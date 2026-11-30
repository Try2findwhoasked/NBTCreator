"""Enumerate supported, joined secondary worktops inside a signed footprint."""

from collections import ChainMap
from copy import copy
from itertools import product

from nbt_building.intent import _location_shape
from nbt_building.stair_states import OPPOSITE, neighbours, updated_stair
from nbt_building.worktop_trim import measure_trim, worktop_trim_options
from nbt_collision import collision_cells
from nbt_composition.working_model import point
from nbt_model import AIR, AIR_NAMES, state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


MAX_OPTIONS = 64
MAX_LAYERED_TRIALS = 64


def _state_key(value):
    name,props = effective(value)
    return name,tuple(sorted(props.items()))


def _state_set(values):
    if not isinstance(values,list) or len(values)>16:
        raise ValueError('Worktop step change lists accept up to 16 exact states')
    keys = {_state_key(state(value)) for value in values}
    if len(keys)!=len(values) or any(name in AIR_NAMES for name,_ in keys):
        raise ValueError('Worktop step change lists must contain distinct non-air states')
    return keys


def _material(raw,height,face,*,edge=False):
    value = state(raw)
    name,props = effective(value)
    if edge and name.endswith('_stairs') and height==1:
        value = state(dict(Name=name,Properties=dict(props,facing=OPPOSITE[face],half='top',shape='straight')))
    cells,reason = collision_cells(value)
    if (reason or props.get('waterlogged')=='true' or any(y>height for _,y,_ in cells)
            or sum(y==height for _,y,_ in cells)!=4):
        raise ValueError('Worktop step material needs a verified full-width top at the signed height')
    return value


def _palettes(raw,height,face):
    if not isinstance(raw,list) or not 1<=len(raw)<=4:
        raise ValueError('Worktop step needs 1 to 4 named palettes')
    palettes = {}
    for row in raw:
        if not isinstance(row,dict) or row.keys()-{'edge'}!={'id','field'}:
            raise ValueError('Worktop step palettes need id and field, with an optional edge block')
        name = identifier(row['id'])
        if name in palettes:
            raise ValueError('Worktop step palette IDs must be unique')
        field = _material(row['field'],height,face)
        edge = _material(row['edge'],height,face,edge=True) if 'edge' in row else field
        palettes[name] = (edge,field)
    return palettes


