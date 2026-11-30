"""Generate scoped fixture repairs while retaining the authored material."""
from collections import ChainMap, deque
from copy import copy
from itertools import chain, combinations
from heapq import nsmallest
import re

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_agent.authoring_tasks import boxes
from nbt_building.detail_effect import verify_fixture_edits
from nbt_building.detail_occupancy import above, equivalent_geometry
from nbt_building.fixture_support import fixture_kind
from nbt_building.stair_states import UNREAD_STAIR_SIDE, neighbours, stair_direction, stair_shape_from_sides
from nbt_building.wall_states import FIELDS, _expected, _explicit_wall, _is_wall, _neighbors, audit_wall_updates
from nbt_collision import fixture_clearance_boxes
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict, WorkingModel
from nbt_connections import DIRECTIONS, audit_fence_updates, audit_pane_updates, family, fence_attachment, pane_attachment
from nbt_registry import effective, normalize


GEOMETRY_FIELDS = {
    'glazing': tuple(DIRECTIONS),
    'trapdoor': ('open','facing','half'),
    'lantern': ('hanging',),
    'chain': ('axis',),
}
MAX_SITES = 64
MAX_ISSUES = 16
PANE_RULE = 'dry-pane-neighbours-1.20.1-v1'
FENCE_RULE = 'dry-fence-neighbours-1.20.1-v1'
WALL_RULE = 'dry-wall-neighbours-1.20.1-v1'
STAIR_RULE = 'dry-stair-neighbours-and-induced-connectors-1.20.1-v2'
DERIVATIONS = {'pane_connections':('glazing',PANE_RULE),'fence_connections':('fence',FENCE_RULE),
               'wall_connections':('wall',WALL_RULE),'stair_corners':('stair',STAIR_RULE)}


def _shape_state(value,reference,kind):
    """Find a minimum property change that attains the reference occupancy."""
    name,old = effective(value)
    _,target = effective(reference)
    changes = [key for key in GEOMETRY_FIELDS[kind] if old[key]!=target[key]]
    for width in range(1,len(changes)+1):
        for keys in combinations(changes,width):
            state = normalize(dict(Name=name,Properties=dict(old,**{key:target[key] for key in keys})))
            if equivalent_geometry(state,reference) is True:
                return state,keys
    return None,()


def _pane_conflict(model,pos,value,keys,readable):
    _,props = effective(value)
    for side in keys:
        neighbour = tuple(a+b for a,b in zip(pos,DIRECTIONS[side],strict=True))
        if not readable(neighbour):
            return dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',side=side)
        attaches = pane_attachment(model.get(neighbour),side)
        if attaches is None:
            return dict(code='FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED',side=side,neighbour=list(neighbour))
        if attaches != (props[side]=='true'):
            return dict(code='FIXTURE_REPAIR_HOST_CONFLICT',side=side,neighbour=list(neighbour))
    return None


def _site_scope(pos,task,protected):
    if any(inside(pos,box) for box in protected):
        return 'FIXTURE_REPAIR_PROTECTED_POSITION'
    if not inside(pos,task['write_box']):
        return 'FIXTURE_REPAIR_OUTSIDE_WRITE'
    return None


