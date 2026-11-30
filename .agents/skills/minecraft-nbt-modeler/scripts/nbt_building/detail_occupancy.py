"""Exact union occupancy for supported block and fixture states."""

from collections import defaultdict
from functools import lru_cache
from itertools import product

from nbt_collision import collision_cells, fixture_clearance_boxes
from nbt_model import AIR, state
from nbt_registry import effective


UNIT_BOX = ((0,0,0,1,1,1),)


def slab_profile_state(actual, expected):
    """Restore a slab layer without repainting a compatible dry slab."""
    current,props = effective(actual)
    material,target = effective(expected)
    if current.endswith('_slab') and material.endswith('_slab') and props['waterlogged']=='false':
        return state(dict(Name=current,Properties=dict(props,type=target['type'])))
    return expected


@lru_cache(maxsize=4096)
def _boxes(value):
    if value is None:
        return None
    if effective(value)[1].get('waterlogged')=='true':
        return None
    if shape := fixture_clearance_boxes(value):
        return tuple(sorted(shape))
    cells,reason = collision_cells(value)
    if reason:
        return None
    if len(cells)==8:
        return UNIT_BOX
    return tuple(sorted(tuple((n+edge)/2 for edge in (0,1) for n in cell) for cell in cells))


def _occupancy_parts(shapes):
    boxes = [box for shape in shapes for box in shape]
    edges = [sorted({box[axis] for box in boxes}|{box[axis+3] for box in boxes}) for axis in range(3)]
    intervals = [list(zip(values,values[1:])) for values in edges]
    for section in product(*intervals):
        lower,upper = zip(*section,strict=True)
        point = tuple((lo+hi)/2 for lo,hi in section)
        occupied = [any(all(box[axis]<n<box[axis+3] for axis,n in enumerate(point)) for box in shape)
                    for shape in shapes]
        yield occupied,lower+upper


@lru_cache(maxsize=8192)
def equivalent_geometry(before,after):
    """Return None if either changed state has no verified occupancy."""
    if before==after:
        return True
    a,b = _boxes(before),_boxes(after)
    if a is None or b is None:
        return None
    if a==b:
        return True
    if not a or not b:
        return False
    return all(first==second for (first,second),_ in _occupancy_parts((a,b)))


@lru_cache(maxsize=8192)
def _world_boxes(value,below):
    own = _boxes(value)
    if own==UNIT_BOX:
        return own
    incoming = _boxes(below)
    if own is None or incoming is None:
        return None
    clipped = [(x0,y0,z0,x1,min(y1,1),z1) for x0,y0,z0,x1,y1,z1 in own if y0<1]
    spill = [(x0,max(y0-1,0),z0,x1,min(y1-1,1),z1) for x0,y0,z0,x1,y1,z1 in incoming if y1>1 and y0<2]
    return tuple(sorted(set(clipped+spill)))


def above(pos):
    x,y,z = pos
    return x,y+1,z


def world_cell_states(get,pos,readable=None):
    """Read the cell and the one layer that can contribute a modeled overhang."""
    x,y,z = pos
    below = x,y-1,z
    own = get(pos) if readable is None or readable(pos) else None
    lower = AIR if y==0 else get(below) if readable is None or readable(below) else None
    return own,lower


def world_box_owners(get,pos,box):
    """Return possible owners of a wholly occupied box in the given world cell."""
    own,lower = world_cell_states(get,pos)
    shapes = (_world_boxes(own,AIR),_world_boxes(AIR,lower))
    if any(shape is None for shape in shapes):
        return frozenset()
    touched = [False,False]
    for (first,second,inside),_ in _occupancy_parts((*shapes,(box,))):
        if not inside:
            continue
        if not first and not second:
            return frozenset()
        touched[0] |= first
        touched[1] |= second
    x,y,z = pos
    return frozenset(owner for owner,used in zip((pos,(x,y-1,z)),touched,strict=True) if used)


@lru_cache(maxsize=16384)
def equivalent_world_cells(before,after):
    if before==after and None not in before:
        return True
    a,b = _world_boxes(*before),_world_boxes(*after)
    if a is None or b is None:
        return None
    return a==b or all(first==second for (first,second),_ in _occupancy_parts((a,b)))


def _join_boxes(boxes):
    """Remove partition planes that cut through a uniform signed difference."""
    for axis in range(3):
        other = tuple(index for index in range(6) if index not in (axis,axis+3))
        groups = defaultdict(list)
        for box in boxes:
            groups[tuple(box[index] for index in other)].append(box)
        boxes = []
        for group in groups.values():
            joined = []
            for box in sorted(group,key=lambda item: item[axis]):
                if joined and joined[-1][axis+3]==box[axis]:
                    prior = joined[-1]
                    joined[-1] = prior[:axis+3]+(box[axis+3],)+prior[axis+4:]
                else:
                    joined.append(box)
            boxes.extend(joined)
    return tuple(sorted(boxes))


def box_difference(before,after):
    """Return disjoint added and removed volumes for two box unions."""
    added,removed = [],[]
    for (prior,current),box in _occupancy_parts((before,after)):
        if prior!=current:
            (added if current else removed).append(box)
    return _join_boxes(added),_join_boxes(removed)


@lru_cache(maxsize=8192)
def world_cell_difference(before,after,*,own,lower):
    """Partition signed occupancy differences contributed by selected owners."""
    a,b = _world_boxes(*before),_world_boxes(*after)
    if a is None or b is None:
        return None
    if a==b:
        return (),()
    selected = tuple(_world_boxes(value if own else AIR, below if lower else AIR)
                     for value,below in (before,after))
    if any(shape is None for shape in selected):
        return None
    added,removed = [],[]
    for (prior,current,selected_prior,selected_current),box in _occupancy_parts((a,b,*selected)):
        if current and not prior and selected_current:
            added.append(box)
        elif prior and not current and selected_prior:
            removed.append(box)
    return _join_boxes(added),_join_boxes(removed)


@lru_cache(maxsize=16384)
def occupancy_error_transition(before,after,target):
    """Give retained, resolved and newly introduced error volumes in half-cell units."""
    if before==after==target and None not in before:
        return 0,0,0
    shapes = tuple(_world_boxes(*pair) for pair in (before,after,target))
    if any(shape is None for shape in shapes):
        return None
    retained,resolved,introduced = 0,0,0
    for (prior,current,desired),box in _occupancy_parts(shapes):
        previous_error,current_error = prior!=desired,current!=desired
        volume = half_cell_volume(box)
        if previous_error:
            if current_error:
                retained += volume
            else:
                resolved += volume
        elif current_error:
            introduced += volume
    return retained,resolved,introduced


def half_cell_volume(box):
    return (box[3]-box[0])*(box[4]-box[1])*(box[5]-box[2])*8
