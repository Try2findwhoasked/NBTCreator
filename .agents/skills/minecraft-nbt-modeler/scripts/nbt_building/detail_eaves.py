"""Continuous exterior eave courses on a simple rectilinear wall outline."""
from collections import Counter
from itertools import combinations, pairwise, product

from nbt_building.detail_occupancy import equivalent_geometry
from nbt_building.structural_members import full
from nbt_building.window_frames import cornice_material
from nbt_collision import FACING, collision_cells
from nbt_model import AIR, AIR_NAMES, state
from nbt_registry import effective


PROFILES = ('drip', 'fascia', 'bracketed')
REQUIRED = {'outline', 'y', 'profile'}
FIELDS = REQUIRED | {'cap_material', 'band_material', 'corner_material', 'stair_material', 'spacing', 'max_unbacked_span'}
NEIGHBORS = tuple((x, z) for x, z in product((-1, 0, 1), repeat=2) if (x, z) != (0, 0))
CARDINAL = tuple(FACING.values())


class PinchedEave(ValueError):
    """An offset would collapse or change a corner in the declared outline."""


def eave_footprint(raw, size):
    if not isinstance(raw, list):
        raise ValueError('An eave outline needs integer XZ vertices')
    outline = raw[:-1] if len(raw) > 1 and raw[0] == raw[-1] else raw
    if not 4 <= len(outline) <= 32 or any(not isinstance(p, list) or len(p) != 2 for p in outline):
        raise ValueError('An eave outline needs 4 to 32 integer XZ vertices')
    if any(any(type(v) is not int or not 0 <= v <= n for v, n in zip(p, (size[0], size[2]))) for p in outline):
        raise ValueError('An eave outline exceeds the model boundary')
    vertices = tuple(map(tuple, outline))
    edges = list(pairwise(vertices + vertices[:1]))
    axes = []
    for a, b in edges:
        if (a[0] == b[0]) == (a[1] == b[1]):
            raise ValueError('An eave outline needs nonempty axis-aligned edges')
        axes.append(a[0] == b[0])
    if any(axes[index] == axes[index-1] for index in range(len(axes))):
        raise ValueError('Combine consecutive collinear edges in an eave outline')
    ranges = [(tuple(map(min, zip(a, b))), tuple(map(max, zip(a, b)))) for a, b in edges]
    for (i, (lo, hi)), (j, (other_lo, other_hi)) in combinations(enumerate(ranges), 2):
        if j-i not in (1, len(edges)-1) and all(a <= d and c <= b for a, b, c, d in zip(lo, hi, other_lo, other_hi)):
            raise ValueError('An eave outline cannot intersect or touch itself')
    z_min, z_max = min(p[1] for p in vertices), max(p[1] for p in vertices)
    footprint = set()
    for z in range(z_min, z_max):
        crosses = sorted(lo[0] for vertical, (lo, hi) in zip(axes, ranges) if vertical and lo[1] <= z < hi[1])
        for a, b in zip(crosses[::2], crosses[1::2]):
            if len(footprint)+b-a > 32768:
                raise ValueError('Eave footprint must contain at most 32768 columns')
            footprint.update((x, z) for x in range(a, b))
    if not footprint:
        raise ValueError('An eave outline must enclose at least one column')
    return vertices, edges, footprint


def _ring(inner):
    ring = {(x+dx, z+dz) for x, z in inner for dx, dz in NEIGHBORS} - inner
    corners = {}
    for x, z in sorted(ring):
        adjacent = [(dx, dz) for dx, dz in CARDINAL if (x+dx, z+dz) in inner]
        if not adjacent:
            diagonals = sum((x+dx, z+dz) in inner for dx, dz in NEIGHBORS if dx and dz)
            if diagonals != 1:
                raise PinchedEave('An eave offset meets more than one outside corner')
            corners[x, z] = 'convex'
        elif len(adjacent) > 1:
            if len(adjacent) != 2 or (sum(a[0] for a in adjacent), sum(a[1] for a in adjacent)) == (0, 0):
                raise PinchedEave('An eave offset would close the space between opposing wall runs')
            corners[x, z] = 'concave'
    return ring, corners


