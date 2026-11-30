"""Trace touched fine details to the frozen body's exact bearing faces."""
from collections import deque
from functools import lru_cache

from nbt_collision import collision_cells


# Opposite faces are paired. Face masks use the two coordinates tangential
# to the face in world axis order, so a bit intersection is a real interface.
SIDES = ((0, -1, 0), (0, 1, 0), (-1, 0, 0), (1, 0, 0), (0, 0, -1), (0, 0, 1))
FULL = (15,)*6


@lru_cache(maxsize=4096)
def _geometry(value):
    cells, reason = collision_cells(value)
    if reason:
        return None
    return tuple(sum(1 << (2 * cell[u] + cell[v]) for cell in cells if cell[axis] == side)
                 for axis, u, v in ((1, 0, 2), (0, 1, 2), (2, 0, 1)) for side in (0, 1))


def _fine(value):
    return value.partition('[')[0].endswith(('_slab', '_stairs'))


def _around(pos):
    x, y, z = pos
    return ((x+dx, y+dy, z+dz) for dx, dy, dz in SIDES)


def _face_contacts(model,pos):
    """Yield neighbouring occupied contacts in quarter-square-block units."""
    faces = _geometry(model.get(pos))
    if not faces:
        return
    for side, q in enumerate(_around(pos)):
        if faces[side]:
            other = _geometry(model.get(q))
            if other is None:
                yield q,None
            elif area := (faces[side] & other[side ^ 1]).bit_count():
                yield q,area


def _contacts(model, pos):
    for q,area in _face_contacts(model,pos):
        yield q,area is not None


class BearingBaseline:
    """Memoize the lowest full-block stratum of each frozen connected body."""
    def __init__(self, model, *, fixture_anchors=()):
        self.model = model
        self.levels = {}
        self.fixture_anchors = frozenset(fixture_anchors)

    def level(self, pos):
        if pos in self.levels:
            return self.levels[pos]
        if not any(_geometry(self.model.get(pos)) or ()):
            return None
        pending, seen, level = [pos], {pos}, None
        while pending:
            p = pending.pop()
            if _geometry(self.model.get(p)) == FULL:
                level = p[1] if level is None else min(level, p[1])
            for q, exact in _contacts(self.model, p):
                if exact and q not in seen:
                    seen.add(q)
                    pending.append(q)
        self.levels.update(dict.fromkeys(seen, level))
        return level

    def bears(self, pos, faces):
        old_faces = _geometry(self.model.get(pos))
        if pos in self.fixture_anchors and faces == old_faces:
            return True
        return bool(faces[0] and old_faces == FULL and self.level(pos) == pos[1])


def _walk(model, seed, frozen, supported):
    pending, seen, unknown = deque([seed]), {seed}, set()
    while pending:
        p = pending.popleft()
        if p in supported or frozen.bears(p, _geometry(model.get(p))):
            supported.update(seen)
            return None, None
        for q, exact in _contacts(model, p):
            if not exact:
                unknown.add(q)
            elif q not in seen:
                seen.add(q)
                if q[1] < p[1]:
                    pending.appendleft(q)
                else:
                    pending.append(q)
    return seen, unknown


def _cut_faces(before, island, changes):
    cuts = {}
    for p in island:
        for q, exact in _contacts(before, p):
            if exact and q in changes and q not in island:
                cuts[q] = dict(position=list(q), owner=changes[q])
    return cuts


def audit_bearing(frozen, after, changes, *, visible=None):
    """Check newly authored fine details and fine details stranded by cuts.

    `changes` maps world positions to the package or part making each edit.
    The source and candidate are read-only, including during diagnostics.
    """
    before = frozen.model
    authored, seeds = set(), set()
    for pos in changes:
        old, value = before.get(pos), after.get(pos)
        prior, current = _geometry(old), _geometry(value)
        if prior == current:
            continue
        if current and _fine(value):
            authored.add(pos)
            seeds.add(pos)
        if prior and any(mask & ~remaining for mask, remaining in zip(prior, current or (0,)*6, strict=True)):
            seeds.update(q for q in _around(pos) if any(_geometry(after.get(q)) or ()))
            if any(current or ()):
                seeds.add(pos)

    supported, exhausted = set(), set()
    failures, concealed, incomplete = [], False, False
    for seed in sorted(seeds):
        if seed in exhausted or seed in supported:
            continue
        island, unknown = _walk(after, seed, frozen, supported)
        if island is None:
            continue
        exhausted.update(island)
        affected = sorted(p for p in island if _fine(after.get(p)) and (p in authored or frozen.level(p) is not None))
        if not affected:
            continue
        cuts = _cut_faces(before, island, changes)
        incomplete |= bool(unknown)
        if visible is not None and not all(visible(p) for p in island | unknown | cuts.keys()):
            concealed = True
            continue
        if len(failures) < 16:
            failures.append(dict(fine_positions=[list(p) for p in affected[:16]], fine_count=len(affected),
                                 component_blocks=len(island), detached_faces=[cuts[p] for p in sorted(cuts)[:16]],
                                 unknown_contacts=[list(p) for p in sorted(unknown)[:16]]))
    if failures or concealed:
        code = 'DETAIL_BEARING_UNVERIFIED' if incomplete else 'DETAIL_UNANCHORED'
        return None, dict(code=code, findings=failures, outside_read_scope=concealed)
    confirmed = {pos for pos in seeds & supported if _fine(after.get(pos)) and (visible is None or visible(pos))}
    if not confirmed:
        return None, None
    basis = 'declared_fixture_or_frozen_body' if frozen.fixture_anchors else 'frozen_body_lowest_full_stratum'
    return dict(checked_new_fine_blocks=len(confirmed & authored),
                checked_existing_fine_at_edits=len(confirmed-authored), basis=basis), None


def bearing_failure(failure):
    from nbt_agent import protocol

    code = failure['code']
    message = ('现有几何无法证实细件承托' if code == 'DETAIL_BEARING_UNVERIFIED'
               else '半砖或楼梯所在的部分失去与既有承托层的连续接面')
    protocol.error(code, message, details={key: value for key, value in failure.items() if key != 'code'})


def enforce_bearing(before, after, changes, *, read_boxes=None):
    from nbt_composition.object_scene import inside

    visible = None if read_boxes is None else lambda pos: any(inside(pos, box) for box in read_boxes)
    proof, failure = audit_bearing(BearingBaseline(before), after, changes, visible=visible)
    if failure:
        bearing_failure(failure)
    return proof
