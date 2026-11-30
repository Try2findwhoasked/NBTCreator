"""Find exact half-brick support paths in a leased area without moving existing details."""
from collections import ChainMap, Counter, defaultdict, deque
from copy import copy
from heapq import heappop, heappush
from itertools import combinations, count, product
from math import prod

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_agent.authoring_fixture_repair import _site_scope
from nbt_agent.authoring_tasks import boxes
from nbt_building.detail_bearing import SIDES, _face_contacts, _fine, _geometry
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.support_audit import _component, footing
from nbt_building.support_contact import (
    contact_distances, dry_contact_geometry, measure_bridge_distribution, measure_support_contact, measure_support_failure,
    support_anchor_issue, support_body,
)
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict, point, value_at
from nbt_model import AIR, AIR_NAMES
from nbt_registry import effective, normalize


def _neighbours(pos):
    x,y,z = pos
    return ((side,(x+dx,y+dy,z+dz)) for side,(dx,dy,dz) in enumerate(SIDES))


def _reseat_options(raw):
    if not isinstance(raw,list) or not 1<=len(raw)<=6:
        raise ValueError('Support reseating requires one to six explicit connectors')
    selected = {}
    for row in raw:
        if (not isinstance(row,dict) or set(row)!={'pos','before'} or not isinstance(row['before'],list)
                or len(row['before'])!=2 or not isinstance(row['before'][0],str) or type(row['before'][1]) is not bool):
            raise ValueError('Support reseating requires the exact slab state and wall layer')
        pos = point(row['pos'])
        before = normalize(row['before'][0])
        material,properties = effective(before)
        half = properties.get('type')
        if (pos in selected or not material.endswith('_slab') or half not in ('top','bottom')
                or properties.get('waterlogged')!='false'):
            raise ValueError('Support reseating requires distinct dry single slabs')
        value = normalize(dict(Name=material,Properties=dict(properties,type='top' if half=='bottom' else 'bottom')))
        selected[pos] = ([before,row['before'][1]],value)
    return selected


def _reseat_ground(model,start,roots,physical_fine,minimum):
    new_roots = footing(model,start,None)
    if not roots<=new_roots:
        return None,'SUPPORT_RESEAT_FOOTING_LOST'
    physical,_ = _component(model,new_roots,set())
    if not physical_fine<=physical:
        return None,'SUPPORT_RESEAT_EXISTING_CONTACT_LOST'
    if minimum==1:
        return physical,None
    strong,_ = _component(model,new_roots,set(),min_half_faces=minimum)
    return strong,None


def _reseat_seeds(model,options,start,roots,physical_fine,strong_fine,minimum,max_writes,limit):
    """Try bounded combinations, keeping pieces already supported at their old threshold."""
    combinations_to_try = (group for size in range(1,min(max_writes,len(options))+1)
                           for group in combinations(sorted(options),size))
    seeds,used,rejected = [],0,Counter()
    for group in combinations_to_try:
        if used==limit:
            return seeds,used,True,rejected
        used += 1
        edits = {pos:options[pos][1] for pos in group}
        overlay = copy(model)
        overlay.blocks = ChainMap(edits,model.blocks)
        attached,issue = _reseat_ground(overlay,start,roots,physical_fine,minimum)
        if issue or not strong_fine<=attached:
            rejected[issue or 'SUPPORT_RESEAT_EXISTING_WIDTH_LOST'] += 1
            continue
        seeds.append((edits,overlay,attached))
    return seeds,used,False,rejected


def _relay_ports(model,group,grounded,positions,variants,readable,min_half_faces):
    """Index writable states that touch the same readable existing component."""
    components,ports,by_tile = {},defaultdict(set),defaultdict(set)
    terminal = group|grounded

    def visible(p):
        return (p not in terminal and readable(p)
                and effective(model.get(p))[1].get('waterlogged')!='true')

    for pos in sorted(positions):
        for side,neighbour in _neighbours(pos):
            if neighbour in terminal or neighbour in positions:
                continue
            shape = _geometry(model.get(neighbour))
            if not shape or not shape[side^1] or not visible(neighbour):
                continue
            keys = [(pos,tile) for tile,faces,_ in variants
                    if (faces[side]&shape[side^1]).bit_count()>=min_half_faces]
            if not keys:
                continue
            if neighbour not in components:
                members,_ = _component(model,{neighbour},terminal,visible=visible,min_half_faces=min_half_faces)
                components.update(dict.fromkeys(members,neighbour))
            component = components[neighbour]
            ports[component].update(keys)
            for key in keys:
                by_tile[key].add(component)
    return {component:sorted(keys) for component,keys in ports.items() if len(keys)>1},by_tile


