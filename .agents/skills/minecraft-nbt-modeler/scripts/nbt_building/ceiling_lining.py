"""Fit an upper-slab interior lining to the lower face of an existing roof."""
from itertools import product

from nbt_building.detail_bearing import _geometry
from nbt_building.floor_inlay import _xz
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


STEPS = ((-1,0),(1,0),(0,-1),(0,1))


def _top_slab(value):
    name, props = effective(state(value))
    if not name.endswith('_slab') or props['type']!='top' or props['waterlogged']!='false':
        raise ValueError('Ceiling lining materials must be dry upper slabs')
    return state(dict(Name=name,Properties=props))


def compile_ceiling_lining(spec):
    required = {'bays','y'}
    if not isinstance(spec,dict) or not required <= spec.keys() or spec.keys()-required-{'field','border'}:
        raise ValueError('Invalid ceiling_lining fields')
    bays,y = spec['bays'],spec['y']
    if not isinstance(bays,list) or not 1<=len(bays)<=12 or type(y) is not int or y<1:
        raise ValueError('Ceiling lining requires one to twelve bays at a positive block height')
    footprint = set()
    for bay in bays:
        if not isinstance(bay,list) or len(bay)!=2:
            raise ValueError('Ceiling bay needs two XZ corners')
        (x,z),(u,v) = map(_xz,bay)
        if not 0<=u-x<64 or not 0<=v-z<64:
            raise ValueError('Ceiling bay has reversed corners or exceeds 64 cells on one axis')
        area = set(product(range(x,u+1),range(z,v+1)))
        if footprint & area or len(footprint)+len(area)>4096:
            raise ValueError('Ceiling bays may not overlap or exceed 4096 cells')
        footprint.update(area)
    first = min(footprint)
    reached, pending = {first}, [first]
    while pending:
        x,z = pending.pop()
        for dx,dz in STEPS:
            neighbor = (x+dx,z+dz)
            if neighbor in footprint and neighbor not in reached:
                reached.add(neighbor)
                pending.append(neighbor)
    if reached!=footprint:
        raise ValueError('Ceiling bays must meet along a side')

    field = _top_slab(spec.get('field','spruce_slab[type=top]'))
    border = _top_slab(spec['border']) if 'border' in spec else None
    rim = {(x,z) for x,z in footprint if any((x+dx,z+dz) not in footprint for dx,dz in STEPS)}
    blocks = [[[x,y,z],border if border and (x,z) in rim else field] for x,z in sorted(footprint)]
    lo = [min(x for x,_ in footprint),y,min(z for _,z in footprint)]
    hi = [max(x for x,_ in footprint),y+1,max(z for _,z in footprint)]
    return dict(blocks=blocks,y=y,read_box=[lo,hi],border_cells=len(rim) if border else 0)


def verify_ceiling_lining(before,after,effect):
    added, contacts = 0,0
    for raw,_ in effect['blocks']:
        pos = tuple(raw)
        original = before.get(pos)
        if original in AIR_NAMES:
            added += 1
        else:
            name, props = effective(original)
            if not name.endswith('_slab') or props['type']!='top' or props['waterlogged']!='false':
                return None, dict(code='CEILING_LINING_OCCUPIED',position=raw,state=original)
        x,y,z = pos
        roof = (x,y+1,z)
        earlier, current = _geometry(before.get(roof)),_geometry(after.get(roof))
        liner = _geometry(after.get(pos))
        contact = (earlier[0] & current[0] & liner[1]).bit_count() if earlier and current and liner else 0
        if contact!=4:
            return None, dict(code='CEILING_LINING_UNBACKED',position=raw,roof=list(roof),half_faces=contact)
        contacts += contact
    return dict(tiles=len(effect['blocks']),new_tiles=added,level=effect['y'],border_cells=effect['border_cells'],
                contact_half_faces=contacts), None