def _placements(step,sizes):
    tier = step['surface']
    lo,hi = [(tier['lo'][axis]+1)//2 for axis in range(2)], [n//2 for n in tier['hi']]
    minimum = [(n+1)//2 for n in tier['min_size']]
    if sizes is not None:
        if (not isinstance(sizes,list) or not 1<=len(sizes)<=16
                or any(not isinstance(size,list) or len(size)!=2
                       or any(type(n) is not int or not need<=n<=b-a
                              for n,need,a,b in zip(size,minimum,lo,hi,strict=True)) for size in sizes)
                or len(set(map(tuple,sizes)))!=len(sizes)):
            raise ValueError('Worktop step sizes require distinct fitting whole-block XZ dimensions')
    else:
        sizes = product(*(range(need,b-a+1) for need,a,b in zip(minimum,lo,hi,strict=True)))
    normal,along = step['normal'],step['along']
    edge = step['secondary_edge']//2
    for width,depth in sizes:
        sizes_xz = (width,depth)
        for lower in product(*(range(a,b-d+1) for a,b,d in zip(lo,hi,sizes_xz,strict=True))):
            upper = tuple(a+d for a,d in zip(lower,sizes_xz,strict=True))
            span = min(2*upper[along],step['hi'])-max(2*lower[along],step['lo'])
            if lower[normal]<=edge<upper[normal] and span>=step['min_edge']:
                yield lower,upper


def _install(model,columns,tier,replace,clear,*,readable,writable):
    level = (tier['y']-1)//2
    top = tier['y']/2
    ceiling = (tier['y']+tier['clearance'])/2
    edits = {}
    for pos,target in columns.items():
        if not readable(pos):
            return {},dict(code='WORKTOP_STEP_OUTSIDE_READ',position=list(pos))
        previous = model.get(pos)
        if _state_key(previous)!=_state_key(target):
            if not writable(pos):
                return {},dict(code='WORKTOP_STEP_OUTSIDE_WRITE',position=list(pos))
            if previous not in AIR_NAMES and _state_key(previous) not in replace:
                return {},dict(code='WORKTOP_STEP_OCCUPIED',position=list(pos),state=previous)
            edits[pos] = target
        for y in range(level+1,(tier['y']+tier['clearance']-1)//2+1):
            p = pos[0],y,pos[2]
            if not readable(p):
                return {},dict(code='WORKTOP_STEP_OUTSIDE_READ',position=list(p))
            value = model.get(p)
            if value in AIR_NAMES:
                continue
            boxes,unknown = _location_shape(value)
            if not unknown and boxes and not any(max(top,y+b[1])<min(ceiling,y+b[4]) for b in boxes):
                continue
            if not writable(p):
                return {},dict(code='WORKTOP_STEP_OUTSIDE_WRITE',position=list(p))
            if _state_key(value) not in clear:
                return {},dict(code='WORKTOP_STEP_CLEARANCE_OCCUPIED',position=list(p),state=value)
            edits[p] = AIR
    for pos,value in sorted(edits.items()):
        if value.partition('[')[0].endswith('_stairs'):
            if any(model.in_bounds(p) and not readable(p) for p in neighbours(pos).values()):
                return {},dict(code='WORKTOP_STEP_OUTSIDE_READ',position=list(pos))
            edits[pos] = updated_stair(lambda p:edits.get(p,model.get(p)),pos)
    return edits,None


def worktop_step_options(model,effect,spec,*,writable,readable,include_existing=False):
    step = effect.get('step')
    if not step or 'support' not in step:
        raise ValueError('Worktop step generation requires a signed step and its bearing support')
    tier = step['surface']
    level = (tier['y']-1)//2
    normal,along = step['normal'],step['along']
    palettes = _palettes(spec['palettes'],(tier['y']-1)%2,step['face'])
    replace,clear = _state_set(spec['replace']),_state_set(spec['clear'])
    sites,options,issues = 0,[],[]
    for lo,hi in _placements(step,spec.get('sizes')):
        sites += len(palettes)
        if sites>MAX_OPTIONS:
            raise ValueError('Worktop step search exceeds 64 placements and palettes; specify narrower sizes')
        area = list(product(range(lo[0],hi[0]),range(lo[1],hi[1])))
        joined = {(x,z) for x,z in area if (x,z)[normal]==step['secondary_edge']//2
                  and 2*(x,z)[along]<step['hi'] and 2*((x,z)[along]+1)>step['lo']}
        for name,(edge,field) in palettes.items():
            columns = {(x,level,z):edge if (x,z) in joined else field for x,z in area}
            info = dict(palette=name,xz=[list(lo),list(hi)],y=tier['y']/2)
            edits,issue = _install(model,columns,tier,replace,clear,readable=readable,writable=writable)
            if issue:
                issues.append(dict(info,**issue))
            elif edits or include_existing:
                options.append(dict(info,edits=edits,tiles=sorted(columns)))
    if not sites:
        issues.append(dict(code='WORKTOP_STEP_NO_FOOTPRINT'))
    return options,issues


def layered_worktop_options(model,effect,steps,trim,*,writable,readable,budget):
    # Validate the trim request on the frozen source first. In the joint
    # search, occupancy queries use the installed tier, not the frozen air.
    worktop_trim_options(model,effect,trim,writable=writable,readable=readable)
    leveling = [point(pos) for pos in trim['level']]
    same_as_base = _state_key(state(trim['slab']))
    candidates,issues = [],[]
    for step in steps:
        step_edits = step['edits']
        level = []
        for p in leveling:
            if p not in step_edits:
                level.append(list(p))
            elif _state_key(step_edits[p])!=same_as_base:
                issues.append(dict(code='WORKTOP_LAYER_LEVEL_CONFLICT',position=list(p),palette=step['palette']))
                break
        else:
            placed = copy(model)
            placed.blocks = ChainMap(step_edits,model.blocks)
            trims,unavailable = worktop_trim_options(placed,effect,dict(trim,level=level),
                                                      writable=writable,readable=readable)
            issues.extend(dict(palette=step['palette'],xz=step['xz'],trim={k:v for k,v in row.items() if k!='code'},
                               code=row['code']) for row in unavailable)
            for edge in trims:
                trim_info = {key:value for key,value in edge.items() if key!='edits'}
                edits = step_edits|edge['edits']
                stairs = [p for p,value in edits.items() if value.partition('[')[0].endswith('_stairs')]
                if any(model.in_bounds(q) and not readable(q) for p in stairs for q in neighbours(p).values()):
                    issues.append(dict(code='WORKTOP_LAYER_OUTSIDE_READ',palette=step['palette'],trim=trim_info))
                    continue
                get = lambda p: edits.get(p,model.get(p))
                for p in stairs:
                    edits[p] = updated_stair(get,p)
                trim_info.update(measure_trim(trim_info,get,effect['y']/2))
                edits = {p:value for p,value in edits.items() if _state_key(value)!=_state_key(model.get(p))}
                if len(edits)>budget:
                    issues.append(dict(code='WORKTOP_LAYER_WRITE_BUDGET',required_writes=len(edits),
                                       palette=step['palette'],trim=trim_info))
                    continue
                if edits:
                    candidates.append(dict(step,edits=edits,trim=trim_info))
    candidates.sort(key=lambda row:(-len(row['tiles']),-row['trim']['length'],row['trim']['relief_volume'],
                                    len(row['edits']),row['palette'],row['xz'],row['trim']['edge']))
    return candidates[:MAX_LAYERED_TRIALS],issues[:64],len(candidates)>MAX_LAYERED_TRIALS
