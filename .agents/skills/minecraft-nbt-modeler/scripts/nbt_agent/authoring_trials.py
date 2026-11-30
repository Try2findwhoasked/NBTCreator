"""Preview bounded modelling operations as ordinary fenced authoring patches."""
import hmac
from math import prod

from nbt_agent import protocol
from nbt_composition.change_policy import ChangePolicyError, WriteConflict, change_sets
from nbt_geometry.box_selection import intersect_selection
from nbt_composition.working_model import value_at
from nbt_detail_control import compile_plan, default_settings, simulate_plan
from nbt_review.protection_view import ProtectionConflict
from nbt_selection_edit import compile_operations


OPERATION_KINDS = {'box', 'frame', 'replace', 'paste_component'}


def operation_patches(package, working, groups):
    from nbt_agent.authoring_tasks import check_scope, fields
    if not 1 <= len(groups) <= 8:
        raise ValueError('每次试摆可提交 1～8 组写盒操作')
    size = working.model.size
    operations = []
    for group in groups:
        fields(group, 'write_box operations')
        index, steps = group['write_box'], group['operations']
        if type(index) is not int or not 0 <= index < len(package['write_boxes']):
            protocol.error('WRITE_OUT_OF_SCOPE', '试摆须引用工作包已有的写盒')
        box = package['write_boxes'][index]
        if prod(b - a + 1 for a, b in zip(box['lo'], box['hi'])) > 32768:
            protocol.error('WRITE_BUDGET', '试摆写盒至多 32768 格，请由区域负责人划分局部写盒')
        if not isinstance(steps, list) or not steps or len(operations) + len(steps) > 32:
            raise ValueError('每次试摆须有 1～32 个操作，总数按全部写盒累计')
        if any(not isinstance(row, dict) or row.get('kind') not in OPERATION_KINDS for row in steps):
            raise ValueError('试摆支持 box、frame、replace 和 paste_component 局部操作')
        selection = package.get('write_selection')
        if selection is not None:
            selection = intersect_selection(selection, box)
            if not selection['include']:
                protocol.error('WRITE_OUT_OF_SCOPE', '此写盒没有可写选区')
        operations.extend(compile_operations(steps, box['lo'], box['hi'], size, True, selection))
    config = working._protection_context()
    config['protected_boxes'] = config.get('protected_boxes', []) + package['protected_boxes']
    budget = working._budget()
    config.update(max_changed_blocks=budget, max_written_positions=working.limits['max_written_positions'])
    settings = default_settings()
    settings.update(operations=operations, max_changed_blocks=budget)
    try:
        candidate, walls, _ = simulate_plan(working.model, working.walls, compile_plan(settings, size), config)
    except ProtectionConflict as failure:
        protocol.error('PROTECTED_POSITION', '局部操作触及保护位置',
                       details={'plan_step': failure.details['plan_step'], 'positions': failure.details['positions'][:12]})
    except WriteConflict as failure:
        if failure.details['kind'] == 'outside_selection':
            protocol.error('WRITE_OUT_OF_SCOPE', str(failure), details=failure.details)
        raise
    except ChangePolicyError as failure:
        protocol.error(failure.kind, str(failure), details={'total': failure.total, 'positions': list(failure.positions)[:12]})
    changed, layers = change_sets(working.model.blocks, candidate.blocks, working.walls, walls)
    patches = []
    for p in sorted(changed | layers):
        check_scope(package, p)
        patches.append(dict(pos=list(p), before=value_at(working.model, working.walls, p),
                            after=value_at(candidate, walls, p)))
    return patches


def trial_fingerprint(package, request, patches):
    payload = ['authoring_trial', request['read_sha256'], package['lease']['fence'], patches]
    return hmac.new(package['read_key'].encode('ascii'), protocol.canonical(payload), 'sha256').hexdigest()


def preview(workspace, run, request):
    from nbt_agent.authoring_tasks import candidate_source, evaluate_patch
    package, working = candidate_source(workspace, run, request)
    sample_limit = request.get('sample_limit', 4)
    if not 0 <= sample_limit <= 8:
        raise ValueError('试摆补丁样例数量须为 0～8')
    patches = operation_patches(package, working, request['edit_groups'])
    knowledge, contacts = evaluate_patch(workspace, package, working, patches)
    failures = [row['id'] for row in (knowledge or {}).get('checks', []) if row['status'] == 'failed']
    blockers = ([dict(code='KNOWLEDGE_CHECK_FAILED', checks=failures)] if failures else [])
    contact_failures = [row['id'] for row in contacts if row['status'] != 'passed']
    if contact_failures:
        blockers.append(dict(code='CONTACT_CHECK_FAILED', checks=contact_failures))
    if not patches:
        blockers.append(dict(code='NO_CHANGES'))
    protocol.check_lease(package, request, required=True)
    return dict(package_id=package['id'], package_revision=package['revision'],
                trial_sha256=trial_fingerprint(package, request, patches),
                changed_positions=len(patches), sample=patches[:sample_limit], knowledge=knowledge,
                blockers=blockers, ready_to_submit=not blockers, **({'contacts': contacts} if contacts else {}))
