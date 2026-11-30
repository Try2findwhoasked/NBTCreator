"""Combine directional evidence without averaging unrelated camera samples."""


def view_votes(records, scales, desired, opposite):
    measured = {desired, opposite, 'matched'}
    votes, observed = [], set()
    conflict = False
    for scale in scales:
        by_view = {}
        for row in records:
            if not row['usable']:
                continue
            band = next((band for band in row['bands'] if band['scale_blocks'] == scale), None)
            if band and band['status'] in measured:
                by_view[row['view']] = band['status']
        values = set(by_view.values())
        observed.update(values)
        conflict |= {desired, opposite} <= values
        votes.append(dict(scale_blocks=scale, votes=by_view))
    if conflict:
        return 'conflicting_views', votes
    if desired in observed and opposite not in observed:
        return 'prioritized', votes
    return ('no_matching_action' if observed else 'advisory'), votes
