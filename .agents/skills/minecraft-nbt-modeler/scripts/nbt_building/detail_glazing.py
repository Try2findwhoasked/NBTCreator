"""Fit flat, connected glass panes and mullions in an existing opening."""

from itertools import product

from nbt_building.detail_windows import PLANES, transparent_aperture
from nbt_collision import collision_cells
from nbt_composition.working_model import point
from nbt_connections import DIRECTIONS, family, pane_attachment
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


FIELDS = {'opening', 'face', 'material', 'mullions', 'mullion_material', 'sill_material', 'reveal'}


def _full_frame(value):
    cells, reason = collision_cells(value)
    return reason is None and len(cells) == 8 and not transparent_aperture(value)


def _frame_interface(value, side):
    cells, reason = collision_cells(value)
    if reason or transparent_aperture(value):
        return False
    return sum(y == side for _, y, _ in cells) == 4



def _compile_reveal(spec, lo, hi, normal, tangent, outward):
    raw = spec['reveal']
    if (not isinstance(raw,dict) or not {'depth'} <= raw.keys() <= {'depth','lining','infill'}
            or 'sill_material' in spec):
        raise ValueError('Glazing reveal needs depth and an optional full lining and original infill')
    depth = raw['depth']
    if type(depth) is not int or not 1 <= depth <= 2:
        raise ValueError('Glazing reveal depth must be one or two blocks')
    lining = state(raw.get('lining','stone_bricks'))
    infill = state(raw['infill']) if 'infill' in raw else None
    if not _full_frame(lining) or pane_attachment(lining,'east') is not True or (infill and not _full_frame(infill)):
        raise ValueError('Glazing reveal lining and original infill need verified opaque full shapes')

    def shifted(pos, level):
        return tuple(coord - outward*level if i==normal else coord for i,coord in enumerate(pos))

    def ring(level):
        rows = []
        for y in range(lo[1]-1,hi[1]+2):
            for column in range(lo[tangent]-1,hi[tangent]+2):
                if y in (lo[1]-1,hi[1]+1) or column in (lo[tangent]-1,hi[tangent]+1):
                    p = list(shifted(lo,level))
                    p[1],p[tangent] = y,column
                    rows.append(tuple(p))
        return rows

    inner = dict(spec)
    del inner['reveal']
    inner['opening'] = [list(shifted(p,depth)) for p in (lo,hi)]
    result = compile_glazing_panel(inner)
    outer = list(product(*(range(a,b+1) for a,b in zip(lo,hi))))
    cavity = [shifted(p,level) for level in range(depth) for p in outer]
    returns = [p for level in range(1,depth+1) for p in ring(level)]
    result['blocks'] += [[list(p),lining] for p in returns] + [[list(p),'minecraft:air'] for p in cavity]
    result['reveal'] = dict(depth=depth, wall_opening=(lo,hi), rim=ring(0), clear=cavity,
                            returns=returns, lining=lining, infill=infill)
    sites = [*result['read_box'],*ring(0),*cavity]
    result['read_box'] = [list(map(bound,zip(*sites))) for bound in (min,max)]
    return result


def _reveal_issue(before, get, reveal):
    lining, infill = reveal['lining'], reveal['infill']
    for p in reveal['rim']:
        if not _full_frame(get(p)):
            return dict(code='GLAZING_REVEAL_RIM_MISSING', position=list(p), state=get(p))
    for p in reveal['returns']:
        old = before.get(p)
        if (old not in AIR_NAMES and effective(old)!=effective(lining)) or effective(get(p))!=effective(lining):
            return dict(code='GLAZING_REVEAL_LINING_BLOCKED', position=list(p), prior=old, state=get(p))
    for pos in reveal['clear']:
        prior = before.get(pos)
        allowed = transparent_aperture(prior) or infill and effective(prior)==effective(infill)
        if not allowed or effective(prior)[1].get('waterlogged')=='true' or get(pos) not in AIR_NAMES:
            return dict(code='GLAZING_REVEAL_NOT_CLEAR', position=list(pos), prior=prior, state=get(pos))
    return None


