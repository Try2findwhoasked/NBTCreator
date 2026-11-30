"""Bind same-position fixture occupancy changes to observed first surfaces."""
from collections import defaultdict
from heapq import nsmallest

import numpy as np

from nbt_building.detail_occupancy import above, box_difference, half_cell_volume, world_cell_difference, world_cell_states
from nbt_building.fixture_support import fixture_kind
from nbt_collision import TALL_OBSTACLES, fixture_outline_boxes, is_stone_wall
from nbt_model import AIR


LEGACY_METHOD = 'same-block-fixture-occupancy-and-first-surface-v1'
METHOD = 'same-block-fixture-occupancy-and-first-surface-v2'
VOLUME_METHOD = 'same-block-fixture-box-volume-v1'
WALL_OUTLINE_METHOD = 'same-block-wall-outline-and-first-surface-v1'


def fixture_volume(exact,unverified):
    return dict(**{name+'_half_cells':sum(half_cell_volume(box) for _,box in exact[name][0])
                   for name in ('added','removed')},unverified_positions=unverified)


def _tall_fixture(value):
    name = value.partition('[')[0].removeprefix('minecraft:')
    return name.endswith(('_fence','_wall')) and name in TALL_OBSTACLES


def wall_outline_changes(reference,candidate):
    """Measure outline differences even when collision is unchanged."""
    result = dict(added={},removed={},unverified=set())
    for pos in reference.keys() & candidate.keys():
        prior,current = reference[pos],candidate[pos]
        if prior==current or not (is_stone_wall(prior) and is_stone_wall(current)):
            continue
        shapes = fixture_outline_boxes(prior),fixture_outline_boxes(current)
        if not all(shapes):
            result['unverified'].add(pos)
            continue
        if shapes[0]==shapes[1]:
            continue
        for direction,boxes in zip(('added','removed'),box_difference(*shapes),strict=True):
            if boxes:
                result[direction][pos] = boxes,{pos}
    return result


def fixture_changes(reference, candidate):
    """Locate disjoint signed box differences contributed by changed fixture owners."""
    owners = defaultdict(set)
    for pos in reference.keys() & candidate.keys():
        old,new = reference[pos],candidate[pos]
        if old==new:
            continue
        tall = _tall_fixture(old) or _tall_fixture(new)
        if tall or fixture_kind(old) or fixture_kind(new):
            owners[pos].add(pos)
        if tall:
            owners[above(pos)].add(pos)

    def before(pos):
        return reference.get(pos,AIR)

    def after(pos):
        return candidate.get(pos,AIR)

    result = dict(added={},removed={},unverified=set())
    for pos,sources in owners.items():
        delta = world_cell_difference(world_cell_states(before,pos),world_cell_states(after,pos),
                                      own=pos in sources,lower=any(owner!=pos for owner in sources))
        if delta is None:
            result['unverified'].add(pos)
            continue
        for name,boxes in zip(('added','removed'),delta,strict=True):
            if boxes:
                result[name][pos] = boxes,sources
    return result


def _visible_boxes(frame, valid, crop, changes, view, axes, scale, *, method):
    x0,y0,x1,y1 = crop
    area = np.s_[y0:y1,x0:x1]
    y,x = np.where(frame.visible[area] & valid[area])
    y,x = y+y0,x+x0
    sx,sy,_ = frame.size
    strides = np.array([1,sx,sx*sy])
    source_ids = {pos @ strides for _,sources in changes.values() for pos in sources}
    fences = ({pos @ strides for _,sources in changes.values() for pos in sources
               if fixture_kind(frame.block_states.get(pos,AIR))=='fence'} if method==METHOD else set())
    owner_keys = frame.blocks[y,x] @ strides
    eligible = np.isin(owner_keys,list(source_ids))
    y,x,owner_keys = y[eligible],x[eligible],owner_keys[eligible]
    normals = frame.normal[y,x]
    normal_axes = np.abs(normals) > .98
    aligned = (normal_axes.sum(axis=1)==1) & np.all(np.abs(np.abs(normals)-normal_axes)<.01,axis=1)
    y,x,owner_keys = y[aligned],x[aligned],owner_keys[aligned]
    normals,normal_axes = np.rint(normals[aligned]),normal_axes[aligned]
    forward,right,down = axes
    hits = (view['camera']['eye'] + frame.depth[y,x,None]*forward
            + ((x[:,None]+.5-view['width']/2)/scale)*right
            + ((y[:,None]+.5-view['height']/2)/scale)*down)
    depth = view['detail_buffers']
    epsilon = 3*(depth['far']-depth['near'])/16777215 + 1e-6
    # Move just inside the first surface so faces on cell boundaries are
    # assigned to the occupied cell, including the modeled layer above a fence.
    cells = np.floor(hits-2*epsilon*normals).astype(np.int32)
    keys = cells @ strides
    order = np.argsort(keys)
    keys = keys[order]
    seen = set()
    for pos,(boxes,sources) in changes.items():
        indices = order[slice(*np.searchsorted(keys,[pos@strides,pos@strides+1]))]
        indices = indices[np.all(cells[indices]==pos,axis=1)
                          & np.isin(owner_keys[indices],[source@strides for source in sources])]
        if not len(indices):
            continue
        points = hits[indices]-pos
        facing = normals[indices]
        axes_of_hit = normal_axes[indices]
        fence_hits = np.isin(owner_keys[indices],list(fences)) if fences else False
        for box in boxes:
            lower,upper = box[:3],box[3:]
            face = np.where(facing>0,upper,lower)
            near = np.abs(points-face)<=epsilon
            within = (points>np.add(lower,epsilon)) & (points<np.subtract(upper,epsilon))
            on_face = np.all(np.where(axes_of_hit,near,within),axis=1)
            # A rendered fence rail is narrower and shorter than its player's
            # collision prism. Its own first surface inside a signed change
            # proves that the changed part is visible.
            if np.any(on_face | (fence_hits & np.all(within,axis=1))):
                seen.add((pos,box))
    return seen


def measure_fixture(region, reference, candidate, valid, changes, view, axes, scale, *, exact=None, method=METHOD):
    lo,hi = region['bounds']

    def inside(pos):
        return all(low<=value<=high for low,value,high in zip(lo,pos,hi,strict=True))

    groups = {}
    for name,frame in (('added',candidate),('removed',reference)):
        relevant = {pos:pair for pos,pair in changes[name].items() if inside(pos)}
        boxes = {(pos,box) for pos,(parts,_) in relevant.items() for box in parts}
        seen = _visible_boxes(frame,valid,region['crop'],relevant,view,axes,scale,method=method) if boxes else set()
        if exact is not None:
            exact[name] = boxes,seen
        groups[name] = dict(total=len(boxes),visible=len(seen),
                            unseen_examples=[dict(position=list(pos),box=list(box))
                                             for pos,box in nsmallest(8,boxes-seen)])
    unknown = {pos for pos in changes['unverified'] if inside(pos)}
    total = sum(group['total'] for group in groups.values())
    seen = sum(group['visible'] for group in groups.values())
    if total:
        status = 'visible' if seen==total and not unknown else 'partial' if seen else 'unseen'
    else:
        status = 'unverified' if unknown else 'unchanged'
    return dict(status=status, **groups, unverified_positions=len(unknown),
                unverified_examples=[list(pos) for pos in nsmallest(8,unknown)])
