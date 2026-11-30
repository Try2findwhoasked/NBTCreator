"""Find room-route blockers and translate supported furniture footprints."""

from collections import deque
from copy import copy
from heapq import heappop, heappush
from itertools import chain, combinations, product
from math import prod

from nbt_building.detail_bearing import SIDES
from nbt_building.detail_use import MAX_ROUTE_POSES, _box, _contains, _size
from nbt_building.operation_route import operation_room
from nbt_building.support_contact import dry_contact_geometry
from nbt_building.work_surface import verify_work_surface
from nbt_collision import EPS, PLAYER_HEIGHT, RADIUS, _move_sweeps, check_routes, collision_cells
from nbt_composition.working_model import point
from nbt_model import AIR, AIR_NAMES, state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


def _state_key(value):
    name,props = effective(value)
    return name,tuple(sorted(props.items()))


def _template(name,blocks,size):
    members = {}
    for row in blocks:
        if not isinstance(row,(list,tuple)) or len(row)!=2:
            raise ValueError('Furniture blocks require an integer offset and an exact state')
        offset = point(row[0])
        value = state(row[1])
        cells,reason = collision_cells(value)
        if (offset in members or any(abs(a)>=n for a,n in zip(offset,size,strict=True)) or reason
                or not cells or not dry_contact_geometry(value)):
            raise ValueError('Furniture blocks need distinct offsets and exact dry occupied geometry')
        members[offset] = (_state_key(value),cells)
    if (0,0,0) not in members:
        raise ValueError('Furniture templates must contain their zero anchor')

    solid = {tuple(2*a+b for a,b in zip(offset,cell,strict=True))
             for offset,(_,cells) in members.items() for cell in cells}
    pending = [min(solid)]
    reached = set(pending)
    while pending:
        x,y,z = pending.pop()
        for dx,dy,dz in SIDES:
            neighbor = (x+dx,y+dy,z+dz)
            if neighbor in solid and neighbor not in reached:
                reached.add(neighbor)
                pending.append(neighbor)
    bottom = min(y for _,y,_ in solid)
    if reached!=solid or bottom%2:
        raise ValueError('Furniture templates need face-connected geometry and bottom contact on a whole-block plane')
    feet = {}
    for x,y,z in solid:
        if y==bottom:
            floor = x//2,y//2-1,z//2
            feet.setdefault(floor,set()).add((x%2,z%2))
    return dict(id=name,members=members,feet=feet)


def compile_relocation(spec,size):
    bounds = {}
    for key in ('source_box','destination_box'):
        box = _box(spec[key])
        if any(a<0 or b>=n for a,b,n in zip(*box,size,strict=True)) or prod(_size(box))>128:
            raise ValueError('Occupied relocation boxes must fit the model and cover at most 128 coordinates each')
        bounds[key] = box
    if ('movable' in spec)==('assemblies' in spec):
        raise ValueError('Specify either exact single movable states or assembly templates')
    grouped = 'assemblies' in spec
    raw = spec['assemblies'] if grouped else spec['movable']
    if not isinstance(raw,list) or not 1<=len(raw)<=16:
        raise ValueError('Occupied relocation needs one to sixteen states or assembly templates')
    templates,ids,shapes = {},set(),set()
    for item in raw:
        if grouped:
            if (not isinstance(item,dict) or set(item)!={'id','blocks'} or not isinstance(item['blocks'],list)
                    or not 2<=len(item['blocks'])<=16):
                raise ValueError('Furniture assemblies need an ID and two to sixteen exact blocks')
            name,blocks = identifier(item['id']),item['blocks']
            if name in ids:
                raise ValueError('Furniture assembly IDs must be distinct')
            ids.add(name)
        else:
            name,blocks = None,[((0,0,0),item)]
        template = _template(name,blocks,size)
        signature = tuple(sorted((p,shape[0]) for p,shape in template['members'].items()))
        if signature in shapes:
            raise ValueError('Movable states and furniture assembly templates must be distinct')
        shapes.add(signature)
        anchor = template['members'][(0,0,0)][0]
        templates.setdefault(anchor,[]).append(template)
    return dict(bounds,templates=templates)


def _points(bounds):
    return product(*(range(lo,hi+1) for lo,hi in zip(*bounds,strict=True)))