def _path_frontier(model,group,grounded,positions,tiles,max_writes,min_half_faces,readable):
    """Expose the next path expansion's lower bound and the last expansion's proposal."""
    variants = [(tile,_geometry(tile),volume) for tile,volume in tiles]
    shapes = {tile:faces for tile,faces,_ in variants}
    volumes = dict(tiles)
    ports,by_tile = _relay_ports(model,group,grounded,positions,variants,readable,min_half_faces)
    anchors,remaining,pending = {},{},deque()
    for pos in sorted(positions):
        neighbours = [(side,anchor,_geometry(model.get(anchor))) for side,anchor in _neighbours(pos)
                      if anchor in grounded]
        for tile,faces,_ in variants:
            contacts = [(anchor,(faces[side]&shape[side^1]).bit_count())
                        for side,anchor,shape in neighbours
                        if (faces[side]&shape[side^1]).bit_count()>=min_half_faces]
            if contacts:
                key = pos,tile
                anchors[key] = min(contacts,key=lambda row:(-row[1],row[0]))
                remaining[key] = 0
                pending.append((key,faces))
    # Each exact existing component is a free connection between its ports.
    # Reverse distances count only the writable states crossed.
    expanded_relays = set()
    while pending:
        (pos,tile),faces = pending.popleft()
        distance = remaining[pos,tile]+1
        for side,neighbour in _neighbours(pos):
            if neighbour not in positions:
                continue
            for other,shape,_ in variants:
                key = neighbour,other
                if key not in remaining and (faces[side]&shape[side^1]).bit_count()>=min_half_faces:
                    remaining[key] = distance
                    pending.append((key,shape))
        for component in sorted(by_tile.get((pos,tile),())):
            if component in expanded_relays:
                continue
            expanded_relays.add(component)
            for key in ports.get(component,()):
                if key not in remaining:
                    remaining[key] = distance
                    pending.append((key,shapes[key[1]]))

    queue,visited,completed = [],set(),set()
    sequence = count()
    too_deep = False
    minimum = None

    def extend(start,member,path,volume,faces,areas,used_relay):
        nonlocal too_deep,minimum
        occupied = {pos for pos,_ in path}

        def add(key,area,relay):
            nonlocal too_deep,minimum
            if key[0] in occupied or key not in remaining:
                return
            chain = path+(key,)
            bound = len(chain)+remaining[key]
            if not path and (minimum is None or bound<minimum):
                minimum = bound
            if bound>max_writes:
                too_deep = True
                return
            identity = chain[-1],frozenset(chain)
            if identity not in visited:
                visited.add(identity)
                heappush(queue,(bound,volume+volumes[key[1]],next(sequence),start,chain,areas+(area,),relay))

        for side,neighbour in _neighbours(member):
            if neighbour not in positions:
                continue
            for tile,shape,_ in variants:
                area = (faces[side]&shape[side^1]).bit_count()
                if area>=min_half_faces:
                    add((neighbour,tile),area,used_relay)
        if path:
            for component in sorted(by_tile.get(path[-1],())):
                for key in ports.get(component,()):
                    add(key,min_half_faces,True)

    for member in sorted(group):
        extend(member,member,(),0,_geometry(model.get(member)),(),False)
    proposal = None
    while queue:
        yield queue[0][:2],proposal,too_deep,minimum
        _,volume,_,member,path,areas,used_relay = heappop(queue)
        proposal = None
        pos,tile = path[-1]
        shape = _geometry(tile)
        connection = anchors.get((pos,tile))
        if connection:
            edits = dict(path)
            identity = frozenset(path)
            if identity not in completed:
                completed.add(identity)
                anchor,area = connection
                proposal = dict(edits=edits,added_volume=volume,path=[list(p) for p,_ in path],member=list(member),
                                anchor=list(anchor),minimum_half_faces=min((*areas,area)))
                if used_relay:
                    proposal['_used_relay'] = True
        else:
            extend(member,pos,path,volume,shape,areas,used_relay)
    yield None,proposal,too_deep,minimum


def _search_paths(model,group,grounded,positions,tiles,max_writes,max_states,readable,*,max_paths=None,min_half_faces=1):
    """Enumerate thin and full-block paths by exact contacts, then write cost."""
    frontier = _path_frontier(model,group,grounded,positions,tiles,max_writes,min_half_faces,readable)
    priority,_,too_deep,minimum = next(frontier)
    proposals,states = [],0
    while priority is not None and states<max_states and (max_paths is None or len(proposals)<max_paths):
        priority,proposal,too_deep,minimum = next(frontier)
        states += 1
        if proposal:
            proposals.append(proposal)
    return proposals,states,priority is not None,too_deep,minimum


