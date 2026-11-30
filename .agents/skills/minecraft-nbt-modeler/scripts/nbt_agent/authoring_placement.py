"""Read-only placement trials and lease-bound patch generation for leaf packages."""
import hmac

from nbt_agent import protocol
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.semantic_placement import resolve
from nbt_composition.working_model import ModelConflict, value_at


def evaluate(workspace, package, working, request):
    from nbt_agent.authoring_tasks import apply_candidate_patch

    plan = request['plan']
    items = [row['id'] for row in plan['items']]
    authorized = {row['id'] for row in package['components']}
    required = {row['id'] for row in package['components'] if row.get('required', True)}
    surfaces = {row['id'] for row in plan.get('surfaces', [])}
    if len(set(items)) != len(items) or set(items) - authorized or set(items) & surfaces:
        raise ValueError('摆件 ID 须唯一、来自工作包已登记构件，且不能与候选面重名')
    if missing := sorted(required - set(items)):
        protocol.error('REQUIRED_COMPONENT_DEFERRED', '摆放计划缺少必做构件', details={'components': missing})

    completed, added, blocker = resolve(workspace, package, working, plan)
    placements = [{k: v for k, v in row.items() if k != 'positions'} for row in completed.values()]
    patches = [dict(pos=list(p), before=value_at(working.model, working.walls, p), after=list(added[p]))
               for p in sorted(added)]
    route_checks = dict(status='not_checked')
    knowledge, contacts = None, []
    if blocker is None:
        if len(patches) > min(32768, working.limits['max_written_positions']):
            blocker = dict(code='WRITE_BUDGET', changed_positions=len(patches))
        else:
            try:
                knowledge, contacts = apply_candidate_patch(workspace, package, working, patches)
                if working.context.get('start') and working.context.get('targets'):
                    reports = [value for _, value in working._declared_host_routes(working.model)]
                    unknown = sum(len(row['unknown_shapes']) for row in reports)
                    route_checks = dict(status='unknown' if unknown else 'passed' if all(r['passed'] for r in reports) else 'failed',
                                        checks=len(reports), passed=sum(row['passed'] for row in reports),
                                        bounded_obstacles=any(row['conservative_obstacles'] for row in reports))
                    if route_checks['status'] != 'passed':
                        blocker = dict(code='ROUTE_UNKNOWN' if unknown else 'ROUTE_FAILED')
                elif working.context.get('route_legs'):
                    blocker = dict(code='ROUTE_CONTEXT_MISSING')
                else:
                    route_checks = dict(status='not_declared')
            except ModelConflict as exc:
                # Full-building route errors can include coordinates beyond the
                # worker's read pages. Return the policy code without those details.
                blocker = dict(code=exc.code)
                if exc.code in ('ROUTE_FAILED', 'ROUTE_LEG_FAILED'):
                    route_checks = dict(status='failed_or_unknown')
            except ChangePolicyError as exc:
                blocker = dict(code=exc.kind, changed_positions=exc.total)
    if blocker is None and any(check['status'] != 'passed' for check in contacts):
        blocker = dict(code='CONTACT_CHECK_FAILED')
    if blocker is None and knowledge and any(check['status'] == 'failed' for check in knowledge['checks']):
        blocker = dict(code='KNOWLEDGE_CHECK_FAILED')
    working._unchanged()
    protocol.check_lease(package, request, required=True)
    proof = None
    if blocker is None:
        payload = ['semantic_placement', request['read_sha256'], package['lease']['fence'], plan, patches]
        proof = hmac.new(package['read_key'].encode('ascii'), protocol.canonical(payload), 'sha256').hexdigest()
    receipt = dict(package_id=package['id'], package_revision=package['revision'],
                   trial_sha256=proof, placements=placements, changed_positions=len(patches),
                   blocker=blocker, ready_to_submit=blocker is None, routes=route_checks,
                   visual_review='pending', game='not_checked')
    if contacts:
        receipt['contacts'] = contacts
    if knowledge:
        receipt['knowledge'] = knowledge
    return patches, receipt


def preview(workspace, run, request):
    from nbt_agent.authoring_tasks import candidate_source

    package, working = candidate_source(workspace, run, request)
    return evaluate(workspace, package, working, request)[1]
