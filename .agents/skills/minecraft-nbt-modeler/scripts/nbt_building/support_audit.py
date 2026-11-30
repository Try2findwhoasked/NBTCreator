"""Locate existing fine details that lack a verified path to an actual footing."""
from math import ceil, floor, isfinite
from heapq import nsmallest

from nbt_building.detail_bearing import _face_contacts, _fine, _geometry
from nbt_building.fixture_support import scan_fixtures
from nbt_collision import EPS, RADIUS, TALL_OBSTACLES, collision_cells


def _entrance_footing(model, start):
    if not isinstance(start,(list,tuple)) or len(start)!=3 or not all(
            type(n) in (int,float) and isfinite(n) for n in start):
        return set()
    x,y,z = start
    if any(not 0 <= coordinate < extent for coordinate,extent in zip(start,model.size)):
        return set()
    top = round(2*y)
    if top < 1 or abs(2*y-top)>EPS:
        return set()
    half_y = top-1
    anchors = set()
    for sx in range(floor(2*(x-RADIUS)+EPS),ceil(2*(x+RADIUS)-EPS)):
        for sz in range(floor(2*(z-RADIUS)+EPS),ceil(2*(z+RADIUS)-EPS)):
            p = sx//2,half_y//2,sz//2
            if model.in_bounds(p):
                cells,reason = collision_cells(model.get(p))
                if reason is None and (sx%2,half_y%2,sz%2) in cells:
                    anchors.add(p)
    return anchors


def _boxed_footing(model, boxes):
    from nbt_composition.working_model import point

    if not isinstance(boxes,list) or not 1 <= len(boxes) <= 32:
        raise ValueError('Support audit requires one to 32 explicit footing boxes')
    limits = []
    for box in boxes:
        if not isinstance(box,dict) or set(box)!= {'lo','hi'}:
            raise ValueError('A footing box requires lo and hi')
        lo,hi = point(box['lo']),point(box['hi'])
        if not (model.in_bounds(lo) and model.in_bounds(hi)) or any(a>b for a,b in zip(lo,hi)):
            raise ValueError('Support audit footing boxes must be in bounds')
        limits.append((lo,hi))
    groups = [set() for _ in limits]
    for p,value in model.blocks.items():
        if any(_geometry(value) or ()):
            for index,(lo,hi) in enumerate(limits):
                if all(a<=coordinate<=b for a,coordinate,b in zip(lo,p,hi)):
                    groups[index].add(p)
    if any(not group for group in groups):
        raise ValueError('Each footing box must contain a block with exact geometry')
    return set.union(*groups)


def _component(model, seeds, covered, *, watch_unknown=False, visible=None, min_half_faces=1):
    seen, boundary = set(seeds), set()
    pending = list(seeds)
    while pending:
        p = pending.pop()
        for q,area in _face_contacts(model,p):
            if visible is not None and not visible(q):
                continue
            if area is not None and area>=min_half_faces and q not in seen and q not in covered:
                seen.add(q)
                pending.append(q)
            elif watch_unknown and area is None and model.get(q) not in ('minecraft:water','minecraft:lava'):
                boundary.add(q)
        if watch_unknown:
            x,y,z = p
            below = x,y-1,z
            name = model.get(below).partition('[')[0].removeprefix('minecraft:')
            if name in TALL_OBSTACLES:
                boundary.add(below)
    return seen,boundary


def footing(model, start, anchors):
    return _boxed_footing(model,anchors) if anchors is not None else _entrance_footing(model,start)


def scan_support(model, *, start=None, anchors=None, limit=32):
    if type(limit) is not int or not 1<=limit<=100:
        raise ValueError('Support audit limit must be 1 to 100')
    roots = footing(model,start,anchors)
    basis = 'explicit_footing_boxes' if anchors is not None else 'declared_entrance_footing'
    fine = {p for p,value in model.blocks.items() if _fine(value) and any(_geometry(value) or ())}
    report = dict(basis=basis,anchor_blocks=len(roots),anchor_sample=[list(p) for p in sorted(roots)[:16]],
                  fine_blocks=len(fine),findings=[])
    if not roots:
        return dict(report,status='footing_not_bound')

    attached,_ = _component(model,roots,set())
    remaining = fine-attached
    counts = dict(attached=len(fine & attached),disconnected=0,unverified=0)
    # Report every disconnected component once, even when it includes solid
    # spacers or several bands of fine pieces.
    components = 0
    def collect():
        nonlocal components
        while remaining:
            seed = remaining.pop()
            group,unknown = _component(model,{seed},attached,watch_unknown=True)
            members = (remaining & group) | {seed}
            remaining.difference_update(members)
            status = 'unverified' if unknown else 'disconnected'
            counts[status] += len(members)
            components += 1
            yield dict(status=status,fine_count=len(members),component_blocks=len(group),
                       bounds=[list(map(min,zip(*group))),list(map(max,zip(*group)))],
                       positions=[dict(pos=list(p),state=model.get(p)) for p in nsmallest(16,members)],
                       unknown_neighbours=[list(p) for p in nsmallest(16,unknown)])
    findings = nsmallest(limit,collect(),key=lambda row: (row['status']!='disconnected',-row['fine_count'],row['bounds']))
    fixtures = scan_fixtures(model, attached, limit)
    status = 'review_required' if components or fixtures['status'] == 'review_required' else 'passed'
    return dict(report,status=status,counts=counts,fixtures=fixtures,
                component_count=components,truncated=components>limit,findings=findings)
