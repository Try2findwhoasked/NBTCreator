"""Localize merged edits that block an otherwise required operating route."""
from collections import defaultdict
from itertools import product
from math import ceil, floor

from nbt_assembly import Volume
from nbt_collision import PLAYER_HEIGHT, PLAYER_WIDTH, check_routes, clearance_radius, collision_cells


MAX_PROBES = 12
MAX_POSES = 12000
MAX_REPORTED_POSITIONS = 32


def _geometry_changed(patch):
    old, old_reason = collision_cells(patch['before'][0])
    new, new_reason = collision_cells(patch['after'][0])
    return old_reason is not None or new_reason is not None or set(old) != set(new)


def _path_writes(paths, positions, radius):
    hits = set()
    for path in paths:
        for a, b in zip(path, path[1:] or path):
            lo = [floor(min(a[0], b[0]) - radius), floor(min(a[1], b[1])) - 1,
                  floor(min(a[2], b[2]) - radius)]
            hi = [ceil(max(a[0], b[0]) + radius) - 1, ceil(max(a[1], b[1]) + PLAYER_HEIGHT) - 1,
                  ceil(max(a[2], b[2]) + radius) - 1]
            box = product(*(range(first, last + 1) for first, last in zip(lo, hi)))
            hits.update(pos for pos in box if pos in positions)
    return frozenset(hits)


def diagnose_access(before, model, start, targets, failed_feet, changes, *,
                    clearance_width=PLAYER_WIDTH, other_routes=None):
    """Test sufficient rollbacks in memory; keep the original failure unchanged."""
    positions = frozenset(pos for pos, (_, patch) in changes.items() if _geometry_changed(patch))
    if not positions:
        return dict(status='no_geometric_writes', probes=0)
    writers = defaultdict(set)
    for pos in positions:
        writers[changes[pos][0]].add(pos)
    routes = [(clearance_width, targets), *sorted((other_routes or {}).items())]
    reference = check_routes(before, start, targets, max_poses=MAX_POSES, clearance_width=clearance_width)
    probes = 1
    paths = [row['path'] for row in reference['targets'] if row['reachable'] and
             tuple(row['feet']) in failed_feet] if reference['route_geometry_supported'] else []
    corridor = _path_writes(paths, positions, clearance_radius(clearance_width))
    ranked = sorted(writers.items(), key=lambda row: (-len(row[1] & corridor), row[0]))
    groups = [corridor, *(frozenset(group) for _, group in ranked), positions]
    attempts = {frozenset(): None}

    def probe(restore):
        nonlocal probes
        if restore in attempts:
            return attempts[restore]
        if probes >= MAX_PROBES:
            return None
        alternate = Volume(model.size)
        alternate.blocks = dict(model.blocks)
        for pos in restore:
            alternate.put(pos, before.get(pos))
        for width, required in routes:
            if probes >= MAX_PROBES:
                return None
            probes += 1
            report = check_routes(alternate, start, required, max_poses=MAX_POSES, clearance_width=width)
            if not report['passed']:
                attempts[restore] = None
                return None
        attempts[restore] = report['geometry_sha256']
        return attempts[restore]

    sufficient, digest = None, None
    for group in groups:
        restored = probe(group)
        if restored:
            sufficient, digest = group, restored
            break
        if probes >= MAX_PROBES:
            break
    if sufficient is None:
        return dict(status='no_verified_recovery', probes=probes, corridor_positions=len(corridor),
                    budget_reached=probes >= MAX_PROBES)

    granularity = 2
    while len(sufficient) > 1 and probes < MAX_PROBES:
        ordered = sorted(sufficient)
        chunk_size = ceil(len(ordered) / granularity)
        reduced = False
        for i in range(0, len(ordered), chunk_size):
            smaller = sufficient - frozenset(ordered[i:i+chunk_size])
            restored = probe(smaller)
            if restored:
                sufficient, digest = smaller, restored
                granularity = max(2, granularity - 1)
                reduced = True
                break
            if probes >= MAX_PROBES:
                break
        if not reduced:
            if granularity >= len(sufficient):
                break
            granularity = min(len(sufficient), 2 * granularity)

    return dict(status='verified_route_recovery', probes=probes, budget_reached=probes >= MAX_PROBES,
                position_count=len(sufficient), geometry_sha256=digest,
                checked_stances=sum(len(required) for _, required in routes),
                positions_truncated=len(sufficient) > MAX_REPORTED_POSITIONS,
                packages=sorted({changes[pos][0] for pos in sufficient}),
                positions=[dict(pos=list(pos), package_id=changes[pos][0],
                                before=changes[pos][1]['before'][0], after=changes[pos][1]['after'][0])
                           for pos in sorted(sufficient)[:MAX_REPORTED_POSITIONS]])


def diagnose_route(before, candidate, context, conflict, changes):
    detail = conflict.conflicts[0]
    name = detail['name'] if conflict.code == 'ROUTE_LEG_FAILED' else 'host'
    report = detail['report'] if conflict.code == 'ROUTE_LEG_FAILED' else detail
    route = context if conflict.code == 'ROUTE_FAILED' else next(row for row in context['route_legs'] if row['name'] == name)

    def verify(model):
        barriers = route.get('validation_only_barriers', []) if conflict.code == 'ROUTE_LEG_FAILED' else []
        if barriers:
            checked = Volume(model.size)
            checked.blocks = dict(model.blocks)
            for box in barriers:
                checked.box(box['lo'], box['hi'], 'stone')
        else:
            checked = model
        return check_routes(checked, route['start'], route['targets'], max_poses=MAX_POSES)

    reference = verify(before)
    failed = {row['name'] for row in report['targets'] if not row['reachable']}
    paths = [row['path'] for row in reference['targets'] if row['reachable'] and row['name'] in failed]
    if not reference['passed']:
        return dict(route=name, status='baseline_not_verified', probes=1)
    writers = defaultdict(set)
    for pos, (owner, change) in changes.items():
        if _geometry_changed(change):
            writers[owner].add(pos)
    positions = frozenset().union(*writers.values())
    corridor = _path_writes(paths, positions, clearance_radius(PLAYER_WIDTH))
    groups = [corridor, *[frozenset(cells) for _, cells in sorted(
        writers.items(), key=lambda row: (-len(row[1] & corridor), len(row[1]), row[0]))], positions]
    attempted = {frozenset()}
    probes = 1
    for restore in groups:
        if restore in attempted:
            continue
        if probes >= MAX_PROBES:
            break
        attempted.add(restore)
        alternate = Volume(candidate.size)
        alternate.blocks = dict(candidate.blocks)
        for pos in restore:
            alternate.put(pos, before.get(pos))
        recovered = verify(alternate)
        probes += 1
        if recovered['passed']:
            return dict(route=name, status='verified_route_recovery', probes=probes,
                        position_count=len(restore), positions_truncated=len(restore) > 32,
                        positions=[dict(pos=list(pos), package_id=changes[pos][0]) for pos in sorted(restore)[:32]])
    return dict(route=name, status='no_verified_recovery', probes=probes, budget_reached=probes >= MAX_PROBES)