def _at(origin,offset):
    return tuple(a+b for a,b in zip(origin,offset,strict=True))


def _move_edits(model,existing,moved):
    desired = dict.fromkeys(existing,AIR)|moved
    return {pos:value for pos,value in desired.items() if model.get(pos)!=value}


def _contacts(path,cells,position):
    # Replay the actual walking sweeps, including vertical portions of half steps.
    shapes = []
    for cell in cells:
        lower = tuple(pos+offset/2 for pos,offset in zip(position,cell,strict=True))
        shapes.append(lower+tuple(value+.5 for value in lower))
    contacts = []
    for index,(a,b) in enumerate(zip(path,path[1:]),1):
        for start,end in _move_sweeps(a,b):
            lo = (min(start[0],end[0])-RADIUS,min(start[1],end[1]),min(start[2],end[2])-RADIUS)
            hi = (max(start[0],end[0])+RADIUS,max(start[1],end[1])+PLAYER_HEIGHT,max(start[2],end[2])+RADIUS)
            if any(all(min(box[d+3],hi[d])-max(box[d],lo[d])>EPS for d in range(3)) for box in shapes):
                contacts.append(index)
                break
    return contacts


def _sources(model,room,config,writable,readable):
    seen = set()
    for source in _points(config['source_box']):
        if not _contains(room,(source,)) or not writable(source) or not readable(source):
            continue
        for template in config['templates'].get(_state_key(model.get(source)),()):
            positions = {_at(source,offset):(key,cells) for offset,(key,cells) in template['members'].items()}
            footprint = frozenset(positions)
            if (footprint in seen or not _contains(room,positions) or not _contains(config['source_box'],positions)
                    or any(not writable(pos) or not readable(pos)
                           or _state_key(model.get(pos))!=key for pos,(key,_) in positions.items())):
                continue
            seen.add(footprint)
            yield source,template,positions,{pos:model.get(pos) for pos in positions}


def _blocker(path,source,template,positions,existing):
    parts = [dict(position=list(pos),state=existing[pos],contact_segments=_contacts(path,cells,pos))
             for pos,(_,cells) in sorted(positions.items())]
    contacts = sorted({index for part in parts for index in part['contact_segments']})
    if not contacts:
        return None
    result = dict(position=list(source),state=existing[source],contact_segments=contacts)
    if template['id'] is not None:
        result.update(assembly=template['id'],members=parts)
    return result


def _ordered_layouts(domains):
    """Enumerate nearby combined destinations without materializing their product."""
    first = (0,)*len(domains)
    pending = [(sum(domain[0][1]['move_distance'] for domain in domains),first)]
    visited = {first}
    while pending:
        _,indices = heappop(pending)
        yield [domain[i] for domain,i in zip(domains,indices,strict=True)]
        for axis,i in enumerate(indices):
            next_key = indices[:axis]+(i+1,)+indices[axis+1:]
            if i+1>=len(domains[axis]) or next_key in visited:
                continue
            visited.add(next_key)
            distance = sum(domain[j][1]['move_distance'] for domain,j in zip(domains,next_key,strict=True))
            heappush(pending,(distance,next_key))


