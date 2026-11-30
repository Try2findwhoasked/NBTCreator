"""Locate visible evidence of half-cell additions or removals at shared block positions."""
from heapq import nsmallest

import numpy as np

from nbt_collision import collision_cells
from nbt_registry import effective


METHOD = 'same-block-half-occupancy-and-first-surface-v1'


def _half_shape(value):
    _, props = effective(value)
    cells, reason = collision_cells(value)
    return None if reason or props.get('waterlogged') == 'true' else set(cells)


def same_block_changes(reference, candidate):
    added, removed, unverified = set(), set(), set()
    for pos in reference.keys() & candidate.keys():
        old, new = reference[pos], candidate[pos]
        if old == new or not any(value.partition('[')[0].endswith(('_slab','_stairs')) for value in (old,new)):
            continue
        before, after = _half_shape(old), _half_shape(new)
        if before is None or after is None:
            unverified.add(pos)
            continue
        added.update((pos,cell) for cell in after-before)
        removed.update((pos,cell) for cell in before-after)
    return dict(added=added,removed=removed,unverified=unverified)


def _visible_cells(frame, valid, crop, positions, view, axes, scale):
    x0,y0,x1,y1 = crop
    area = np.s_[y0:y1,x0:x1]
    y,x = np.where(frame.visible[area] & valid[area])
    y, x = y+y0, x+x0
    sx,sy,_ = frame.size
    strides = np.array([1,sx,sx*sy])
    eligible = np.isin(frame.blocks[y,x] @ strides, np.array(sorted(positions)) @ strides)
    y,x = y[eligible],x[eligible]
    owners = frame.blocks[y,x]
    normals = frame.normal[y,x]
    forward,right,down = axes
    relative = (view['camera']['eye'] + frame.depth[y,x,None]*forward
                + ((x[:,None]+.5-view['width']/2)/scale)*right
                + ((y[:,None]+.5-view['height']/2)/scale)*down - owners)

    # The depth buffer is 24-bit. Allow rounding near a face along its
    # normal, and discard rays whose tangential coordinates straddle a seam.
    depth = view['detail_buffers']
    epsilon = 3*(depth['far']-depth['near'])/16777215 + 1e-6
    near_face = np.abs(normals) > .98
    axis_aligned = (np.sum(near_face,axis=1)==1) & np.all(np.abs(np.abs(normals)-near_face)<.01,axis=1)
    nearest = np.rint(2*relative)
    at_seam = np.abs(relative-nearest/2) <= epsilon
    credible = axis_aligned & np.all(at_seam == near_face,axis=1)
    touched = np.where(near_face,nearest-(normals>0),np.floor(2*relative)).astype(np.int32)
    inside = credible & np.all((touched>=0) & (touched<=1),axis=1)
    return {(tuple(owner),tuple(cell)) for owner,cell in zip(
        owners[inside].tolist(),touched[inside].tolist(),strict=True)}


def measure(region, reference, candidate, valid, changes, view, axes, scale, *, exact=None):
    lo,hi = region['bounds']
    def inside(pos):
        return all(low <= coordinate <= high for low,coordinate,high in zip(lo,pos,hi))
    groups = {}
    for name,frame in (('added',candidate),('removed',reference)):
        cells = {row for row in changes[name] if inside(row[0])}
        unseen = cells
        if cells:
            positions = {pos for pos,_ in cells}
            observed = _visible_cells(frame,valid,region['crop'],positions,view,axes,scale)
            unseen = cells-observed
        if exact is not None:
            exact[name] = (cells,cells-unseen)
        groups[name] = dict(total=len(cells),visible=len(cells)-len(unseen),
                            unseen_examples=[dict(position=list(pos),half=list(cell))
                                             for pos,cell in nsmallest(8,unseen)])
    unknown = {pos for pos in changes['unverified'] if inside(pos)}
    total = sum(group['total'] for group in groups.values())
    seen = sum(group['visible'] for group in groups.values())
    if total:
        status = 'visible' if seen==total else 'partial' if seen else 'unseen'
    else:
        status = 'unverified' if unknown else 'unchanged'
    return dict(status=status, **groups, unverified_positions=len(unknown),
                unverified_examples=[list(pos) for pos in nsmallest(8,unknown)])
