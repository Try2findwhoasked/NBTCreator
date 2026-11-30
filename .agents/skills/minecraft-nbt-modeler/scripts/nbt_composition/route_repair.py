"""Propose grounded side extensions for disconnected, already standable routes."""
from collections import Counter
from copy import copy
from itertools import product
from math import ceil, floor, isfinite

from nbt_agent import protocol
from nbt_assembly import Volume
from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.floor_inlay import SIDES
from nbt_building.stair_states import enforce_stair_updates
from nbt_building.structural_members import full
from nbt_building.support_audit import _component, footing
from nbt_collision import PLAYER_WIDTH, RADIUS, _Space, check_routes, clearance_radius
from nbt_composition.change_policy import ChangePolicyError, reserved_position
from nbt_composition.working_model import ModelConflict, point, value_at
from nbt_connections import enforce_fence_updates, enforce_pane_updates
from nbt_building.wall_states import enforce_wall_updates
from nbt_model import AIR_NAMES
from nbt_refine import box_points, protections
from nbt_registry import effective


MAX_POSES = 18000
MAX_PRUNES = 96
MAX_REROUTES = 24


def _pose(value, size):
    if not isinstance(value, (list,tuple)) or len(value)!=3 or not all(
            type(v) in (int,float) and isfinite(v) and 0 <= v < n for v,n in zip(value,size)):
        raise ValueError('Route repair requires finite in-bounds feet coordinates')
    return tuple(value)


def _neighbors(p):
    x,y,z = p
    return [(x+dx,y,z+dz) for dx,dz in SIDES]


def _rooted(tiles, foundation):
    pending = set(tiles)
    reached = set()
    frontier = {p for p in pending if any(q in foundation for q in _neighbors(p))}
    while frontier:
        reached.update(frontier)
        pending.difference_update(frontier)
        frontier = {q for p in frontier for q in _neighbors(p) if q in pending}
    return reached


def _overlay(model, tiles, value):
    candidate = Volume(model.size)
    candidate.blocks = dict(model.blocks)
    for p in tiles:
        candidate.put(p,value)
    return candidate


def _paths_footing(path, level, parents):
    used = set()
    for a,b in zip(path,path[1:]):
        if level+1 not in (a[1],b[1]):
            continue
        xs = range(floor(min(a[0],b[0])-RADIUS),ceil(max(a[0],b[0])+RADIUS))
        zs = range(floor(min(a[2],b[2])-RADIUS),ceil(max(a[2],b[2])+RADIUS))
        for q in product(xs,[level],zs):
            while q in parents and q not in used:
                used.add(q)
                q = parents[q]
    return used


def _preserves_walk(model, path, width):
    space = _Space(model,clearance_width=width)
    return space.standing(path[0]) and all(space.move(a,b) for a,b in zip(path,path[1:]))


def _prune(model, candidate, foundation, value, path, width, *, reroute_budget=0):
    trials = reroutes = 0
    start, target = path[0], path[-1]
    while True:
        changed = False
        for p in sorted(candidate):
            smaller = candidate - {p}
            if not smaller or _rooted(smaller,foundation)!=smaller:
                continue
            if trials >= MAX_PRUNES:
                return candidate,trials,reroutes,True
            trials += 1
            overlay = _overlay(model,smaller,value)
            if not _preserves_walk(overlay,path,width):
                if reroutes >= reroute_budget:
                    continue
                reroutes += 1
                route = check_routes(overlay,start,{'goal':target},clearance_width=width,max_poses=MAX_POSES)
                if not route['passed']:
                    continue
                path = route['targets'][0]['path']
            candidate,changed = smaller,True
        if not changed:
            return candidate,trials,reroutes,bool(reroute_budget and reroutes>=reroute_budget)


def _filled_corners(tiles, parents, foundation):
    result = set()
    for x,y,z in parents.keys()-tiles:
        for i,(dx,dz) in enumerate(SIDES):
            ex,ez = SIDES[(i+1)%len(SIDES)]
            if ((x+dx,y,z+dz) in tiles and (x+ex,y,z+ez) in tiles and
                    (x+dx+ex,y,z+dz+ez) in foundation):
                result.add((x,y,z))
                break
    return result


def _replay(working, tiles, value, start, target, width):
    alternate = copy(working)
    patches = [dict(pos=list(p),before=value_at(working.model,working.walls,p),after=[value,False])
               for p in sorted(tiles)]
    origins = dict.fromkeys(tiles,'route_repair')
    try:
        change = alternate.patch(patches)
        enforce_stair_updates(working.model,alternate.model,origins)
        enforce_pane_updates(working.model,alternate.model,origins)
        enforce_fence_updates(working.model,alternate.model,origins)
        enforce_wall_updates(working.model,alternate.model,origins)
        route = check_routes(alternate.model,start,{'goal':target},clearance_width=width,max_poses=MAX_POSES)
        if not route['passed']:
            return None, 'ROUTE_FAILED'
        verified = alternate.validate()
    except ModelConflict as error:
        if error.code.startswith(('STALE_','CONTEXT_')):
            raise
        return None,error.code
    except protocol.ProtocolError as error:
        return None,error.code
    except ChangePolicyError as error:
        return None,error.kind
    except ValueError:
        return None,'MODEL_VALIDATION_FAILED'
    previous = working.source_sha256,working.model.fingerprint()
    digest = protocol.fingerprint('route_repair',[*previous,start,target,width,patches,change['model_sha256']])
    path = route['targets'][0]['path']
    proof = dict(added_tiles=len(tiles), patches=patches, path=path, segments=len(path)-1,
                 model_sha256=change['model_sha256'],geometry_sha256=alternate.model.fingerprint(),
                 candidate_sha256=digest, validated=True,
                 grounding='original_entrance_footing',whole_model_validated='whole_model' in verified)
    return proof,None


