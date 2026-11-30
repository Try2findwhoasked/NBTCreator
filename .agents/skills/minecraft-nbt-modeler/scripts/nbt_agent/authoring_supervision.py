"""Package-local collaboration with separate worker and reviewer capabilities."""
import hashlib
import hmac
from pathlib import Path
import tempfile
from uuid import uuid4

from nbt_agent import protocol
from nbt_agent.authoring_tasks import boxes, check_scope, fields, overlaps, owned
from nbt_assembly import Volume
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import model_hash, point, value_at
from nbt_model import AIR_NAMES
from nbt_project.authoring_runs import check_references, identifier, open_baseline
from nbt_project.prompts import inside as workspace_path
from nbt_refine import read_master
from nbt_selection_edit import encode_context
from nbt_snbt import save_snbt


MANAGER_ACTIONS = ('supervision_open', 'supervision_status', 'supervision_checkpoint',
                   'supervision_evidence', 'supervision_review', 'supervision_rotate',
                   'supervision_detail_search', 'supervision_alignment_followup', 'supervision_shape_followup',
                   'supervision_relief_followup', 'supervision_material_preview', 'supervision_reference_preview')
REVIEWER_ACTIONS = ('supervision_status', 'supervision_review')
WORKER_ACTIONS = ('supervision_status', 'supervision_context', 'supervision_propose')
MAX_PATCHES = 32768
SUPERVISOR = 'supervisor'


def _credential(token):
    return hashlib.sha256(token.encode('utf8')).hexdigest()


def _new_participant(run, package, name, digest_by_actor):
    token = uuid4().hex
    digest_by_actor[name] = _credential(token)
    return dict(batch_id=run['batch_id'], run_id=run['id'], package_id=package['id'],
                package_revision=package['revision'], fence=package['lease']['fence'],
                participant=name, participant_token=token)


def _denied(message):
    protocol.error('SUPERVISION_ACCESS_DENIED', message)


def participant_actions(run, session):
    """Authorize host-scoped capabilities without exposing the owner lease."""
    name = session.get('participant')
    token = session.get('participant_token')
    package = (run or {}).get('packages', {}).get(session.get('package_id'))
    if not package or not isinstance(name, str) or not isinstance(token, str):
        _denied('无效的包内会话')
    team = package.get('supervision')
    lease = package.get('lease') or {}
    if (not team or package['status'] != 'in_progress' or not protocol.lease_active(package)
            or package['revision'] != session.get('package_revision')
            or not lease.get('fence') == team['fence'] == session.get('fence')
            or (run['batch_id'], run['id']) != (session.get('batch_id'), session.get('run_id'))):
        _denied('包内会话对应的三级租约或工作包修订已失效')
    expected = team['actor_digests'].get(name)
    if not expected or not hmac.compare_digest(_credential(token), expected):
        _denied('包内会话凭据已失效')
    return REVIEWER_ACTIONS if name == SUPERVISOR else WORKER_ACTIONS


def scoped_participant(run, action, request, session):
    if action not in participant_actions(run, session):
        _denied('当前包内角色无权执行此动作')
    if any(request[key] != session.get(key) for key in ('batch_id', 'run_id', 'package_id', 'package_revision')):
        _denied('包内会话仅能访问绑定的三级包')
    if 'lease_token' in request or 'fence' in request:
        _denied('包内参与者使用各自的会话凭据')
    return action, dict(request, _participant=session['participant'], _team_fence=session['fence'])


