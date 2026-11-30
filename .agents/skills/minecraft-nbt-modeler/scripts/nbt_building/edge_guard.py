"""Fit an exterior rail or parapet against an existing level terrace edge."""
from itertools import pairwise, product

from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.floor_inlay import _xz
from nbt_building.railings import DIRECTIONS, _post
from nbt_building.structural_members import full
from nbt_collision import TALL_OBSTACLES, collision_cells, fixture_clearance_boxes
from nbt_connections import fence_attachment
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


def _line(points):
    if not isinstance(points,list) or not 2 <= len(points) <= 16:
        raise ValueError('Edge guard needs two to sixteen XZ points')
    controls = list(map(_xz,points))
    ordered = [controls[0]]
    for (x,z),(u,v) in pairwise(controls):
        dx,dz = u-x,v-z
        distance = abs(dx)+abs(dz)
        if not 1 <= distance <= 64 or dx*dz:
            raise ValueError('Edge guard runs must be orthogonal and up to 64 cells long')
        ordered.extend((x+i*(dx//distance),z+i*(dz//distance)) for i in range(1,distance+1))
    occupied = set(ordered)
    if len(occupied)!=len(ordered) or len(ordered)>128:
        raise ValueError('Edge guard cannot cross itself or exceed 128 cells')
    for i,(x,z) in enumerate(ordered):
        actual = {(x+dx,z+dz) for dx,dz in DIRECTIONS.values()} & occupied
        expected = set(ordered[max(0,i-1):i]+ordered[i+1:i+2])
        if actual!=expected:
            raise ValueError('Edge guard parallel runs must leave a gap')
    return ordered,controls


def compile_edge_guard(spec):
    if not isinstance(spec,dict) or not {'points','y','profile'} <= spec.keys() <= {'points','y','profile','materials'}:
        raise ValueError('Invalid edge_guard fields')
    y, profile = spec['y'],spec['profile']
    if type(y) is not int or y<0 or profile not in ('baluster','parapet'):
        raise ValueError('Edge guard requires a floor level and a supported profile')
    points,newel_points = _line(spec['points'])
    posts = set(newel_points)
    raw = spec.get('materials',{})
    palette = dict(footing='polished_andesite',newel='stripped_dark_oak_log[axis=y]',
                   infill='dark_oak_fence' if profile=='baluster' else 'stone_bricks',cap='stone_brick_slab')
    if not isinstance(raw,dict) or raw.keys()-palette.keys():
        raise ValueError('Invalid edge guard materials')
    palette.update(raw)
    footing,newel = full(palette['footing']),full(palette['newel'])
    cap = state(palette['cap'])
    cells,reason = collision_cells(cap)
    if reason or set(cells)!={(x,0,z) for x,z in product((0,1),repeat=2)}:
        raise ValueError('Edge guard caps require lower slabs')
    infill = state(palette['infill'])
    if any(effective(value)[1].get('waterlogged')=='true' for value in (footing,newel,cap,infill)):
        raise ValueError('Edge guard materials must be dry')
    if profile=='baluster':
        short = effective(infill)[0].removeprefix('minecraft:')
        if not short.endswith('_fence') or short not in TALL_OBSTACLES:
            raise ValueError('Baluster infill requires a stock fence')
        if fence_attachment(newel,infill,'east') is not True:
            raise ValueError('Newels require a verified fence connection surface')
    else:
        infill = full(infill)
    occupied = set(points)
    blocks, fences, grounds = [], [], []
    for x,z in points:
        bottom = (x,y,z)
        grounds.append(bottom)
        blocks.append([list(bottom),footing])
        if profile=='baluster' and (x,z) not in posts:
            connected = [side for side,(dx,dz) in DIRECTIONS.items() if (x+dx,z+dz) in occupied]
            value = _post(infill,connected)
            assert fixture_clearance_boxes(value)
            fences.append((x,y+1,z))
        else:
            value = newel if profile=='baluster' else infill
            blocks.append([[x,y+2,z],cap])
        blocks.append([[x,y+1,z],value])
    scope = [pos for pos,_ in blocks]
    scope += [[x+dx,y+offset,z+dz] for x,z in points for dx,dz in DIRECTIONS.values() for offset in (0,1)]
    read_box = [list(map(bound,zip(*scope))) for bound in (min,max)]
    return dict(blocks=blocks,read_box=read_box,fences=fences,footing=grounds,footing_material=footing,
                newels=[[x,y+1,z] for x,z in newel_points],profile=profile)


def verify_edge_guard(before, after, effect):
    grounds = set(effect['footing'])
    ties = set()
    for p in sorted(grounds):
        previous = before.get(p)
        if previous not in AIR_NAMES and effective(previous)!=effective(effect['footing_material']):
            return None, dict(code='EDGE_GUARD_FOOTING_OCCUPIED',position=list(p),state=previous)
        x,y,z = p
        for dx,dz in DIRECTIONS.values():
            q = x+dx,y,z+dz
            if q not in grounds and _geometry(before.get(q))==FULL and _geometry(after.get(q))==FULL:
                ties.add(q)
    if not ties:
        return None, dict(code='EDGE_GUARD_UNBACKED',position=list(min(grounds)))
    for x,y,z in effect['fences']:
        value = after.get((x,y,z))
        _,props = effective(value)
        for side,(dx,dz) in DIRECTIONS.items():
            q = x+dx,y,z+dz
            predicted = fence_attachment(after.get(q),value,side)
            if predicted is None or predicted != (props[side]=='true'):
                return None,dict(code='EDGE_GUARD_FENCE_LINK',position=[x,y,z],
                                 neighbour=list(q),direction=side,computed=predicted)
    return dict(profile=effect['profile'],fixture_columns=len(effect['fences']),footing_cells=len(grounds),
                substrate_contacts=len(ties),newels=effect['newels']),None
