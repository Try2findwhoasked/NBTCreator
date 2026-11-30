"""Trace thin fixtures to grounded carriers without granting them structural bearing."""
from collections import Counter, defaultdict, deque
from functools import lru_cache

from nbt_building.detail_bearing import SIDES, _contacts, _geometry
from nbt_collision import TALL_OBSTACLES, fixture_clearance_boxes, fixture_outline_boxes, is_stone_wall
from nbt_registry import effective


AXES = ((1, 0, 2), (0, 1, 2), (2, 0, 1))
CENTER = (7/16, 7/16, 9/16, 9/16)
FULL_FACE = (0, 0, 1, 1)


@lru_cache(maxsize=4096)
def fixture_kind(value):
    name = value.partition('[')[0].removeprefix('minecraft:')
    if name == 'glass_pane' or name.endswith('_stained_glass_pane'):
        return 'glazing'
    if name in TALL_OBSTACLES and name.endswith('_fence') and fixture_clearance_boxes(value):
        return 'fence'
    if name.endswith('_trapdoor'):
        return 'trapdoor'
    if name in ('lantern', 'soul_lantern'):
        return 'lantern'
    return name if name in ('chain', 'lectern', 'cauldron') else None


@lru_cache(maxsize=4096)
def _faces(value):
    boxes = (fixture_outline_boxes(value) if is_stone_wall(value) or fixture_kind(value)=='fence'
             else fixture_clearance_boxes(value))
    if boxes:
        return tuple(tuple((box[u], box[v], box[u+3], box[v+3]) for box in boxes
                           if box[axis+3*side] == side)
                     for axis,u,v in AXES for side in (0,1))
    mask = _geometry(value)
    if mask is None:
        if value.partition('[')[0] in ('minecraft:water', 'minecraft:lava'):
            return ((),)*6
        return None
    return tuple(tuple((u/2,v/2,(u+1)/2,(v+1)/2) for u in (0,1) for v in (0,1)
                       if bits & (1 << (2*u+v))) for bits in mask)


def _covers(rectangles, target):
    left, near, right, far = target
    xs, zs = {left,right}, {near,far}
    for a,b,c,d in rectangles:
        xs.update(x for x in (a,c) if left < x < right)
        zs.update(z for z in (b,d) if near < z < far)
    xs, zs = sorted(xs), sorted(zs)
    return all(any(a <= x <= c and b <= z <= d for a,b,c,d in rectangles)
               for x in ((a+b)/2 for a,b in zip(xs,xs[1:]))
               for z in ((a+b)/2 for a,b in zip(zs,zs[1:])))


def _overlap(a, b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])


def lantern_mount(value, host):
    """Return the proven 1.20.1 centre support of the face toward a dry lantern."""
    _, props = effective(value)
    # The game's support shape for leaves is empty even though players
    # collide with a full cube.
    if effective(host)[0].endswith('_leaves'):
        return False
    carrier = _faces(host)
    face = int(props['hanging'] == 'false')  # top of floor or bottom of ceiling
    return None if carrier is None else _covers(carrier[face], CENTER)


def _candidate_carriers(model, pos, value, kind):
    faces = _faces(value)
    if kind in ('lectern','lantern'):
        index = 1 if kind == 'lantern' and effective(value)[1]['hanging'] == 'true' else 0
        q = tuple(x+d for x,d in zip(pos, SIDES[index]))
        host = model.get(q)
        if kind == 'lantern':
            yield q, lantern_mount(value,host), 'lantern_center_mount'
        else:
            carrier = _faces(host)
            yield q, None if carrier is None else _covers(carrier[1], FULL_FACE), 'lectern_base'
        return
    for side, delta in enumerate(SIDES):
        if not faces[side]:
            continue
        q = tuple(x+d for x,d in zip(pos,delta))
        host = _faces(model.get(q))
        if host is None:
            yield q, None, 'face_contact'
        elif any(_overlap(a,b) for a in faces[side] for b in host[side^1]):
            yield q, True, 'face_contact'


