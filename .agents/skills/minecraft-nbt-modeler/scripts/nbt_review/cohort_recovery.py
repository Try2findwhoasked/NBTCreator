"""Choose supplemental views without combining errors from different captures."""

from itertools import combinations


INCOMPLETE = 'incomplete_common_evidence'


def band_key(row):
    return row['metric'],tuple(row['band'])


def select_recovery(rows):
    """Prefer verified retention and sampling even when measured quality regresses."""
    ready = [row for row in rows if row['criteria'] and all(
        criterion['status']!=INCOMPLETE for criterion in row['criteria'])]
    return max(ready,key=lambda row:(min(item['retained_support'] for item in row['criteria']),
                                     min(item['shared_samples'] for item in row['criteria'])),default=None)


def covering_views(strengths,limit):
    """Maximize distinct covered criteria, then minimize the number of views."""
    available = [index for index,row in enumerate(strengths) if row]

    def rank(indices):
        coverage = {}
        for index in indices:
            for key,value in strengths[index].items():
                coverage[key] = max(coverage.get(key,0),value)
        return len(coverage),-len(indices),tuple(sorted(coverage.values()))

    subsets = (group for size in range(1,min(len(available),limit)+1)
               for group in combinations(available,size))
    return max(subsets,key=rank,default=())


def joint_recovery(original,attempts):
    """Summarize each band against one capture shared by all its candidates."""
    pending = {band_key(group[0]):{row['candidate'] for row in group}
               for group in original if any(row['status']==INCOMPLETE for row in group)}
    per_view = []
    strengths = []
    for attempt in attempts:
        groups = {}
        for row in attempt['criteria']:
            key = band_key(row)
            if key in pending:
                groups.setdefault(key,[]).append(row)
        per_view.append(groups)
        strengths.append({key:min(row['retained_support'] for row in group) for key,group in groups.items()
                          if len(group)==len(pending[key]) and {row['candidate'] for row in group}==pending[key]
                          and all(row['status']!=INCOMPLETE for row in group)})
    selected = covering_views(strengths,len(attempts))
    criteria = []
    for band in original:
        key = band_key(band[0])
        entry = {field:band[0][field] for field in ('metric','band')}
        if key not in pending:
            criteria.append(dict(entry,status='original_measured',view=band[0]['view'],evidence=band))
            continue
        recovered = select_recovery([dict(view=attempts[i]['view'],criteria=per_view[i].get(key,[]))
                                     for i in selected if key in strengths[i]])
        criteria.append(dict(entry,status='recovered' if recovered else 'unresolved',
                             view=recovered['view'] if recovered else None,
                             evidence=recovered['criteria'] if recovered else []))
    return [attempts[i]['view'] for i in selected],criteria
