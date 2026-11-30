"""Measure the widest exact half-cell contact path to declared grounded hosts."""
from collections import defaultdict, deque
from functools import lru_cache
from math import prod

from nbt_building.detail_bearing import FULL, _face_contacts, _fine, _geometry
from nbt_building.support_audit import _component, footing
from nbt_composition.working_model import point
from nbt_registry import effective


def _points(rows,lo,hi):
    if not isinstance(rows,list) or not 1<=len(rows)<=16:
        raise ValueError('Support contact requires one to sixteen distinct coordinates per role')
    points = [point(row) for row in rows]
    if len(set(points))!=len(points) or any(
            any(not a<=n<=b for a,n,b in zip(lo,p,hi,strict=True)) for p in points):
        raise ValueError('Support contact coordinates must be distinct and within its bounds')
    return tuple(sorted(points))


def compile_support_contact(spec,size):
    required = {'bounds','targets','anchors','min_half_faces'}
    if not isinstance(spec,dict) or not required<=spec.keys()<=required|{'min_after_single_loss','max_face_steps'}:
        raise ValueError('Support contact requires bounds, targets, anchors and min_half_faces')
    bound = spec['bounds']
    if not isinstance(bound,dict) or set(bound)!={'lo','hi'}:
        raise ValueError('Support contact bounds need lo and hi')
    lo,hi = point(bound['lo']),point(bound['hi'])
    if not all(0<=a<=b<n for a,b,n in zip(lo,hi,size,strict=True)) or prod(
            b-a+1 for a,b in zip(lo,hi,strict=True))>4096:
        raise ValueError('Support contact bounds must fit the model and cover at most 4096 cells')
    minimum = spec['min_half_faces']
    if type(minimum) is not int or not 1<=minimum<=4:
        raise ValueError('Support contact min_half_faces must be an integer from 1 to 4')
    targets,anchors = (_points(spec[key],lo,hi) for key in ('targets','anchors'))
    if set(targets)&set(anchors):
        raise ValueError('A support contact target cannot anchor itself')
    effect = dict(bounds=(lo,hi),targets=targets,anchors=anchors,min_half_faces=minimum)
    if 'max_face_steps' in spec:
        cap = spec['max_face_steps']
        if type(cap) is not int or not 1<=cap<=4095:
            raise ValueError('Support contact max_face_steps must be from 1 to 4095')
        effect['max_face_steps'] = cap
    if 'min_after_single_loss' in spec:
        survivors = spec['min_after_single_loss']
        if type(survivors) is not int or not 1<=survivors<=len(targets):
            raise ValueError('Support contact min_after_single_loss must fit the number of targets')
        effect['min_after_single_loss'] = survivors
    return effect


@lru_cache(maxsize=4096)
def dry_contact_geometry(value):
    return any(_geometry(value) or ()) and effective(value)[1].get('waterlogged')!='true'


def support_body(model,roots,minimum=1):
    """Follow the verified footing through full cells without trusting slender relays."""
    roots = {p for p in roots if dry_contact_geometry(model.get(p))}
    body,_ = _component(model,roots,set(),min_half_faces=minimum,
                        visible=lambda p:_geometry(model.get(p))==FULL and dry_contact_geometry(model.get(p)))
    return body


def support_anchor_issue(before,after,effect,old_ground,new_ground):
    unavailable = [list(p) for p in effect['anchors'] if (p not in old_ground or p not in new_ground
                   or not dry_contact_geometry(after.get(p)) or effective(before.get(p))!=effective(after.get(p)))]
    return dict(code='SUPPORT_CONTACT_ANCHOR_UNVERIFIED',positions=unavailable) if unavailable else None


def _contact_bfs(anchors,neighbours,width,*,targets=None,limit=None):
    distances = dict.fromkeys(sorted(anchors),0)
    queue = deque(distances)
    previous = {}
    pending = None if targets is None else targets-distances.keys()
    while queue and (pending is None or pending):
        pos = queue.popleft()
        steps = distances[pos]
        if limit is not None and steps>=limit:
            continue
        for next_pos,area in neighbours(pos):
            if area>=width and next_pos not in distances:
                distances[next_pos] = steps+1
                previous[next_pos] = (pos,area)
                queue.append(next_pos)
                if pending is not None:
                    pending.discard(next_pos)
    return distances,previous


