"""Search signed worktop edges without writing proposals or assets."""

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.worktop_trim import worktop_trim_options
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier


def search_worktop_trim(working, package, team, request):
    search = request['search']
    spec = search['worktop_trim']
    required = {'check','faces','lengths','slab','stair','panel','level','max_writes'}
    if (set(search)-{'selection','objectives'}!={'worktop_trim'}
            or search.get('selection','ranked') not in ('ranked','pareto')
            or not isinstance(spec,dict) or spec.keys()!=required
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Worktop trim requires a signed surface, trim materials and explicit lengths and write budget')
    key = identifier(spec['check'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={key} or len(team['tasks'])!=1:
        raise ValueError('Worktop trim requires one active task mapped from the signed work surface')
    task = team['tasks'].get(identifier(mapping[key]))
    if task is None:
        raise ValueError('Worktop trim must map to an active supervision task')
    budget = spec['max_writes']
    if type(budget) is not int or not 1<=budget<=min(32,working.limits['max_written_positions']):
        raise ValueError('Worktop trim write budget exceeds the supported or source limit')
    read = package['read_boxes']
    bounds = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    requirements = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],read,bounds)
    effect = next((row for name,kind,row,_ in requirements if name==key and kind=='work_surface'),None)
    if effect is None:
        raise ValueError('Worktop trim requires a work_surface check in the signed package')
    objectives = compile_tradeoffs(search,{name:kind for name,kind,_,_ in requirements},
                                   extra=('trim_length','trim_relief_volume'))

    def readable(pos):
        return any(inside(pos,box) for box in read)

    def writable(pos):
        return inside(pos,task['write_box']) and not any(inside(pos,p) for p in package['protected_boxes'])

    options, issues = worktop_trim_options(working.model,effect,spec,writable=writable,readable=readable)
    revisions = {task['id']:task['revision']}
    candidates = []
    for row in options:
        edits = row.pop('edits')
        if len(edits)>budget:
            issues.append(dict(row,code='WORKTOP_TRIM_WRITE_BUDGET'))
            continue
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
            code = failure.kind if isinstance(failure,ChangePolicyError) else failure.code
            details = failure.details if code=='DETAIL_CHECK_FAILED' else None
            issues.append(dict(row,code=code,**({'details':details} if details else {})))
            continue
        proof = next(check for check in verified['detail_checks'] if check['check']==key)
        area = proof['size'][0]*proof['size'][1]
        binding = [package['source_binding'],package['id'],package['revision'],team['fence'],
                   revisions,spec,row,verified['patches'],verified['model_sha256']]
        candidates.append(dict(row,**verified,usable_area=area,
                               task_patches={task['id']:verified['patches']},
                               candidate_sha256=protocol.fingerprint('worktop_trim',binding)))
    candidates.sort(key=lambda row:(-row['usable_area'],-row['length'],row['relief_volume'],
                                    len(row['patches']),row['face'],row['edge']))
    selection = {}
    if objectives:
        candidates,selection['selection'] = pareto_cohort(candidates,objectives)
    return dict(package_id=package['id'],package_revision=package['revision'],
                check=key,task_revisions=revisions,candidates=candidates,issues=issues,
                proposal_created=False,approval_created=False,**selection)