def relocation_options(model,access,issue,config,*,writable,readable,max_source_probes=128,
                       max_moved_items=1,max_layout_probes=256):
    """Find layouts by replaying the original occupied approach without selected furniture."""
    room = access['room']
    origin = room[0]
    scoped = operation_room(model,room)

    def local(point):
        return tuple(v-o for v,o in zip(point,origin,strict=True))

    def world(point):
        return [v+o for v,o in zip(point,origin,strict=True)]

    arrival = local(issue['arrival_feet'])
    target = {issue['station']:local(issue['approach_feet'])}
    reserved = [(*local(box[:3]),*local(box[3:])) for boxes in issue['held_boxes'].values() for box in boxes]
    options,blockers = [],[]
    sources = list(_sources(model,room,config,writable,readable))
    groups = chain.from_iterable(combinations(sources,count) for count in range(1,max_moved_items+1))
    probes,unverified,layouts = 0,0,0
    source_search_truncated,layout_search_truncated = False,False
    for group in groups:
        vacated = {pos:value for _,_,_,existing in group for pos,value in existing.items()}
        if len(vacated)!=sum(len(existing) for _,_,_,existing in group):
            continue
        if probes>=max_source_probes:
            source_search_truncated = True
            break
        removed = copy(scoped)
        removed.blocks = dict(scoped.blocks)
        for pos in vacated:
            removed.put(local(pos),AIR)
        route = check_routes(removed,arrival,target,clearance_boxes=reserved,max_poses=MAX_ROUTE_POSES)
        probes += 1
        if not route['passed']:
            unverified += int(not route['route_geometry_supported'] or route['search_limit_reached'])
            continue
        path = [world(point) for point in route['targets'][0]['path']]
        pieces = [_blocker(path,*item) for item in group]
        if any(piece is None for piece in pieces):
            continue
        if len(group)==1:
            source,template,_,existing = group[0]
            blockers.append(dict(pieces[0],station=issue['station'],path_without_block=path))
            options.extend(_placements(model,source,existing,template,config['destination_box'],
                                       writable=writable,readable=readable))
            continue
        blockers.append(dict(items=pieces,station=issue['station'],path_without_group=path))
        domains = [list(_destination_options(model,source,existing,template,config['destination_box'],vacated,
                                              writable=writable,readable=readable))
                   for source,template,_,existing in group]
        if not all(domains):
            continue
        for selection in _ordered_layouts(domains):
            if layouts>=max_layout_probes:
                layout_search_truncated = True
                break
            layouts += 1
            moved = {pos:value for proposed,_ in selection for pos,value in proposed.items()}
            if len(moved)!=sum(len(proposed) for proposed,_ in selection):
                continue
            edits = _move_edits(model,vacated,moved)
            if edits:
                details = [row for _,row in selection]
                options.append(dict(edits=edits,items=details,move_distance=sum(row['move_distance'] for row in details),
                                    bearing_half_faces=sum(row['bearing_half_faces'] for row in details)))
        if layout_search_truncated:
            break
    def order(row):
        return (row['move_distance'],[(item['source'],item['destination']) for item in row.get('items',[row])])

    unique = {}
    for row in sorted(options,key=order):
        unique.setdefault(tuple(sorted(row['edits'].items())),row)
    return list(unique.values()),dict(source_probes=probes,unverified_source_probes=unverified,blockers=blockers,
                                      source_search_truncated=source_search_truncated,layout_probes=layouts,
                                      layout_search_truncated=layout_search_truncated)


def zone_relocation_options(model,effect,issue,config,*,start,writable,readable,max_source_probes=128,
                            max_moved_items=1,max_layout_probes=256):
    """Follow signed clearance or first-hit evidence through successive removals."""
    sources = list(_sources(model,config['source_box'],config,writable,readable))
    queue,seen = deque([((),issue,())]),set()
    cleared,blockers,options = [],[],[]
    probes,unverified,layouts = 0,int(bool(issue.get('unverified_half_cells'))),0
    source_cut,layout_cut = False,False
    while queue and not source_cut:
        selected,current,evidence = queue.popleft()
        sites = {tuple(row['position']):row for row in current.get('blockers',())}
        for index,(origin,template,positions,existing) in enumerate(sources):
            if index in selected or not (positions.keys() & sites.keys()):
                continue
            combined = tuple(sorted((*selected,index)))
            if combined in seen:
                continue
            seen.add(combined)
            group = [sources[i] for i in combined]
            vacated = {pos:value for _,_,_,old in group for pos,value in old.items()}
            if len(vacated)!=sum(len(item[3]) for item in group):
                continue
            if probes>=max_source_probes:
                source_cut = True
                break
            removed = copy(model)
            removed.blocks = dict(model.blocks)
            for pos in vacated:
                removed.put(pos,AIR)
            probes += 1
            _,remaining = verify_work_surface(removed,effect,start=start)
            witness = dict(position=list(origin),state=existing[origin],zone=current['zone'],
                           blockers=[sites[p] for p in sorted(positions.keys() & sites.keys())])
            if template['id'] is not None:
                witness['assembly'] = template['id']
                witness['member_positions'] = [list(p) for p in sorted(positions)]
            proven = (*evidence,witness)
            if remaining is None:
                cleared.append((group,vacated))
                blockers.append(proven[0] if len(proven)==1 else dict(items=list(proven)))
            elif remaining['code']=='WORK_SURFACE_ZONE_TOO_SMALL':
                unverified += int(bool(remaining['unverified_half_cells']))
                if len(combined)<max_moved_items:
                    queue.append((combined,remaining,proven))

    for group,vacated in cleared:
        domains = [list(_destination_options(model,source,existing,template,config['destination_box'],vacated,
                                              writable=writable,readable=readable))
                   for source,template,_,existing in group]
        if not all(domains):
            continue
        for selection in _ordered_layouts(domains):
            if layouts>=max_layout_probes:
                layout_cut = True
                break
            layouts += 1
            moved = {pos:value for proposal,_ in selection for pos,value in proposal.items()}
            if len(moved)!=sum(len(proposal) for proposal,_ in selection):
                continue
            edits = _move_edits(model,vacated,moved)
            if not edits:
                continue
            parts = [row for _,row in selection]
            offer = (parts[0] if len(parts)==1 else dict(items=parts,
                move_distance=sum(row['move_distance'] for row in parts),
                bearing_half_faces=sum(row['bearing_half_faces'] for row in parts)))
            options.append(dict(offer,edits=edits))
        if layout_cut:
            break
    options.sort(key=lambda row:(row['move_distance'],len(row['edits']),
                                 tuple(tuple(item['destination']) for item in row.get('items',[row]))))
    unique = {}
    for option in options:
        unique.setdefault(tuple(sorted(option['edits'].items())),option)
    return list(unique.values()),dict(source_probes=probes,unverified_source_probes=unverified,blockers=blockers,
        source_search_truncated=source_cut,layout_probes=layouts,layout_search_truncated=layout_cut)