def contact_distances(model,anchors,visible,width,limit):
    """Return positions reachable in at most the given number of exact interfaces."""
    def neighbours(p):
        return ((q,area) for q,area in _face_contacts(model,p) if area is not None
                and visible(q) and dry_contact_geometry(model.get(q)))

    distances,_ = _contact_bfs(anchors,neighbours,width,limit=limit)
    return distances


def measure_contact_paths(model,anchors,targets,visible,*,required_width=None):
    """Use distinct shortest walks for each attainable width."""
    targets = tuple(targets)
    remaining,results,unknown = set(targets),{},False

    @lru_cache(maxsize=None)
    def neighbours(p):
        nonlocal unknown
        known = []
        for q,area in _face_contacts(model,p):
            if visible(q):
                if area is None or not dry_contact_geometry(model.get(q)):
                    unknown = True
                else:
                    known.append((q,area))
        return tuple(known)

    qualified = {}
    # A later narrow joint can equalize the widths of two different prefixes.
    # Each level must keep its own shortest prefix to report the right length.
    for width in range(4,0,-1):
        if not remaining and width!=required_width:
            continue
        observed = set(targets) if width==required_width else remaining
        distances,previous = _contact_bfs(anchors,neighbours,width,targets=observed)
        if width==required_width:
            qualified = distances
        for target in sorted(remaining & distances.keys()):
            pos,weakest = target,None
            while pos in previous:
                parent,area = previous[pos]
                if weakest is None and area==width:
                    weakest = [list(pos),list(parent)]
                pos = parent
            results[target] = dict(target=list(target),anchor=list(pos),face_steps=distances[target],
                                   minimum_half_faces=width,weakest_contact=weakest)
        remaining.difference_update(distances)
    rows = [results.get(p,dict(target=list(p),minimum_half_faces=0)) for p in targets]
    if required_width is not None:
        for p,row in zip(targets,rows,strict=True):
            row['shortest_qualified_face_steps'] = qualified.get(p)
    return rows,unknown,bool(remaining)


def measure_bridge_distribution(model,anchors,targets,edits,visible,minimum):
    """Measure shortest qualifying face paths from the unchanged grounded body."""
    targets = set(targets)
    # A new path out of the frozen body has to cross an edited cell first.
    roots = {p:(p,min(hosts)) for p in sorted(edits) if visible(p) and (hosts:=[
        q for q,area in _face_contacts(model,p) if q in anchors and area is not None and area>=minimum])}
    distances = dict.fromkeys(roots,1)
    queue = deque(roots)
    remaining = targets-distances.keys()
    while queue and remaining:
        pos = queue.popleft()
        for q,area in _face_contacts(model,pos):
            if (area is not None and area>=minimum and q not in anchors and q not in distances and visible(q)):
                distances[q] = distances[pos]+1
                roots[q] = roots[pos]
                remaining.discard(q)
                queue.append(q)
    restored = {p:distances[p] for p in targets-remaining}
    farthest = max(restored.values(),default=0)
    assignments = {}
    for p in restored:
        key = roots[p]
        assignments[key] = assignments.get(key,0)+1
    supports = [dict(connector=list(p),anchor=list(q),fine_blocks=count) for (p,q),count in sorted(assignments.items())]
    return dict(required_half_faces=minimum,fine_blocks=len(restored),farthest_face_steps=farthest,
                total_face_steps=sum(restored.values()),support_points=supports,
                farthest_positions=[list(p) for p in sorted(restored) if restored[p]==farthest][:8]),set(restored)


def _bridge_graph(model,body,targets,visible,minimum):
    # Collapse the frozen body to one vertex. Older supports outside that
    # body are still ordinary vertices, including those already grounded.
    graph = defaultdict(set,{None:set()})
    seen = {p for p in targets if visible(p)}
    pending = list(seen)
    while pending:
        pos = pending.pop()
        for q,area in _face_contacts(model,pos):
            if area is None or area<minimum or not visible(q):
                continue
            neighbour = None if q in body else q
            graph[pos].add(neighbour)
            graph[neighbour].add(pos)
            if neighbour is not None and q not in seen:
                seen.add(q)
                pending.append(q)
    return graph


