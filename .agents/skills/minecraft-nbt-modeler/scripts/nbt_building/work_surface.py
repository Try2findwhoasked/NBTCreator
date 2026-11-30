"""Verify continuous, reachable worktops using actual half-cell geometry."""

from collections import Counter, deque
from itertools import combinations, product
from math import dist, floor, isfinite, prod
from re import fullmatch

from nbt_building.detail_bearing import SIDES, _geometry
from nbt_building.detail_use import _box, _pose, _pose_cells
from nbt_building.intent import _location_shape, trace_segment
from nbt_building.support_audit import _component, footing
from nbt_building.support_contact import dry_contact_geometry, measure_contact_paths
from nbt_building.worktop_access import compile_occupied_access, verify_occupied_access
from nbt_building.worktop_seat import compile_worktop_seat, verify_worktop_seat
from nbt_collision import PLAYER_WIDTH, _Space, collision_cells
from nbt_model import AIR_NAMES
from nbt_registry import effective


EDGES = dict(west=(0,-1),east=(0,1),north=(1,-1),south=(1,1))


def _half(value):
    if type(value) is int:
        return 2*value
    if type(value) is float and isfinite(value) and value%1 in (0,.5):
        return 2*floor(value)+int(2*(value%1))
    raise ValueError('Work surface dimensions and positions require half-block increments')


def _xz(value):
    if not isinstance(value,list) or len(value)!=2:
        raise ValueError('Work surface XZ points need two coordinates')
    return tuple(map(_half,value))


def _compile_station(station,y,size,bounds):
    if not isinstance(station,dict) or (station.keys()-{'seat'}!={'feet','max_reach'}
            and station.keys()!={'approach_box','seat','max_reach'}):
        raise ValueError('Work surface station requires reach and either feet or a seated approach box')
    reach = station['max_reach']
    if type(reach) not in (int,float) or not 0<reach<=6:
        raise ValueError('Work surface reach must be positive and at most 6 blocks')
    compiled = dict(max_reach=reach)
    feet,approach = None,None
    if 'feet' in station:
        feet = _pose(station['feet'],size)
        eye = feet[0],feet[1]+1.62,feet[2]
        if 'seat' not in station and eye[1]<=y/2:
            raise ValueError('Work surface station eye must be above the worktop')
        bounds.extend(_pose_cells(feet,PLAYER_WIDTH/2))
        compiled.update(feet=feet,eye=eye)
    else:
        raw = station['approach_box']
        if not isinstance(raw,list) or len(raw)!=2:
            raise ValueError('Work surface approach box needs two half-grid corners')
        approach = tuple(tuple(_half(n)/2 for n in _pose(corner,size)) for corner in raw)
        for corner in approach:
            bounds.extend(_pose_cells(corner,PLAYER_WIDTH/2))
        if any(a>b for a,b in zip(*approach,strict=True)):
            raise ValueError('Work surface approach box has reversed corners')
        compiled['approach_box'] = approach
    if 'seat' in station:
        seat,seat_bounds = compile_worktop_seat(station['seat'],feet,size,approach_box=approach)
        compiled['seat'] = seat
        bounds.extend(seat_bounds)
    return compiled


def _compile_use_zones(raw,lo,hi,stations):
    if not stations or not isinstance(raw,dict) or not 1<=len(raw)<=8 or any(
            not isinstance(key,str) or not fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}',key) for key in raw):
        raise ValueError('Work surface use zones require named stations and up to 8 named zones')
    zones = {}
    for name,spec in sorted(raw.items()):
        if (not isinstance(spec,dict) or set(spec)!={'xz','min_size','stations'}
                or not isinstance(spec['xz'],list) or len(spec['xz'])!=2):
            raise ValueError('Work surface use zone requires xz, min_size and stations')
        start,end = map(_xz,spec['xz'])
        minimum = _xz(spec['min_size'])
        roles = spec['stations']
        if (not isinstance(roles,list) or not roles or any(not isinstance(role,str) or role not in stations for role in roles)
                or len(set(roles))!=len(roles)):
            raise ValueError('Work surface use zone stations must be distinct declared roles')
        if any(not a<=b<c<=d or not 1<=need<=c-b for a,b,c,d,need in zip(lo,start,end,hi,minimum,strict=True)):
            raise ValueError('Work surface use zone must fit within the work surface plane')
        zones[name] = dict(lo=start,hi=end,min_size=minimum,stations=sorted(roles))
    for a,b in combinations(zones.values(),2):
        if all(max(low_a,low_b)<min(high_a,high_b) for low_a,high_a,low_b,high_b in
               zip(a['lo'],a['hi'],b['lo'],b['hi'],strict=True)):
            raise ValueError('Work surface use zones cannot overlap')
    return zones


