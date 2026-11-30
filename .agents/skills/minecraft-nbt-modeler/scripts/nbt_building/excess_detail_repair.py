"""Plan visible candidate-only block removals against a registered model."""

from collections import Counter
from copy import copy

from nbt_building.fixture_support import fixture_bearings
from nbt_building.missing_detail_repair import _connected_components
from nbt_building.support_audit import _component, footing
from nbt_building.support_contact import dry_contact_geometry
from nbt_composition.object_scene import inside
from nbt_model import AIR, AIR_NAMES


def excess_positions(reference,candidate,bounds,components):
    area = dict(zip(('lo','hi'),bounds,strict=True))
    moved = set().union(*(current for _,_,current in components))
    return {p for p in (candidate.keys()-reference.keys())-moved if inside(p,area)}


def plan_excess_values(model,reference,positions,confirmed,*,readable,writable):
    if any(not readable(p) for p in positions):
        return {},[],dict(code='EXCESS_REPAIR_OUTSIDE_READ')
    components = []
    for group in _connected_components(positions):
        axes = tuple(zip(*group,strict=True))
        views = Counter(view for p in group for view in confirmed.get(p,()))
        components.append(dict(bounds=[list(map(min,axes)),list(map(max,axes))],blocks=len(group),
                               confirmed_blocks=sum(bool(confirmed.get(p)) for p in group),views=dict(views)))
    hidden = sorted(p for p in positions if not confirmed.get(p))
    if hidden:
        return {},components,dict(code='EXCESS_REPAIR_VISIBLE_CONFIRMATION_REQUIRED',unconfirmed_blocks=len(hidden),
                                  positions=[list(p) for p in hidden[:16]])
    for p in sorted(positions):
        if not writable(p):
            return {},components,dict(code='EXCESS_REPAIR_OUTSIDE_WRITE',position=list(p))
        if model.get(p) in AIR_NAMES or reference.get(p) not in AIR_NAMES:
            return {},components,dict(code='EXCESS_REPAIR_OCCUPANCY_CHANGED',position=list(p))
    return {p:[AIR,False] for p in sorted(positions)},components,None


def _supported(model,start):
    def dry(pos):
        return dry_contact_geometry(model.get(pos))

    roots = {pos for pos in footing(model,start,None) if dry(pos)}
    if not roots:
        return None
    grounded,_ = _component(model,roots,set(),visible=dry)
    attached = fixture_bearings(model,grounded,include_walls=True)[1]
    return grounded|attached.keys()


def removal_support_issue(model,values,start):
    """Reject loss of support for previously grounded, surviving blocks or fixtures."""
    trial = copy(model)
    trial.blocks = {pos:value for pos,value in model.blocks.items() if pos not in values}
    trial.blocks.update((p,value) for p,(value,_) in values.items() if value not in AIR_NAMES)
    before,after = _supported(model,start),_supported(trial,start)
    if before is None or after is None:
        return dict(code='EXCESS_REPAIR_FOOTING_UNVERIFIED')
    lost = sorted((before & trial.blocks.keys())-after)
    if lost:
        return dict(code='EXCESS_REPAIR_LOST_SUPPORT',affected_blocks=len(lost),
                    positions=[list(p) for p in lost[:16]])
    return None
