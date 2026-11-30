"""Fit a shallow planted bed with a low seat on a verified existing surface."""
from itertools import product

from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.floor_inlay import _xz
from nbt_building.structural_members import full
from nbt_collision import collision_cells
from nbt_model import state
from nbt_registry import effective


PALETTE = dict(soil='moss_block', rim='stone_brick_slab', seat='dark_oak_slab')
SEAT_FACES = {'west':(0,-1),'east':(0,1),'north':(1,-1),'south':(1,1)}
LOWER = {(x,0,z) for x,z in product((0,1),repeat=2)}


def _lower(value):
    value = state(value)
    cells, reason = collision_cells(value)
    if reason or set(cells)!=LOWER or effective(value)[1].get('waterlogged')=='true':
        raise ValueError('Planter rim and seat require dry lower slabs')
    return value


def compile_courtyard_planter(spec):
    required = {'rectangle','y'}
    if not isinstance(spec,dict) or not required <= spec.keys() <= required | {'seat_face','planting','materials'}:
        raise ValueError('Invalid courtyard planter fields')
    rectangle = spec['rectangle']
    y = spec['y']
    if not isinstance(rectangle,list) or len(rectangle)!=2 or type(y) is not int or y<0:
        raise ValueError('A planter requires an XZ rectangle and an existing floor level')
    lo,hi = map(_xz,rectangle)
    if any(not 3 <= b-a+1 <= 24 for a,b in zip(lo,hi)):
        raise ValueError('A planter needs three to twenty-four cells per side')
    face = spec.get('seat_face')
    if face is not None and (not isinstance(face,str) or face not in SEAT_FACES):
        raise ValueError('Planter seat_face must point to a horizontal use side')
    raw = spec.get('materials',{})
    if not isinstance(raw,dict) or raw.keys()-PALETTE.keys():
        raise ValueError('Invalid courtyard planter materials')
    materials = PALETTE | raw
    soil, rim, seat = full(materials['soil']), _lower(materials['rim']), _lower(materials['seat'])
    interior = set(product(range(lo[0]+1,hi[0]),range(lo[1]+1,hi[1])))
    perimeter = set(product(range(lo[0],hi[0]+1),range(lo[1],hi[1]+1))) - interior
    blocks = {(x,y,z):soil for x,z in interior} | {(x,y+1,z):rim for x,z in perimeter}
    seat_cells = []
    if face:
        axis, sign = SEAT_FACES[face]
        other = 1-axis
        location = (lo[axis] if sign<0 else hi[axis])+sign
        for offset in range(lo[other]+1,hi[other]):
            x,z = (location,offset) if axis==0 else (offset,location)
            seat_cells.append([x,y+1,z])
            blocks[x,y+1,z] = seat
    records = spec.get('planting',[])
    if not isinstance(records,list):
        raise ValueError('Planter planting must list interior leaf columns')
    columns = {}
    for row in records:
        if not isinstance(row,dict) or not {'position','leaves'} <= row.keys() <= {'position','leaves','height'}:
            raise ValueError('Invalid planter leaf column')
        p, height = _xz(row['position']), row.get('height',1)
        if p not in interior or p in columns or type(height) is not int or height not in (1,2):
            raise ValueError('Leaf columns need distinct interior positions and a height of one or two')
        name, props = effective(full(row['leaves']))
        if not name.endswith('_leaves') or props.get('waterlogged')=='true':
            raise ValueError('Planting requires a supported dry leaves block')
        value = state(dict(Name=name,Properties=dict(props,persistent='true')))
        columns[p] = height
        x,z = p
        blocks.update({(x,k,z):value for k in range(y+1,y+height+1)})
    footing = sorted((x,y,z) for x,z in interior | perimeter | {(x,z) for x,_,z in seat_cells})
    bounds = [list(map(bound,zip(*blocks,*footing))) for bound in (min,max)]
    return dict(blocks=[[list(p),value] for p,value in sorted(blocks.items())],
                read_box=bounds, footing=footing, soil_cells=len(interior), rim_cells=len(perimeter),
                leaf_cells=sum(columns.values()), seat=seat_cells, seat_face=face)


def verify_courtyard_planter(before, after, effect):
    for pos in effect['footing']:
        old,current = before.get(pos),after.get(pos)
        if _geometry(old)!=FULL or _geometry(current)!=FULL:
            return None, dict(code='PLANTER_FOOTING_MISSING',position=list(pos),prior=old,state=current)
    return dict(footing_cells=len(effect['footing']),soil_cells=effect['soil_cells'],
                rim_cells=effect['rim_cells'],leaf_cells=effect['leaf_cells'],
                seat=effect['seat'],seat_face=effect['seat_face']),None