def _task_specs(package, records):
    if not 1 <= len(records) <= 16:
        raise ValueError('包内需要 1～16 个执行任务')
    tasks = {}
    components = {item['id']: item for item in package['components']}
    assigned = set()
    for spec in records:
        fields(spec, 'id components write_box read_box depends_on')
        key = identifier(spec['id'])
        if key == SUPERVISOR or key in tasks:
            raise ValueError('执行任务编号重复或为保留编号')
        write, = boxes([spec['write_box']], package['write_boxes'])
        read, = boxes([spec['read_box']], package['read_boxes'])
        boxes([write], [read])
        if any(overlaps(write, task['write_box']) for task in tasks.values()):
            protocol.error('SUPERVISION_WRITE_OVERLAP', '同一方块只能分配给一个执行任务')
        ids, depends = spec['components'], spec.get('depends_on', [])
        if (not isinstance(ids, list) or not ids or len(ids) != len(set(ids))
                or any(name not in components or name in assigned or not inside(components[name]['position'], write)
                       for name in ids)
                or not isinstance(depends, list) or len(depends) != len(set(depends))):
            raise ValueError('每个构件须唯一分配给覆盖其位置的执行者')
        assigned.update(ids)
        tasks[key] = dict(id=key, components=ids, write_box=write, read_box=read, depends_on=depends,
                          revision=0, proposal=None)
    if assigned != components.keys():
        raise ValueError('包内任务须覆盖三级包登记的所有构件')
    pending = set(tasks)
    ordered = {}
    while pending:
        ready = sorted(key for key in pending if set(tasks[key]['depends_on']) <= ordered.keys())
        if not ready:
            protocol.error('SUPERVISION_DEPENDENCY', '包内依赖须引用有效任务并且无环')
        for key in ready:
            ordered[key] = tasks[key]
            pending.remove(key)
    for task in ordered.values():
        for writer in ordered.values():
            if (task['id'] != writer['id'] and overlaps(task['read_box'], writer['write_box'])
                    and writer['id'] not in task['depends_on']):
                protocol.error('SUPERVISION_DEPENDENCY', '读取其他执行任务的写区时须显式声明依赖')
    return ordered


def _open(run, package, request):
    current = package.get('supervision')
    if current and current['fence'] == request['fence']:
        protocol.error('SUPERVISION_ALREADY_OPEN', '当前三级租约已有包内会话')
    tasks = _task_specs(package, request['tasks'])
    team = dict(fence=request['fence'], tasks=tasks, actor_digests={}, checkpoint=None, issues={}, reviews=[])
    package['supervision'] = team
    sessions = [_new_participant(run, package, key, team['actor_digests']) for key in (SUPERVISOR, *tasks)]
    return dict(status='open', invitations=sessions, tasks=list(tasks))


def _dependencies(team, task, checked=None):
    checked = set() if checked is None else checked
    result = {}
    for key in task['depends_on']:
        earlier = team['tasks'][key]
        if key not in checked:
            if not earlier['proposal'] or earlier['proposal']['depends_on'] != _dependencies(team, earlier, checked):
                protocol.error('SUPERVISION_DEPENDENCY', '前置任务需要当前有效的提案', details={'task_id': key})
            checked.add(key)
        result[key] = earlier['proposal']['sha256']
    return result


def _context(working, package, team, actor):
    task = team['tasks'][actor]
    dependencies = _dependencies(team, task)
    box = task['read_box']
    selection = encode_context(working.model, working.walls, box['lo'], box['hi'], exact_states=True)
    # Return only the predecessor's changes visible inside this worker's read box.
    updates = [row for key in dependencies for row in team['tasks'][key]['proposal']['patches']
               if inside(row['pos'], box)]
    working._unchanged()
    return dict(task_id=actor, revision=task['revision'], write_box=task['write_box'], read_box=box,
                selection=selection, dependency_updates=updates, depends_on=dependencies,
                components=[item for item in package['components'] if item['id'] in task['components']])


def _propose(working, package, team, actor, request):
    task = team['tasks'][actor]
    if request['task_revision'] != task['revision']:
        protocol.error('REVISION_CONFLICT', '执行提案已更新', details={'current': task['revision']})
    dependencies = _dependencies(team, task)
    if request['depends_on'] != dependencies:
        protocol.error('SUPERVISION_DEPENDENCY', '前置提案已变化，请重读工作区')
    patches = request['patches']
    unchanged = request.get('unchanged',False)
    if type(unchanged) is not bool or unchanged and patches:
        raise ValueError('unchanged 表示明确提交零写入提案')
    if (not patches and not unchanged) or len(patches)>min(MAX_PATCHES,working.limits['max_written_positions']):
        protocol.error('WRITE_BUDGET', '补丁长度超出上限或为空')
    positions = set()
    for row in patches:
        fields(row, 'pos before after')
        pos = point(row['pos'])
        check_scope(package, pos)
        if not inside(pos, task['write_box']):
            protocol.error('WRITE_OUT_OF_SCOPE', '补丁超出当前执行任务写区', details={'pos': list(pos)})
        if pos in positions or row['before'] == row['after']:
            raise ValueError('每个补丁坐标须唯一且须有实际变化')
        for pair in (row['before'], row['after']):
            if (not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
                    or type(pair[1]) is not bool or (pair[0] in AIR_NAMES and pair != ['minecraft:air', False])):
                raise ValueError('补丁值须为 [方块状态, 墙层]')
        if row['before'] != value_at(working.model, working.walls, pos):
            protocol.error('OLD_VALUE_CONFLICT', '补丁旧值与冻结基线不一致', details={'pos': list(pos)})
        positions.add(pos)
    working._unchanged()
    task['revision'] += 1
    proposal = dict(revision=task['revision'], depends_on=dependencies, patches=sorted(patches, key=lambda row: row['pos']))
    proposal['sha256'] = protocol.fingerprint('authoring_supervision_proposal', [actor, team['fence'], proposal])
    task['proposal'] = proposal
    team['checkpoint'] = None
    return dict(task_id=actor, revision=task['revision'], sha256=proposal['sha256'], changed_positions=len(positions))


