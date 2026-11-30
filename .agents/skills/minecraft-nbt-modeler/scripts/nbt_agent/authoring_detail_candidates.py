"""Replay proposed detail edits through the same whole-building checks as submission."""

from copy import copy

from nbt_agent.authoring_supervision import MAX_PATCHES
from nbt_building.detail_bearing import enforce_bearing
from nbt_building.detail_requirements import enforce_detail_checks, verify_detail_access
from nbt_building.fixture_support import enforce_fixture_support
from nbt_building.stair_states import enforce_stair_updates
from nbt_building.wall_states import enforce_wall_updates
from nbt_composition.working_model import value_at
from nbt_connections import enforce_fence_updates, enforce_pane_updates
from nbt_model import AIR_NAMES


def rebase_detail_candidate(working,package,team,checkpoint,task_id,current,patches,owners,values,*,
                            budget_code,required_walls=()):
    """Keep other proposals and revalidate the complete replacement against the frozen source."""
    desired = {p:row['after'] for p,row in patches.items()}|values
    origins = owners|dict.fromkeys(values,task_id)
    replacement = {p:pair for p,pair in desired.items() if pair!=value_at(working.model,working.walls,p)}
    repaired = [dict(pos=list(p),before=value_at(current.model,current.walls,p),after=after)
                for p,after in sorted(values.items())]
    limit = min(MAX_PATCHES,working.limits['max_written_positions'])
    if len(replacement)>limit:
        return None,'budget_exhausted',dict(code=budget_code,required_writes=len(replacement))
    if not any(origins[p]==task_id for p in replacement):
        return dict(repair_patches=repaired),'no_task_patch_needed',None
    verified = validate_detail_edits(working,package,task_id,{p:pair[0] for p,pair in replacement.items()},
        wall_flags={p:pair[1] for p,pair in replacement.items()},origins={p:origins[p] for p in replacement},
        required_walls=required_walls)
    selected = [row for row in verified.pop('patches') if origins[tuple(row['pos'])]==task_id]
    stale = {task_id}
    while linked := {name for name in checkpoint['proposals'] if set(team['tasks'][name]['depends_on'])&stale}-stale:
        stale.update(linked)
    retained = {name:digest for name,digest in checkpoint['proposals'].items() if name not in stale}
    candidate = dict(**verified,patches=selected,task_patches={task_id:selected},repair_patches=repaired,
        retained_proposals=retained,dependent_reproposal_required=sorted(stale-{task_id}))
    return candidate,'candidates_ready',None


def validate_detail_edits(working, package, task_id, edits, *, wall_flags=None, origins=None, required_walls=()):
    trial = copy(working)
    wall_flags = wall_flags or {}
    patches = [dict(pos=list(pos), before=value_at(working.model, working.walls, pos),
                    after=[value,value not in AIR_NAMES and wall_flags.get(pos,pos in working.walls)])
               for pos,value in sorted(edits.items())]
    if origins is None:
        origins = dict.fromkeys(edits,task_id)
    read = package['read_boxes']
    trial.patch(patches)
    model_hash = trial.validate()['model_sha256']
    enforce_stair_updates(working.model,trial.model,origins,read_boxes=read)
    bearing = enforce_bearing(working.model,trial.model,origins,read_boxes=read)
    enforce_pane_updates(working.model,trial.model,origins,read_boxes=read)
    fences = enforce_fence_updates(working.model,trial.model,origins,read_boxes=read)
    wall_updates = enforce_wall_updates(working.model,trial.model,origins,read_boxes=read,require_proof=required_walls)
    fixtures = enforce_fixture_support(working.model,trial.model,origins,
                                       start=working.context.get('start'),read_boxes=read)
    proofs = enforce_detail_checks(package,working.model,trial.model,start=working.context.get('start'))
    access = verify_detail_access(trial.model,working.context.get('start'),proofs)
    result = dict(patches=patches,model_sha256=model_hash,detail_checks=proofs,
                  detail_bearing=bearing,fixture_support=fixtures,detail_access=access)
    if fences:
        result['fence_updates'] = fences
    if wall_updates:
        result['wall_updates'] = wall_updates
    return result
