"""Compile a bounded, flush panel, orthogonal band or stencilled floor inlay."""
from collections import Counter
from itertools import product

from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.structural_members import full


SIDES = ((-1,0),(0,-1),(1,0),(0,1))


def _xz(value):
    if not isinstance(value,list) or len(value)!=2 or any(type(coord) is not int for coord in value):
        raise ValueError('Floor inlay positions require integer XZ pairs')
    return tuple(value)


def _footprint(spec):
    if 'rectangle' in spec:
        box = spec['rectangle']
        if not isinstance(box,list) or len(box)!=2:
            raise ValueError('A floor panel needs two opposite corners')
        lo,hi = map(_xz,box)
        if any(not 1<=b-a+1<=64 for a,b in zip(lo,hi)):
            raise ValueError('Floor panel corners must enclose up to 64 cells per axis')
        return set(product(*(range(a,b+1) for a,b in zip(lo,hi))))
    ribbon = spec['ribbon']
    if not isinstance(ribbon,dict) or set(ribbon)!={'points','width'}:
        raise ValueError('A floor ribbon needs points and a width')
    positions,width = ribbon['points'],ribbon['width']
    if not isinstance(positions,list) or not 2<=len(positions)<=16 or type(width) is not int or width not in (1,3,5,7):
        raise ValueError('A floor ribbon needs 2 to 16 points and an odd width from 1 to 7')
    ordered = list(map(_xz,positions))
    trace = set()
    for (a,b),(x,z) in zip(ordered,ordered[1:]):
        dx,dz = x-a,z-b
        length = abs(dx)+abs(dz)
        if dx*dz or not 1<=length<=64:
            raise ValueError('Floor ribbon legs must be orthogonal and 1 to 64 cells long')
        trace.update((a+i*(dx//length),b+i*(dz//length)) for i in range(length+1))
    radius = width//2
    return {(x+dx,z+dz) for x,z in trace for dx,dz in product(range(-radius,radius+1),repeat=2)}


def _stencil_roles(spec):
    if not isinstance(spec,dict) or set(spec)!={'origin','rows'}:
        raise ValueError('Floor stencil needs an origin and rows')
    x,z = _xz(spec['origin'])
    rows = spec['rows']
    if (not isinstance(rows,list) or not 1<=len(rows)<=64
            or any(not isinstance(row,str) or not 1<=len(row)<=64 for row in rows)
            or any(len(row)!=len(rows[0]) for row in rows)
            or any(c!='.' and not (c.isascii() and c.isalnum()) for row in rows for c in row)):
        raise ValueError('Floor stencil needs regular ASCII rows up to 64 by 64')
    roles = {(x+u,z+v):symbol for v,row in enumerate(rows) for u,symbol in enumerate(row) if symbol!='.'}
    if not roles:
        raise ValueError('Floor stencil cannot be entirely blank')
    return roles


def compile_floor_inlay(spec):
    forms = {'rectangle','ribbon','stencil'}
    if not isinstance(spec,dict) or len(forms & spec.keys())!=1 or spec.keys()-forms!={'y','materials'}:
        raise ValueError('Invalid floor inlay fields')
    y = spec['y']
    if type(y) is not int or y<0:
        raise ValueError('Floor inlay y must be a nonnegative block level')
    raw = spec['materials']
    if 'stencil' in spec:
        roles = _stencil_roles(spec['stencil'])
        symbols = set(roles.values())
        if len({key.lower() for key in symbols})!=len(symbols):
            raise ValueError('Floor stencil symbols must remain distinct ignoring case')
        if not isinstance(raw,dict) or raw.keys()!=symbols:
            raise ValueError('Floor stencil materials must match all used symbols')
        palette = {symbol:full(value) for symbol,value in raw.items()}
    else:
        if not isinstance(raw,dict) or 'field' not in raw or raw.keys()-{'field','edge','corner'}:
            raise ValueError('Floor inlay requires a field material and optional edge and corner materials')
        field = full(raw['field'])
        edge = full(raw.get('edge',field))
        palette = dict(field=field,edge=edge,corner=full(raw.get('corner',edge)))
        footprint = _footprint(spec)
        if len(footprint)>4096:
            raise ValueError('A floor inlay may use up to 4096 cells')
        roles = {}
        for x,z in footprint:
            exposed = [(x+dx,z+dz) not in footprint for dx,dz in SIDES]
            corner = any(exposed[i] and exposed[(i+1)%4] for i in range(4))
            roles[x,z] = 'corner' if corner else 'edge' if any(exposed) else 'field'
    blocks = [[[x,y,z],palette[role]] for (x,z),role in sorted(roles.items())]
    points = [p for p,_ in blocks]
    bounds = [list(map(min,zip(*points))),list(map(max,zip(*points)))]
    return dict(blocks=blocks,read_box=bounds,roles=dict(Counter(roles.values())))


def verify_floor_inlay(before, after, effect):
    for p,_ in effect['blocks']:
        old,new = before.get(tuple(p)),after.get(tuple(p))
        if _geometry(old)!=FULL:
            return None,dict(code='FLOOR_INLAY_NO_FULL_SUBSTRATE',position=p,state=old)
        if _geometry(new)!=FULL:
            return None,dict(code='FLOOR_INLAY_NOT_FLUSH',position=p,state=new)
    return dict(flush_blocks=len(effect['blocks']),roles=effect['roles']),None
