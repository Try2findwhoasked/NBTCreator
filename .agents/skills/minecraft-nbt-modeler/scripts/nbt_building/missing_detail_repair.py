"""Plan exact missing-detail fills from verified reference occupancy."""
from collections import ChainMap, Counter
from copy import copy

from nbt_building.fixture_support import fixture_bearings
from nbt_building.support_audit import _component, footing
from nbt_building.support_contact import dry_contact_geometry
from nbt_composition.object_scene import inside
from nbt_composition.working_model import value_at
from nbt_model import AIR_NAMES
from nbt_review.local_alignment import translated_components


def missing_positions(reference,candidate,bounds,radius,*,components=None,vacated=()):
    """A shifted part has its own correction and must never be filled in place."""
    area = dict(zip(('lo','hi'),bounds,strict=True))
    missing = {p for p in (reference.keys()-candidate.keys())|(reference.keys()&set(vacated)) if inside(p,area)}
    if components is None:
        components = translated_components(reference,candidate,bounds,radius)
    for _,original,_ in components:
        missing.difference_update(original)
    return missing


def _connected_components(positions):
    pending = set(positions)
    for seed in sorted(positions):
        if seed not in pending:
            continue
        pending.remove(seed)
        group = [seed]
        for x,y,z in group:
            for p in ((x-1,y,z),(x+1,y,z),(x,y-1,z),(x,y+1,z),(x,y,z-1),(x,y,z+1)):
                if p in pending:
                    pending.remove(p)
                    group.append(p)
        yield group


def plan_missing_values(model,walls,reference,target_walls,positions,confirmed,*,readable,writable,vacated=()):
    if any(not readable(p) for p in positions):
        return {},[],dict(code='MISSING_REPAIR_OUTSIDE_READ')
    components = []
    for group in _connected_components(positions):
        groups = tuple(zip(*group,strict=True))
        views = Counter(view for p in group for view in confirmed.get(p,()))
        components.append(dict(bounds=[list(map(min,groups)),list(map(max,groups))],blocks=len(group),
                               confirmed_blocks=sum(bool(confirmed.get(p)) for p in group),views=dict(views)))
    unseen = sorted(p for p in positions if not confirmed.get(p))
    if unseen:
        return {},components,dict(code='MISSING_REPAIR_VISIBLE_CONFIRMATION_REQUIRED',unconfirmed_blocks=len(unseen),
                                   positions=[list(p) for p in unseen[:16]])
    values = {}
    for p in sorted(positions):
        if p not in vacated and value_at(model,walls,p)[0] not in AIR_NAMES:
            return {},components,dict(code='MISSING_REPAIR_DESTINATION_OCCUPIED',position=list(p))
        if not writable(p):
            return {},components,dict(code='MISSING_REPAIR_OUTSIDE_WRITE',position=list(p))
        after = value_at(reference,target_walls,p)
        if after[0] in AIR_NAMES:
            return {},components,dict(code='MISSING_REPAIR_TARGET_CHANGED',position=list(p))
        values[p] = after
    return values,components,None


def restored_support_issue(model,values,start):
    after = copy(model)
    occupied = {p:pair[0] for p,pair in values.items() if pair[0] not in AIR_NAMES}
    cleared = values.keys()-occupied.keys()
    # The fixture pass iterates the model. Keep vacated cells out of the
    # resulting sparse volume rather than overriding them with explicit air.
    prior = ({p:v for p,v in model.blocks.items() if p not in cleared} if cleared else model.blocks)
    after.blocks = ChainMap(occupied,prior)

    def dry(p):
        return dry_contact_geometry(after.get(p))

    roots = {p for p in footing(after,start,None) if dry(p)}
    if not roots:
        return dict(code='MISSING_REPAIR_FOOTING_UNVERIFIED')
    anchored,_ = _component(after,roots,set(),visible=dry)
    absent = occupied.keys()-anchored
    if absent:
        attached = fixture_bearings(after,anchored,include_walls=True)[1]
        unsupported = sorted(absent-attached.keys())
        if unsupported:
            return dict(code='MISSING_REPAIR_UNSUPPORTED',affected_blocks=len(unsupported),
                        positions=[list(p) for p in unsupported[:16]])
    return None
