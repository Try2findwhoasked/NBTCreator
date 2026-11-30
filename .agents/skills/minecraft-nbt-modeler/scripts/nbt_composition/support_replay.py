"""Validate read-only support candidates against the actual working model."""
from copy import copy

from nbt_agent import protocol
from nbt_building.stair_states import enforce_stair_updates
from nbt_building.wall_states import enforce_wall_updates
from nbt_building.support_audit import _component, footing
from nbt_connections import enforce_fence_updates
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.working_model import ModelConflict


def replay_support(working, patches, targets, anchors, kind, binding, *, fixture_targets=()):
    alternate = copy(working)
    origins = {tuple(row['pos']): kind for row in patches}
    try:
        difference = alternate.patch(patches)
        stairs = enforce_stair_updates(working.model,alternate.model,origins)
        fences = enforce_fence_updates(working.model,alternate.model,origins)
        wall_updates = enforce_wall_updates(working.model,alternate.model,origins)
        roots = footing(alternate.model,working.context.get('start'),anchors)
        verified,_ = _component(alternate.model,roots,set())
        if not targets <= verified:
            return None,'DETAIL_UNANCHORED'
        if fixture_targets:
            from nbt_building.fixture_support import fixture_bearings
            from nbt_connections import enforce_pane_updates

            enforce_pane_updates(working.model, alternate.model, origins)
            _, attached, _, _, _ = fixture_bearings(alternate.model, verified)
            if not fixture_targets <= attached.keys():
                return None,'FIXTURE_UNANCHORED'
        validation = alternate.validate()
    except ModelConflict as exc:
        if exc.code.startswith(('STALE_','CONTEXT_')):
            raise
        return None,exc.code
    except protocol.ProtocolError as exc:
        return None,exc.code
    except ChangePolicyError as exc:
        return None,exc.kind

    model_hash = difference['model_sha256']
    proof = dict(block_states=validation['block_states'],bounds=validation['bounds'],
                 reattached_fine_blocks=len(targets))
    if fixture_targets:
        proof['reattached_fixtures'] = len(fixture_targets)
    if stairs:
        proof['stair_updates']=stairs
    if fences:
        proof['fence_updates']=fences
    if wall_updates:
        proof['wall_updates']=wall_updates
    routes = (validation.get('whole_model') or {}).get('routes')
    if isinstance(routes,dict):
        proof['whole_routes_passed']=routes['passed']
    identity = [working.source_sha256,working.model.fingerprint(),*binding,patches,model_hash]
    return dict(model_sha256=model_hash,patches=patches,validation=proof,
                candidate_sha256=protocol.fingerprint(kind+'_bearing_repair',identity)),None
