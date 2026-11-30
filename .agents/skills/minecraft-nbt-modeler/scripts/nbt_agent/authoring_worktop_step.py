"""Search for low worktops using the signed support and both operating stations."""

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.worktop_step import layered_worktop_options, worktop_step_options
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier


def search_worktop_step(working,package,team,request):
    search = request['search']
    spec = search['worktop_step']
    required = {'check','palettes','replace','clear','max_writes'}
    if (search.keys()-{'selection','objectives'}!={'worktop_step'}
            or not isinstance(spec,dict) or not required<=spec.keys()<=required|{'sizes','trim'}
            or search.get('selection','ranked') not in ('ranked','pareto')
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Worktop step needs a signed surface, exact change rules, palettes and a write budget')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={key} or len(team['tasks'])!=1:
        raise ValueError('Worktop step requires one active task mapped from the signed work surface')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Worktop step must map to an active supervision task')
    budget = spec['max_writes']
    if type(budget) is not int or not 1<=budget<=min(32,working.limits['max_written_positions']):
        raise ValueError('Worktop step write budget exceeds the supported or source limit')
    read = package['read_boxes']
    bounds = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    checks = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],read,bounds)
    effect = next((row for name,kind,row,_ in checks if name==key and kind=='work_surface'),None)
    if effect is None:
        raise ValueError('Worktop step requires a work_surface check in the signed package')
    if any(not inside(pos,task['read_box']) for pos in effect['read_box']):
        protocol.error('SCOPE_EXCEEDED','双层台面及承托必须完整位于执行任务的读区',details=dict(check=key))

    layered = 'trim' in spec
    trim = spec.get('trim')
    if layered:
        trim_fields = {'faces','lengths','slab','stair','panel'}
        if not isinstance(trim,dict) or not trim_fields<=trim.keys()<=trim_fields|{'level'}:
            raise ValueError('Layered worktop trim requires faces, lengths, slab, stair and panel')
        trim = {'level':[]}|trim
    extra = ('trim_length','trim_relief_volume') if layered else ()
    objectives = compile_tradeoffs(search,{name:kind for name,kind,_,_ in checks},extra=extra)

    def readable(pos):
        return inside(pos,task['read_box']) and any(inside(pos,box) for box in read)

    def writable(pos):
        return (inside(pos,task['write_box']) and pos not in working.walls
                and not any(inside(pos,box) for box in package['protected_boxes']))

    options,issues = worktop_step_options(working.model,effect,spec,writable=writable,readable=readable,
                                          include_existing=layered)
    truncated = False
    if layered:
        options,trim_issues,truncated = layered_worktop_options(working.model,effect,options,trim,
            writable=writable,readable=readable,budget=budget)
        issues.extend(trim_issues)
    revisions = {task['id']:task['revision']}
    candidates = []
    for row in options:
        edits,tiles = row.pop('edits'),row.pop('tiles')
        if len(edits)>budget:
            issues.append(dict(row,code='WORKTOP_STEP_WRITE_BUDGET'))
            continue
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
            code = failure.kind if isinstance(failure,ChangePolicyError) else failure.code
            details = failure.details if code=='DETAIL_CHECK_FAILED' else {}
            issues.append(dict(row,code=code,**({'details':details} if details else {})))
            continue
        surface = next(item for item in verified['detail_checks'] if item['check']==key)
        proof = surface['step']
        unsupported = set(tiles)-set(map(tuple,proof['supported_positions']))
        if unsupported:
            bearing = {'bearing':proof['bearing']} if 'bearing' in proof else {}
            issues.append(dict(row,code='WORK_SURFACE_STEP_UNSUPPORTED',
                               positions=[list(pos) for pos in sorted(unsupported)],**bearing))
            continue
        binding = [package['source_binding'],package['id'],package['revision'],team['fence'],
                   revisions,spec,row,verified['patches'],verified['model_sha256']]
        result = dict(row,**verified,secondary_area=proof['size'][0]*proof['size'][1],
                      shared_edge=proof['shared_edge'],task_patches={task['id']:verified['patches']},
                      candidate_sha256=protocol.fingerprint('worktop_step',binding))
        if layered:
            result['usable_area'] = surface['size'][0]*surface['size'][1]
        candidates.append(result)
    candidates.sort(key=lambda row:(-row['secondary_area'],-row.get('usable_area',0),-row['shared_edge'],
                                    -row.get('trim',{}).get('length',0),len(row['patches']),row['palette'],row['xz']))
    selection = {}
    if objectives:
        candidates,selection['selection'] = pareto_cohort(candidates,objectives,pool_complete=not truncated)
    if layered:
        selection['search_truncated'] = truncated
    return dict(package_id=package['id'],package_revision=package['revision'],check=key,task_revisions=revisions,
                candidates=candidates,issues=issues,proposal_created=False,approval_created=False,**selection)
