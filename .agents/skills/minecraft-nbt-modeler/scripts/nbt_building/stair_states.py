"""Replay horizontal neighbour updates for Java Edition 1.20.1 stairs."""
from functools import lru_cache
from itertools import combinations

from nbt_model import state
from nbt_registry import effective


CARDINAL = {'north': (0, -1), 'east': (1, 0), 'south': (0, 1), 'west': (-1, 0)}
OPPOSITE = dict(zip(CARDINAL, ('south', 'west', 'north', 'east')))
LEFT = dict(zip(CARDINAL, ('west', 'north', 'east', 'south')))
UNREAD_STAIR_SIDE = object()


def neighbours(pos):
    x, y, z = pos
    return {side: (x + dx, y, z + dz) for side, (dx, dz) in CARDINAL.items()}


@lru_cache(maxsize=4096)
def stair_direction(value):
    name, properties = effective(value)
    if name.endswith('_stairs'):
        return properties['facing'], properties['half']


def stair_shape(direction, adjacent):
    """Use facing and half only. A front corner takes precedence over a rear one."""
    return stair_shape_from_sides(direction, adjacent.get)


def stair_shape_from_sides(direction, side_direction):
    """Return no shape when the decision needs an unread side."""
    facing, half = direction
    for side, family in ((facing, 'outer'), (OPPOSITE[facing], 'inner')):
        joined = side_direction(side)
        if joined is UNREAD_STAIR_SIDE:
            return None
        if joined is None:
            continue
        turn, other_half = joined
        if other_half != half or turn in (facing, OPPOSITE[facing]):
            continue
        guard = OPPOSITE[turn] if family == 'outer' else turn
        blocker = side_direction(guard)
        if blocker is UNREAD_STAIR_SIDE:
            return None
        if blocker != direction:
            return family + ('_left' if turn == LEFT[facing] else '_right')
    return 'straight'


def updated_stair(get, pos):
    """Return the same state with the shape a horizontal update would select."""
    value = get(pos)
    direction = stair_direction(value)
    if direction is None:
        return value
    name, properties = effective(value)
    adjacent = {side: stair_direction(get(other)) for side, other in neighbours(pos).items()}
    shape = stair_shape(direction, adjacent)
    if shape == properties['shape']:
        return value
    return state(dict(Name=name, Properties=dict(properties, shape=shape)))


def _minimal_restore(direction, neighbours_after, changed, wanted):
    """Find a smallest set of neighbouring orientation reversals for this stair."""
    for count in range(1, len(changed) + 1):
        for group in combinations(changed, count):
            restored = neighbours_after | {side: prior for side, _, prior in group}
            if stair_shape(direction, restored) == wanted:
                return [pos for _, pos, _ in group]
    return []


def audit_stair_updates(before, after, changes, *, visible=None):
    """Check written stairs and neighbours whose connected shape may change.

    Changes maps written positions to their owners. Existing drift is only a
    regression when the patch changes its resolved shape or authors new geometry.
    """
    direction_edits, affected = {}, set()
    for pos in changes:
        old, new = before.get(pos), after.get(pos)
        if old == new:
            continue
        prior, current = stair_direction(old), stair_direction(new)
        if prior != current:
            direction_edits[pos] = prior
            affected.update(neighbours(pos).values())
        if current and (prior != current or effective(old)[1]['shape'] != effective(new)[1]['shape']):
            affected.add(pos)

    checked = 0
    findings, omitted = [], False
    for pos in sorted(affected):
        value = after.get(pos)
        direction = stair_direction(value)
        if direction is None:
            continue
        around = neighbours(pos)
        readable = visible is None or (visible(pos) and all(
            not after.in_bounds(q) or visible(q) for q in around.values()))
        checked += int(readable)
        directions = {side: stair_direction(after.get(q)) for side, q in around.items()}
        authored = effective(value)[1]['shape']
        resolved = stair_shape(direction, directions)
        if authored == resolved:
            continue
        old = before.get(pos)
        if stair_direction(old) == direction and effective(old)[1]['shape'] == authored:
            prior = {side: stair_direction(before.get(q)) for side, q in around.items()}
            if stair_shape(direction, prior) == resolved:
                continue
        if not readable:
            omitted = True
            continue
        relevant = [(side, q, direction_edits[q]) for side, q in around.items() if q in direction_edits]
        restored = _minimal_restore(direction, directions, relevant, authored)
        def record(q):
            return dict(position=list(q), owner=changes[q])
        findings.append(dict(position=list(pos), owner=changes.get(pos), saved_shape=authored,
                             resolved_shape=resolved, neighbouring_writes=[record(q) for _, q, _ in relevant],
                             restoring_neighbours=[record(q) for q in restored]))
        if len(findings) == 16:
            break
    if findings or omitted:
        return None, dict(findings=findings, outside_read_scope=omitted)
    if not checked:
        return None, None
    scope = 'granted_neighbourhoods' if visible is not None else 'affected_neighbourhoods'
    return dict(checked_stairs=checked, scope=scope), None


def enforce_stair_updates(before, after, changes, *, read_boxes=None):
    from nbt_agent import protocol
    from nbt_composition.object_scene import inside

    visible = None if read_boxes is None else lambda pos: any(inside(pos, box) for box in read_boxes)
    proof, failure = audit_stair_updates(before, after, changes, visible=visible)
    if failure:
        protocol.error('STAIR_UPDATE_DRIFT', '横向邻块更新会改变楼梯形状，请核对构件交接', details=failure)
    return proof
