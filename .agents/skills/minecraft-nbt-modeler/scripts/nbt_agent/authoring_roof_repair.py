"""Run signed roof-continuity repairs within an existing supervision task."""

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.roof_edge_finish import roof_finish_options
from nbt_building.roof_gable_repair import gable_roof_options
from nbt_building.roof_hip_repair import hip_roof_options
from nbt_building.roof_level_repair import level_roof_options
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier


def search_roof_repair(working, package, team, request):
    search = request['search']
    finishing = 'roof_finish' in search
    mode = 'roof_finish' if finishing else 'roof_repair'
    spec = search[mode]
    required = {'check','max_writes'} | ({'palettes','source_materials'} if finishing else
                                         {'cube','slab','stairs','max_raise','max_drop'})
    optional = set() if finishing else {'refine','refine_along','refine_priority'}
    if (set(search) - {'selection','objectives'} != {mode}
            or search.get('selection','ranked') not in ('ranked','pareto')
            or not isinstance(spec, dict) or not required<=spec.keys()<=required|optional
            or type(spec.get('refine',False)) is not bool
            or 'feedback' in request or 'limits' in request):
        raise ValueError(f'{mode} needs a signed check, authorized materials and an explicit write limit')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping, dict) or set(mapping) != {key} or len(team['tasks']) != 1:
        raise ValueError('Roof repair requires one supervision task mapped from the roof continuity check')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Roof repair must map to an active supervision task')
    budget = spec['max_writes']
    if type(budget) is not int or not 1 <= budget <= min(4096, working.limits['max_written_positions']):
        raise ValueError('Roof repair write budget exceeds supported or source limits')
    read = package['read_boxes']
    bounds = dict(lo=[0, 0, 0], hi=[axis-1 for axis in working.model.size])
    checks = compile_detail_checks(package.get('detail_checks', []), package['write_boxes'], read, bounds)
    match = next((effect for name, kind, effect, _ in checks if name == key and kind == 'roof_continuity'), None)
    if match is None:
        raise ValueError('Roof repair must use a roof_continuity requirement of this package')
    refining = spec.get('refine',False)
    if 'refine_along' in spec and not refining:
        raise ValueError('A roof refinement interval requires refine=true')
    hip_refinement = refining and 'gable' not in match
    if hip_refinement and 'refine_along' in spec:
        raise ValueError('A roof refinement interval requires a signed gable')
    priority = spec.get('refine_priority','exposed_bands' if hip_refinement and 'max_exposed_band_run' in match else 'seam_area')
    supported = ('seam_area','long_risers','contours','short_returns','exposed_bands','pareto')
    if 'refine_priority' in spec and (not hip_refinement or priority not in supported):
        raise ValueError('Roof refine_priority needs a multi-slope refinement with a supported priority')
    if priority=='pareto' and search.get('selection')!='pareto':
        raise ValueError('Joint roof priorities require Pareto objectives')
    metrics = ('roof_block_seam_area','roof_longest_interior_riser','roof_interior_turns','roof_short_returns','roof_exposed_band_run'
               ) if hip_refinement else (('roof_block_seam_area','roof_grade_error') if refining else ())
    objectives = compile_tradeoffs(search,{name:kind for name,kind,_,_ in checks},extra=metrics)

    def writable(pos):
        return inside(pos, task['write_box']) and not any(inside(pos, box) for box in package['protected_boxes'])

    search_basis = {}
    if finishing:
        variants,issues = roof_finish_options(working.model,match,spec,writable=writable)
        truncated = False
    elif hip_refinement:
        variants,issues,search_basis['refinement_search'] = hip_roof_options(working.model,match,dict(spec,refine_priority=priority),
            writable=writable,readable=lambda pos:any(inside(pos,box) for box in read),budget=budget,
            include_short_returns=any(item['metric']=='roof_short_returns' for item in objectives),
            include_exposed_bands=('max_exposed_band_run' in match or
                                   any(item['metric']=='roof_exposed_band_run' for item in objectives)))
        truncated = False
    else:
        generate = gable_roof_options if 'gable' in match else level_roof_options
        variants,issues,truncated = generate(working.model,match,spec,writable=writable,budget=budget)
    revisions = {task['id']: task['revision']}
    candidates = []
    for row in variants:
        edits = row.pop('edits')
        if finishing and len(edits)>budget:
            issues.append(dict(code='ROOF_WRITE_BUDGET',palette=row['palette'],required_writes=len(edits)))
            continue
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (ProtocolError, ModelConflict, ChangePolicyError) as failure:
            code = failure.kind if isinstance(failure, ChangePolicyError) else failure.code
            profile = {key:value for key,value in row.items() if key in ('section_top_y','section_half_heights','palette')}
            issues.append(dict(code=code, **profile))
            continue
        patches, model_hash = verified['patches'], verified['model_sha256']
        binding = [package['source_binding'], package['id'], package['revision'], team['fence'],
                   revisions, spec, patches, model_hash]
        if finishing:
            binding.append(row['palette'])
        kind = 'roof_finish' if finishing else 'roof_continuity_repair'
        candidates.append(dict(row, patches=patches, task_patches={task['id']: patches}, model_sha256=model_hash,
                               candidate_sha256=protocol.fingerprint(kind, binding),
                               detail_checks=verified['detail_checks'], detail_bearing=verified['detail_bearing']))
    selection = {}
    if objectives:
        candidates,selection['selection'] = pareto_cohort(candidates,objectives,
                                                           pool_complete=not truncated and not hip_refinement)
    return dict(package_id=package['id'], package_revision=package['revision'],
                task_revisions=revisions, check=key, candidates=candidates, issues=issues,
                search_truncated=truncated, proposal_created=False, approval_created=False,**search_basis,**selection)
