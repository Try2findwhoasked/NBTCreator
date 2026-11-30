"""Compile a book wall with a protected view to glazing behind the shelves."""
from itertools import product

from nbt_building.detail_windows import transparent_aperture
from nbt_collision import FACING, collision_cells
from nbt_composition.working_model import point
from nbt_model import state
from nbt_registry import effective


PALETTE = dict(post='stripped_dark_oak_log[axis=y]', storage='chiseled_bookshelf',
               books='bookshelf', cap='spruce_slab')


def _positions(bounds):
    return product(*(range(lo, hi + 1) for lo, hi in zip(*bounds)))


def compile_book_wall(spec):
    required = {'start', 'end', 'face', 'bays'}
    optional = {'post_projection', 'projected_posts', 'backing_distance', 'materials'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | optional:
        raise ValueError('Invalid book_wall fields')
    start, end = point(spec['start']), point(spec['end'])
    x0, y, z0 = start
    dx, dy, dz = (b - a for a, b in zip(start, end))
    face = spec['face']
    if not isinstance(face, str) or face not in FACING:
        raise ValueError('Book wall face must be horizontal')
    vx, vz = FACING[face]
    span = abs(dx) + abs(dz) + 1
    if dy or (dx and dz) or dx*vx + dz*vz or not 3 <= span <= 24:
        raise ValueError('Book wall needs a level run perpendicular to its face')
    bays = spec['bays']
    if not isinstance(bays, list) or not 1 <= len(bays) <= 5 or any(
            not isinstance(row, dict) or set(row) != {'width', 'tiers'} or
            type(row['width']) is not int or not 1 <= row['width'] <= 6 or
            type(row['tiers']) is not int or not 0 <= row['tiers'] <= 4 for row in bays):
        raise ValueError('Book bays need width 1 to 6 and tiers 0 to 4 above the base cabinet')
    if 1 + sum(row['width'] + 1 for row in bays) != span:
        raise ValueError('Book bays and intervening posts must cover the entire run exactly')
    projection, backing = spec.get('post_projection', 0), spec.get('backing_distance', 1)
    projected_posts = spec.get('projected_posts', 'all')
    if type(projection) is not int or projection not in (0, 1) or type(backing) is not int or not 1 <= backing <= 3:
        raise ValueError('Invalid book wall post projection or glazing distance')
    if projected_posts not in ('all', 'outer'):
        raise ValueError('Book wall projected_posts must be all or outer')
    materials = spec.get('materials', {})
    if not isinstance(materials, dict) or materials.keys() - PALETTE.keys():
        raise ValueError('Invalid book wall materials')
    palette = {name: state(value) for name, value in (PALETTE | materials).items()}
    for name in ('post', 'storage', 'books'):
        occupied, reason = collision_cells(palette[name])
        if reason or len(occupied) != 8:
            raise ValueError('Book wall case, posts and book blocks require exact full-cube shapes')
        block, properties = effective(palette[name])
        if name != 'post' and properties.get('facing') in FACING:
            palette[name] = state(dict(Name=block, Properties=dict(properties, facing=face)))
    occupied, reason = collision_cells(palette['cap'])
    if reason or set(occupied) != {(x, 0, z) for x in (0, 1) for z in (0, 1)}:
        raise ValueError('Book wall cap requires a lower slab')
    tx, tz = dx // (span - 1), dz // (span - 1)
    blocks, sections, posts = [], [], {0: bays[0]['tiers']}
    offset = 1
    for index, row in enumerate(bays):
        first = offset
        cap_y = y + 1 + row['tiers']
        for _ in range(row['width']):
            x, z = x0 + offset*tx, z0 + offset*tz
            blocks.append([[x, y, z], palette['storage']])
            blocks.extend([[x, level, z], palette['books']] for level in range(y+1, cap_y))
            blocks.append([[x, cap_y, z], palette['cap']])
            offset += 1
        neighbour = bays[index+1]['tiers'] if index+1 < len(bays) else 0
        posts[offset] = max(row['tiers'], neighbour)
        sections.append(dict(offsets=[first, offset-1], cap_y=cap_y))
        offset += 1
    for offset, tiers in posts.items():
        x, z = x0 + offset*tx, z0 + offset*tz
        cap_y = y + 1 + tiers
        depth = projection if projected_posts == 'all' or offset in (0, span-1) else 0
        for layer in range(depth + 1):
            px, pz = x + layer*vx, z + layer*vz
            blocks.extend([[px, level, pz], palette['post']] for level in range(y, cap_y))
            blocks.append([[px, cap_y, pz], palette['cap']])
    # Bind the whole possible sightline, including the outside of a raised post.
    x1, _, z1 = end
    furthest = ((x0-backing*vx,z0-backing*vz),(x1-backing*vx,z1-backing*vz),
                (x0+projection*vx,z0+projection*vz),(x1+projection*vx,z1+projection*vz))
    top = max(row['cap_y'] for row in sections)
    lo_x, lo_z = map(min, zip(*furthest))
    hi_x, hi_z = map(max, zip(*furthest))
    return dict(blocks=blocks, face=face, sections=sections, post_projection=projection, projected_posts=projected_posts,
                glazing_box=[[min(x0,x1)-backing*vx,y,min(z0,z1)-backing*vz],
                             [max(x0,x1)-backing*vx,top,max(z0,z1)-backing*vz]],
                sight_box=[[lo_x,y,lo_z],[hi_x,top,hi_z]], sight_length=backing+projection)


def book_wall_read_scope(effect, bounds):
    """Include pre-existing furniture within the node, even above a lower variant."""
    lo, hi = map(point, bounds)
    glazing = [list(row) for row in effect['glazing_box']]
    sight = [list(row) for row in effect['sight_box']]
    for box in (sight, glazing):
        box[0][1] = min(box[0][1], lo[1])
        box[1][1] = max(box[1][1], hi[1])
    vx, vz = FACING[effect['face']]
    axis = 0 if vx else 2
    sign = vx or vz
    outer = max(sight[1][axis], hi[axis]) if sign > 0 else min(sight[0][axis], lo[axis])
    sight[int(sign > 0)][axis] = outer
    return dict(effect, glazing_box=glazing, sight_box=sight, sight_length=abs(outer-glazing[0][axis]))


def book_wall_glazing(model, effect):
    return {pos: value for pos in _positions(effect['glazing_box'])
            if (value := model.get(pos)) != 'minecraft:air' and transparent_aperture(value)
            and 'glass' in effective(value)[0]}


def verify_book_wall(model, effect):
    vx, vz = FACING[effect['face']]
    for (x, y, z), value in effect['glazing'].items():
        if model.get((x, y, z)) != value:
            return None, dict(code='BOOK_WALL_GLAZING_CHANGED', position=[x,y,z])
        for depth in range(1, effect['sight_length'] + 1):
            pos = x + depth*vx, y, z + depth*vz
            if not transparent_aperture(model.get(pos)):
                return None, dict(code='BOOK_WALL_GLAZING_BLOCKED', position=list(pos), glazing=[x,y,z])
    return dict(glazing_cells=len(effect['glazing'])), None