def _runs(edges, footprint):
    for a, b in edges:
        axis = 0 if a[0] == b[0] else 1
        along = 1-axis
        sites = []
        for u in range(min(a[along], b[along]), max(a[along], b[along])):
            positive = (a[axis], u) if axis == 0 else (u, a[axis])
            negative = (positive[0]-int(axis == 0), positive[1]-int(axis == 1))
            wall, face_pos = (positive, negative) if positive in footprint else (negative, positive)
            sites.append((wall, face_pos))
        wall, outer = sites[0]
        direction = next(name for name, delta in FACING.items() if delta == (wall[0]-outer[0], wall[1]-outer[1]))
        yield dict(edge=[a, b], inward=direction, sites=sites)


def compile_eave_run(spec, size):
    if not isinstance(spec, dict) or not REQUIRED <= spec.keys() <= FIELDS:
        raise ValueError('Invalid eave_run fields')
    cap_y, profile = spec['y'], spec['profile']
    spacing = spec.get('spacing', 4)
    gap_limit = spec.get('max_unbacked_span')
    if type(cap_y) is not int or not 0 <= cap_y < size[1] or profile not in PROFILES:
        raise ValueError('An eave_run needs an in-bounds cap level and a supported profile')
    if type(spacing) is not int or spacing < 2:
        raise ValueError('Eave bracket spacing must be an integer of at least two blocks')
    if 'max_unbacked_span' in spec and (type(gap_limit) is not int or gap_limit < 0):
        raise ValueError('max_unbacked_span must be a nonnegative integer')
    vertices, edges, footprint = eave_footprint(spec['outline'], size)
    inner, corners = _ring(footprint)
    if len(corners) != len(vertices):
        raise PinchedEave('A one-block eave offset would remove an outline corner')
    outer, outer_corners = set(), {}
    if profile == 'bracketed':
        outer, outer_corners = _ring(footprint | inner)
        if Counter(corners.values()) != Counter(outer_corners.values()):
            raise PinchedEave('A two-block eave offset would remove an outline corner')

    cap = cornice_material(spec.get('cap_material', 'spruce_slab'))
    band = full(spec.get('band_material', 'stripped_spruce_wood'))
    corner = full(spec.get('corner_material', band))
    stair, props = effective(state(spec.get('stair_material', 'spruce_stairs')))
    if not stair.endswith('_stairs'):
        raise ValueError('The eave bracket material must be stairs')
    cap_name, cap_props = effective(cap)
    top = state(dict(Name=cap_name, Properties=dict(cap_props, type='top')))
    blocks = {(x, cap_y, z): cap for x, z in inner | outer}
    lower = () if profile == 'drip' else (cap_y-1,)
    if lower:
        for x, z in inner:
            treatment = corners.get((x, z))
            blocks[x, cap_y-1, z] = corner if treatment == 'concave' else top if treatment == 'convex' else band
    for (x, z), kind in outer_corners.items():
        blocks[x, cap_y-1, z] = corner if kind == 'concave' else top
    runs = list(_runs(edges, footprint))
    stairs = []
    if profile == 'bracketed':
        for run in runs:
            facing = run['inward']
            dx, dz = FACING[facing]
            value = state(dict(Name=stair, Properties=dict(props, facing=facing, half='top', shape='straight', waterlogged='false')))
            for _, (x, z) in run['sites'][1:-1:spacing]:
                pos = x-dx, cap_y-1, z-dz
                if (pos[0], pos[2]) in outer and (pos[0], pos[2]) not in outer_corners and pos not in blocks:
                    blocks[pos] = value
                    stairs.append(pos)
    return dict(outline=vertices, profile=profile, y=cap_y, levels=(cap_y, *lower), runs=runs, stairs=stairs,
                max_unbacked_span=gap_limit,
                convex_corners=sum(kind == 'convex' for kind in corners.values()),
                concave_corners=sum(kind == 'concave' for kind in corners.values()),
                corner_links=[dict(position=(x,cap_y,z),kind=kind,course=course,
                    flanks=[(name,(x+dx,cap_y,z+dz)) for name,(dx,dz) in FACING.items() if (x+dx,z+dz) in ring])
                    for course,ring,turns in (('inner',inner,corners),('outer',outer,outer_corners))
                    for (x,z),kind in sorted(turns.items())],
                open_recesses=sorted((x,cap_y-1,z) for x,z in outer if (x,cap_y-1,z) not in blocks),
                blocks=[[list(pos), value] for pos, value in sorted(blocks.items())])


