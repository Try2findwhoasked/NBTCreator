"""Restore signed exterior profiles under one write budget."""
from collections import defaultdict

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_agent.authoring_supervision import MAX_PATCHES
from nbt_building.detail_eaves import eave_course_defects, eave_profile_issue, verify_eave_course
from nbt_building.detail_occupancy import slab_profile_state
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.window_assembly import (
    verify_window_assembly, window_assembly_defects, window_profile_issue, window_repair_value,
)
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_model import AIR_NAMES, state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


PROFILES = {
    'eave_repair': ('檐口','eave_course',eave_course_defects,verify_eave_course,slab_profile_state),
    'window_repair': ('窗跨','window_assembly',window_assembly_defects,verify_window_assembly,window_repair_value),
}
BY_KIND = {profile[1]:profile for profile in PROFILES.values()}
JOINT = 'profile_repair'


def _accepts(kind,pos,value,effect):
    expected = effect['course'][pos]
    if kind=='eave_course':
        return eave_profile_issue(value,expected) is None
    return window_profile_issue(value,expected,effect['roles'][pos]) is None


def _joint_edits(model,selected,defects,assignments,protected,allowed):
    edits,owners,shared = {},{},[]
    for pos,rows in sorted(defects.items()):
        claims = {check:(kind,effect) for check,(kind,effect) in selected.items() if pos in effect['course']}
        task_claims = {assignments[check]['id']:assignments[check] for check in claims}
        owner = next((task['id'] for task in task_claims.values()
                      if inside(pos,task['write_box']) and inside(pos,task['read_box'])),None)
        if owner is None or any(inside(pos,box) for box in protected):
            return None,dict(code='PROFILE_REPAIR_OUTSIDE_WRITE',position=list(pos),checks=sorted(claims))
        actual = model.get(pos)
        options = dict.fromkeys(BY_KIND[claims[check][0]][-1](actual,row['expected']) for check,row in rows)
        value = next((option for option in options
                      if all(_accepts(kind,pos,option,effect) for kind,effect in claims.values())),None)
        if value is None:
            return None,dict(code='PROFILE_REPAIR_CONFLICT',position=list(pos),checks=[
                dict(check=check,kind=kind,expected=effect['course'][pos])
                for check,(kind,effect) in claims.items()])
        if actual not in AIR_NAMES and effective(actual) not in allowed:
            return None,dict(code='PROFILE_REPAIR_REPLACEMENT_REQUIRED',position=list(pos),checks=sorted(claims))
        edits[pos],owners[pos] = value,owner
        if len(claims)>1:
            shared.append(dict(position=list(pos),checks=sorted(claims),task_id=owner))
    return (edits,owners,shared),None


def search_profile_repair(working,package,team,request):
    search = request['search']
    mode = next(iter(search)) if len(search)==1 else None
    joint = mode==JOINT
    if mode not in PROFILES and not joint:
        raise ValueError('每次只搜索一种外部构件剖面')
    label,kind = ('联合外部剖面',None) if joint else PROFILES[mode][:2]
    spec = search[mode]
    required = {'checks' if joint else 'check','max_writes'}
    if (not isinstance(spec,dict) or not required<=spec.keys()<=required|{'replace'}
            or 'feedback' in request or 'limits' in request):
        raise ValueError(f'{label}修复需要已签发剖面、预算和可选的替换状态')
    requested = spec['checks'] if joint else [spec['check']]
    if not isinstance(requested,list) or (joint and not 2<=len(requested)<=16):
        raise ValueError('联合修复需要 2 至 16 项已签发剖面')
    keys = sorted(identifier(key) for key in requested)
    if len(keys)!=len(set(keys)):
        raise ValueError('剖面检查 ID 须唯一')
    budget = spec['max_writes']
    if type(budget) is not int or not 1<=budget<=min(MAX_PATCHES,working.limits['max_written_positions']):
        raise ValueError(f'{label}修复写位预算超过制作源上限')
    raw = spec.get('replace',[])
    if not isinstance(raw,list) or len(raw)>32 or any(not isinstance(value,str) for value in raw):
        raise ValueError('replace 须列出最多 32 个明确允许替换的现存状态')
    allowed = [effective(state(value)) for value in raw]
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!=set(keys):
        raise ValueError(f'将{label}剖面检查映射到一个执行任务')
    assignments = {key:team['tasks'].get(identifier(mapping[key])) for key in keys}
    if any(task is None for task in assignments.values()):
        raise ValueError(f'{label}修复需要当前执行任务')
    bounds = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    compiled = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],package['read_boxes'],bounds)
    available = {name:(registered,effect) for name,registered,effect,_ in compiled
                 if registered in BY_KIND and (joint or registered==kind)}
    if not set(keys)<=available.keys():
        raise ValueError(f'{label}修复须引用当前工作包内的外部剖面检查' if joint else
                         f'{label}修复须引用当前工作包内的 {kind} 检查')
    selected = {key:available[key] for key in keys}
    revisions = {name:row['revision'] for name,row in team['tasks'].items()}
    by_position = defaultdict(list)
    for key,(registered,effect) in selected.items():
        for row in BY_KIND[registered][2](working.model,effect):
            by_position[tuple(row['position'])].append((key,row))
    defects = [dict(row,check=key) if joint else row for _,rows in sorted(by_position.items()) for key,row in rows]
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  required_writes=len(by_position),defects=defects[:32],candidates=[],issues=[],
                  proposal_created=False,approval_created=False)
    result['checks' if joint else 'check'] = keys if joint else keys[0]

    def finish(status,issue=None):
        working._unchanged()
        if issue:
            result['issues'].append(issue)
        return dict(result,status=status)

    if not defects:
        proofs = {}
        for key,(registered,effect) in selected.items():
            proof,issue = BY_KIND[registered][3](working.model,effect)
            if issue:
                return finish('infeasible',dict(issue,check=key) if joint else issue)
            proofs[key] = proof
        return dict(finish('no_change_needed'),**({'profiles':proofs} if joint else {kind:proofs[keys[0]]}))
    planned,issue = _joint_edits(working.model,selected,by_position,assignments,package['protected_boxes'],allowed)
    if issue:
        if not joint:
            issue.pop('checks')
            issue['code'] = issue['code'].replace('PROFILE_REPAIR',mode.upper(),1)
        return finish('infeasible',issue)
    edits,owners,shared = planned
    if joint:
        result['shared_writes'] = shared
    if len(edits)>budget:
        return finish('budget_exhausted',dict(code=f'{mode.upper()}_WRITE_BUDGET',required_writes=len(edits)))
    try:
        verified = validate_detail_edits(working,package,assignments[keys[0]]['id'],edits,origins=owners)
    except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
        issue = dict(code=failure.kind if isinstance(failure,ChangePolicyError) else failure.code)
        if issue['code']=='DETAIL_CHECK_FAILED':
            issue['details'] = failure.details
        return finish('infeasible',issue)
    task_patches = {task['id']:[] for task in assignments.values()}
    for patch in verified['patches']:
        task_patches[owners[tuple(patch['pos'])]].append(patch)
    result['candidates'].append(dict(verified,task_patches=task_patches,
        candidate_sha256=protocol.fingerprint(mode,[
            package['source_binding'],package['revision'],team['fence'],revisions,
            dict(spec,checks=keys) if joint else spec,dict(verified,task_patches=task_patches) if joint else verified])))
    return finish('candidates_ready')
