"""Bounded, deterministic preview selection by occupied half-cell geometry."""
from collections import deque
from functools import lru_cache
from itertools import combinations
from math import prod


def interleave(branches):
    pending = deque(branches)
    while pending:
        branch = pending.popleft()
        result = next(branch, None)
        if result is not None:
            pending.append(branch)
            yield result


def _volume(box):
    return prod(box[i+3]-box[i] for i in range(3))


def _intersection(first, second):
    return prod(max(0, min(first[i+3], second[i+3])-max(first[i], second[i])) for i in range(3))


def _occupancy_distance(first, second):
    if isinstance(first, dict):
        # Typed glazing stores disjoint collision boxes inside each voxel.
        shared = sum(_intersection(a, b) for pos in first.keys() & second.keys()
                     for a in first[pos] for b in second[pos])
        occupied = sum(_volume(box) for shape in (first, second) for boxes in shape.values() for box in boxes)
    else:
        shared = len(first & second)
        occupied = len(first) + len(second)
    union = occupied-shared
    return 1 - shared / union if union else 0.0


def shape_distance(a, b, groups):
    group_distances = []
    for names in groups:
        total = 0.0
        for name in names:
            total += _occupancy_distance(a[name], b[name])
        group_distances.append(total / len(names))
    return sum(group_distances) / len(groups)


def diverse_cohort(candidates, shapes, groups, count):
    """Retain the top candidate, then cover design profiles and separate shapes."""
    @lru_cache(maxsize=None)
    def distance(left, right):
        return shape_distance(shapes[left], shapes[right], groups)

    selected = [0] if candidates else []
    remaining = list(range(1, len(candidates)))
    profiles = [{(rule, name) for rule, names in row.get('composition_profiles', {}).items() for name in names}
                for row in candidates]
    covered = set(profiles[0]) if selected else set()

    def rank(index):
        return len(profiles[index] - covered), min(distance(index, other) for other in selected)

    while remaining and len(selected) < count:
        chosen = max(remaining, key=rank)
        selected.append(chosen)
        covered.update(profiles[chosen])
        remaining.remove(chosen)
    pairs = [distance(left, right) for left, right in combinations(selected, 2)]
    report = dict(strategy='diverse', examined_legal_candidates=len(candidates),
                  minimum_shape_distance=round(min(pairs), 6) if pairs else None)
    if covered:
        coverage = {}
        for rule, name in sorted(covered):
            coverage.setdefault(rule, []).append(name)
        report['profile_coverage'] = coverage
    return [candidates[index] for index in selected], report