def fixture_bearings(model, grounded, *, include_walls=False):
    """Resolve exact fixtures, leaving unknown shapes and unsupported paths distinguishable."""
    kinds = {p: kind for p,value in model.blocks.items() if (kind := fixture_kind(value))}
    if include_walls:
        kinds.update((p,'wall') for p,value in model.blocks.items() if is_stone_wall(value))
    reverse, attached, contacts, unknown = defaultdict(list), {}, defaultdict(list), {}
    unknown_shape = set()
    for p in sorted(kinds):
        kind, value = kinds[p], model.get(p)
        if _faces(value) is None:
            unknown_shape.add(p)
            unknown[p] = p
            continue
        for q, verified, basis in _candidate_carriers(model,p,value,kind):
            if verified is None:
                unknown.setdefault(p,q)
                continue
            if not verified:
                continue
            if q in grounded:
                attached.setdefault(p,(q,basis))
            elif q in kinds:
                # An attached lamp may hang from a verified carrier. Other
                # thin details only follow their own continuous material group.
                if kind != 'lantern' and (kind == 'lectern' or kinds[q] != kind):
                    continue
                reverse[q].append((p,basis))
            else:
                contacts[p].append(q)
                continue
            contacts[p].append(q)

    pending = deque(attached)
    while pending:
        q = pending.popleft()
        for p,basis in reverse[q]:
            if p not in attached:
                attached[p] = q,basis
                pending.append(p)
    pending = deque(p for p in unknown if p not in attached)
    while pending:
        q = pending.popleft()
        for p,_ in reverse[q]:
            if p not in attached and p not in unknown:
                unknown[p] = unknown[q]
                pending.append(p)
    return kinds, attached, unknown, unknown_shape, contacts


def scan_fixtures(model, grounded, limit):
    kinds, attached, unknown, unknown_shape, contacts = fixture_bearings(model,grounded)
    counts = Counter()
    families = defaultdict(Counter)
    problems = []
    for p, kind in sorted(kinds.items()):
        if p in attached:
            status = 'attached'
        else:
            if p in unknown:
                status = 'unverified'
                reason = 'unverified_fixture_shape' if p in unknown_shape else 'unverified_carrier'
            else:
                status = 'disconnected'
                reason = 'carrier_not_grounded' if contacts[p] else 'no_verified_contact'
            row = dict(position=list(p), state=model.get(p), kind=kind, status=status, reason=reason)
            if p in unknown:
                row['unverified_position'] = list(unknown[p])
            if kind in ('lantern','lectern') and p not in unknown_shape:
                host, _, _ = next(_candidate_carriers(model,p,model.get(p),kind))
                row['required_carrier'] = list(host)
            problems.append(row)
        counts[status] += 1
        families[kind][status] += 1
    problems.sort(key=lambda row: (row['status']!='disconnected',row['position']))
    samples = [dict(position=list(p), carrier=list(q), kind=kinds[p], basis=basis)
               for p,(q,basis) in sorted(attached.items())[:limit]]
    summary = {name:counts[name] for name in ('attached','disconnected','unverified')}
    return dict(status='review_required' if problems else 'passed', counts=summary,
                by_kind={name:dict(group) for name,group in sorted(families.items())},
                findings=problems[:limit], attachment_samples=samples,
                truncated=len(problems)>limit, basis='anchored_body_and_verified_fixture_interfaces')

@lru_cache(maxsize=4096)
def _support_signature(value):
    name = value.partition('[')[0]
    kind = fixture_kind(value)
    if kind == 'lantern':
        return kind, _faces(value), effective(value)[1]['hanging']
    if kind:
        return kind, _faces(value)
    return _geometry(value), name.endswith('_leaves')


def _prior_path_cuts(before, after, position, previous, grounded, affected, cache):
    from nbt_building.support_audit import _component

    cuts = set()
    p = position
    while p in previous:
        p, _ = previous[p]
        if p in affected:
            cuts.add(p)
    if p in grounded or not any(_geometry(after.get(p)) or ()):
        return cuts
    if p not in cache:
        island, _ = _component(after,{p},grounded)
        boundary = set()
        for member in island:
            for q, exact in _contacts(before,member):
                if exact and q not in island:
                    if q in affected:
                        boundary.add(q)
                    if member in affected and q in grounded:
                        boundary.add(member)
        cache.update(dict.fromkeys(island,boundary))
    return cuts | cache[p]


