"""Propose seam repairs against the frozen model and its signed read and write scopes."""

from collections import Counter

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_building.contact_seam import verify_contact_seam
from nbt_building.contact_seam_repair import contact_repair_bounds, contact_repair_combinations, joint_contact_repair_domains
from nbt_building.detail_requirements import compile_detail_checks
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict
from nbt_project.authoring_runs import identifier
from nbt_review.seam_template import open_repair_reference, open_repair_references


MAX_LEGAL = 32
MAX_SITE_PREVIEW = 128
MAX_JOINT_SAMPLES = 8192


def _repairability(sites,required):
    mandatory = set(required)
    counts = Counter(row['code'] for row in sites if 'code' in row)
    prioritized = sorted(sites,key=lambda row:('code' not in row,tuple(row['position']) not in mandatory))
    return dict(position_count=len(sites),blocked_position_count=sum(counts.values()),
                complete=len(sites)<=MAX_SITE_PREVIEW,blockers=dict(sorted(counts.items())),
                positions=[dict(row,mandatory=tuple(row['position']) in mandatory)
                           for row in prioritized[:MAX_SITE_PREVIEW]])


def search_seam_repair(working,package,team,request):
    search = request['search']
    spec = search['seam_repair']
    required = {'max_writes'}
    providers = {'reference','replacements'}
    selectors = {'check','checks'}
    if (search.keys()-{'objectives'}!={'seam_repair'} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|providers|selectors|{'max_trials'}
            or len(spec.keys()&providers)!=1 or len(spec.keys()&selectors)!=1
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Seam repair requires a signed check, a write budget, and either a reference or replacements')
    joint = 'checks' in spec
    raw_checks = spec.get('checks') if joint else [spec['check']]
    if not isinstance(raw_checks,list) or not (2 if joint else 1)<=len(raw_checks)<=4:
        raise ValueError('Joint seam repair requires 2 to 4 distinct checks')
    keys = [identifier(key) for key in raw_checks]
    if len(set(keys))!=len(keys):
        raise ValueError('Joint seam repair checks must be unique')
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!=set(keys) or len(team['tasks'])!=1:
        raise ValueError('Seam repair requires one active task mapped from the signed contact seams')
    writers = {identifier(mapping[key]) for key in keys}
    task = team['tasks'].get(next(iter(writers))) if len(writers)==1 else None
    if task is None:
        raise ValueError('Seam repair must map to an active supervision task')
    max_writes, max_trials = spec['max_writes'], spec.get('max_trials',128)
    if (type(max_writes) is not int or not 1<=max_writes<=min(32,working.limits['max_written_positions'])
            or type(max_trials) is not int or not 1<=max_trials<=256):
        raise ValueError('Seam repair exceeds its write or trial limit')
    bounds = dict(lo=[0,0,0],hi=[n-1 for n in working.model.size])
    checks = compile_detail_checks(package.get('detail_checks',[]),package['write_boxes'],package['read_boxes'],bounds)
    compiled = {name:value for name,kind,value,_ in checks if kind=='contact_seam'}
    if any(key not in compiled for key in keys):
        raise ValueError('Seam repair requires signed contact_seam requirements of this package')
    effects = {key:compiled[key] for key in keys}
    if joint and sum(len(effect['samples'])+len(effect['empty_samples']) for effect in effects.values())>MAX_JOINT_SAMPLES:
        raise ValueError('Joint seam repair exceeds 8192 signed face samples')
    defaults = [dict(metric='changed_blocks'),*(dict(metric='seam_missing_area',check=key) for key in keys)]
    if not joint:
        defaults.append(dict(metric='seam_longest_gap',check=keys[0]))
    objectives = compile_tradeoffs(dict(selection='pareto',objectives=search.get('objectives',defaults)),
                                   {name:kind for name,kind,_,_ in checks})

    def scope_issue(pos):
        if any(inside(pos,box) for box in package['protected_boxes']):
            return 'SEAM_REPAIR_PROTECTED_POSITION'
        if not inside(pos,task['write_box']):
            return 'SEAM_REPAIR_OUTSIDE_WRITE'

    def writable(pos):
        return scope_issue(pos) is None

    def anchor_state(pos):
        if (writable(pos) or not inside(pos,task['read_box'])
                or not any(inside(pos,box) for box in package['read_boxes'])):
            protocol.error('SCOPE_EXCEEDED','接缝参考锚点必须在任务的只读范围内',details=dict(position=list(pos)))
        return working.model.get(pos)

    reference,states,reference_record = None,None,{}
    matching = None
    if 'reference' in spec:
        request_reference = spec['reference']
        if joint:
            reference,states,records,matching = open_repair_references(
                working.workspace,request_reference,effects,anchor_state=anchor_state)
            reference_record = dict(references_by_check=records)
            if matching is not None:
                reference_record['reference_match'] = matching
        else:
            reference,states,record = open_repair_reference(
                working.workspace,request_reference,effects[keys[0]],anchor_state=anchor_state)
            reference_record = dict(reference=record)
            matching = record.get('match')
    domains,required_positions,unworkable,sites = joint_contact_repair_domains(
        working.model,effects if joint else {None:effects[keys[0]]},
        spec.get('replacements'),writable=writable,reference_states=states,
        scope_issue=scope_issue)
    baselines = {}
    for key,effect in effects.items():
        proof,failure = verify_contact_seam(working.model,effect)
        baselines[key] = proof or failure
    bounds_by_check = {}
    issue_check = next((key for key,before in baselines.items() if before.get('code')==unworkable),None)
    minimum_writes = len(required_positions)
    if not unworkable or unworkable in ('SEAM_REPAIR_NO_ELIGIBLE_EDITS','CONTACT_SEAM_VOID_FILLED'):
        for key,effect in effects.items():
            plan = contact_repair_bounds(working.model,effect,domains,required_positions)
            bounds_by_check[key] = plan.proof
            if not unworkable:
                if plan.issue:
                    unworkable,issue_check = plan.issue,key
                domains,required_positions = plan.domains,plan.required
                minimum_writes = max(minimum_writes,plan.minimum_writes,len(required_positions))
    if not unworkable and minimum_writes>max_writes:
        unworkable = 'SEAM_REPAIR_WRITE_BUDGET'
    revisions = {task['id']:task['revision']}
    attempted, geometric_rejected, truncated = 0,0,False
    issues = [dict(code=unworkable)] if unworkable else []
    if joint and issue_check and issues:
        issues[0]['check'] = issue_check
    if unworkable=='SEAM_REPAIR_WRITE_BUDGET':
        issues[0].update(minimum_writes=minimum_writes,max_writes=max_writes)
    candidates = []
    combinations = () if unworkable else contact_repair_combinations(domains,max_writes,required=required_positions,
                                                                     minimum_writes=minimum_writes)
    for edits in combinations:
        if attempted>=max_trials or len(candidates)>=MAX_LEGAL:
            truncated = True
            break
        attempted += 1
        improved = False
        issue = None
        for key,effect in effects.items():
            geometry,issue = verify_contact_seam(working.model,effect,edits=edits)
            if issue:
                if joint:
                    issue['check'] = key
                break
            before = baselines[key]
            improved |= (geometry['missing_area']<before['missing_area']
                         or geometry.get('intruded_area',0)<before.get('intruded_area',0))
        if issue or not improved:
            geometric_rejected += 1
            if issue and len(issues)<16:
                issues.append(issue)
            continue
        try:
            verified = validate_detail_edits(working,package,task['id'],edits)
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as error:
            if len(issues)<16:
                code = error.kind if isinstance(error,ChangePolicyError) else error.code
                rejected = dict(code=code,positions=[list(p) for p in sorted(edits)])
                if code=='DETAIL_CHECK_FAILED' and isinstance(error,protocol.ProtocolError):
                    details = error.details
                    if details.get('check') and details.get('code'):
                        rejected.update(check=details['check'],check_code=details['code'])
                issues.append(rejected)
            continue
        binding = [package['source_binding'],package['id'],package['revision'],team['fence'],
                   revisions,spec,verified['patches'],verified['model_sha256']]
        if matching is not None:
            binding.append(reference_record if joint else reference_record['reference'])
        candidates.append(dict(**verified,task_patches={task['id']:verified['patches']},
                               candidate_sha256=protocol.fingerprint('contact_seam_repair',binding)))
    candidates.sort(key=lambda row:(len(row['patches']),[p['pos'] for p in row['patches']]))
    incomplete = truncated or unworkable in ('CONTACT_SEAM_UNVERIFIED','CONTACT_SEAM_VOID_UNVERIFIED')
    candidates, selection = pareto_cohort(candidates,objectives,pool_complete=not incomplete)
    status = ('candidates_ready' if candidates else 'no_change_needed' if unworkable=='SEAM_ALREADY_CLOSED'
              else 'budget_exhausted' if truncated else 'evidence_incomplete' if incomplete else 'infeasible')
    if reference is not None:
        reference._unchanged()
    evidence = (dict(checks=keys,baselines=baselines,contact_bounds_by_check=bounds_by_check) if joint
                else dict(check=keys[0],baseline=baselines[keys[0]],contact_bounds=bounds_by_check.get(keys[0],{})))
    return dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                status=status,eligible_positions=len(domains),attempted=attempted,
                required_positions=[list(pos) for pos in required_positions],minimum_writes=minimum_writes,
                repairability=_repairability(sites,required_positions),
                geometry_rejected=geometric_rejected,search_truncated=truncated,
                candidates=candidates,issues=issues,selection=selection,proposal_created=False,approval_created=False,
                **evidence,**reference_record)
