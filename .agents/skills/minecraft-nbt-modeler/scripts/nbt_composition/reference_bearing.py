"""Find exact missing connections to a live footing from a bound prior model."""
from collections import deque

from nbt_building.detail_bearing import BearingBaseline, _contacts, _fine, _geometry
from nbt_building.support_audit import _component, footing
from nbt_composition.bearing_repair import _RestoredBlock, propose_bearing_repairs
from nbt_composition.support_replay import replay_support
from nbt_composition.working_model import value_at
from nbt_model import AIR_NAMES


MAX_MISSING_CHAIN = 4


def _live_contacts(current, prior, position):
    return {q for q,exact in _contacts(_RestoredBlock(current,position,prior.get(position)),position) if exact}


def _short_connection(current, prior, first, grounded, restorable):
    paths = deque([(first,)])
    known = {first}
    while paths:
        path = paths.popleft()
        last = path[-1]
        if _live_contacts(current,prior,last) & grounded:
            return path
        if len(path) < MAX_MISSING_CHAIN:
            for q,exact in sorted(_contacts(prior,last)):
                if exact and q not in known and q in restorable:
                    known.add(q)
                    paths.append((*path,q))
    return None


def reference_repairs(working, reference, report, anchors=None):
    current, prior = working.model, reference.model
    if current.size!=prior.size:
        raise ValueError('Support reference must use the same world grid')
    base = dict(reference_sha256=reference.source_sha256,missing_chain_limit=MAX_MISSING_CHAIN)
    disconnected = [row for row in report['findings'] if row['status']=='disconnected']
    if not disconnected:
        return dict(base,status='no_disconnected_findings',candidates=[])
    start = working.context.get('start')
    roots = footing(current,start,anchors)
    shared_roots = roots & footing(prior,start,anchors)
    if not shared_roots:
        return dict(base,status='no_shared_footing',candidates=[])
    grounded,_ = _component(current,roots,set())
    prior_grounded,_ = _component(prior,shared_roots,set())
    restorable = {p for p in prior_grounded if current.get(p) in AIR_NAMES}
    islands, paths, rows, excluded = set(), {}, [], []
    for finding in disconnected:
        seed = tuple(finding['positions'][0]['pos'])
        group,_ = _component(current,{seed},grounded)
        frontier = {q for p in group if p in prior_grounded and _geometry(current.get(p))==_geometry(prior.get(p))
                    for q,exact in _contacts(prior,p) if exact and q in restorable}
        found = []
        for q in sorted(frontier):
            if not _live_contacts(current,prior,q) & group:
                continue
            path = paths.get(q) or _short_connection(current,prior,q,grounded,restorable)
            if path:
                paths[q] = path
                found.append(q)
        if found:
            islands.update(group)
            rows.append(dict(detached_faces=[dict(position=list(p)) for p in found]))
        else:
            excluded.append(finding['bounds'])

    targets = {p for p in islands if _fine(current.get(p))}
    changes = {p:('reference',dict(before=value_at(prior,reference.walls,p)))
               for path in paths.values() for p in path}
    def replay(restored):
        patches = [dict(pos=list(p),before=value_at(current,working.walls,p),after=changes[p][1]['before'])
                   for p in restored]
        return replay_support(working,patches,targets,anchors,'reference',[reference.source_sha256])

    suggestions = propose_bearing_repairs(BearingBaseline(prior),current,changes,dict(findings=rows),replay,
                                           islands=islands,restore_paths=paths)
    return dict(base,unresolved_bounds=excluded,considered_components=len(rows),**suggestions)


def reference_fixture_repairs(working, reference, report, anchors=None):
    from nbt_building.fixture_support import fixture_bearings

    current, prior = working.model, reference.model
    details = report.get('fixtures', {}).get('findings', ())
    disconnected = [tuple(row['position']) for row in details if row['status'] == 'disconnected']
    result = dict(reference_sha256=reference.source_sha256, missing_chain_limit=MAX_MISSING_CHAIN,
                  candidates=[], rejected={}, unresolved_positions=[])
    if not disconnected:
        return dict(result, status='no_disconnected_findings')
    start = working.context.get('start')
    shared_roots = footing(current,start,anchors) & footing(prior,start,anchors)
    if not shared_roots:
        return dict(result, status='no_shared_footing')
    prior_grounded, _ = _component(prior,shared_roots,set())
    _, witnesses, _, _, _ = fixture_bearings(prior,prior_grounded)

    groups = {}
    for p in disconnected:
        if p not in witnesses or prior.get(p) != current.get(p):
            result['unresolved_positions'].append(list(p))
            continue
        missing = []
        q = p
        while q in witnesses:
            q, _ = witnesses[q]
            if current.get(q) in AIR_NAMES:
                missing.append(q)
            elif current.get(q) != prior.get(q):
                break
        else:
            if 1 <= len(missing) <= MAX_MISSING_CHAIN:
                groups.setdefault(tuple(sorted(missing)),set()).add(p)
                continue
        result['unresolved_positions'].append(list(p))

    for positions, targets in sorted(groups.items(), key=lambda row: (len(row[0]), row[0])):
        patches = [dict(pos=list(p), before=value_at(current,working.walls,p),
                        after=value_at(prior,reference.walls,p)) for p in positions]
        replay, code = replay_support(working,patches,set(),anchors,'reference_fixture',
                                      [reference.source_sha256],fixture_targets=targets)
        if replay:
            replay['reattached_positions'] = [list(p) for p in sorted(targets)]
            result['candidates'].append(replay)
        else:
            result['rejected'][code] = result['rejected'].get(code,0)+1
            result['unresolved_positions'].extend(list(p) for p in sorted(targets))
    return dict(result,status='verified_candidates' if result['candidates'] else 'no_verified_repair')