def _join_paths(model,groups,grounded,positions,tiles,max_writes,max_states,max_trials,readable,*,
                partial=False,min_half_faces=1):
    """Grow from exact grounded geometry; each new branch can use any earlier branch."""
    sequence = count()
    queue = [(0,0,0,next(sequence),{},set())]
    visited = {frozenset()}
    original_anchors = {p for p in grounded if readable(p)}
    states,plans,truncated,too_deep = 0,[],False,False
    while queue:
        writes,volume,_,_,edits,reached = heappop(queue)
        unresolved = [group for group in groups if not group & reached]
        if edits and (partial or not unresolved):
            plan = dict(edits=edits,added_volume=volume)
            if partial:
                plan['reached'] = reached
            plans.append(plan)
        if not unresolved:
            if not partial and len(plans)>max_trials:
                truncated |= bool(queue)
                break
            continue
        if writes==max_writes:
            too_deep = True
            continue
        if states>=max_states:
            truncated = True
            continue
        overlay = copy(model)
        overlay.blocks = ChainMap(edits,model.blocks)
        anchors = original_anchors | reached
        available = positions-edits.keys()
        for index,group in enumerate(unresolved):
            remaining = max_states-states
            if remaining<=0:
                truncated = True
                break
            allowance = max(1,remaining//(len(unresolved)-index))
            options,used,cut,limited,_ = _search_paths(overlay,group,anchors,available,tiles,
                max_writes-writes,allowance,readable,max_paths=min(24,max_trials+1),min_half_faces=min_half_faces)
            states += used
            truncated |= cut
            too_deep |= limited
            for option in options:
                combined = edits|option['edits']
                signature = frozenset(combined.items())
                if signature in visited:
                    continue
                visited.add(signature)
                candidate = copy(model)
                candidate.blocks = ChainMap(combined,model.blocks)
                attached,_ = _component(candidate,combined.keys(),grounded,visible=readable,
                                         min_half_faces=min_half_faces)
                heappush(queue,(len(combined),volume+option['added_volume'],
                               -sum(bool(branch & attached) for branch in groups),
                               next(sequence),combined,attached))
    return plans,states,truncated,too_deep,None


def _bridge_trace(model,target,anchors,edits,readable,min_half_faces):
    """Verify a target's final support path to an originally grounded block."""
    pending,prior = deque([target]),{target:(None,None)}
    while pending:
        pos = pending.popleft()
        if pos in anchors:
            route,areas,anchor = [pos],[],pos
            while prior[pos][0] is not None:
                parent,area = prior[pos]
                areas.append(area)
                route.append(parent)
                pos = parent
            route.reverse()
            writes = [i for i,p in enumerate(route) if p in edits]
            proof = dict(target=list(target),anchor=list(anchor),path=[list(route[i]) for i in writes],
                         minimum_half_faces=min(areas))
            relays = [[list(route[a+1]),list(route[b-1])] for a,b in zip(writes,writes[1:]) if b>a+1]
            if relays:
                proof['existing_relay_segments'] = relays
            return proof
        for adjacent,area in _face_contacts(model,pos):
            if area is not None and area>=min_half_faces and adjacent not in prior and readable(adjacent):
                prior[adjacent] = (pos,area)
                pending.append(adjacent)
    return None


def _signed_trace(model,target,effect,edits,readable):
    lo,hi = effect['bounds']
    region = dict(lo=lo,hi=hi)

    def local(p):
        return (readable(p) and inside(p,region)
                and effective(model.get(p))[1].get('waterlogged')!='true')

    return _bridge_trace(model,target,{p for p in effect['anchors'] if local(p)},edits,local,effect['min_half_faces'])


def _discover(model,grounded,region,readable,limit,min_half_faces,*,physical=None):
    """Bind one readable representative per verified detached component."""
    present = {p:value for p,value in model.blocks.items() if inside(p,region) and _fine(value)}
    dry = {p for p,value in present.items()
           if any(_geometry(value) or ()) and effective(value)[1].get('waterlogged')!='true'}
    attached = dry & grounded
    unscanned = dry-grounded
    skipped,found = [],[]
    for representative in sorted(unscanned):
        if representative not in unscanned:
            continue
        group,unknown = _component(model,{representative},grounded,watch_unknown=True,min_half_faces=min_half_faces)
        unscanned.difference_update(group)
        if any(not readable(p) for p in group|unknown):
            skipped.append(dict(position=list(representative),reason='outside_read_scope'))
        elif unknown:
            skipped.append(dict(position=list(representative),reason='unverified_contacts'))
        else:
            members = {p for p in group if _fine(model.get(p))}
            found.append((representative,group,members))
    physical = grounded if physical is None else physical
    found.sort(key=lambda row:(row[0] in physical,-len(row[2]),row[0]))
    report = dict(bounds=region,scanned_fine_blocks=len(present),already_grounded_fine_blocks=len(attached),
                  unsupported_fine_blocks=len(present)-len(dry),unverified_components=len(skipped),
                  skipped_examples=skipped[:8],verified_detached_components=len(found),
                  selected_components=min(len(found),limit),deferred_components=max(0,len(found)-limit))
    if min_half_faces>1:
        weak = sum(pos in physical for pos,_,_ in found)
        report.update(verified_floating_components=len(found)-weak,subthreshold_components=weak,
                      priority=[dict(pos=list(pos),status='subthreshold' if pos in physical else 'floating')
                                for pos,_,_ in found[:limit]])
    return found[:limit],report


def _signed_scope(model,effect,readable):
    lo,hi = effect['bounds']
    region = dict(lo=lo,hi=hi)

    def local(p):
        return inside(p,region) and readable(p)

    def dry(p):
        return local(p) and dry_contact_geometry(model.get(p))

    return local,dry


def _signed_deficit(overlay,scoped_demands,readable):
    for effect,selected in scoped_demands.values():
        local,dry = _signed_scope(overlay,effect,readable)
        threshold = effect['min_half_faces']
        anchors = {p for p in effect['anchors'] if dry(p)}
        maximum = effect.get('max_face_steps')
        if maximum is not None:
            nearby = contact_distances(overlay,anchors,local,threshold,maximum)
            overlong = selected-nearby.keys()
            if overlong:
                return overlay,anchors,overlong,local,dry,threshold,set(),maximum
        connected,_ = _component(overlay,anchors,set(),visible=dry,min_half_faces=threshold)
        missing = selected-connected
        if missing:
            return overlay,connected,missing,local,dry,threshold,set(),None
        if 'min_after_single_loss' not in effect:
            continue
        failure = measure_support_failure(overlay,anchors,effect['targets'],dry,threshold)
        if failure['guaranteed_supported_fine_blocks']>=effect['min_after_single_loss']:
            continue
        if not failure['critical_supports']:
            return overlay,connected,set(),local,dry,threshold,set(),None
        cut = tuple(failure['critical_supports'][0]['position'])
        fault = copy(overlay)
        fault.blocks = ChainMap({cut:AIR},overlay.blocks)
        _,fault_scope = _signed_scope(fault,effect,readable)
        remaining,_ = _component(fault,anchors,set(),visible=fault_scope,min_half_faces=threshold)
        return fault,remaining,selected-remaining,local,fault_scope,threshold,{cut},None
    return None


def _shortcut_frontier(model,target,anchors,positions,tiles,max_writes,threshold,maximum,dry):
    """Enumerate exact paths under the signed contact and distance limits."""
    queue,best,finished = [],{},set()
    sequence = count()
    too_deep = False
    volumes = dict(tiles)

    def lower_bound(pos):
        return min((sum(abs(a-b) for a,b in zip(pos,anchor,strict=True)) for anchor in anchors),default=maximum+1)

    def enqueue(pos,edits,steps,volume):
        if steps+lower_bound(pos)>maximum:
            return
        key = pos,frozenset(edits.items())
        if steps>=best.get(key,maximum+1):
            return
        best[key] = steps
        heappush(queue,(len(edits),volume,steps,next(sequence),pos,edits,key))

    enqueue(target,{},0,0)
    proposal = None
    while queue:
        yield queue[0][:2],proposal,too_deep,None
        writes,volume,steps,_,pos,edits,key = heappop(queue)
        proposal = None
        if steps!=best[key]:
            continue
        if pos in anchors:
            if edits and key[1] not in finished:
                finished.add(key[1])
                proposal = dict(edits=edits,added_volume=volume)
            continue
        faces = _geometry(edits.get(pos,model.get(pos)))
        for side,q in _neighbours(pos):
            if steps+1+lower_bound(q)>maximum:
                continue
            if q in edits or dry(q):
                value = edits.get(q,model.get(q))
                if (faces[side]&_geometry(value)[side^1]).bit_count()>=threshold:
                    enqueue(q,edits,steps+1,volume)
            elif q in positions:
                for tile in volumes:
                    if (faces[side]&_geometry(tile)[side^1]).bit_count()<threshold:
                        continue
                    if writes<max_writes:
                        enqueue(q,edits|{q:tile},steps+1,volume+volumes[tile])
                    else:
                        too_deep = True
    yield None,proposal,too_deep,None


def _signed_plans(model,demands,positions,tiles,max_writes,max_states,readable):
    """Search the declared local contact graphs before spending validation trials."""
    sequence = count()
    queue = [(0,0,False,next(sequence),{},0,None)]
    visited = {frozenset()}
    used,plans,truncated,too_deep = 0,[],False,False
    scoped_demands = {}
    for target,effect in demands:
        scoped_demands.setdefault(id(effect),(effect,set()))[1].add(target)

    def schedule(frontier,priority,edits,volume):
        if priority is not None:
            length,amount = priority
            heappush(queue,(len(edits)+length,volume+amount,True,next(sequence),edits,volume,frontier))

    while queue:
        _,_,_,_,edits,volume,frontier = heappop(queue)
        if frontier is not None:
            if used>=max_states:
                truncated = True
                continue
            priority,option,limited,_ = next(frontier)
            used += 1
            too_deep |= limited
            if option:
                combined = edits|option['edits']
                signature = frozenset(combined.items())
                if signature not in visited:
                    visited.add(signature)
                    added = volume+option['added_volume']
                    heappush(queue,(len(combined),added,False,next(sequence),combined,added,None))
            schedule(frontier,priority,edits,volume)
            continue

        overlay = copy(model)
        overlay.blocks = ChainMap(edits,model.blocks)
        writes = len(edits)
        pending = _signed_deficit(overlay,scoped_demands,readable)
        if pending is None:
            if edits:
                plans.append(dict(edits=edits,added_volume=volume))
            continue
        if writes>=max_writes or used>=max_states:
            too_deep |= writes>=max_writes
            truncated |= used>=max_states
            continue
        search_model,connected,missing,local,dry,threshold,excluded,maximum = pending
        cells = {p for p in positions-edits.keys()-excluded if local(p)}
        covered = set()
        for target in sorted(missing):
            if target in covered:
                continue
            if maximum is None:
                group,_ = _component(search_model,{target},connected,visible=dry,min_half_faces=threshold)
                covered.update(group)
                frontier = _path_frontier(search_model,group,connected,cells,tiles,max_writes-writes,threshold,dry)
            else:
                frontier = _shortcut_frontier(search_model,target,connected,cells,tiles,max_writes-writes,
                                              threshold,maximum,dry)
            priority,_,limited,_ = next(frontier)
            too_deep |= limited
            schedule(frontier,priority,edits,volume)
    return plans,used,truncated,too_deep


def search_support_bridge(working,package,team,request):
    search = request['search']
    spec = search['support_bridge']
    required = {'bounds','max_writes'}
    selectors = {'target','targets','discover'}
    if (set(search)!={'support_bridge'} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|selectors|{'slab','allow_double','max_trials','max_states','min_half_faces','reseats'}
            or len(selectors&spec.keys())!=1
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Support bridge requires an existing detail, connector bounds and a write budget')
    task_map = request['task_map']
    if not isinstance(task_map,dict) or set(task_map)!={'support_bridge'} or len(team['tasks'])!=1:
        raise ValueError('Support bridge requires one active task mapped from support_bridge')
    key = task_map['support_bridge']
    task = team['tasks'].get(key) if isinstance(key,str) else None
    if task is None:
        raise ValueError('Support bridge task is missing')
    bound, = boxes([spec['bounds']],[task['write_box']])
    boxes([bound],package['read_boxes'])
    if prod(hi-lo+1 for lo,hi in zip(bound['lo'],bound['hi'],strict=True))>4096:
        raise ValueError('Support bridge bounds exceed 4096 cells')
    max_writes,max_trials,max_states = spec['max_writes'],spec.get('max_trials',32),spec.get('max_states',1024)
    if (type(max_writes) is not int or not 1<=max_writes<=min(16,working.limits['max_written_positions'])
            or type(max_trials) is not int or not 1<=max_trials<=128
            or type(max_states) is not int or not 1<=max_states<=4096):
        raise ValueError('Support bridge exceeds its planning or validation limits')
    min_half_faces = spec.get('min_half_faces',1)
    if type(min_half_faces) is not int or not 1<=min_half_faces<=4:
        raise ValueError('Support bridge min_half_faces must be an integer from 1 to 4')
    automatic = 'discover' in spec
    joint = automatic or 'targets' in spec
    raw = [] if automatic else spec['targets'] if joint else [spec['target']]
    if not automatic and (not isinstance(raw,list) or not 1<=len(raw)<=8):
        raise ValueError('Support bridge needs one to eight targets')
    model = working.model

    def readable(p):
        return model.in_bounds(p) and inside(p,task['read_box']) and any(inside(p,r) for r in package['read_boxes'])

    if automatic:
        discovery = spec['discover']
        if not isinstance(discovery,dict) or 'bounds' not in discovery or discovery.keys()-{'bounds','max_components'}:
            raise ValueError('Support discovery requires bounds and an optional component limit')
        region, = boxes([discovery['bounds']],[task['read_box']])
        boxes([region],package['read_boxes'])
        if not model.in_bounds(tuple(region['lo'])) or not model.in_bounds(tuple(region['hi'])):
            raise ValueError('Support discovery bounds must fit the model')
        limit = discovery.get('max_components',8)
        if type(limit) is not int or not 1<=limit<=8:
            raise ValueError('Support discovery component limit must be 1 to 8')
    declared = {}
    for target in raw:
        if (not isinstance(target,dict) or set(target)!={'pos','before'} or not isinstance(target['before'],list)
                or len(target['before'])!=2 or not isinstance(target['before'][0],str)
                or type(target['before'][1]) is not bool):
            raise ValueError('Support bridge target needs pos and its exact state and wall layer')
        pos = point(target['pos'])
        if not readable(pos) or pos in declared:
            raise ValueError('Support bridge targets must be unique and inside the granted read area')
        prior = normalize(target['before'][0])
        if not _fine(prior) or not any(_geometry(prior) or ()) or effective(prior)[1].get('waterlogged')=='true':
            raise ValueError('Support bridge target must be a dry slab or stair with exact faces')
        declared[pos] = [prior,target['before'][1]]
    allowed = spec.get('allow_double',True)
    if type(allowed) is not bool:
        raise ValueError('allow_double must be boolean')
    material,properties = effective(normalize(spec.get('slab','spruce_slab')))
    reseats = _reseat_options(spec['reseats']) if 'reseats' in spec else {}
    if not material.endswith('_slab'):
        raise ValueError('Support bridge material must be a slab')
    tiles = [(normalize(dict(Name=material,Properties=dict(properties,type=half,waterlogged='false'))),
              1.0 if half=='double' else .5) for half in (('bottom','top','double') if allowed else ('bottom','top'))]
    definitions = [row for row in package.get('detail_checks',[]) if 'support_contact' in row]
    model_box = dict(lo=[0,0,0],hi=[n-1 for n in model.size])
    checks = [(check,effect) for check,_,effect,_ in compile_detail_checks(
        definitions,package['write_boxes'],package['read_boxes'],model_box)]

    revisions = {key:task['revision']}
    identity = [package['source_binding'],package['id'],package['revision'],team['fence'],revisions,spec]
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  attempted=0,issues=[],candidates=[],proposal_created=False,approval_created=False,
                  required_half_faces=min_half_faces)
    if joint and not automatic:
        result['targets'] = [list(p) for p in sorted(declared)]
    elif not joint:
        result['target'] = list(next(iter(declared)))

    def finish(status,issue=None):
        working._unchanged()
        if issue:
            result['issues'].append(issue)
        return dict(result,status=status)

    for pos,prior in declared.items():
        if prior!=value_at(model,working.walls,pos):
            return finish('infeasible',dict(code='PATCH_BASE_MISMATCH',position=list(pos)))
    for pos,(before,_) in reseats.items():
        if not readable(pos) or not inside(pos,bound) or _site_scope(pos,task,package['protected_boxes']):
            return finish('infeasible',dict(code='SUPPORT_RESEAT_OUTSIDE_WRITE'))
        if before!=value_at(model,working.walls,pos):
            return finish('infeasible',dict(code='PATCH_BASE_MISMATCH',position=list(pos)))
    start = working.context.get('start')
    roots = footing(model,start,None)
    if not roots:
        return finish('evidence_incomplete',dict(code='SUPPORT_FOOTING_UNVERIFIED'))
    grounded,_ = _component(model,roots,set(),min_half_faces=min_half_faces)
    physical = grounded
    if min_half_faces!=1 and (checks or automatic or reseats):
        physical,_ = _component(model,roots,set())
    demands,anchor_issues,baseline_issues,bodies = [],{},{},{}
    for check,effect in checks:
        hosts = physical
        if 'min_after_single_loss' in effect:
            threshold = effect['min_half_faces']
            if threshold not in bodies:
                bodies[threshold] = support_body(model,roots,threshold)
            hosts = bodies[threshold]
        if issue:=support_anchor_issue(model,model,effect,hosts,hosts):
            anchor_issues[check] = issue
            continue
        _,issue = measure_support_contact(model,effect)
        if issue:
            baseline_issues[check] = issue
            for row in issue.get('measurements',[]):
                pos = tuple(row['target'])
                selected = inside(pos,region) if automatic else pos in declared
                if selected and readable(pos) and ('min_after_single_loss' in effect
                                                    or 'max_face_steps' in effect
                                                    or row['minimum_half_faces']<effect['min_half_faces']):
                    demands.append((pos,effect))
    policy_targets = {pos for pos,_ in demands}
    if automatic:
        discovered,result['discovery'] = _discover(model,grounded,region,readable,limit,min_half_faces,physical=physical)
        declared = {pos:value_at(model,working.walls,pos) for pos,_,_ in discovered}
        reinforced = sorted((policy_targets & grounded)-declared.keys())
        retained = reinforced[:limit-len(declared)]
        declared.update((pos,value_at(model,working.walls,pos)) for pos in retained)
        if reinforced:
            result['discovery']['signed_reinforcement_targets'] = [list(p) for p in retained]
            result['discovery']['deferred_components'] += len(reinforced)-len(retained)
        result['targets'] = [list(p) for p in sorted(declared)]
        result['discovery']['bindings'] = [dict(pos=list(p),before=declared[p]) for p in sorted(declared)]
        if not declared:
            for check,effect in checks:
                issue = anchor_issues.get(check) or baseline_issues.get(check)
                if issue and any(inside(pos,region) for pos in effect['targets']):
                    return finish('evidence_incomplete',dict(code='DETAIL_CHECK_FAILED',check=check,
                                  kind='support_contact',check_code=issue['code']))
            incomplete = result['discovery']['unverified_components'] or result['discovery']['unsupported_fine_blocks']
            return finish('evidence_incomplete' if incomplete else 'no_change_needed')
    pending = declared.keys()-grounded
    selected_targets = set(declared)
    if automatic:
        selected_targets.update(p for _,group,_ in discovered for p in group)
    demands = [(pos,effect) for pos,effect in demands if pos in selected_targets]
    policy_targets = {pos for pos,_ in demands}
    for check,effect in checks:
        if check in anchor_issues and selected_targets.intersection(effect['targets']):
            issue = anchor_issues[check]
            return finish('evidence_incomplete',dict(code='DETAIL_CHECK_FAILED',check=check,
                          kind='support_contact',check_code=issue['code']))
    if not pending and not demands:
        for check,effect in checks:
            if check in baseline_issues and selected_targets.intersection(effect['targets']):
                return finish('evidence_incomplete',dict(code='DETAIL_CHECK_FAILED',check=check,
                              kind='support_contact',check_code=baseline_issues[check]['code']))
        return finish('no_change_needed')
    groups,targets,covered = [],set(),set()
    for pos in (() if automatic else sorted(pending)):
        if pos in covered:
            continue
        group,unknown = _component(model,{pos},grounded,watch_unknown=True,min_half_faces=min_half_faces)
        if any(not readable(p) for p in group|unknown):
            return finish('evidence_incomplete',dict(code='SUPPORT_COMPONENT_OUTSIDE_READ',outside_read_scope=True))
        if unknown:
            return finish('evidence_incomplete',dict(code='DETAIL_BEARING_UNVERIFIED',
                                                    unknown_neighbours=[list(p) for p in sorted(unknown)[:8]]))
        groups.append(group)
        covered.update(group)
        targets.update(p for p in group if _fine(model.get(p)))
    if automatic:
        groups = [group for _,group,_ in discovered]
        targets = set().union(*(members for _,_,members in discovered))
    if reseats.keys() & (targets | selected_targets):
        return finish('infeasible',dict(code='SUPPORT_RESEAT_TARGET_PROTECTED'))
    positions,excluded = set(),Counter()
    for p in product(*(range(lo,hi+1) for lo,hi in zip(bound['lo'],bound['hi'],strict=True))):
        issue = _site_scope(p,task,package['protected_boxes'])
        if issue or not readable(p):
            excluded['outside_write_or_protected'] += 1
        elif model.get(p) not in AIR_NAMES:
            excluded['occupied'] += 1
        else:
            positions.add(p)
    anchored = {p for p in grounded if readable(p)}
    seeded,reseat_states,reseat_cut,reseat_rejected = [],0,False,{}
    if reseats:
        physical_fine = {p for p in physical if _fine(model.get(p))}
        strong_fine = physical_fine & grounded
        seeded,reseat_states,reseat_cut,reseat_rejected = _reseat_seeds(
            model,reseats,start,roots,physical_fine,strong_fine,min_half_faces,max_writes,max_states)
    planning_limit = max_states-reseat_states
    guided,signed_states,signed_cut,signed_limited = [],0,False,False
    if demands and planning_limit:
        allowance = max(1,planning_limit//2) if groups else planning_limit
        guided,signed_states,signed_cut,signed_limited = _signed_plans(
            model,demands,positions,tiles,max_writes,allowance,readable)
    remaining = planning_limit-signed_states
    hybrids = [seed for seed in seeded if len(seed[0])<max_writes]
    hybrid_budget = remaining//2 if hybrids and groups else 0
    ordinary_budget = remaining-hybrid_budget
    plans,used,too_deep,minimum = [],0,False,None
    truncated = bool((groups and not remaining) or (demands and not planning_limit))
    if groups and ordinary_budget:
        if len(groups)==1:
            plans,used,truncated,too_deep,minimum = _search_paths(model,groups[0],anchored,positions,tiles,
                max_writes,ordinary_budget,readable,min_half_faces=min_half_faces)
        else:
            plans,used,truncated,too_deep,minimum = _join_paths(model,groups,grounded,positions,tiles,max_writes,
                                       ordinary_budget,max_trials,readable,partial=automatic,min_half_faces=min_half_faces)
    hybrid_budget = remaining-used
    truncated |= signed_cut or reseat_cut
    too_deep |= signed_limited
    if guided:
        volumes = dict(tiles)
        combined = []
        # Preserve local signed alternatives and combine with ordinary repairs
        # when the same request also includes physically detached pieces.
        comparisons = 0
        for ordinary,signed in product(plans,guided):
            if comparisons>=max_states:
                truncated = True
                break
            comparisons += 1
            a,b = ordinary['edits'],signed['edits']
            if any(a[p]!=b[p] for p in a.keys()&b.keys()):
                continue
            edits = a|b
            if len(edits)<=max_writes:
                combined.append(dict(edits=edits,added_volume=sum(volumes[value] for value in edits.values())))
        seen,merged = set(),[]
        for plan in (*guided,*plans,*combined):
            identity_key = frozenset(plan['edits'].items())
            if identity_key not in seen:
                seen.add(identity_key)
                merged.append(plan)
        plans = merged
    for index,(edits,overlay,new_ground) in enumerate(seeded):
        stable = (anchored & new_ground)-edits.keys()
        reached,_ = _component(overlay,stable,set(),visible=readable,min_half_faces=min_half_faces)
        trace = dict(reseated_positions=[list(p) for p in sorted(edits)])
        if pending & reached or demands:
            plans.append(dict(trace,edits=edits,added_volume=0,reached=reached))
        unresolved = [group for group in groups if not group & reached]
        if not unresolved or len(edits)==max_writes:
            continue
        if not hybrid_budget:
            truncated = True
            continue
        available = max(1,hybrid_budget//(len(seeded)-index))
        budget = max_writes-len(edits)
        if len(unresolved)==1:
            options,spent,cut,limited,_ = _search_paths(overlay,unresolved[0],reached,positions,tiles,
                budget,available,readable,min_half_faces=min_half_faces)
        else:
            options,spent,cut,limited,_ = _join_paths(overlay,unresolved,reached,positions,tiles,
                budget,available,max_trials,readable,partial=automatic,min_half_faces=min_half_faces)
        used += spent
        hybrid_budget -= spent
        truncated |= cut
        too_deep |= limited
        for option in options:
            combined = edits | option['edits']
            trial = copy(model)
            trial.blocks = ChainMap(combined,model.blocks)
            attached,_ = _component(trial,stable,set(),visible=readable,min_half_faces=min_half_faces)
            plans.append(dict(trace,edits=combined,added_volume=option['added_volume'],reached=attached))
    if reseats and any('reseated_positions' in plan and len(plan['edits'])==1 for plan in plans):
        minimum = 1

    def stable_anchors(plan,overlay):
        if 'reseated_positions' not in plan:
            return anchored,None
        new_ground,issue = _reseat_ground(overlay,start,roots,physical_fine,min_half_faces)
        if issue or not strong_fine<=new_ground:
            return set(),issue or 'SUPPORT_RESEAT_EXISTING_WIDTH_LOST'
        return (anchored & new_ground)-plan['edits'].keys(),None

    distribute = len(targets)>1
    measure_failure = bool(targets)
    paired = 0
    if measure_failure and max_writes>1:
        # A single complete path reconnects the span. Two complete paths can
        # also cut its distance to the nearest bracket without changing the span.
        pair_budget = max_states-used-signed_states-reseat_states
        options = [plan for plan in plans if len(plan['edits'])<max_writes]
        signatures = {frozenset(plan['edits'].items()) for plan in plans}
        volumes = dict(tiles)
        for first,second in combinations(options,2):
            if paired==pair_budget:
                truncated = True
                break
            paired += 1
            a,b = first['edits'],second['edits']
            if any(a[p]!=b[p] for p in a.keys()&b.keys()):
                continue
            edits = a|b
            signature = frozenset(edits.items())
            if len(edits)>max_writes or signature in signatures:
                continue
            signatures.add(signature)
            flipped = {tuple(p) for plan in (first,second) for p in plan.get('reseated_positions',())}
            offer = dict(edits=edits,added_volume=sum(volumes[value] for p,value in edits.items() if p not in flipped))
            if flipped:
                offer['reseated_positions'] = [list(p) for p in sorted(flipped)]
            plans.append(offer)
    if measure_failure:
        fixed_body = support_body(model,roots,min_half_faces)
        local_body = {p for p in fixed_body if readable(p)}
        for plan in plans:
            overlay = copy(model)
            overlay.blocks = ChainMap(plan['edits'],model.blocks)
            stable,_ = stable_anchors(plan,overlay)
            measured,reached = measure_bridge_distribution(overlay,stable,targets,plan['edits'],readable,min_half_faces)
            measured['single_support_failure'] = measure_support_failure(
                overlay,(local_body & stable)-plan['edits'].keys(),reached,readable,min_half_faces)
            plan['contact_distribution'] = measured
            plan['reached'] = reached

    def spread(plan):
        stats = plan.get('contact_distribution',{})
        guaranteed = stats.get('single_support_failure',{}).get('guaranteed_supported_fine_blocks',0)
        distances = (stats.get('farthest_face_steps',0),stats.get('total_face_steps',0)) if distribute else ()
        return -guaranteed,*distances

    if automatic:
        for plan in plans:
            reached = plan.pop('reached',None)
            if guided and reached is None:
                overlay = copy(model)
                overlay.blocks = ChainMap(plan['edits'],model.blocks)
                reached,_ = _component(overlay,plan['edits'].keys(),grounded,visible=readable,
                                       min_half_faces=min_half_faces)
            attached = targets if reached is None else targets & reached
            plan['discovered_coverage'] = len(attached)
            plan['floating_coverage'] = len(attached-physical)
        plans.sort(key=lambda plan:(-plan['floating_coverage'],-plan['discovered_coverage'],len(plan['edits']),
                                    plan['added_volume'],*spread(plan),sorted(plan['edits'].items())))
    elif guided or reseats or measure_failure:
        plans.sort(key=lambda plan:(-plan.get('contact_distribution',{}).get('fine_blocks',0),
                                    len(plan['edits']),plan['added_volume'],*spread(plan),sorted(plan['edits'].items())))
    result['planning'] = dict(eligible=len(positions),states=used+signed_states+reseat_states+paired,complete_paths=len(plans),
                              excluded=dict(excluded),hit_write_limit=too_deep,minimum_writes_bound=minimum)
    if measure_failure:
        result['planning']['distribution_pairs'] = paired
    if reseats:
        result['planning']['reseat'] = dict(authorized=len(reseats),states=reseat_states,
                                            safe_seeds=len(seeded),rejected=dict(reseat_rejected))
    if checks:
        result['planning'].update(signed_states=signed_states,signed_preflight_rejected=0)
    if joint:
        result['planning']['detached_components'] = len(groups)
    for plan in plans:
        if result['attempted']>=max_trials:
            truncated = True
            break
        edits = plan['edits']
        overlay = copy(model)
        overlay.blocks = ChainMap(edits,model.blocks)
        # These plans add to air only, so the originally verified anchors
        # cannot lose their existing path to the footing during preflight.
        rejected = False
        for check,effect in checks:
            issue = anchor_issues.get(check)
            if not issue:
                _,issue = measure_support_contact(overlay,effect)
            if issue:
                result['planning']['signed_preflight_rejected'] += 1
                if len(result['issues'])<16:
                    result['issues'].append(dict(code='DETAIL_CHECK_FAILED',check=check,kind='support_contact',
                                                check_code=issue['code'],positions=[list(p) for p in sorted(edits)]))
                rejected = True
                break
        if rejected:
            continue
        candidate_anchors,issue = stable_anchors(plan,overlay)
        if issue:
            if len(result['issues'])<16:
                result['issues'].append(dict(code=issue))
            continue
        if plan.get('reseated_positions'):
            seeds,covered = candidate_anchors,set()
        else:
            seeds,covered = (anchored,set()) if guided else (edits.keys(),grounded)
        reached,_ = _component(overlay,seeds,covered,visible=readable,min_half_faces=min_half_faces)
        attached = targets & reached
        reinforced = policy_targets & grounded
        if (not attached and not reinforced) or (not automatic and attached!=targets):
            continue
        if measure_failure and plan['contact_distribution']['fine_blocks']!=len(attached):
            if len(result['issues'])<16:
                result['issues'].append(dict(code='SUPPORT_DISTRIBUTION_UNVERIFIED'))
            continue
        trace = None
        if not joint and 'path' not in plan:
            target = next(iter(declared))
            if target in pending:
                trace = _bridge_trace(overlay,target,candidate_anchors,edits,readable,min_half_faces)
            else:
                effect = next(rule for pos,rule in demands if pos==target)
                trace = _signed_trace(overlay,target,effect,edits,readable)
            if trace is None:
                if len(result['issues'])<16:
                    result['issues'].append(dict(code='SUPPORT_COMPONENT_OUTSIDE_READ',outside_read_scope=True))
                continue
        result['attempted'] += 1
        try:
            verified = validate_detail_edits(working,package,key,edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError,ValueError) as error:
            if len(result['issues'])<16:
                code = error.kind if isinstance(error,ChangePolicyError) else getattr(error,'code','SUPPORT_BRIDGE_VALIDATION_FAILED')
                issue = dict(code=code,positions=[list(p) for p in sorted(edits)])
                if isinstance(error,protocol.ProtocolError):
                    issue.update({field:error.details[field] for field in ('check','kind') if field in error.details})
                    if 'code' in error.details:
                        issue['check_code'] = error.details['code']
                result['issues'].append(issue)
            continue
        proof = {name:value for name,value in plan.items()
                 if name not in ('edits','reached','discovered_coverage','floating_coverage','_used_relay')}
        if reinforced:
            proof['reinforced_targets'] = [list(p) for p in sorted(reinforced)]
        if joint:
            traced = pending & reached
            if automatic:
                proof['remaining_targets'] = [list(p) for p in sorted(pending-traced)]
            traces = [_bridge_trace(overlay,p,candidate_anchors,edits,readable,min_half_faces) for p in sorted(traced)]
            if any(trace is None for trace in traces):
                raise AssertionError('Shared support path failed scoped replay')
            signed_traces = []
            for check,effect in checks:
                for target in effect['targets']:
                    if (target,effect) not in demands:
                        continue
                    contact = _signed_trace(overlay,target,effect,edits,readable)
                    if contact is not None:
                        signed_traces.append(dict(contact,check=check))
            if signed_traces:
                proof['signed_support_paths'] = signed_traces
            uses = {}
            for contact in (*traces,*signed_traces):
                for p in contact['path']:
                    uses.setdefault(tuple(p),set()).add(tuple(contact['target']))
            proof.update(support_paths=traces,shared_positions=[list(p) for p,members in sorted(uses.items()) if len(members)>1],
                         already_grounded=[list(p) for p in sorted(declared.keys()&grounded)])
        elif 'path' in plan:
            endpoint,anchor = tuple(plan['path'][-1]),tuple(plan['anchor'])
            if not any(area is not None and area>=min_half_faces and adjacent==anchor
                       for adjacent,area in _face_contacts(overlay,endpoint)):
                raise AssertionError('Support path failed exact anchor replay')
            if plan.get('_used_relay'):
                def dry(p):
                    return (readable(p) and (p==anchor
                            or effective(overlay.get(p))[1].get('waterlogged')!='true'))

                relay = _bridge_trace(overlay,tuple(plan['member']),{anchor},edits,dry,min_half_faces)
                if relay is None:
                    raise AssertionError('Existing relay failed exact contact replay')
                proof.update({name:value for name,value in relay.items() if name!='target'})
        else:
            proof.update({name:value for name,value in trace.items() if name!='target'})
            proof['member'] = list(target)
        result['candidates'].append(dict(**verified,**proof,reattached_fine_blocks=len(attached),
            task_patches={key:verified['patches']},candidate_sha256=protocol.fingerprint(
                'support_bridge_candidate',[*identity,verified['patches'],verified['model_sha256']])))
    metrics = ['changed_blocks','support_added_volume']
    if automatic:
        metrics.insert(0,'support_reattached_details')
    if measure_failure:
        metrics.append('support_single_failure_coverage')
    if distribute:
        metrics.extend(['support_farthest_contact_path','support_total_contact_paths'])
    objectives = compile_tradeoffs(dict(selection='pareto',objectives=[dict(metric=metric) for metric in metrics]),
                                   {},extra=tuple(metrics))
    incomplete = False
    if automatic:
        truncated |= bool(result['discovery']['deferred_components'])
        incomplete = bool(result['discovery']['unverified_components'] or result['discovery']['unsupported_fine_blocks'])
    result['candidates'],result['selection'] = pareto_cohort(result['candidates'],objectives,count=3,
                                                            pool_complete=not truncated and not incomplete)
    result['search_truncated'] = truncated
    return finish('candidates_ready' if result['candidates'] else 'budget_exhausted'
                  if truncated or too_deep else 'evidence_incomplete' if incomplete else 'infeasible')
