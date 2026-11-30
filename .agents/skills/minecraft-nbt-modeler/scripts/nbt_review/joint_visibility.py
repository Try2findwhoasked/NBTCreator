"""Combine verified per-view change coverage without counting duplicate samples."""
from collections import defaultdict
from heapq import nsmallest
from itertools import combinations


METHOD = 'union-of-checked-change-pixels-v1'
KINDS = ('added','removed')


def _tags(coverage):
    return {(kind,point) for kind in KINDS for point in coverage[kind]}


def _minimal_views(observed, combined):
    if not combined:
        return []
    # The monitoring protocol admits at most four views. Try whole subsets
    # so a wide but redundant view cannot force an extra image.
    for size in range(1, len(observed) + 1):
        for names in combinations(sorted(observed), size):
            if set().union(*(observed[name] for name in names)) != combined:
                continue
            remaining = set(names)
            seen = set()
            selected = []
            while remaining:
                name = min(remaining, key=lambda key: (-len(observed[key]-seen),key))
                new = observed[name]-seen
                selected.append(dict(view=name, added=sum(kind=='added' for kind,_ in new),
                                     removed=sum(kind=='removed' for kind,_ in new)))
                remaining.remove(name)
                seen.update(new)
            return selected
    raise AssertionError('Every observed position must come from a view')


def _unseen(points, seen, channel):
    sample = nsmallest(8,(point for point in points if point not in seen))
    if channel=='half':
        return [dict(position=list(pos),half=list(cell)) for pos,cell in sample]
    if channel in ('fixture','wall_outline'):
        return [dict(position=list(pos),box=list(box)) for pos,box in sample]
    return [list(point) for point in sample]


class JointVisibility:
    def __init__(self):
        self.groups = defaultdict(dict)

    def add(self, report, target, region, channel, measurements, exact):
        reference = report['reference_input']
        candidate = report['candidate_input']
        scope = ('target' if target else 'baseline',report.get('geometry_surface','atlas'),
                 reference['source_sha256'],reference['geometry_sha256'],
                 candidate['source_sha256'],candidate['geometry_sha256'])
        totals = {kind:measurements[kind]['total'] for kind in KINDS}
        if not any(totals.values()):
            return
        group = self.groups[region['id'],channel,scope]
        if not group:
            group.update(total=totals,changed={kind:exact[kind][0] for kind in KINDS},
                         unverified=measurements.get('unverified_positions',0),views={})
        if totals != group['total'] or measurements.get('unverified_positions',0) != group['unverified']:
            raise ValueError('联合入镜证据的变化范围不一致')
        group['views'][report['view']] = {kind:exact[kind][1] for kind in KINDS}

    def summarize(self):
        regions = []
        for (region,channel,scope),group in sorted(self.groups.items()):
            views = group.get('views',{})
            if len(views)<2:
                continue
            combined = {kind:set().union(*(seen[kind] for seen in views.values())) for kind in KINDS}
            coverage = {kind:dict(total=group['total'][kind],visible=len(combined[kind]),
                                  unseen_examples=_unseen(group['changed'][kind],combined[kind],channel))
                        for kind in KINDS}
            observed = {name:_tags(seen) for name,seen in views.items()}
            preferred = _minimal_views(observed,_tags(combined))
            individual = [dict(view=name, **{kind:len(seen[kind]) for kind in KINDS})
                          for name,seen in sorted(views.items())]
            reference_kind, surface, reference_sha, _, candidate_sha, _ = scope
            regions.append(dict(id=region,channel=channel,reference_kind=reference_kind,surface=surface,
                                reference_source_sha256=reference_sha,candidate_source_sha256=candidate_sha,
                                **coverage,unverified_positions=group['unverified'],views=individual,
                                preferred_views=preferred))
        return dict(method=METHOD,regions=regions)