class FixtureSupportBaseline:
    """Compare whole carrier paths against the entrance footing of a frozen model."""
    def __init__(self, model, start):
        self.model = model
        self.start = start
        self.previous = None

    def _scan(self, model):
        from nbt_building.support_audit import _component, footing

        roots = footing(model,self.start,None)
        anchored, _ = _component(model,roots,set()) if roots else (set(),set())
        return roots, anchored, fixture_bearings(model,anchored)

    def audit(self, after, changes, *, visible=None):
        if self.start is None:
            return None, None
        affected = {p for p in changes if _support_signature(self.model.get(p)) != _support_signature(after.get(p))}
        if not affected:
            return None, None
        authored = {p for p in affected if fixture_kind(after.get(p))}
        if self.previous is None:
            if not authored and not any(fixture_kind(value) for value in self.model.blocks.values()):
                return None, None
            self.previous = self._scan(self.model)
        roots, prior_body, (prior_kinds, prior, _, _, _) = self.previous
        if not roots or not (prior_kinds or authored):
            return None, None
        body_changed = any((_geometry(self.model.get(p)) or (0,)*6) !=
                           (_geometry(after.get(p)) or (0,)*6) for p in affected)
        if body_changed:
            _, current_body, current_fixtures = self._scan(after)
        else:
            current_body = prior_body
            current_fixtures = fixture_bearings(after,prior_body)
        kinds, attached, unknown, _, contacts = current_fixtures

        local = {}
        if authored - attached.keys() - prior.keys():
            # A component can use an existing carrier outside the entrance's
            # grounded body. Keep its evidence local and preserve prior grounding.
            local_body = {q for neighbors in contacts.values() for q in neighbors
                          if q not in kinds and q not in prior_body and q not in current_body
                          and any(_geometry(self.model.get(q)) or ())
                          and _support_signature(self.model.get(q)) == _support_signature(after.get(q))}
            if local_body:
                _, local, _, _, _ = fixture_bearings(after,local_body)

        checked = new_unverified = recovered = local_only = 0
        findings, concealed, cuts_cache = [], False, {}
        for p in sorted(((prior.keys() | attached.keys()) & kinds.keys()) | authored):
            previous = prior.get(p)
            current = attached.get(p)
            extra = [edge[0] for edge in (previous,current) if edge]
            if p in unknown and not current:
                extra.append(unknown[p])
            if p in local and not previous and not current:
                extra.append(local[p][0])
            readable = visible is None or (visible(p) and all(
                not after.in_bounds(q) or visible(q) for q in extra))
            if current:
                checked += int(readable)
                recovered += int(readable and not previous and p not in authored)
                continue
            if p in local and not previous:
                local_only += int(readable)
                continue
            if p in unknown and not previous:
                new_unverified += int(readable)
                continue
            if not readable:
                concealed = True
                continue
            if len(findings) == 16:
                continue
            reason = ('support_now_unverified' if p in unknown else
                      'lost_grounded_support' if previous else 'new_fixture_disconnected')
            row = dict(position=list(p), kind=kinds[p], state=after.get(p), owner=changes.get(p), reason=reason)
            if previous:
                carrier = previous[0]
                row['previous_carrier'] = list(carrier)
                cuts = _prior_path_cuts(self.model,after,p,prior,current_body,affected,cuts_cache)
                visible_cuts = [dict(position=list(q),owner=changes[q]) for q in sorted(cuts)
                                if visible is None or visible(q)]
                if visible_cuts:
                    row['detached_at'] = visible_cuts[:16]
            if p in unknown:
                row['unverified_position'] = list(unknown[p])
            findings.append(row)
        if findings or concealed:
            return None, dict(code='FIXTURE_SUPPORT_LOST', findings=findings, outside_read_scope=concealed)
        if checked or new_unverified or local_only:
            return dict(checked_fixtures=checked, reattached_existing_fixtures=recovered,
                        unverified_new_fixtures=new_unverified, local_only_new_fixtures=local_only,
                        basis='declared_entrance_footing'), None
        return None, None


def enforce_fixture_support(before, after, changes, *, start, read_boxes=None):
    from nbt_agent import protocol
    from nbt_composition.object_scene import inside

    visible = None if read_boxes is None else lambda pos: any(inside(pos, box) for box in read_boxes)
    proof, failure = FixtureSupportBaseline(before,start).audit(after,changes,visible=visible)
    if failure:
        protocol.error(failure['code'], '候选使薄件失去可证实的接地路径',
                       details={key:value for key,value in failure.items() if key!='code'})
    return proof