def _scoped_source(workspace, folder, model, walls, read_boxes):
    from nbt_project.batches import sha
    visible = Volume(model.size)
    for position, state in model.blocks.items():
        if any(inside(position, box) for box in read_boxes):
            visible.put(position, state)
    visible_walls = set(visible.blocks).intersection(walls)
    identity = model_hash(visible, visible_walls)
    destination = workspace_path(workspace, folder / (identity + '.snbt'))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        stage = Path(temporary) / 'source.snbt'
        save_snbt(stage, visible, visible_walls)
        if model_hash(*read_master(stage)) != identity:
            raise ValueError('局部候选回读不一致')
        if destination.exists():
            if sha(destination) != sha(stage):
                protocol.error('EVIDENCE_CHANGED', '原局部预览文件已变化')
        else:
            stage.replace(destination)
    return dict(source=destination.relative_to(workspace).as_posix(), source_sha256=sha(destination))


def _checkpoint(workspace, folder, working, package, team, request):
    from nbt_building.detail_bearing import BearingBaseline, audit_bearing, enforce_bearing
    from nbt_building.fixture_support import FixtureSupportBaseline, enforce_fixture_support
    from nbt_building.stair_states import audit_stair_updates, enforce_stair_updates
    from nbt_building.wall_states import audit_wall_updates, enforce_wall_updates
    from nbt_connections import audit_fence_updates, audit_pane_updates, enforce_fence_updates, enforce_pane_updates

    requested = request['proposals']
    if set(requested) - team['tasks'].keys():
        raise ValueError('检查点只可使用当前工作包的执行提案')
    patches, origins = [], {}
    for key, sha256 in requested.items():
        task = team['tasks'][key]
        proposal = task['proposal']
        dependencies = _dependencies(team, task)
        if not proposal or proposal['sha256'] != sha256 or proposal['depends_on'] != dependencies:
            protocol.error('SUPERVISION_PROPOSAL_CHANGED', '执行提案或依赖已变化', details={'task_id': key})
        if any(requested.get(name) != digest for name, digest in dependencies.items()):
            protocol.error('SUPERVISION_DEPENDENCY', '检查点须包含实际使用的前置提案')
        patches.extend(proposal['patches'])
        origins.update({point(row['pos']): key for row in proposal['patches']})
    if len(patches) > min(MAX_PATCHES, working.limits['max_written_positions']):
        protocol.error('WRITE_BUDGET', '包内候选并集超出写入上限')
    patches.sort(key=lambda row: row['pos'])
    before_model, before_walls = working.model, working.walls
    try:
        if patches:
            working.patch(patches)
        full_validation = working.validate()
    except ChangePolicyError as exc:
        protocol.error(exc.kind, str(exc), details={'total': exc.total, 'positions': list(exc.positions)[:32]})
    validation = {key: full_validation[key] for key in ('block_states', 'bounds', 'game', 'design')}
    validation['required_routes'] = 'passed' if working.context.get('require_routes') else 'not_declared'
    complete = set(requested) == team['tasks'].keys()
    if complete:
        stairs = enforce_stair_updates(before_model, working.model, origins, read_boxes=package['read_boxes'])
        if stairs:
            validation['stair_updates'] = stairs
        bearing = enforce_bearing(before_model, working.model, origins, read_boxes=package['read_boxes'])
        if bearing:
            validation['detail_bearing'] = bearing
    else:
        visible = lambda pos: any(inside(pos, box) for box in package['read_boxes'])
        stairs, failure = audit_stair_updates(before_model, working.model, origins, visible=visible)
        if stairs or failure:
            validation['stair_updates'] = dict(status='pending_components')
            if failure:
                validation['stair_updates']['provisional_drift'] = failure
        bearing, failure = audit_bearing(BearingBaseline(before_model), working.model, origins, visible=visible)
        if bearing or failure:
            validation['detail_bearing'] = dict(status='pending_components')
            if failure:
                validation['detail_bearing']['provisional_failure'] = failure
    if package.get('detail_checks'):
        if complete:
            from nbt_building.detail_requirements import enforce_detail_checks
            validation['detail_checks'] = enforce_detail_checks(package, before_model, working.model,
                                                                start=working.context.get('start'))
        else:
            validation['detail_checks'] = 'pending_components'
    for key,audit,enforce in (('pane_updates',audit_pane_updates,enforce_pane_updates),
                              ('fence_updates',audit_fence_updates,enforce_fence_updates),
                              ('wall_updates',audit_wall_updates,enforce_wall_updates)):
        if complete:
            proof = enforce(before_model,working.model,origins,read_boxes=package['read_boxes'])
            if proof:
                validation[key] = proof
        else:
            proof,failure = audit(before_model,working.model,origins,visible=visible)
            if proof or failure:
                validation[key] = dict(status='pending_components')
                if failure:
                    validation[key]['provisional_drift'] = failure
    start = working.context.get('start')
    if complete:
        fixtures = enforce_fixture_support(before_model, working.model, origins, start=start,
                                           read_boxes=package['read_boxes'])
        if fixtures:
            validation['fixture_support'] = fixtures
    else:
        fixtures, failure = FixtureSupportBaseline(before_model,start).audit(working.model,origins,visible=visible)
        if fixtures or failure:
            validation['fixture_support'] = dict(status='pending_components')
            if failure:
                validation['fixture_support']['provisional_failure'] = failure
    identity = protocol.fingerprint('authoring_supervision_checkpoint', [
        package['source_binding'], package['id'], package['revision'], team['fence'], requested, patches])
    target = folder / 'supervision' / package['id'] / identity
    baseline = _scoped_source(workspace, target, before_model, before_walls, package['read_boxes'])
    candidate = _scoped_source(workspace, target, working.model, working.walls, package['read_boxes'])
    working._unchanged()
    previous = team.get('checkpoint')
    if previous and previous['sha256'] == identity:
        return previous
    checkpoint = dict(sha256=identity, proposals=requested, changed_positions=len(patches), baseline=baseline,
                      candidate=candidate, model_sha256=full_validation['model_sha256'], validation=validation)
    team['checkpoint'] = checkpoint
    return checkpoint