def _derived_connector_site(model,pos,kind,task,protected,readable):
    prior = model.get(pos)
    if kind=='fence':
        if family(effective(prior)[0]) not in ('wood_fence','nether_fence'):
            return None,[]
    elif fixture_kind(prior)!=kind:
        return None,[]
    if not fixture_clearance_boxes(prior):
        return None,[dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED')]
    name,props = effective(prior)
    changes,issues = [],[]
    for side,delta in DIRECTIONS.items():
        neighbour = tuple(a+b for a,b in zip(pos,delta,strict=True))
        if not readable(neighbour):
            issues.append(dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',side=side))
            continue
        host = model.get(neighbour)
        attaches = fence_attachment(host,prior,side) if kind=='fence' else pane_attachment(host,side)
        if attaches is None:
            issues.append(dict(code='FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED',side=side,
                               neighbour=list(neighbour)))
        elif attaches!=(props[side]=='true'):
            changes.append(dict(side=side,neighbour=list(neighbour),neighbour_state=host,
                                before=props[side]=='true',after=attaches))
    if not changes:
        return None,issues
    scope = _site_scope(pos,task,protected)
    if scope:
        return None,[dict(code=scope),*issues]
    keys = [row['side'] for row in changes]
    value = normalize(dict(Name=name,Properties=dict(props,**{row['side']:str(row['after']).lower()
                                                            for row in changes})))
    def target(point):
        return value if point==pos else model.get(point)

    effect = verify_fixture_edits(model,target,{pos:value},readable=readable)
    if effect['status']!='toward_target':
        return None,[dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',geometry_effect=effect),*issues]
    return dict(value=value,properties=keys,kind=kind,geometry_effect=effect,connections=changes),issues


def _derived_stair_site(model,pos,writable,readable):
    prior = model.get(pos)
    direction = stair_direction(prior)
    if direction is None:
        return None,[]
    name,props = effective(prior)
    if props['waterlogged']=='true':
        return None,[dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED')]
    around = neighbours(pos)
    consulted = {}

    def read_side(side):
        other = around[side]
        if side not in consulted:
            consulted[side] = stair_direction(model.get(other)) if readable(other) else UNREAD_STAIR_SIDE
        return consulted[side]

    shape = stair_shape_from_sides(direction,read_side)
    if shape is None:
        return None,[dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',side=side)
                     for side,observed in consulted.items() if observed is UNREAD_STAIR_SIDE]
    if shape==props['shape']:
        return None,[]
    scope = writable(pos)
    if scope:
        return None,[dict(code=scope)]
    explicit = dict(pair.split('=',1) for pair in prior.partition('[')[2].rstrip(']').split(',') if pair)
    value = normalize(dict(Name=name,Properties=dict(explicit,shape=shape)))

    def target(point):
        return value if point==pos else model.get(point)

    effect = verify_fixture_edits(model,target,{pos:value},readable=readable)
    if effect['status']!='toward_target':
        return None,[dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',geometry_effect=effect)]
    evidence = [dict(side=side,position=list(around[side]),direction=list(observed) if observed else None)
                for side,observed in consulted.items()]
    return dict(value=value,properties=['shape'],kind='stair',geometry_effect=effect,
                shape_change=dict(before=props['shape'],after=shape,neighbours=evidence)),[]


def _close_stair_neighbours(model,edits,readable,writable):
    """Replay induced dry connector changes until the complete patch is stable."""
    overlay = copy(model)
    overlay.blocks = ChainMap(edits,model.blocks)
    induced = {}
    audits = (('glazing',audit_pane_updates,'unverified_sides'),
              ('fence',audit_fence_updates,'unverified_sides'),
              ('wall',audit_wall_updates,'unverified_walls'))
    for _ in range(MAX_SITES+1):
        updates,unknown = {},[]
        origins = dict.fromkeys(edits,'stair_repair')
        for kind,audit,unknown_field in audits:
            proof,drift = audit(model,overlay,origins,visible=readable)
            if proof and proof.get(unknown_field):
                unknown.append(kind)
            if not drift:
                continue
            if drift['outside_read_scope']:
                return {},dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',kind=kind,
                               outside_read_scope=True)
            for row in drift['findings']:
                pos = tuple(row['position'])
                issue = writable(pos)
                if issue:
                    return {},dict(code=issue,position=list(pos),kind=kind,induced=True)
                if kind=='wall':
                    values = row['resolved']
                    sources = [tuple(source['position']) for source in row['neighbours']]
                else:
                    values = {row['direction']:str(row['resolved_connection']).lower()}
                    sources = [tuple(row['neighbour'])]
                updates.setdefault(pos,{}).update(values)
                entry = induced.setdefault(pos,dict(kind=kind,sources=set()))
                entry['sources'].update(sources)
        if not updates:
            if unknown:
                return {},dict(code='FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED',kinds=unknown,induced=True)
            break
        if len(edits.keys()|updates.keys())>MAX_SITES:
            return {},dict(code='FIXTURE_REPAIR_NEIGHBOUR_LIMIT',maximum_positions=MAX_SITES)
        for pos,values in updates.items():
            name,props = effective(overlay.get(pos))
            edits[pos] = normalize(dict(Name=name,Properties=dict(props,**values)))
    else:
        return {},dict(code='FIXTURE_REPAIR_NEIGHBOUR_LIMIT',maximum_positions=MAX_SITES)
    changes = {}
    for pos,entry in induced.items():
        _,before = effective(model.get(pos))
        _,after = effective(edits[pos])
        values = {key:dict(before=before[key],after=value) for key,value in after.items() if value!=before[key]}
        if values:
            changes[pos] = dict(kind=entry['kind'],properties=list(values),values=values,
                                induced_by=[list(p) for p in sorted(entry['sources'])])
        else:
            del edits[pos]
    return changes,None


def _repair_site(model,reference,pos,task,protected,readable):
    prior,desired = model.get(pos),reference.get(pos)
    kind = fixture_kind(prior)
    if kind not in GEOMETRY_FIELDS or fixture_kind(desired)!=kind or prior==desired:
        return None
    if not fixture_clearance_boxes(prior) or not fixture_clearance_boxes(desired):
        return dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED')
    if equivalent_geometry(prior,desired) is True:
        return None
    scope = _site_scope(pos,task,protected)
    if scope:
        return dict(code=scope)
    if kind=='trapdoor' and any(effective(item)[1]['powered']=='true' for item in (prior,desired)):
        return dict(code='FIXTURE_REPAIR_POWERED_STATE')
    value,keys = _shape_state(prior,desired,kind)
    if value is None:
        return dict(code='FIXTURE_REPAIR_SHAPE_UNAVAILABLE')
    if kind=='glazing':
        issue = _pane_conflict(model,pos,value,keys,readable)
        if issue:
            return issue
    effect = verify_fixture_edits(model,reference.get,{pos:value},readable=readable)
    if effect['status']!='toward_target':
        return dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',geometry_effect=effect)
    return dict(value=value,properties=list(keys),kind=kind,geometry_effect=effect)


def _wall_targets(model,bound,readable,writable,max_writes):
    """Infer each column top-down and keep coupled writes in the same group."""
    targets,roots,groups,issues = {},{},{},[]

    def inferred(pos):
        return targets[pos]['value'] if pos in targets else model.get(pos)

    for pos in sorted((p for p in model.blocks if inside(p,bound) and _is_wall(model.get(p))),
                      key=lambda p:(-p[1],p)):
        wall = model.get(pos)
        authored = _explicit_wall(wall)
        ceiling,neighbors = above(pos),_neighbors(pos)
        if not authored or not fixture_clearance_boxes(wall):
            issues.append(dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',position=list(pos)))
            continue
        if not all(readable(q) for q in (ceiling,*neighbors.values())):
            issues.append(dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',position=list(pos)))
            continue
        expected = _expected(model,authored,neighbors,DIRECTIONS,ceiling,get=inferred)
        if expected is None:
            issues.append(dict(code='FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED',position=list(pos)))
            continue
        changes = {key:expected[key] for key,old in zip(FIELDS,authored,strict=True) if expected[key]!=old}
        if not changes:
            continue
        name,props = effective(wall)
        value = normalize(dict(Name=name,Properties=dict(props,**changes)))
        root = pos
        if ceiling in roots and _expected(model,authored,neighbors,DIRECTIONS,ceiling)!=expected:
            root = roots[ceiling]
        roots[pos] = root
        groups.setdefault(root,[]).append(pos)
        targets[pos] = dict(value=value,properties=list(changes),kind='wall')
    if len(targets)+len(issues)>MAX_SITES:
        raise ValueError('Fixture repair supports up to 64 affected or unverified positions')
    eligible = []
    for group in groups.values():
        blocked = [(pos,issue) for pos in group if (issue:=writable(pos))]
        if blocked:
            issues.extend(dict(code=issue,position=list(pos),coupled_positions=[list(q) for q in group])
                          for pos,issue in blocked)
            continue
        if len(group)>max_writes:
            issues.append(dict(code='FIXTURE_REPAIR_WRITE_BUDGET',positions=[list(p) for p in group],
                               minimum_writes=len(group)))
            continue
        effect = verify_fixture_edits(model,inferred,{p:targets[p]['value'] for p in group},readable=readable)
        if effect['status'] not in ('toward_target','same_error'):
            issues.append(dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',positions=[list(p) for p in group],
                               geometry_effect=effect))
            continue
        eligible.append(tuple(group))
    sites = {pos:targets[pos] for group in eligible for pos in group}
    return sites,issues,eligible


def _wall_bundles(groups,sites,max_writes,limit):
    """Keep the best property coverage at each write count for bounded trial replay."""
    ranked = {0:[(0,())]}
    for group in groups:
        weight = sum(len(sites[pos]['properties']) for pos in group)
        for used,prior in sorted(ranked.items(),reverse=True):
            total = used+len(group)
            if total<=max_writes:
                current = ranked.get(total,[])
                expanded = ((score-weight,poses+group) for score,poses in prior)
                ranked[total] = nsmallest(limit,(*current,*expanded))
    ordered = nsmallest(limit,((score,used,poses) for used,entries in ranked.items() if used
                              for score,poses in entries))
    return (poses for _,_,poses in ordered)


def _stair_components(positions):
    """Separate roots that cannot send changes to the same XZ connector column."""
    pending = set(positions)
    neighbors_by_column = {}
    offsets = [(dx,dz) for dx in range(-2,3) for dz in range(-2,3) if abs(dx)+abs(dz)<=2]
    for p in positions:
        neighbors_by_column.setdefault((p[0],p[2]),set()).add(p)
    for start in positions:
        if start not in pending:
            continue
        pending.remove(start)
        component = [start]
        for x,_,z in component:
            nearby = set().union(*(neighbors_by_column.get((x+dx,z+dz),()) for dx,dz in offsets))
            for p in sorted(nearby & pending):
                pending.remove(p)
                component.append(p)
        yield sorted(component)


def _stair_combinations(component,max_writes):
    # Share the planning budget across root counts even when wide selections
    # are plentiful. A pair can share a connector that would cost twice alone.
    streams = deque(combinations(component,width) for width in range(min(len(component),max_writes),1,-1))
    while streams:
        stream = streams.popleft()
        roots = next(stream,None)
        if roots is not None:
            yield roots
            streams.append(stream)


def _stair_bundles(model,sites,readable,writable,max_writes,max_trials):
    components = list(_stair_components(sorted(sites)))
    options = {index:[] for index in range(len(components))}
    issues = []
    checked = 0
    budget_rejections = 0
    root_volume = {p:sites[p]['geometry_effect']['resolved_half_cells'] for p in sites}

    def add(index,roots):
        nonlocal checked,budget_rejections
        checked += 1
        edits = {p:sites[p]['value'] for p in roots}
        induced,issue = _close_stair_neighbours(model,edits,readable,writable)
        if issue is None and len(edits)>max_writes:
            budget_rejections += 1
            issue = dict(code='FIXTURE_REPAIR_WRITE_BUDGET',minimum_writes=len(edits),
                         induced_positions=[list(p) for p in sorted(induced)])
        if issue is not None:
            if len(issues)<MAX_ISSUES:
                issues.append(dict(issue,positions=[list(p) for p in roots]))
            return
        options[index].append((roots,edits,induced))

    for index,component in enumerate(components):
        for root in component:
            add(index,(root,))
    pending = deque((index,_stair_combinations(component,max_writes))
                    for index,component in enumerate(components) if len(component)>1)
    # Each root gets an individual closure. Shared choices have a separate
    # bounded planning allowance and never spend the signed validation budget.
    allowance = max(MAX_SITES,max_trials*2)
    planning_truncated = False
    while pending:
        index,choices = pending.popleft()
        roots = next(choices,None)
        if roots is None:
            continue
        if allowance==0:
            planning_truncated = True
            break
        add(index,roots)
        allowance -= 1
        pending.append((index,choices))

    # Closures in distinct column components have disjoint writes. Keep a
    # window of best combinations at every exact write cost for validation,
    # without copying edit dictionaries for branches that will be discarded.
    portfolios = {0:[(0,0,0,(),())]}
    indexed = []
    keep = max_trials+1
    for group in options.values():
        streams = {cost:[rows] for cost,rows in portfolios.items()}
        for option in group:
            index = len(indexed)
            indexed.append(option)
            roots,edits,induced = option
            volume = sum(root_volume[p] for p in roots)
            for cost,rows in portfolios.items():
                if (total:=cost+len(edits))<=max_writes:
                    streams.setdefault(total,[]).append(_extend_stair_portfolio(rows,index,roots,len(induced),volume))
        portfolios = {cost:nsmallest(keep,chain.from_iterable(rows)) for cost,rows in streams.items()}
    winners = nsmallest(keep,(bundle for cost,rows in portfolios.items() if cost for bundle in rows))
    ordered = []
    for _,_,_,roots,selected in winners:
        edits,induced = {},{}
        for index in selected:
            _,patch,dependencies = indexed[index]
            edits.update(patch)
            induced.update(dependencies)
        ordered.append((roots,edits,induced))
    return ordered,issues,dict(components=len(components),closure_checks=checked,
                               over_budget_closures=budget_rejections,truncated=planning_truncated)


def _extend_stair_portfolio(rows,index,roots,induced,volume):
    for count,extra,weight,positions,selected in rows:
        yield count-len(roots),extra+induced,weight-volume,tuple(sorted(positions+roots)),selected+(index,)


def search_fixture_repair(working,package,team,request):
    search = request['search']
    spec = search['fixture_repair']
    required = {'bounds','max_writes'}
    providers = {'reference','derive'}
    if (set(search)!={'fixture_repair'} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|providers|{'max_trials'} or len(spec.keys()&providers)!=1
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Fixture repair requires bounds, a write budget, and one target provider')
    derived = 'derive' in spec
    if derived and (not isinstance(spec['derive'],str) or spec['derive'] not in DERIVATIONS):
        raise ValueError('Unknown fixture repair derivation')
    kind,rule = DERIVATIONS[spec['derive']] if derived else (None,None)
    task_map = request['task_map']
    if not isinstance(task_map,dict) or set(task_map)!={'fixture_repair'} or len(team['tasks'])!=1:
        raise ValueError('Fixture repair requires one active task mapped from fixture_repair')
    key = task_map['fixture_repair']
    task = team['tasks'].get(key) if isinstance(key,str) else None
    if task is None:
        raise ValueError('Fixture repair task is missing')
    bound, = boxes([spec['bounds']],[task['read_box']])
    boxes([bound],package['read_boxes'])
    max_writes,max_trials = spec['max_writes'],spec.get('max_trials',32)
    if (type(max_writes) is not int or not 1<=max_writes<=min(32,working.limits['max_written_positions'])
            or type(max_trials) is not int or not 1<=max_trials<=128):
        raise ValueError('Fixture repair exceeds its write or trial limit')
    model = working.model
    reference = None
    if not derived:
        source = spec['reference']
        if (not isinstance(source,dict) or set(source)!={'source','source_sha256'}
                or not isinstance(source['source_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',source['source_sha256'])):
            raise ValueError('Fixture repair reference needs source and SHA256')
        reference = WorkingModel.open(working.workspace,_workspace_path(working.workspace,source['source']),
                                      source_sha256=source['source_sha256'])
        if model.size!=reference.model.size:
            raise ValueError('Fixture repair requires the same world coordinate canvas')

    def readable(pos):
        return (not model.in_bounds(pos) or (inside(pos,task['read_box'])
                and any(inside(pos,area) for area in package['read_boxes'])))

    def writable(pos):
        return _site_scope(pos,task,package['protected_boxes'])

    def writable_neighbour(pos):
        return writable(pos) if inside(pos,bound) else 'FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_BOUNDS'

    sites,issues,inspected = {},[],0
    groups = []
    positions = () if kind=='wall' else sorted(p for p in model.blocks if inside(p,bound))
    for pos in positions:
        if kind=='stair':
            site,findings = _derived_stair_site(model,pos,writable,readable)
        elif derived:
            site,findings = _derived_connector_site(model,pos,kind,task,package['protected_boxes'],readable)
        else:
            site = _repair_site(model,reference.model,pos,task,package['protected_boxes'],readable)
            findings = []
            if site and 'code' in site:
                findings,site = [site],None
        if site is None and not findings:
            continue
        if inspected==MAX_SITES:
            raise ValueError('Fixture repair supports up to 64 affected or unverified positions')
        inspected += 1
        issues.extend(dict(position=list(pos),**finding) for finding in findings)
        if site is not None:
            sites[pos] = site
    if kind=='wall':
        sites,issues,groups = _wall_targets(model,bound,readable,writable,max_writes)
    def inferred_target(pos):
        return sites[pos]['value'] if pos in sites else model.get(pos)

    target_get = inferred_target if derived else reference.model.get
    planning = None
    if kind=='wall':
        subsets = _wall_bundles(groups,sites,max_writes,max_trials+1)
    elif kind=='stair':
        bundles,findings,planning = _stair_bundles(model,sites,readable,writable_neighbour,max_writes,max_trials)
        issues.extend(findings)
    else:
        ranked = sorted(sites,key=lambda pos:(-sites[pos]['geometry_effect']['resolved_half_cells'],pos))
        subsets = (subset for width in range(min(max_writes,len(ranked)),0,-1)
                   for subset in combinations(ranked,width))
    if kind!='stair':
        bundles = ((subset,{pos:sites[pos]['value'] for pos in subset},{}) for subset in subsets)
    candidates,attempted,truncated = [],0,False
    revisions = {key:task['revision']}
    issue_limit = len(issues)+MAX_ISSUES
    allowed = ('toward_target','same_error') if kind=='wall' else ('toward_target',)
    for subset,edits,induced in bundles:
        if attempted>=max_trials:
            truncated = True
            break
        attempted += 1
        target,positions = target_get,sites
        if kind=='stair':
            def target(pos):
                return edits[pos] if pos in edits else target_get(pos)

            positions = sites.keys()|induced.keys()
        effect = verify_fixture_edits(model,target,edits,readable=readable,positions=positions)
        if effect['status'] not in allowed:
            if induced and effect['status']=='unverified_geometry' and len(issues)<issue_limit:
                issues.append(dict(code='FIXTURE_REPAIR_GEOMETRY_UNVERIFIED',geometry_effect=effect,
                                   positions=[list(pos) for pos in sorted(subset)]))
            continue
        try:
            candidate = validate_detail_edits(working,package,key,edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError,ValueError) as error:
            if len(issues)<issue_limit:
                code = (error.kind if isinstance(error,ChangePolicyError) else
                        getattr(error,'code','FIXTURE_REPAIR_VALIDATION_FAILED'))
                rejected = dict(code=code,positions=[list(pos) for pos in sorted(edits)])
                if code=='WALL_UPDATE_DRIFT':
                    rejected['wall_updates'] = error.details
                if code=='DETAIL_CHECK_FAILED':
                    rejected.update({field:error.details[field] for field in ('check','kind')
                                     if field in error.details})
                    if 'code' in error.details:
                        rejected['check_code'] = error.details['code']
                issues.append(rejected)
            continue
        identity = [package['source_binding'],package['id'],package['revision'],team['fence'],revisions,
                    spec,candidate['patches'],candidate['model_sha256'],effect]
        property_changes = [dict(position=list(pos),**{key:sites[pos][key]
                            for key in ('properties','kind','connections','shape_change') if key in sites[pos]})
                            for pos in sorted(subset)]
        property_changes.extend(dict(position=list(pos),**induced[pos]) for pos in sorted(induced))
        result = dict(**candidate,task_patches={key:candidate['patches']},geometry_effect=effect,
                      remaining_eligible_positions=len(sites)-len(subset),property_changes=property_changes,
                      candidate_sha256=protocol.fingerprint('fixture_geometry_repair',identity))
        if kind=='wall':
            fixed = sum(len(sites[pos]['properties']) for pos in edits)
            result['wall_state_effect'] = dict(resolved_properties=fixed,
                remaining_properties=sum(len(site['properties']) for site in sites.values())-fixed)
        if kind=='stair':
            result['stair_shape_effect'] = dict(resolved_positions=len(subset),induced_positions=len(induced))
        candidates.append(result)
        if len(subset)==len(sites):
            break
    candidates.sort(key=lambda row:(-row.get('wall_state_effect',{}).get('resolved_properties',0),
                                   -row.get('stair_shape_effect',{}).get('resolved_positions',0),
                                   row.get('stair_shape_effect',{}).get('induced_positions',0),
                                   -row['geometry_effect']['resolved_half_cells'],len(row['patches']),
                                   [patch['pos'] for patch in row['patches']]))
    working._unchanged()
    if reference is not None:
        reference._unchanged()
        provider = dict(reference=dict(source=reference.source.relative_to(working.workspace).as_posix(),
                                       source_sha256=reference.source_sha256))
    else:
        provider = dict(derivation=rule)
    if planning is not None:
        provider['planning'] = planning
        truncated |= planning['truncated']
    budget_blocked = (planning['over_budget_closures']>0 if planning is not None else
                      not sites and any(row['code']=='FIXTURE_REPAIR_WRITE_BUDGET' for row in issues))
    incomplete = any(row['code'] in ('FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',
        'FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED','FIXTURE_REPAIR_GEOMETRY_UNVERIFIED','FIXTURE_REPAIR_NEIGHBOUR_LIMIT')
        for row in issues)
    status = ('candidates_ready' if candidates else 'budget_exhausted' if truncated or budget_blocked else
              'evidence_incomplete' if derived and incomplete else
              'infeasible' if issues or sites else 'no_change_needed')
    return dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                status=status,eligible_positions=len(sites),attempted=attempted,search_truncated=truncated,
                candidates=candidates[:3],issues=issues,proposal_created=False,approval_created=False,**provider)
