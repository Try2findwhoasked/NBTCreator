"""Repair half-height errors at signed worktop zones using authorized materials."""

from copy import copy
from heapq import heapify, heappop, heappush, nsmallest
from itertools import count

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.support_contact import dry_contact_geometry
from nbt_building.work_surface import verify_work_surface
from nbt_building.worktop_relocation import compile_relocation, worktop_bearing_faces, zone_move_candidates
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_model import AIR, AIR_NAMES, state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


def _materials(raw):
    if not isinstance(raw,list) or not 1<=len(raw)<=16:
        raise ValueError('Worktop leveling needs one to sixteen declared cube and slab pairs')
    materials = {}
    for row in raw:
        if not isinstance(row,dict) or set(row)!={'cube','slab'}:
            raise ValueError('Worktop leveling requires the exact cube and slab material')
        cube,slab = state(row['cube']),state(row['slab'])
        cube_name,cube_props = effective(cube)
        slab_name,slab_props = effective(slab)
        if (cube_props or not dry_contact_geometry(cube) or _geometry(cube)!=FULL
                or not slab_name.endswith('_slab') or slab_props.get('type')!='bottom'
                or slab_props.get('waterlogged')!='false' or not dry_contact_geometry(slab)
                or cube_name in materials or slab_name in materials):
            raise ValueError('Worktop leveling needs distinct exact full cubes and dry bottom slabs')
        double = state(dict(Name=slab_name,Properties=dict(slab_props,type='double')))
        materials[cube_name] = materials[slab_name] = (cube_name,slab_name,slab,double)
    return materials


def _level_site(model,site,plane,materials,readable):
    p = tuple(site['surface_position'])
    obstruction = tuple(site['obstruction']) if site['obstruction'] is not None else None
    below,above = (p[0],p[1]-1,p[2]),(p[0],p[1]+1,p[2])
    y = plane['y']
    if not readable(p):
        return None
    current = model.get(p)
    name,properties = effective(current)
    pair = materials.get(name)
    half = properties.get('type')
    if pair and not dry_contact_geometry(current):
        return None
    if y%2:
        high_cube = obstruction==p and _geometry(current)==FULL
        upper_slab = obstruction is None and half=='top'
        if pair and (high_cube or upper_slab):
            return p,pair[2],'lower_half'
        if current in AIR_NAMES and obstruction is None and readable(below):
            base = model.get(below)
            support = materials.get(effective(base)[0])
            if support and dry_contact_geometry(base) and _geometry(base)==FULL:
                return p,support[2],'add_half_cap'
    elif pair:
        if obstruction is None and half=='bottom':
            return p,pair[3],'raise_half'
        if obstruction==above and readable(above) and (_geometry(current)==FULL or half=='top'):
            over = model.get(above)
            if effective(over)==effective(pair[2]):
                return above,AIR,'remove_half_cap'
    return None


def _level_plans(model,effect,issue,materials,*,start,writable,readable,budget,limit,relocation=None):
    queue,best,visited = [(0,0,0,{},(),0)],{frozenset():0},{}
    order = count(1)
    plans,unverified,probes,unsupported_landings = [],False,0,0
    write_cut,search_cut = False,False
    while queue:
        _,distance,_,edits,trace,moves = heappop(queue)
        signature = frozenset(edits.items())
        if best[signature]!=distance or signature in visited:
            continue
        visited[signature] = distance
        overlay = copy(model)
        overlay.blocks = dict(model.blocks)
        for pos,value in edits.items():
            overlay.put(pos,value)
        current = issue
        if edits:
            if probes==limit:
                search_cut = True
                break
            probes += 1
            _,current = verify_work_surface(overlay,effect,start=start)
            if current is None:
                feet = [(tuple(row['position']),set(map(tuple,row['half_cells'])))
                        for move in trace if move['change']=='relocate' for row in move['support']]
                if worktop_bearing_faces(overlay,feet,readable) is None:
                    unsupported_landings += 1
                else:
                    plans.append((edits,trace))
                continue
            if current['code']!='WORK_SURFACE_ZONE_TOO_SMALL':
                continue
            unverified |= bool(current['unverified_half_cells'])
        plane = effect['step']['surface'] if current.get('tier')=='step' else effect

        def enqueue(delta,witness,move_count,move_distance):
            nonlocal write_cut
            if edits.keys() & delta.keys():
                return
            combined = edits|delta
            signature = frozenset(combined.items())
            cost = distance+move_distance
            if cost>=best.get(signature,float('inf')):
                return
            if len(combined)>budget:
                write_cut = True
                return
            best[signature] = cost
            if current.get('tier')=='step':
                witness['tier'] = 'step'
            heappush(queue,(len(combined),cost,next(order),combined,(*trace,witness),moves+move_count))

        for site in current.get('height_sites',()):
            option = _level_site(overlay,site,plane,materials,readable)
            if option is None:
                continue
            pos,value,kind = option
            if writable(pos):
                enqueue({pos:value},dict(position=list(pos),change=kind,zone=current['zone'],target_y=plane['y']/2),0,0)
        if relocation and moves<relocation['max_moved_items']:
            def untouched(pos):
                return pos not in edits and writable(pos)

            for move in zone_move_candidates(overlay,current,relocation,writable=untouched,readable=readable):
                delta = move.pop('edits')
                enqueue(delta,dict(move,change='relocate',zone=current['zone']),1,move['move_distance'])
        capacity = limit-probes
        if len(queue)>capacity:
            pending = [row for row in queue if best[frozenset(row[3].items())]==row[1]]
            search_cut |= len(pending)>capacity
            queue = nsmallest(capacity,pending)
            heapify(queue)
            best = visited|{frozenset(row[3].items()):row[1] for row in queue}
    return plans,dict(source_probes=probes,hit_write_limit=write_cut,search_truncated=search_cut,
                      unverified_probes=unverified,unsupported_landings=unsupported_landings)