def propose_route_repair(working, bounds, target, *, start=None, material='polished_andesite',
                         clearance_width=PLAYER_WIDTH, max_extension=2, max_tiles=96):
    model = working.model
    if not isinstance(bounds,dict) or set(bounds)!={'lo','hi'}:
        raise ValueError('Route repair bounds require lo and hi')
    lo, hi = point(bounds['lo']),point(bounds['hi'])
    if (not model.in_bounds(lo) or not model.in_bounds(hi) or lo[1]!=hi[1]
            or any(not 1 <= hi[i]-lo[i]+1 <= 64 for i in (0,2))):
        raise ValueError('Route repair bounds must specify one in-bounds layer at most 64 by 64')
    if type(max_extension) is not int or max_extension not in (1,2) or type(max_tiles) is not int or not 1<=max_tiles<=256:
        raise ValueError('Route repair requires one or two extension layers and a positive tile budget')
    clearance_radius(clearance_width)
    value = full(material)
    if effective(value)[1].get('waterlogged')=='true':
        raise ValueError('Route repair paving must be dry')
    start = _pose(working.context.get('start') if start is None else start,model.size)
    target = _pose(target,model.size)
    report = dict(start=list(start),target=list(target),bounds=dict(lo=list(lo),hi=list(hi)),
                  clearance_width=clearance_width,material=value,attempts=[],candidates=[],
                  max_extension=max_extension,max_tiles=max_tiles)
    baseline = check_routes(model,start,{'goal':target},clearance_width=clearance_width,max_poses=MAX_POSES)
    if baseline['passed']:
        return dict(report,status='already_reachable',path=baseline['targets'][0]['path'])
    if not baseline['route_geometry_supported'] or baseline['search_limit_reached']:
        return dict(report,status='baseline_unverified')
    if not baseline['start_standing'] or not baseline['targets'][0]['standing']:
        return dict(report,status='invalid_endpoint')
    grounded, _ = _component(model,footing(model,start,None),set())
    layer = lo[1]
    foundation = {p for p in grounded if p[1]==layer and _geometry(model.get(p))==FULL}
    if not foundation:
        return dict(report,status='no_grounded_surface')

    protected = protections(model,working._protection_context())
    protected.update(protections(working._baseline,working._protection_context(working._baseline_phase)))
    for instance in working.instances.values():
        for box in instance['compiled'].get('policy',{}).get('protected_boxes',[]):
            protected.update(box_points(box['lo'],box['hi']))
    permitted = {p for p in product(range(lo[0],hi[0]+1),[layer],range(lo[2],hi[2]+1))
                 if model.get(p) in AIR_NAMES and p not in protected
                 and reserved_position((p,),working.context.get('reserved_boxes')) is None}
    parents, frontier, plans = {}, foundation, {}
    for depth in range(1,max_extension+1):
        new = {}
        for p in sorted(frontier):
            for q in _neighbors(p):
                if q in permitted and q not in parents:
                    new.setdefault(q,p)
        if not new:
            break
        parents.update(new)
        frontier = new.keys()
        route = check_routes(_overlay(model,parents,value),start,{'goal':target},clearance_width=clearance_width,
                             max_poses=MAX_POSES)
        step = dict(depth=depth,eligible_tiles=len(parents),routed=route['passed'],
                    search_limit_reached=route['search_limit_reached'])
        report['attempts'].append(step)
        if not route['passed']:
            continue
        path = route['targets'][0]['path']
        required = _paths_footing(path,layer,parents)
        if not required or not _preserves_walk(_overlay(model,required,value),path,clearance_width):
            required = set(parents)
        trimmed, trials, _, limited = _prune(model,required,foundation,value,path,clearance_width)
        reused, more_trials, reroutes, reuse_limited = _prune(model,trimmed,foundation,value,path,clearance_width,
                                                            reroute_budget=MAX_REROUTES)
        step.update(witness_tiles=len(required),trimmed_tiles=len(trimmed),reuse_tiles=len(reused),
                    trim_probes=trials+more_trials,reroute_probes=reroutes,trim_limit_reached=limited or reuse_limited)
        plans.setdefault(frozenset(trimmed),'edge_walk')
        plans.setdefault(frozenset(reused),'reuse_floor')

    for tiles,style in list(plans.items()):
        if style!='edge_walk':
            continue
        fills = _filled_corners(tiles,parents,foundation)
        if fills:
            plans[frozenset(tiles|fills)] = 'square_corner'
    rejected = Counter()
    for tiles,style in sorted(plans.items(),key=lambda row: (len(row[0]),sorted(row[0]))):
        if len(tiles)>max_tiles:
            rejected['TILE_BUDGET'] += 1
            continue
        if _rooted(tiles,foundation)!=tiles:
            rejected['UNANCHORED_TILES'] += 1
            continue
        recovered, problem = _replay(working,tiles,value,start,target,clearance_width)
        if recovered:
            report['candidates'].append(dict(recovered,style=style))
        else:
            rejected[problem] += 1
    report['rejected'] = dict(rejected)
    return dict(report,status='candidates_ready' if report['candidates'] else 'no_verified_repair')