def eave_reads(effect):
    for run in effect['runs']:
        for wall, outside in run['sites']:
            for y in effect['levels']:
                yield (wall[0], y, wall[1])
                yield (outside[0], y, outside[1])
    for x, y, z in effect['stairs']:
        yield (x, y, z)
        for dx, dz in CARDINAL:
            yield (x+dx, y, z+dz)


def verify_eave_backing(model, effect):
    from nbt_building.wavelet_eave import face_contacts, stair_conflicts

    runs = []
    for index, run in enumerate(effect['runs']):
        contacted, unknown = [], False
        for wall, outside in run['sites']:
            count = 0
            for y in effect['levels']:
                source = outside[0], y, outside[1]
                backing = wall[0], y, wall[1]
                unknown |= collision_cells(model.get(backing))[1] is not None
                _, faces = face_contacts(model, source, backing, run['inward'])
                count += len(faces)
            contacted.append(count)
        if not any(contacted):
            return [], dict(code='EAVE_HOST_UNVERIFIED' if unknown else 'EAVE_UNANCHORED_RUN',
                            run=index+1, edge=run['edge'], face=run['inward'])
        gap, longest = 0, 0
        for count in contacted:
            gap = 0 if count else gap+1
            longest = max(gap, longest)
        limit = effect['max_unbacked_span']
        if limit is not None and longest > limit:
            return [], dict(code='EAVE_HOST_UNVERIFIED' if unknown else 'EAVE_BACKING_GAP', run=index+1,
                            edge=run['edge'], face=run['inward'], longest_unbacked=longest, limit=limit)
        runs.append(dict(run=index+1, edge=run['edge'], face=run['inward'], contact_half_faces=sum(contacted),
                         columns=len(contacted), backed_columns=sum(bool(count) for count in contacted),
                         longest_unbacked=longest))
    conflicts = stair_conflicts(model, [dict(pos=pos) for pos in effect['stairs']])
    if conflicts:
        return [], dict(code='EAVE_STAIR_NEIGHBOR_CONFLICT', positions=conflicts[0]['positions'])
    return runs, None


def compile_eave_course(spec, size):
    """Freeze the cap and its lower profile without fixing their palette."""
    effect = compile_eave_run(spec,size)
    course = {tuple(pos):value for pos,value in effect.pop('blocks')}
    course.update(dict.fromkeys(effect['open_recesses'],AIR))
    reads = course.keys()|set(eave_reads(effect))
    if any(not all(0<=value<axis for value,axis in zip(pos,size,strict=True)) for pos in reads):
        raise ValueError('The signed eave profile or its backing exceeds the model boundary')
    return dict(effect,course=course,read_positions=sorted(reads))


def eave_profile_issue(actual,expected):
    if expected in AIR_NAMES:
        return 'filled_recess' if actual not in AIR_NAMES else None
    if actual in AIR_NAMES:
        return 'missing'
    geometry = equivalent_geometry(actual,expected)
    return None if geometry is True else 'profile_mismatch' if geometry is False else 'unverified'


def eave_course_defects(model, effect):
    turns = {edge['position'][::2]:edge['kind'] for edge in effect['corner_links']}
    defects = []
    for pos,expected in sorted(effect['course'].items()):
        actual = model.get(pos)
        reason = eave_profile_issue(actual,expected)
        if reason:
            defects.append(dict(position=list(pos),expected=expected,actual=actual,reason=reason,
                corner=turns.get((pos[0],pos[2]))))
    return defects


def verify_eave_course(model, effect):
    from nbt_building.wavelet_eave import face_contacts

    defects = eave_course_defects(model,effect)
    if defects:
        return {},dict(code='EAVE_COURSE_PROFILE',defects=len(defects),positions=defects[:32])
    runs,issue = verify_eave_backing(model,effect)
    if issue:
        return {},issue
    runs = [dict(run,edge=[list(pos) for pos in run['edge']]) for run in runs]
    corners = []
    for link in effect['corner_links']:
        pos = link['position']
        faces = [dict(position=list(flank),area=len(face_contacts(model,pos,flank,direction)[1])/4)
                 for direction,flank in link['flanks']]
        if len(faces)<2 or any(face['area']==0 for face in faces):
            return {},dict(code='EAVE_COURSE_CORNER_OPEN',position=list(pos),connections=faces)
        corners.append(dict(position=list(pos),kind=link['kind'],course=link['course'],connections=faces))
    return dict(profile=effect['profile'],checked_positions=len(effect['course']),runs=runs,corners=corners,
                open_recesses=len(effect['open_recesses'])),None