def summary(package, *, with_sources=False, worker=None):
    team = package.get('supervision')
    if not team:
        return None
    checkpoint = team['checkpoint']
    status = ('open' if protocol.lease_active(package) and package['lease']['fence'] == team['fence']
              else 'submitted' if package['status'] in ('submitted', 'checked', 'adopted') else 'expired')
    tasks = [dict(id=key, revision=task['revision'], depends_on=task['depends_on'],
                  proposal_sha256=(task['proposal'] or {}).get('sha256')) for key, task in team['tasks'].items()
             if worker is None or key == worker]
    scope = (
        (checkpoint or {}).get('sha256'),
        ((checkpoint or {}).get('evidence') or {}).get('sha256'),
    )
    def is_current(item):
        return (item['checkpoint_sha256'], item['evidence_sha256']) == scope

    issues = [dict(item, current=is_current(item)) for item in team.get('issues', {}).values()
              if worker is None or item.get('owner') == worker]
    if checkpoint and not with_sources:
        checkpoint = {key: checkpoint[key] for key in ('sha256', 'changed_positions')}
    last = next(reversed(team['reviews']), None) if team.get('reviews') else None
    if last:
        keys = last.keys() if with_sources else ('status', 'checkpoint_sha256', 'sha256', 'actor')
        last = dict({key: last[key] for key in keys}, current=is_current(last))
    return dict(status=status, tasks=tasks, checkpoint=checkpoint, issues=issues, review=last)