def search_worktop_level(working,package,team,request):
    search = request['search']
    spec = search['worktop_level']
    required = {'check','materials','max_writes'}
    if (set(search)!={'worktop_level'} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|{'max_source_probes','relocate'} or 'feedback' in request or 'limits' in request):
        raise ValueError('Worktop leveling requires a signed surface, authorized materials and write budget')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={key}:
        raise ValueError('Map the signed work surface to one active task')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Worktop leveling requires an active task')
    budget,limit = spec['max_writes'],spec.get('max_source_probes',64)
    if (type(budget) is not int or not 1<=budget<=min(16,working.limits['max_written_positions'])
            or type(limit) is not int or not 1<=limit<=256):
        raise ValueError('Worktop leveling exceeds the source or planning limits')
    read = package['read_boxes']
    bounds = dict(lo=[0]*3,hi=[n-1 for n in working.model.size])
    checks = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],read,bounds)
    effect = next((row for name,kind,row,_ in checks if name==key and kind=='work_surface'),None)
    if effect is None or not (effect.get('use_zones') or effect.get('step',{}).get('surface',{}).get('use_zones')):
        raise ValueError('Worktop leveling requires signed use zones')
    if any(not inside(pos,task['read_box']) for pos in effect['read_box']):
        protocol.error('SCOPE_EXCEEDED','调平台面及站位须在执行任务读区内',details=dict(check=key))
    materials = _materials(spec['materials'])
    relocation = None
    if 'relocate' in spec:
        raw = spec['relocate']
        boxes = {'source_box','destination_box'}
        if not isinstance(raw,dict) or not boxes<=raw.keys()<=boxes|{'movable','assemblies','max_moved_items'}:
            raise ValueError('Worktop leveling relocation requires authorized furniture and movement boxes')
        moves = raw.get('max_moved_items',1)
        if type(moves) is not int or not 1<=moves<=3:
            raise ValueError('Worktop leveling may relocate up to three authorized items')
        relocation = dict(compile_relocation(raw,working.model.size),max_moved_items=moves)
        if any(not inside(p,task['write_box']) or not inside(p,task['read_box'])
               for name in boxes for p in relocation[name]):
            protocol.error('SCOPE_EXCEEDED','家具起点和落点区域须位于执行任务读写区内',details=dict(check=key))
    revisions = {task['id']:task['revision']}
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,check=key,
                  candidates=[],issues=[],proposal_created=False,approval_created=False,source_probes=0)

    def finish(status):
        working._unchanged()
        return dict(result,status=status)

    def readable(pos):
        return working.model.in_bounds(pos) and inside(pos,task['read_box']) and any(inside(pos,box) for box in read)

    def writable(pos):
        return (readable(pos) and inside(pos,task['write_box']) and pos not in working.walls
                and not any(inside(pos,box) for box in package['protected_boxes']))

    start = working.context.get('start')
    _,issue = verify_work_surface(working.model,effect,start=start)
    if issue is None:
        return finish('no_change_needed')
    result['baseline_issue'] = issue
    if issue['code']!='WORK_SURFACE_ZONE_TOO_SMALL':
        return finish('unsupported_failure')
    plans,stats = _level_plans(working.model,effect,issue,materials,start=start,writable=writable,readable=readable,
                               budget=budget,limit=limit,relocation=relocation)
    result.update(stats)
    for edits,trace in plans:
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as error:
            code = error.kind if isinstance(error,ChangePolicyError) else error.code
            details = error.details if isinstance(error,protocol.ProtocolError) and code=='DETAIL_CHECK_FAILED' else {}
            result['issues'].append(dict(code=code,details=details,changes=list(trace)))
            continue
        binding = [package['source_binding'],package['revision'],team['fence'],revisions,spec,verified['patches'],
                   verified['model_sha256']]
        candidate = dict(**verified,leveling=[row for row in trace if row['change']!='relocate'],
                         task_patches={task['id']:verified['patches']},
                         candidate_sha256=protocol.fingerprint('worktop_level',binding))
        if relocation:
            candidate['repairs'] = list(trace)
        result['candidates'].append(candidate)
        if len(result['candidates'])==3:
            result['search_truncated'] |= len(plans)>len(result['candidates'])+len(result['issues'])
            break
    if result['candidates']:
        return finish('candidates_ready')
    if stats['hit_write_limit'] or stats['search_truncated']:
        return finish('budget_exhausted')
    if issue['unverified_half_cells'] or stats['unverified_probes']:
        return finish('evidence_incomplete')
    return finish('no_verified_leveling')