def _compile_plane(spec,size):
    required = {'xz','y','clear_height','min_size'}
    if (not isinstance(spec,dict) or not required<=spec.keys()<=required|{'station','stations','use_zones','occupied_access'}
            or {'station','stations'}<=spec.keys()):
        raise ValueError('Invalid work_surface fields')
    if not isinstance(spec['xz'],list) or len(spec['xz'])!=2:
        raise ValueError('Work surface xz needs two corners with an exclusive upper corner')
    lo,hi = map(_xz,spec['xz'])
    minimum = _xz(spec['min_size'])
    if any(not 0<=a<b<=n*2 or not 1<=need<=b-a<=32 for a,b,need,n in zip(lo,hi,minimum,(size[0],size[2]))):
        raise ValueError('Work surface footprint or minimum size exceeds its bounds')
    y, clearance = _half(spec['y']), _half(spec['clear_height'])
    if not 1<=clearance<=8 or not 1<=y<y+clearance<=size[1]*2:
        raise ValueError('Work surface clearance or height exceeds supported bounds')
    bounds = [(lo[0]//2,max(0,y//2-1),lo[1]//2),
              ((hi[0]-1)//2,(y+clearance-1)//2,(hi[1]-1)//2)]
    result = dict(lo=lo,hi=hi,min_size=minimum,y=y,clearance=clearance)
    if 'station' in spec:
        result['station'] = _compile_station(spec['station'],y,size,bounds)
    if 'stations' in spec:
        stations = spec['stations']
        if not isinstance(stations,dict) or not 2<=len(stations)<=4 or any(
                not isinstance(key,str) or not fullmatch(r'[a-z0-9][a-z0-9_-]{0,31}',key) for key in stations):
            raise ValueError('A shared work surface needs 2 to 4 named stations')
        result['stations'] = {key:_compile_station(station,y,size,bounds) for key,station in sorted(stations.items())}
    if 'use_zones' in spec:
        result['use_zones'] = _compile_use_zones(spec['use_zones'],lo,hi,result.get('stations'))
    if 'occupied_access' in spec:
        access = compile_occupied_access(spec['occupied_access'],result.get('stations'),size)
        result['occupied_access'] = access
        bounds.extend(access['room'])
    result['read_box'] = [tuple(map(min,zip(*bounds))),tuple(map(max,zip(*bounds)))]
    if any(a<0 or b>=n for a,b,n in zip(*result['read_box'],size)):
        raise ValueError('Work surface station and complete pose must fit in the model')
    return result


def compile_work_surface(spec,size):
    if not isinstance(spec,dict) or 'step' not in spec:
        return _compile_plane(spec,size)
    base = _compile_plane({key:value for key,value in spec.items() if key!='step'},size)
    raw = spec['step']
    if (not isinstance(raw,dict) or raw.keys()-{'support'}!={'face','min_edge','surface'}
            or not isinstance(raw['face'],str) or raw['face'] not in EDGES):
        raise ValueError('Work surface step requires a face, minimum edge and secondary surface')
    tier = _compile_plane(raw['surface'],size)
    normal,sign = EDGES[raw['face']]
    along = 1-normal
    primary_edge = base['hi'][normal]-1 if sign>0 else base['lo'][normal]
    secondary_edge = tier['lo'][normal] if sign>0 else tier['hi'][normal]-1
    lo,hi = max(base['lo'][along],tier['lo'][along]),min(base['hi'][along],tier['hi'][along])
    minimum = _half(raw['min_edge'])
    if base['y']==tier['y'] or secondary_edge!=primary_edge+sign or not 1<=minimum<=hi-lo:
        raise ValueError('Work surface step requires different heights and adjacent footprints with the requested edge length')
    reads = base['read_box']+tier['read_box']
    step = dict(face=raw['face'],min_edge=minimum,normal=normal,along=along,
                primary_edge=primary_edge,secondary_edge=secondary_edge,lo=lo,hi=hi,surface=tier)
    if 'support' in raw:
        carrier = raw['support']
        if isinstance(carrier,dict):
            if set(carrier)!={'bounds','min_half_faces'} or type(carrier['min_half_faces']) is not int or not 1<=carrier['min_half_faces']<=4:
                raise ValueError('Signed work surface support requires bounds and 1 to 4 half faces')
            step['support_min_half_faces'] = carrier['min_half_faces']
            carrier = carrier['bounds']
        support = _box(carrier)
        level = (tier['y']-1)//2
        if (any(not 0<=a<=b<n for a,b,n in zip(*support,size,strict=True))
                or not level-1<=support[0][1]<=support[1][1]<=level
                or prod(b-a+1 for a,b in zip(*support))>128):
            raise ValueError('Work surface step support must be a bounded carrier below or beside the second level')
        for x,_,z in _step_tiles(tier,level):
            if (support[0][1]<=level<=support[1][1]
                    and support[0][0]<=x<=support[1][0] and support[0][2]<=z<=support[1][2]):
                raise ValueError('Work surface step support cannot include its own surface tiles')
        step['support'] = support
        reads.extend(support)
    base['read_box'] = [tuple(map(min,zip(*reads))),tuple(map(max,zip(*reads)))]
    base['step'] = step
    return base


def _surface_probe(model, x, z, y, clearance):
    pos = x//2,(y-1)//2,z//2
    support = model.get(pos)
    cells, reason = collision_cells(support)
    if reason or (x%2,(y-1)%2,z%2) not in cells:
        return pos, dict(reason='unverified_support' if reason else 'missing_surface',position=list(pos))
    for layer in range(max(0,y//2-1),(y+clearance-1)//2+1):
        site = pos[0],layer,pos[2]
        value = model.get(site)
        if value in AIR_NAMES:
            continue
        shape, uncertain = _location_shape(value)
        lo,hi = ((x%2)/2,y/2-layer,(z%2)/2),((x%2+1)/2,(y+clearance)/2-layer,(z%2+1)/2)
        if uncertain or not shape or effective(value)[1].get('waterlogged')=='true':
            if lo[1]<1 and hi[1]>0:
                return pos, dict(reason='clearance_unverified',position=list(site),state=value)
        if any(all(max(a,box[i])<min(b,box[i+3]) for i,(a,b) in enumerate(zip(lo,hi))) for box in shape):
            return pos, dict(reason='clearance_blocked',position=list(site),state=value)
    return pos, None


def _zone_match(options,x0,z0,x1,z1):
    return next((box for box in options if x0<=box[0] and z0<=box[1] and box[2]<=x1 and box[3]<=z1),None)


def _largest_rect(cells, lo, hi, minimum, required=None, *, zones=None):
    best, score = None, (0,0,0)
    if required is None:
        x0,x1,z_lo,z_hi = hi[0],lo[0],hi[1]-1,lo[1]
    else:
        (x0,z_lo),(x1,z_hi) = required
    for z0 in range(lo[1],z_lo+1):
        common = set(range(lo[0],hi[0]))
        for z in range(z0,hi[1]):
            common = {x for x in common if (x,z) in cells}
            if not common:
                break
            depth, start = z-z0+1,None
            for x in range(lo[0],hi[0]+1):
                if x in common:
                    start = x if start is None else start
                elif start is not None:
                    width = x-start
                    rank = width*depth,width,depth
                    if (width>=minimum[0] and depth>=minimum[1] and rank>score
                            and start<=x0 and x>x1 and z>=z_hi
                            and (not zones or all(_zone_match(options,start,z0,x,z+1) for options in zones.values()))):
                        best, score = [[start/2,z0/2],[x/2,(z+1)/2]],rank
                    start = None
    return best,score[1:]


def _zone_blockers(effect,observations):
    blockers,height_sites = {},{}
    unverified = 0
    lo,hi = effect['lo'],effect['hi']
    for pos,(support,physical,by_role) in observations.items():
        if not all(a<=value<b for a,value,b in zip(lo,pos,hi,strict=True)):
            continue
        issues = ([physical] if physical else [by_role[role] for role in effect['stations'] if role in by_role])
        if physical and physical['reason'] in ('clearance_blocked','missing_surface'):
            obstruction = tuple(physical['position']) if physical['reason']=='clearance_blocked' else None
            key = support,obstruction
            entry = height_sites.setdefault(key,dict(surface_position=list(support),
                obstruction=list(obstruction) if obstruction is not None else None,affected_half_cells=0))
            entry['affected_half_cells'] += 1
        if any(row['reason'] in ('unverified_support','clearance_unverified','sight_unverified') for row in issues):
            unverified += 1
            continue
        if any(row['reason'] not in ('clearance_blocked','sight_blocked') or row.get('position') is None
               or tuple(row['position'])==support for row in issues):
            continue
        sites = {tuple(row['position']) for row in issues}
        for site in sites:
            entry = blockers.setdefault(site,dict(position=list(site),affected_half_cells=0,examples=[]))
            entry['affected_half_cells'] += 1
            if len(entry['examples'])<4:
                roles = [role for role in effect['stations']
                         if role in by_role and by_role[role].get('position')==list(site)]
                entry['examples'].append(dict(xz_half=list(pos),reason='clearance_blocked' if physical else 'sight_blocked',
                                              stations=effect['stations'] if physical else roles))
    ordered_blockers = sorted(blockers.values(),key=lambda row:(-row['affected_half_cells'],row['position']))
    ordered_sites = sorted(height_sites.values(),key=lambda row:(row['surface_position'],row['obstruction'] or []))
    return ordered_blockers,unverified,ordered_sites


def _zone_options(effects,available,observations):
    options = {}
    for name,effect in effects.items():
        width,depth = effect['min_size']
        lo,hi = effect['lo'],effect['hi']
        shared = set.intersection(*(available[role] for role in effect['stations']))
        span = {(x,z) for x,z in shared if lo[0]<=x<hi[0] and lo[1]<=z<hi[1]}
        windows = []
        for z in range(lo[1],hi[1]-depth+1):
            common = {x for x in range(lo[0],hi[0]) if all((x,k) in span for k in range(z,z+depth))}
            for x in range(lo[0],hi[0]-width+1):
                if all(i in common for i in range(x,x+width)):
                    windows.append((x,z,x+width,z+depth))
        if not windows:
            largest,size = _largest_rect(span,effect['lo'],effect['hi'],(1,1))
            blockers,unverified,height_sites = _zone_blockers(effect,observations)
            return None,dict(code='WORK_SURFACE_ZONE_TOO_SMALL',zone=name,stations=effect['stations'],
                required_size=[width/2,depth/2],largest_available_xz=largest,available_size=[n/2 for n in size],
                blockers=blockers,unverified_half_cells=unverified,height_sites=height_sites)
        options[name] = windows
    return options,None


def _zone_proofs(effect,options,rectangle):
    (x0,z0),(x1,z1) = rectangle
    proofs = {}
    for name,windows in options.items():
        a,b,c,d = _zone_match(windows,int(2*x0),int(2*z0),int(2*x1),int(2*z1))
        proofs[name] = dict(stations=effect['use_zones'][name]['stations'],xz=[[a/2,b/2],[c/2,d/2]],
                            size=[(c-a)/2,(d-b)/2])
    return proofs


def _station_pose(model,space,station,y,start):
    feet = station.get('feet')
    if feet is not None and not space.standing(feet):
        return None,dict(code='WORK_SURFACE_STATION',feet=list(feet))
    if seat := station.get('seat'):
        return verify_worktop_seat(model,space,seat,feet,y,approach_box=station.get('approach_box'),start=start)
    return dict(posture='standing',approach_feet=list(feet),eye=list(station['eye'])),None


def _reach_issue(model,station,eye,point,support):
    if 'seat' in station and sum((point[i]-eye[i])*d for i,d in zip((0,2),station['seat']['direction'],strict=True))<0:
        return dict(reason='behind_seat')
    if dist(eye,point)>station['max_reach']:
        return dict(reason='out_of_reach')
    target = (point[0],point[1]-.01,point[2])
    hit = trace_segment(model,eye,target,through_glass=False,include_overhang=True)
    if hit['uncertain'] or hit['blocker']!=list(support) or hit['hit_face']!='up':
        return dict(reason='sight_unverified' if hit['uncertain'] else 'sight_blocked',position=hit['blocker'])
    return None


def _measure_plane(model,effect,start):
    lo,hi,y = effect['lo'],effect['hi'],effect['y']
    shared = 'stations' in effect
    zones = effect.get('use_zones',{})
    stations = effect['stations'] if shared else ({None:effect['station']} if 'station' in effect else {})
    space = _Space(model) if stations else None
    poses, available, excluded = {},{},{}
    for name,station in stations.items():
        pose,issue = _station_pose(model,space,station,y/2,start)
        if issue:
            return None,None,None,dict(issue,station=name) if shared else issue
        poses[name],available[name],excluded[name] = pose,set(),Counter()

    usable, reasons, examples = set(),Counter(),[]
    observations = {}
    for x,z in product(range(lo[0],hi[0]),range(lo[1],hi[1])):
        pos, issue = _surface_probe(model,x,z,y,effect['clearance'])
        if zones and issue:
            observations[x,z] = (pos,issue,{})
        if not issue and stations:
            point = ((x+.5)/2,y/2,(z+.5)/2)
            blocked = {}
            for name,station in stations.items():
                obstruction = _reach_issue(model,station,poses[name]['eye'],point,pos)
                if obstruction:
                    excluded[name][obstruction['reason']] += 1
                    blocked[name] = obstruction
                else:
                    available[name].add((x,z))
            if blocked and not zones:
                issue = dict(reason='outside_shared_reach',blocked_stations=blocked) if shared else blocked[None]
            elif blocked:
                observations[x,z] = (pos,None,blocked)
        if issue:
            reasons[issue['reason']] += 1
            if len(examples)<12:
                examples.append(dict(xz_half=[x,z],**issue))
        else:
            usable.add((x,z))
    payload = dict(y=y/2,usable_half_cells=len(usable),tested_half_cells=(hi[0]-lo[0])*(hi[1]-lo[1]),
                   exclusions=dict(reasons),examples=examples)
    if shared:
        payload['stations'] = {}
        for name,pose in poses.items():
            own = available[name]
            rectangle,size = _largest_rect(own,lo,hi,(1,1))
            meets_minimum = (all(v>=n for v,n in zip(size,effect['min_size'],strict=True))
                             or _largest_rect(own,lo,hi,effect['min_size'])[0] is not None)
            payload['stations'][name] = dict(pose,usable_half_cells=len(own),exclusions=dict(excluded[name]),
                                            largest_available_xz=rectangle,available_size=[n/2 for n in size],
                                            meets_minimum=meets_minimum)
    elif None in poses and poses[None]['posture']=='seated':
        payload['station'] = poses[None]
    options,issue = _zone_options(zones,available,observations)
    return usable,payload,options,issue


def _plane_rect(usable,payload,effect,zones):
    lo,hi = effect['lo'],effect['hi']
    rect,dims = _largest_rect(usable,lo,hi,effect['min_size'],zones=zones)
    if rect is None:
        largest, dimensions = _largest_rect(usable,lo,hi,(1,1))
        code = ('WORK_SURFACE_ZONES_DISCONNECTED' if zones else 'WORK_SURFACE_SHARED_TOO_SMALL'
                if 'stations' in payload else 'WORK_SURFACE_TOO_SMALL')
        return None, dict(code=code,required_size=[n/2 for n in effect['min_size']],
                          largest_available_xz=largest,available_size=[n/2 for n in dimensions],**payload)
    proof = dict(xz=rect,size=[n/2 for n in dims],**payload)
    if zones:
        proof['use_zones'] = _zone_proofs(effect,zones,rect)
    return proof,None


def _joined_rects(base,lower,step,base_cells,lower_cells,base_zones,lower_zones):
    normal,along = step['normal'],step['along']
    minimum = step['min_edge']

    def point(edge,coordinate):
        return (edge,coordinate) if normal==0 else (coordinate,edge)

    primary,secondary = step['primary_edge'],step['secondary_edge']
    best,rank = None,()
    longest,run = 0,0
    for end in range(step['lo'],step['hi']):
        if point(primary,end) in base_cells and point(secondary,end) in lower_cells:
            run += 1
            longest = max(longest,run)
        else:
            run = 0
        if run<minimum:
            continue
        start = end-minimum+1
        base_box,base_dims = _largest_rect(base_cells,base['lo'],base['hi'],base['min_size'],
                                            (point(primary,start),point(primary,end)),zones=base_zones)
        tier_box,tier_dims = _largest_rect(lower_cells,lower['lo'],lower['hi'],lower['min_size'],
                                            (point(secondary,start),point(secondary,end)),zones=lower_zones)
        if base_box is None or tier_box is None:
            continue
        lo = max(base_box[0][along],tier_box[0][along])
        hi = min(base_box[1][along],tier_box[1][along])
        score = (base_dims[0]*base_dims[1],tier_dims[0]*tier_dims[1],hi-lo)
        if score>rank:
            best,rank = (base_box,base_dims,tier_box,tier_dims,lo,hi),score
    return best,longest


def _step_tiles(tier,level):
    lo,hi = tier['lo'],tier['hi']
    return {(x,level,z) for x,z in product(range(lo[0]//2,(hi[0]+1)//2),range(lo[1]//2,(hi[1]+1)//2))}


def _carrier_tiles(step):
    return set(product(*(range(lo,hi+1) for lo,hi in zip(*step['support']))))


def step_bearing(model,step):
    """Only count known touching faces inside the secondary surface and its signed carrier."""
    tier = step['surface']
    tiles = _step_tiles(tier,(tier['y']-1)//2)
    carriers = _carrier_tiles(step)
    masks = {pos:_geometry(model.get(pos)) for pos in tiles|carriers}
    pending = deque(pos for pos in carriers if any(masks[pos] or ()))
    grounded = set()
    while pending:
        pos = pending.popleft()
        for index,delta in enumerate(SIDES):
            neighbour = tuple(n+d for n,d in zip(pos,delta,strict=True))
            if (neighbour in tiles and neighbour not in grounded and masks[neighbour]
                    and masks[pos][index]&masks[neighbour][index^1]):
                grounded.add(neighbour)
                pending.append(neighbour)
    return grounded


def _grounded_bearing(model,step,tiles,start):
    carriers = _carrier_tiles(step)

    def visible(p):
        return p not in tiles and dry_contact_geometry(model.get(p))

    roots = {p for p in footing(model,start,None) if visible(p)}
    if not roots:
        return None,None,dict(code='WORK_SURFACE_STEP_FOOTING_UNVERIFIED')
    dry_carriers = {p for p in carriers if dry_contact_geometry(model.get(p))}
    if not dry_carriers:
        return None,None,dict(code='WORK_SURFACE_STEP_CARRIER_UNVERIFIED',positions=[list(p) for p in sorted(carriers)])
    # The carrier must reach the footing without using the tray it supports.
    grounded,_ = _component(model,roots,set(),visible=visible)
    anchors = sorted(grounded&dry_carriers)
    if not anchors:
        return None,None,dict(code='WORK_SURFACE_STEP_CARRIER_UNGROUNDED',positions=[list(p) for p in sorted(dry_carriers)])
    present = sorted(p for p in tiles if model.get(p) not in AIR_NAMES)
    measures,_,_ = measure_contact_paths(model,anchors,present,tiles.__contains__)
    required = step['support_min_half_faces']
    supported = {tuple(row['target']) for row in measures if row['minimum_half_faces']>=required}
    proof = dict(required_half_faces=required,grounded_carriers=[list(p) for p in anchors],measurements=measures)
    return supported,proof,None


def _plane_stops(effect,payload,key):
    if 'stations' in payload:
        stops = [dict(id=f'{key}-{name}',feet=pose['approach_feet']) for name,pose in payload['stations'].items()]
        if access := effect.get('occupied_access'):
            stops.extend(dict(id=f'{key}-arrival:{name}',feet=list(feet)) for name,feet in access['arrivals'].items())
        return stops
    if 'station' not in effect:
        return []
    pose = payload.get('station')
    return [dict(id=key,feet=list(pose['approach_feet'] if pose else effect['station']['feet']))]


def verify_work_surface(model,effect,*,start=None):
    cells,payload,zones,issue = _measure_plane(model,effect,start)
    if issue:
        return None,issue
    proof,issue = _plane_rect(cells,payload,effect,zones)
    if issue:
        return None,issue
    if access := effect.get('occupied_access'):
        occupancy,issue = verify_occupied_access(model,access,payload['stations'])
        if issue:
            return None,issue
        proof['occupied_access'] = occupancy
    stops = _plane_stops(effect,payload,'worktop')
    if step := effect.get('step'):
        tier = step['surface']
        second_cells,second_payload,second_zones,issue = _measure_plane(model,tier,start)
        if not issue:
            _,issue = _plane_rect(second_cells,second_payload,tier,second_zones)
        if issue:
            return None,dict(issue,tier='step')
        usable = second_cells
        support = {}
        if 'support' in step:
            level = (tier['y']-1)//2
            if 'support_min_half_faces' in step:
                grounded,bearing,issue = _grounded_bearing(model,step,_step_tiles(tier,level),start)
                if issue:
                    return None,issue
                support['bearing'] = bearing
            else:
                grounded = step_bearing(model,step)
            usable = {(x,z) for x,z in second_cells if (x//2,level,z//2) in grounded}
            support['supported_positions'] = [list(pos) for pos in sorted(grounded)]
            if 'bearing' in support and usable!=second_cells:
                unsupported = {(x//2,level,z//2) for x,z in second_cells-usable}
                return None,dict(code='WORK_SURFACE_STEP_UNSUPPORTED',
                                 positions=[list(pos) for pos in sorted(unsupported)],**support)
        matched,longest = _joined_rects(effect,tier,step,cells,usable,zones,second_zones)
        if matched is None:
            if len(usable)<len(second_cells) and _joined_rects(effect,tier,step,cells,second_cells,zones,second_zones)[0]:
                return None,dict(code='WORK_SURFACE_STEP_UNSUPPORTED',**support)
            return None,dict(code='WORK_SURFACE_STEP_DISCONNECTED',face=step['face'],
                             min_edge=step['min_edge']/2,longest_usable_edge=longest/2)
        top,top_dims,secondary,secondary_dims,lo,hi = matched
        proof.update(xz=top,size=[n/2 for n in top_dims],
                     step=dict(xz=secondary,size=[n/2 for n in secondary_dims],face=step['face'],
                               height_delta=(tier['y']-effect['y'])/2,shared_edge=hi-lo,
                               edge_span=[lo,hi],**second_payload,**support))
        if zones:
            proof['use_zones'] = _zone_proofs(effect,zones,top)
        if second_zones:
            proof['step']['use_zones'] = _zone_proofs(tier,second_zones,secondary)
        if access := tier.get('occupied_access'):
            occupancy,issue = verify_occupied_access(model,access,second_payload['stations'])
            if issue:
                return None,dict(issue,tier='step')
            proof['step']['occupied_access'] = occupancy
        stops.extend(_plane_stops(tier,second_payload,'step'))
    if stops:
        proof['use_stops'] = stops
    return proof,None