def _single_support_cuts(graph,targets):
    """Count targets separated from the body by each articulation vertex."""
    order,lowest,weights = {None:0},{None:0},{None:0}
    losses = defaultdict(int)
    stack = [(None,iter(graph[None]))]
    while stack:
        node,neighbours = stack[-1]
        parent = stack[-2][0] if len(stack)>1 else None
        for q in neighbours:
            if q==parent:
                continue
            if q in order:
                lowest[node] = min(lowest[node],order[q])
                continue
            order[q] = lowest[q] = len(order)
            weights[q] = int(q in targets)
            stack.append((q,iter(graph[q])))
            break
        else:
            stack.pop()
            if stack:
                weights[parent] += weights[node]
                if lowest[node]>=order[parent]:
                    losses[parent] += weights[node]
                lowest[parent] = min(lowest[parent],lowest[node])
    return weights[None],losses


def measure_support_failure(model,body,targets,visible,minimum):
    """Verify post-failure contact to the body with one support block omitted."""
    targets = set(targets)
    supported = {p for p in targets & body if visible(p)}
    branches = targets-supported
    graph = _bridge_graph(model,body,branches,visible,minimum)
    connected,losses = _single_support_cuts(graph,branches)
    failures = sorted(((-loss,p) for p,loss in losses.items() if p is not None and p not in targets and loss))
    worst = -failures[0][0] if failures else 0
    verified = len(supported)+connected
    return dict(status='verified' if verified==len(targets) else 'incomplete_body_evidence',
                verified_fine_blocks=verified,unverified_fine_blocks=len(targets)-verified,
                worst_detached_fine_blocks=worst,guaranteed_supported_fine_blocks=verified-worst,
                critical_supports=[dict(position=list(p),detached_fine_blocks=-loss) for loss,p in failures[:8]])


def measure_support_contact(after,effect):
    """Replay scoped face widths after the caller has verified the anchors."""
    targets,anchors = effect['targets'],effect['anchors']
    unavailable = [list(p) for p in targets if not _fine(after.get(p)) or not dry_contact_geometry(after.get(p))]
    if unavailable:
        return None,dict(code='SUPPORT_CONTACT_TARGET_UNVERIFIED',positions=unavailable)

    lo,hi = effect['bounds']

    def visible(p):
        return all(a<=n<=b for a,n,b in zip(lo,p,hi,strict=True))

    minimum = effect['min_half_faces']
    cap = effect.get('max_face_steps')
    measures,unknown,remaining = measure_contact_paths(after,anchors,targets,visible,
        required_width=minimum if cap is not None else None)
    proof = dict(required_half_faces=minimum,measurements=measures)
    if cap is not None:
        proof['maximum_face_steps'] = cap
    if all(row['minimum_half_faces']>=minimum for row in measures):
        if cap is not None:
            overlong = [row['target'] for row in measures if row['shortest_qualified_face_steps']>cap]
            if overlong:
                return None,dict(code='SUPPORT_CONTACT_TOO_LONG',overlong_targets=overlong,**proof)
        if 'min_after_single_loss' in effect:
            failure = measure_support_failure(after,set(anchors),targets,
                lambda p:visible(p) and dry_contact_geometry(after.get(p)),minimum)
            proof.update(required_after_single_loss=effect['min_after_single_loss'],single_support_failure=failure)
            if failure['guaranteed_supported_fine_blocks']<effect['min_after_single_loss']:
                return None,dict(code='SUPPORT_CONTACT_SINGLE_LOSS',**proof)
        return proof,None
    code = ('SUPPORT_CONTACT_UNVERIFIED' if unknown else 'SUPPORT_CONTACT_DISCONNECTED' if remaining
            else 'SUPPORT_CONTACT_TOO_NARROW')
    return None,dict(code=code,**proof)


def verify_support_contact(before,after,effect,start):
    old_roots,new_roots = (footing(model,start,None) for model in (before,after))
    if not old_roots or not new_roots:
        return None,dict(code='SUPPORT_CONTACT_FOOTING_UNVERIFIED')
    if 'min_after_single_loss' in effect:
        minimum = effect['min_half_faces']
        old_ground,new_ground = (support_body(model,roots,minimum)
                                 for model,roots in ((before,old_roots),(after,new_roots)))
    else:
        old_ground,_ = _component(before,old_roots,set())
        new_ground,_ = _component(after,new_roots,set())
    issue = support_anchor_issue(before,after,effect,old_ground,new_ground)
    return (None,issue) if issue else measure_support_contact(after,effect)
