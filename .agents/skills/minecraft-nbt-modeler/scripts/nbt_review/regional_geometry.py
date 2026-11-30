"""Compare exact modeled occupancy separately from rendered appearance."""

from heapq import nsmallest
from typing import NamedTuple

from nbt_building.detail_occupancy import above, equivalent_geometry, equivalent_world_cells, world_cell_states
from nbt_model import AIR


LEGACY_METHOD = 'regional-modeled-occupancy-v1'
METHOD = 'regional-world-cell-occupancy-v2'


class GeometryChanges(NamedTuple):
    states: set
    cells: dict


def geometry_changes(reference,candidate,*,method=METHOD,readable=None):
    def prior(pos):
        return reference.get(pos,AIR)

    def current(pos):
        return candidate.get(pos,AIR)

    changed = {pos for pos in reference.keys()|candidate.keys()
               if (readable is None or readable(pos)) and prior(pos)!=current(pos)}
    if method==LEGACY_METHOD:
        return GeometryChanges(changed,{pos:equivalent_geometry(prior(pos),current(pos)) for pos in changed})
    cells = changed|{above(pos) for pos in changed}
    return GeometryChanges(changed,{pos:equivalent_world_cells(world_cell_states(prior,pos,readable),
                                                               world_cell_states(current,pos,readable))
                                    for pos in cells if readable is None or readable(pos)})


def _inside(pos,bounds):
    lo,hi = bounds
    return all(a<=n<=b for a,n,b in zip(lo,pos,hi,strict=True))


def measure_region(region,changes):
    rows = {pos:match for pos,match in changes.cells.items() if _inside(pos,region['bounds'])}
    changed = [pos for pos,match in rows.items() if match is False]
    unknown = [pos for pos,match in rows.items() if match is None]
    status = 'unverified' if unknown else 'shape_changed' if changed else 'shape_equivalent'
    return dict(status=status,state_changes=sum(_inside(pos,region['bounds']) for pos in changes.states),
                changed_positions=len(changed),
                unverified_positions=len(unknown),changed_examples=[list(p) for p in nsmallest(8,changed)],
                unverified_examples=[list(p) for p in nsmallest(8,unknown)])


def verify_variant_shape_preservation(baseline,checkpoint,bounds,variants,*,readable=None):
    """Compare proposed states against the checkpoint, even when edits use an older baseline."""
    def derived(pos):
        return (readable is None or readable(pos)) and (_inside(pos,bounds) or _inside(above(pos),bounds))

    base = {pos:value for pos,value in baseline.blocks.items() if derived(pos)}
    reference = {pos:value for pos,value in checkpoint.blocks.items() if derived(pos)}
    return {key:measure_region(dict(bounds=bounds),geometry_changes(reference,base|{
                pos:value for pos,(value,_) in edits.items() if derived(pos)
            },readable=derived)) for key,edits in variants.items()}