def compile_glazing_panel(spec):
    """Compile the straight pane pattern and the scope required to certify it."""
    if not isinstance(spec, dict) or not {'opening', 'face'} <= spec.keys() <= FIELDS:
        raise ValueError('Invalid glazing_panel fields')
    face, opening = spec['face'], spec['opening']
    if not isinstance(face, str) or face not in PLANES or not isinstance(opening, (list, tuple)) or len(opening) != 2:
        raise ValueError('Glazing needs two aperture corners and a horizontal face')
    lo, hi = map(point, opening)
    axis, outward, _ = PLANES[face]
    tangent = 2-axis
    if lo[axis] != hi[axis] or any(a > b for a, b in zip(lo, hi)):
        raise ValueError('Glazing must be a single plane normal to its exterior face')
    width, height = hi[tangent]-lo[tangent]+1, hi[1]-lo[1]+1
    if max(width, height) > 30:
        raise ValueError('Glazing can be at most 30 blocks wide or tall')
    if 'reveal' in spec:
        return _compile_reveal(spec,lo,hi,axis,tangent,outward)
    pane, props = effective(state(spec.get('material', 'glass_pane')))
    if family(pane) != 'pane' or pane == 'minecraft:iron_bars' or props['waterlogged'] != 'false':
        raise ValueError('Glazing material must be a dry glass pane')
    offsets = spec.get('mullions', ())
    if not isinstance(offsets, (list, tuple)) or any(type(c) is not int or not 1 <= c < width-1 for c in offsets):
        raise ValueError('Every mullion needs at least one pane column on either side')
    ordered = sorted(offsets)
    if any(b-a < 2 for a, b in zip(ordered, ordered[1:])):
        raise ValueError('Adjacent mullions need at least one intervening pane column')
    post = state(spec.get('mullion_material', 'stripped_spruce_log[axis=y]'))
    if offsets and (not _full_frame(post) or pane_attachment(post, 'east') is not True):
        raise ValueError('Mullions need an opaque full block that accepts panes')

    tangential = {'west', 'east'} if tangent == 0 else {'north', 'south'}
    directions = {direction: 'true' if direction in tangential else 'false' for direction in DIRECTIONS}
    glass = state(dict(Name=pane, Properties=dict(directions, waterlogged='false')))
    blocks, posts = [], []
    for pos in product(*(range(a,b+1) for a,b in zip(lo, hi))):
        is_post = pos[tangent]-lo[tangent] in offsets
        if is_post:
            posts.append(pos)
        blocks.append([list(pos), post if is_post else glass])

    sill = {}
    if 'sill_material' in spec:
        value = state(spec['sill_material'])
        name, props = effective(value)
        if not name.endswith('_slab') or props['type'] != 'double' or props['waterlogged'] != 'false':
            raise ValueError('A repaired glazing sill needs a dry double slab')
        for raw, _ in blocks:
            x,y,z = raw
            if y == lo[1]:
                sill[x,y-1,z] = value
    read_box = [[v-1 for v in lo], [v+1 for v in hi]]
    return dict(blocks=blocks + [[list(pos), value] for pos, value in sill.items()],
                glass=blocks, sill=sill, read_box=read_box, opening=(lo, hi), face=face, tangential=tangential,
                posts=posts, pane_cells=len(blocks)-len(posts), mullion_cells=len(posts), pane_thickness=2/16)


def _verify_glazing(before, get, effect, aperture_source=None):
    lo, hi = effect['opening']
    if not all(before.in_bounds(tuple(p)) for p in effect['read_box']):
        return None, dict(code='GLAZING_READ_OUTSIDE_MODEL', bounds=effect['read_box'])
    reveal = effect.get('reveal')
    if reveal and (issue := _reveal_issue(before,get,reveal)):
        return None, issue
    posts = set(effect['posts'])
    aperture = {tuple(pos) for pos, _ in effect['glass']}
    for pos, expected in effect['sill'].items():
        old, props = effective(before.get(pos))
        if (old != effective(expected)[0] or props['type'] not in ('bottom', 'double')
                or props['waterlogged'] != 'false' or get(pos) != expected):
            return None, dict(code='GLAZING_SILL_SUBSTRATE', position=list(pos), before=before.get(pos),
                              actual=get(pos), expected=expected)
    for raw, expected in effect['glass']:
        pos = tuple(raw)
        prior = before.get(pos)
        prior_state = effective(prior)
        authorized_panel = aperture_source is not None and prior_state == effective(aperture_source)
        allowed_source = (transparent_aperture(prior) or authorized_panel or
                          pos in posts and prior_state == effective(expected))
        if reveal and reveal['infill']:
            allowed_source |= prior_state == effective(reveal['infill'])
        if (not allowed_source or prior_state[1].get('waterlogged') == 'true'
                or not reveal and prior in AIR_NAMES):
            return None, dict(code='GLAZING_APERTURE_CHANGED', position=raw, state=prior)
        for delta, end in ((-1, lo[1]), (1, hi[1])):
            host = (pos[0], pos[1]+delta, pos[2])
            if pos[1] == end and not _frame_interface(get(host), int(delta < 0)):
                return None, dict(code='GLAZING_FRAME_MISSING', position=raw, neighbour=list(host))
        if pos not in posts:
            for direction, delta in DIRECTIONS.items():
                host = tuple(p+d for p,d in zip(pos,delta))
                neighbour = get(host)
                connected = pane_attachment(neighbour, direction)
                tangent = direction in effect['tangential']
                if connected is None or connected != tangent or (tangent and host not in aperture and not _full_frame(neighbour)):
                    return None, dict(code='GLAZING_LINK_MISMATCH', position=raw, direction=direction,
                                      neighbour=list(host), state=neighbour, resolved=connected)
    proof = dict(opening=[list(lo), list(hi)], face=effect['face'], pane_cells=effect['pane_cells'],
                 mullion_cells=effect['mullion_cells'], pane_thickness=effect['pane_thickness'])
    if effect['sill']:
        proof['sill_positions'] = [list(pos) for pos in effect['sill']]
    if reveal:
        proof['reveal'] = dict(depth=reveal['depth'], wall_opening=[list(p) for p in reveal['wall_opening']],
                               recess_cells=len(reveal['clear']), lining_cells=len(reveal['returns']))
    return proof, None


def verify_glazing_panel(before, after, effect, *, aperture_source=None):
    """Verify backing and actual neighbour states when a work package is replayed."""
    posts = set(effect['posts'])
    for raw, expected in effect['glass']:
        pos = tuple(raw)
        if pos not in posts and after.get(pos) != expected:
            return None, dict(code='GLAZING_STATE_NOT_EXPLICIT', position=raw, expected=expected,
                              actual=after.get(pos))
    return _verify_glazing(before, after.get, effect, aperture_source)


def glaze_proposal(model, effect):
    writes = {tuple(pos): value for pos, value in effect['blocks']}
    proof, issue = _verify_glazing(model, lambda pos: writes[pos] if pos in writes else model.get(pos), effect)
    return writes, proof, issue


def plan_glazing_panel(model, spec):
    """Propose a verified window replacement without mutating the model."""
    effect = compile_glazing_panel(spec)
    writes, proof, issue = glaze_proposal(model, effect)
    if issue:
        raise ValueError(str(issue))
    return dict(states=writes, read_box=effect['read_box'], proof=proof)
