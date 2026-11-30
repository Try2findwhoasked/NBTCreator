"""Confirm actual geometry improvements without creating new target mismatches."""

from heapq import nsmallest

from nbt_building.detail_occupancy import above, occupancy_error_transition, world_cell_states
from nbt_collision import fixture_clearance_boxes


def _report(transitions):
    unknown = [pos for pos,volumes in transitions.items() if volumes is None]
    if unknown:
        return dict(status='unverified_geometry',unverified_positions=len(unknown),
                    unverified_examples=[list(pos) for pos in nsmallest(8,unknown)])
    retained = resolved = introduced = 0
    improvements,regressions = [],[]
    for pos,(stays,fixes,breaks) in transitions.items():
        retained += stays
        resolved += fixes
        introduced += breaks
        if fixes:
            improvements.append((-fixes,pos))
        if breaks:
            regressions.append((-breaks,pos))
    if introduced>resolved:
        status = 'away_from_target'
    elif introduced:
        status = 'mixed_effect'
    else:
        status = 'toward_target' if resolved else 'same_error'
    return dict(status=status,before_half_cells=retained+resolved,after_half_cells=retained+introduced,
                resolved_half_cells=resolved,introduced_half_cells=introduced,
                improved_positions=len(improvements),regressed_positions=len(regressions),
                improvements=[dict(position=list(pos),half_cells=-volume)
                              for volume,pos in nsmallest(8,improvements)],
                regressions=[dict(position=list(pos),half_cells=-volume)
                             for volume,pos in nsmallest(8,regressions)])


def verify_fixture_edits(model,target_get,edits,*,readable,positions=None):
    """Measure the world-cell unions affected by the editable fixture positions."""
    def proposed(pos):
        return edits[pos] if pos in edits else model.get(pos)

    owners = edits if positions is None else positions
    cells = set(owners)
    cells.update(above(pos) for pos in owners if any(
        box[4]>1 for get in (model.get,proposed,target_get) for box in fixture_clearance_boxes(get(pos))))
    return _report({pos:occupancy_error_transition(world_cell_states(model.get,pos,readable),
                                                    world_cell_states(proposed,pos,readable),
                                                    world_cell_states(target_get,pos,readable))
                    for pos in cells})


def verify_variant_geometry(baseline,checkpoint,target,bounds,variants,*,readable=None):
    """Compare each variant applied to the baseline with the actual checkpoint."""
    lo,hi = bounds

    def inside(pos):
        return all(a<=n<=b for a,n,b in zip(lo,pos,hi,strict=True))

    positions = {cell for model in (baseline,checkpoint,target) for pos in model.blocks
                 for cell in (pos,above(pos)) if inside(cell)}

    def transition(pos,get):
        return occupancy_error_transition(world_cell_states(checkpoint.get,pos,readable),
                                          world_cell_states(get,pos,readable),
                                          world_cell_states(target.get,pos,readable))

    original = {pos:transition(pos,baseline.get) for pos in positions}
    results = {}
    for name,edits in variants.items():
        transitions = dict(original)
        covered = {cell for pos in edits for cell in (pos,above(pos)) if inside(cell)}
        def proposed(pos):
            return edits[pos][0] if pos in edits else baseline.get(pos)
        for pos in covered:
            transitions[pos] = transition(pos,proposed)
        results[name] = _report(transitions)
    return results
