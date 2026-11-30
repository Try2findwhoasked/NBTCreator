"""Find independently replayed alternatives for a rejected bearing cut."""
from collections import defaultdict, deque
from heapq import nsmallest
from itertools import combinations

from nbt_building.detail_bearing import _contacts, _fine, _walk


MAX_REPLAYS = 10
MAX_CANDIDATES = 3
MAX_FRONTIER = 24
MAX_FINE_SCORE_POINTS = 1024


class _RestoredBlock:
    def __init__(self, model, position, value):
        self.model, self.position, self.value = model, position, value

    def get(self, position):
        return self.value if position == self.position else self.model.get(position)


def _distance_map(model, island, cut, prior):
    overlay = _RestoredBlock(model, cut, prior)
    distances = {p: 0 for p, exact in _contacts(overlay, cut) if exact and p in island}
    pending = deque(distances)
    while pending:
        p = pending.popleft()
        for q, exact in _contacts(model, p):
            if exact and q in island and q not in distances:
                distances[q] = distances[p] + 1
                pending.append(q)
    return distances


def _subsets(cuts, targets, distances):
    if (2 ** len(cuts) - 1) * len(targets) <= 160_000:
        for size in range(1, len(cuts) + 1):
            yield from combinations(cuts, size)
        return

    yield from combinations(cuts, 1)
    yield from combinations(cuts, 2)
    # Larger seams get one nested sequence, greedily covering missing
    # components first and then reducing their farthest uncovered tail.
    selected, nearest = [], dict.fromkeys(targets, float('inf'))
    while len(selected) < len(cuts):
        def rank(q):
            trial = [min(nearest[p], distances[q].get(p, float('inf'))) for p in targets]
            finite = [distance for distance in trial if distance != float('inf')]
            return len(trial)-len(finite), max(finite, default=0), sum(finite), q
        cut = min((q for q in cuts if q not in selected), key=rank)
        selected.append(cut)
        for p in targets:
            nearest[p] = min(nearest[p], distances[cut].get(p, float('inf')))
        if len(selected) > 2:
            yield tuple(sorted(selected))


def propose_bearing_repairs(frozen, model, changes, failure, replay, *, islands=None, restore_paths=None):
    """Propose subsets of already authorized writes to omit, without applying them."""
    cuts = sorted({tuple(row['position']) for finding in failure['findings']
                   for row in finding['detached_faces']} & changes.keys())
    if not cuts:
        return dict(status='no_restorable_cut', candidates=[], replays=0)
    if len(cuts) > MAX_FRONTIER:
        return dict(status='frontier_limit', candidates=[], replays=0, cut_count=len(cuts), limit=MAX_FRONTIER)
    if islands is None:
        islands = set()
        for finding in failure['findings']:
            seed = tuple(finding['fine_positions'][0])
            if seed not in islands:
                island, _ = _walk(model, seed, frozen, set())
                if island:
                    islands.update(island)
    targets = sorted(p for p in islands if _fine(model.get(p)))
    if not targets:
        return dict(status='no_restorable_cut', candidates=[], replays=0)
    if len(targets) > MAX_FINE_SCORE_POINTS:
        return dict(status='fine_detail_limit', candidates=[], replays=0,
                    fine_blocks=len(targets), limit=MAX_FINE_SCORE_POINTS)

    distances = {q: _distance_map(model, islands, q, changes[q][1]['before'][0]) for q in cuts}
    spans = [(min(p[i] for p in targets), max(p[i] for p in targets)) for i in range(3)]
    axis = max(range(3), key=lambda i: spans[i][1] - spans[i][0])
    mirror = sum(spans[axis])
    tiers = defaultdict(list)
    infinity = float('inf')
    restore_paths = restore_paths or {cut:(cut,) for cut in cuts}
    seen = set()
    full = None
    cut_set = set(cuts)
    for sites in _subsets(cuts, targets, distances):
        restored = tuple(sorted({p for site in sites for p in restore_paths[site]}))
        if restored in seen:
            continue
        seen.add(restored)
        contacts = cut_set.intersection(restored)
        nearest = [min(distances[q].get(p, infinity) for q in contacts) for p in targets]
        farthest = max(nearest)
        if farthest != infinity:
            projected = sorted(q[axis] for q in contacts)
            imbalance = sum(abs(a + b - mirror) for a, b in zip(projected, reversed(projected)))
            offer = farthest, sum(nearest), imbalance, restored
            tiers[len(restored)].append(offer)
            if contacts==cut_set:
                full = offer

    candidates, rejected = [], defaultdict(int)
    calls, last_score, tested = 0, (infinity, infinity), set()

    def test(farthest, total, restored):
        nonlocal calls
        tested.add(restored)
        calls += 1
        proof, code = replay(restored)
        if code:
            rejected[code] += 1
            return None
        return dict(restores=[dict(position=list(p), owner=changes[p][0], value=changes[p][1]['before'])
                              for p in restored],
                    contact_distribution=dict(farthest_face_steps=farthest,
                                              total_face_steps=total, fine_blocks=len(targets)), **proof)

    for count in sorted(tiers):
        if len(candidates) >= MAX_CANDIDATES or calls >= MAX_REPLAYS - 1:
            break
        for farthest, total, _, restored in nsmallest(3, tiers[count]):
            if (farthest, total) >= last_score or calls >= MAX_REPLAYS - 1:
                break
            if candidate := test(farthest, total, restored):
                candidates.append(candidate)
                last_score = farthest, total
                break
    # Restore the full reported frontier once when shorter candidates all fail.
    # The replay still checks every other edit and every declared requirement.
    if not candidates and full and full[-1] not in tested and calls < MAX_REPLAYS:
        farthest, total, _, restored = full
        if candidate := test(farthest, total, restored):
            candidates.append(candidate)
    return dict(status='candidates_ready' if candidates else 'no_verified_repair', candidates=candidates,
                replays=calls, replay_limit=MAX_REPLAYS, rejected=dict(rejected))
