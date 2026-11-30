"""Qualify and rank joint material trials without mixing color and texture units."""

from nbt_review.material_review import pareto_frontier


def _axes(profile):
    if not profile:
        return []
    return [dict(metric='color',error=profile['color_error'],block_errors=profile['block_errors']),
            *(dict(row,metric='texture') for row in profile['texture'])]


def required_material_edits(candidate,edited,view,primary):
    if candidate.get('layout',{}).get('views'):
        return {tuple(row['position']) for row in candidate['visual_observations'] if row['view']==view}
    return edited if primary else set()


def qualify_joint_trials(candidates,measurement,*,primary,view=None):
    profiles = {row['id']:row for row in measurement['profiles']}
    original = _axes(profiles.get('before'))
    result = []
    for key,candidate in candidates.items():
        edited = {tuple(row['pos']) for row in candidate['repair_patches']}
        required = required_material_edits(candidate,edited,view,primary)
        proposed = _axes(profiles.get(key))
        missing = set(required) if not original else set()
        improved,metrics = set(),[]
        for before,after in zip(original,proposed or [{}]*len(original),strict=True):
            old = {tuple(row['position']):row['error'] for row in before['block_errors']}
            new = {tuple(row['position']):row['error'] for row in after.get('block_errors',())}
            tested = required | (edited&old.keys())
            missing.update((tested-old.keys()) | (tested-new.keys()))
            improved.update(pos for pos in tested&old.keys()&new.keys() if new[pos]<old[pos])
            losses = sorted(pos for pos in old.keys()&new.keys() if new[pos]>old[pos])
            metric = {name:before[name] for name in ('metric','band') if name in before}
            metrics.append(dict(metric,before_error=before['error'],after_error=after.get('error'),
                                regressed_blocks=len(losses),regressed_positions=[list(p) for p in losses[:16]]))
        unimproved = (required-missing-improved) if proposed else set()
        regression = any(row['regressed_blocks'] or (row['after_error'] is not None
                         and row['after_error']>row['before_error']) for row in metrics)
        improvement = any(row['after_error'] is not None and row['after_error']<row['before_error'] for row in metrics)
        status = ('incomplete_common_evidence' if not original or not proposed or missing else
                  'regressed' if regression else 'unimproved_edits' if unimproved else
                  'improved' if improvement else 'unchanged')
        result.append(dict(id=key,status=status,metrics=metrics,
                           unsupported_edit_positions=[list(p) for p in sorted(missing)],
                           unimproved_edit_positions=[list(p) for p in sorted(unimproved)],
                           color_scope=measurement.get('color_scope'),texture_scopes=measurement.get('texture_scopes',[])))
    return result


def combine_joint_trials(candidates,by_view):
    """Keep all nondominated candidates that pass every measured view and axis."""
    index = {view:{row['id']:row for row in trials} for view,trials in by_view.items()}
    result,scores = [],{}
    for key,candidate in candidates.items():
        views = {view:{name:value for name,value in trials[key].items() if name!='id'} for view,trials in index.items()}
        statuses = {row['status'] for row in views.values()}
        status = ('regressed' if 'regressed' in statuses else 'incomplete_common_evidence'
                  if 'incomplete_common_evidence' in statuses else 'no_improvement' if 'unimproved_edits' in statuses else
                  'improved' if 'improved' in statuses else 'no_improvement')
        result.append(dict(id=key,status=status,views=views,repair_patches=candidate['repair_patches'],
                           candidate_sha256=candidate['candidate_sha256']))
        if status=='improved':
            scores[key] = tuple(axis['after_error'] for row in views.values() for axis in row['metrics'])
    return result,pareto_frontier(scores)
