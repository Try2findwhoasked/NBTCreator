"""Fit exterior window surrounds to an existing rectangular aperture."""
from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.structural_members import full, grain
from nbt_building.window_frames import cornice_material, sill_material
from nbt_composition.working_model import point
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


PLANES = {'north': (2, -1, 'south'), 'south': (2, 1, 'north'),
          'west': (0, -1, 'east'), 'east': (0, 1, 'west')}
PROFILES = ('lintel', 'cornice', 'corbelled')
REQUIRED = {'opening', 'face', 'profile'}
FIELDS = REQUIRED | {'frame_material', 'head_material', 'sill_material', 'trim_material', 'stair_material'}


def transparent_aperture(value):
    if value in AIR_NAMES:
        return True
    name, _ = effective(value)
    return (name in ('minecraft:glass', 'minecraft:glass_pane', 'minecraft:tinted_glass')
            or name.endswith(('_stained_glass', '_stained_glass_pane')))


def compile_window_bay(spec):
    """Return proposed voxels and the exact aperture prism they must leave clear."""
    if not isinstance(spec, dict) or not REQUIRED <= spec.keys() <= FIELDS:
        raise ValueError('Invalid window_bay fields')
    face, profile = spec['face'], spec['profile']
    if not isinstance(face, str) or face not in PLANES or profile not in PROFILES:
        raise ValueError('A window_bay needs a horizontal face and a supported profile')
    opening = spec['opening']
    if not isinstance(opening, list) or len(opening) != 2:
        raise ValueError('A window_bay opening needs two integer XYZ corners')
    lo, hi = map(point, opening)
    axis, outward, inward = PLANES[face]
    tangent = 2 - axis
    if lo[axis] != hi[axis] or any(a > b for a, b in zip(lo, hi)):
        raise ValueError('A window_bay opening must be one plane normal to its exterior face')
    width, height = hi[tangent]-lo[tangent]+1, hi[1]-lo[1]+1
    if max(width, height) > 30:
        raise ValueError('A window_bay opening can be at most 30 blocks wide or tall')
    depth = 1 if profile == 'lintel' else 2

    def world(u, y, d):
        pos = [lo[0], lo[1]+y, lo[2]]
        pos[tangent] += u
        pos[axis] += d*outward
        return tuple(pos)

    frame = full(spec.get('frame_material', 'stone_bricks'))
    head = full(spec.get('head_material', frame))
    if transparent_aperture(frame) or transparent_aperture(head):
        raise ValueError('A window_bay surround needs opaque frame and head materials')
    stile, rail = grain(frame, 'y'), grain(head, 'x' if tangent == 0 else 'z')
    sill = sill_material({'sill_material': spec.get('sill_material', 'stone_brick_slab[type=bottom]')})
    trim = cornice_material(spec.get('trim_material', 'stone_brick_slab[type=bottom]'))
    stair, props = effective(state(spec.get('stair_material', 'stone_brick_stairs')))
    if not stair.endswith('_stairs'):
        raise ValueError('A window_bay support material must be stairs')
    bracket = state(dict(Name=stair, Properties=dict(props, facing=inward, half='top', shape='straight', waterlogged='false')))
    cells = {}
    for u in range(-1, width+1):
        cells[world(u, -1, 1)] = sill
        cells[world(u, height, 1)] = rail
        if depth == 2:
            cells[world(u, -1, 2)] = sill
            cells[world(u, height, 2)] = trim
    for u in (-1, width):
        for y in range(height):
            cells[world(u, y, 1)] = stile
    if depth == 2 and effective(sill)[1]['type'] == 'bottom':
        supports = {-1, width}
        if profile == 'corbelled' and width >= 6:
            divisions = (width+4)//4
            for index in range(1, (divisions+2)//2):
                offset = (width+1)*index//divisions - 1
                supports.update((offset, width-1-offset))
        for u in supports:
            for d in (1, 2):
                cells[world(u, -2, d)] = bracket
    if profile == 'corbelled':
        for u in range(width):
            cells[world(u, height, 2)] = bracket if u in (0, width-1) else rail
        shoulder = width//4
        for u in range(shoulder, width-shoulder):
            cells[world(u, height+1, 2)] = trim
    end = world(width-1, height-1, depth)
    prism = tuple(tuple(compare(a, b) for a, b in zip(lo, end)) for compare in (min, max))
    return dict(opening=(lo, hi), view_box=prism, face=face, width=width, height=height,
                blocks=[[list(pos), value] for pos, value in sorted(cells.items())])


def compile_sill_seat(spec):
    """Raise the existing lower slab directly below each of two jambs."""
    required = {'jambs', 'face', 'profile'}
    if (not isinstance(spec, dict) or not required <= spec.keys()
            or spec.keys() - required - {'sill_material', 'stair_material'}):
        raise ValueError('Invalid sill_seat fields')
    raw, face, profile = spec['jambs'], spec['face'], spec['profile']
    if not isinstance(raw, list) or len(raw) != 2 or not isinstance(face, str) or face not in PLANES:
        raise ValueError('Sill seat requires two jamb positions and a horizontal window face')
    axis, _, inward = PLANES[face]
    tangent = 2 - axis
    first, second = sorted(map(point, raw))
    if first[1] != second[1] or first[1] < 2 or first[axis] != second[axis] or not 2 <= second[tangent]-first[tangent] <= 32:
        raise ValueError('Sill-seat jambs must be level, coplanar and two to thirty-two cells apart')
    original = cornice_material(spec.get('sill_material', 'stone_brick_slab'))
    slab, _ = effective(original)
    if profile == 'solid':
        if 'stair_material' in spec:
            raise ValueError('Stair material applies only to stepped sill seats')
        value = state(f'{slab}[type=double,waterlogged=false]')
    elif profile == 'stepped':
        stair, _ = effective(state(spec.get('stair_material', 'stone_brick_stairs')))
        if not stair.endswith('_stairs'):
            raise ValueError('Stepped sill seats require a stair material')
        value = state(f'{stair}[facing={inward},half=bottom,shape=straight,waterlogged=false]')
    else:
        raise ValueError('Sill seat profile must be solid or stepped')
    jambs = (first, second)
    blocks = [[[x,y-1,z],value] for x,y,z in jambs]
    # Stair neighbour updates and both vertical contact faces are in this scope.
    lo = [min(first[0],second[0])-1, first[1]-2, min(first[2],second[2])-1]
    hi = [max(first[0],second[0])+1, first[1], max(first[2],second[2])+1]
    return dict(blocks=blocks, jambs=jambs, read_box=[lo,hi], original=original, face=face, profile=profile)


def verify_sill_seat(before, after, effect):
    joints = []
    for jamb,(seat,expected) in zip(effect['jambs'],effect['blocks'],strict=True):
        seat = tuple(seat)
        original = before.get(seat)
        if effective(original) not in (effective(effect['original']), effective(expected)):
            return None, dict(code='SILL_SEAT_SOURCE_MISMATCH', position=list(seat), state=original)
        lower = seat[0],seat[1]-1,seat[2]
        upper = after.get(jamb)
        if (_geometry(upper) != FULL or transparent_aperture(upper)
                or effective(upper) != effective(before.get(jamb))):
            return None, dict(code='SILL_SEAT_JAMB_MISSING', position=list(jamb))
        lower_faces = _geometry(after.get(lower))
        seat_faces = _geometry(after.get(seat))
        below = (seat_faces[0] & lower_faces[1]).bit_count() if seat_faces and lower_faces else 0
        above = seat_faces[1].bit_count() if seat_faces else 0
        if not below or above < 2:
            return None, dict(code='SILL_SEAT_CONTACT_MISSING', position=list(seat), jamb=list(jamb),
                              backing=list(lower), lower_half_faces=below, upper_half_faces=above)
        joints.append(dict(seat=list(seat), jamb=list(jamb), backing=list(lower),
                           lower_half_faces=below, upper_half_faces=above))
    return dict(face=effect['face'], profile=effect['profile'], joints=joints), None