def _placements(model,source,existing,template,bounds,*,writable,readable):
    for moved,row in _destination_options(model,source,existing,template,bounds,existing,
                                            writable=writable,readable=readable):
        yield dict(row,edits=_move_edits(model,existing,moved))


def zone_move_candidates(model,issue,config,*,writable,readable):
    """Enumerate legal landings for authorized items with an observed contact."""
    sites = {tuple(row['position']) for row in issue.get('blockers',())}
    for source,template,positions,existing in _sources(model,config['source_box'],config,writable,readable):
        hit = positions.keys() & sites
        if hit:
            for row in _placements(model,source,existing,template,config['destination_box'],
                                   writable=writable,readable=readable):
                support = [dict(position=list(_at(row['destination'],offset)),half_cells=[list(p) for p in sorted(cells)])
                           for offset,cells in sorted(template['feet'].items())]
                yield dict(row,blocker_positions=[list(p) for p in sorted(hit)],support=support)


def worktop_bearing_faces(model,requirements,readable):
    bearing = 0
    for foot,cells in requirements:
        if not model.in_bounds(foot) or not readable(foot):
            return None
        floor = model.get(foot)
        if not dry_contact_geometry(floor):
            return None
        below,_ = collision_cells(floor)
        if not cells<={(x,z) for x,y,z in below if y==1}:
            return None
        bearing += len(cells)
    return bearing


def _destination_options(model,source,existing,template,bounds,vacated,*,writable,readable):
    options = []
    for destination in _points(bounds):
        if destination==source:
            continue
        moved = {_at(destination,offset):existing[_at(source,offset)] for offset in template['members']}
        if not _contains(bounds,moved) or any(
                not writable(pos) or not readable(pos) or (pos not in vacated and model.get(pos) not in AIR_NAMES)
                for pos in moved):
            continue
        requirements = [(_at(destination,offset),cells) for offset,cells in template['feet'].items()]
        bearing = worktop_bearing_faces(model,requirements,lambda p: p not in vacated and readable(p))
        if bearing is not None:
            distance = sum(abs(a-b) for a,b in zip(source,destination,strict=True))
            row = dict(source=list(source),destination=list(destination),move_distance=distance,bearing_half_faces=bearing)
            if template['id'] is not None:
                row.update(assembly=template['id'],members=[
                    dict(source=list(_at(source,offset)),destination=list(_at(destination,offset)),
                         state=existing[_at(source,offset)]) for offset in sorted(template['members'])])
            options.append((moved,row))
    return sorted(options,key=lambda option:(option[1]['move_distance'],option[1]['destination']))