def inspected_summary(workspace, package, *, with_sources=False, worker=None, references_current=True):
    result = summary(package, with_sources=with_sources, worker=worker)
    checkpoint = (package.get('supervision') or {}).get('checkpoint')
    if not checkpoint or not checkpoint.get('evidence'):
        return result
    from nbt_review.authoring_supervision import check_evidence, detail_summary
    try:
        if not references_current:
            raise ValueError('冻结的参考图已变化')
        evidence = checkpoint['evidence']
        check_evidence(workspace, package, checkpoint, evidence)
        detail = detail_summary(workspace, evidence) if worker is None else None
    except (OSError, ValueError, KeyError, TypeError):
        result['evidence_status'] = 'changed'
        if result['review']:
            result['review']['current'] = False
        for issue in result['issues']:
            issue['current'] = False
    else:
        result['evidence_status'] = 'verified'
        if detail:
            result['detail'] = detail
    return result


def dispatch(workspace, folder, run, action, request):
    actor = request.get('_participant')
    if actor is None and action not in MANAGER_ACTIONS:
        _denied('执行者须使用独立的包内会话')
    package = run['packages'][request['package_id']] if actor else owned(run, request)
    if package['depth'] != 3 or package['status'] != 'in_progress':
        _denied('包内监理仅适用于已领取的第三级工作包')
    check_references(workspace, run)
    working = open_baseline(workspace, run)
    if action == 'supervision_open':
        return _open(run, package, request)
    team = package.get('supervision')
    if not team or team['fence'] != package['lease']['fence']:
        _denied('当前三级租约没有包内会话')
    if action == 'supervision_detail_search':
        from nbt_agent.authoring_detail_search import search_package_details
        result = search_package_details(workspace, working, package, team, request)
        if not protocol.lease_active(package):
            _denied('细部搜索期间三级租约已失效')
        check_references(workspace, run)
        return result
    if action == 'supervision_status':
        result = inspected_summary(workspace, package, with_sources=actor is None or actor == SUPERVISOR,
                                   worker=actor if actor in team['tasks'] else None)
        if actor == SUPERVISOR:
            from nbt_agent.authoring_views import references_for
            from nbt_review.reference_pack import crop_evidence
            rows = references_for(run, package['reference_refs'])
            for row in rows:
                if ':' in row['ref']:
                    row['image'] = crop_evidence(workspace, folder, row['image'], row['image']['crops'][0])
            result['references'] = rows
        return result
    if action == 'supervision_rotate':
        name = request['participant_id']
        if name not in team['actor_digests']:
            _denied('只能更换当前包内参与者')
        return _new_participant(run, package, name, team['actor_digests'])
    if action == 'supervision_context':
        return _context(working, package, team, actor)
    if action == 'supervision_propose':
        return _propose(working, package, team, actor, request)
    if action == 'supervision_checkpoint':
        checkpoint = _checkpoint(workspace, folder, working, package, team, request)
        check_references(workspace, run)
        return checkpoint
    if action in ('supervision_evidence', 'supervision_review'):
        from nbt_review.authoring_supervision import bind_evidence, record_review
        if action == 'supervision_evidence':
            return bind_evidence(workspace, run, package, team, request)
        return record_review(workspace, run, package, team, request, actor or 'manager')
    _denied('未知的包内操作')


def verify_submission(workspace, package, request, patches):
    team = package.get('supervision')
    if not team:
        return None
    from nbt_review.authoring_supervision import check_evidence
    checkpoint = team['checkpoint']
    review = team['reviews'][-1] if team.get('reviews') else None
    if (team['fence'] != request['fence'] or not checkpoint or not review
            or review['status'] != 'accepted' or len(checkpoint['proposals']) != len(team['tasks'])
            or review['checkpoint_sha256'] != checkpoint['sha256']
            or review['sha256'] != request.get('supervision_review_sha256')
            or review['evidence_sha256'] != (checkpoint.get('evidence') or {}).get('sha256')):
        protocol.error('SUPERVISION_REVIEW_REQUIRED', '采用包内监理的正式提交需要当前完整候选的复验回执')
    selected = [row for name in checkpoint['proposals'] for row in team['tasks'][name]['proposal']['patches']]
    if sorted(selected, key=lambda row: row['pos']) != sorted(patches, key=lambda row: row['pos']):
        protocol.error('SUPERVISION_PROPOSAL_CHANGED', '正式提交补丁与已经复验的局部候选不一致')
    check_evidence(workspace, package, checkpoint, checkpoint['evidence'])
    return dict(checkpoint_sha256=checkpoint['sha256'], review_sha256=review['sha256'],
                evidence_sha256=review['evidence_sha256'])
