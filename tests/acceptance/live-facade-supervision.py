"""Exercise a real model reviewer and executor pair through the scoped authoring protocol."""
import argparse
from pathlib import Path
import runpy
import sys
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import box
from concept_study_cases import geometry, prepare
from detail_fixture import render_source, write_json
from nbt_agent.machine import dispatch
from nbt_project import batches
from nbt_refine import read_master
from nbt_review.detail_diagnostics import compare_detail


def run(args):
    workspace = args.output.resolve()
    case, source, camera, reference, regions, size, frozen = prepare('industrial', args.image.resolve(), workspace)
    batch = batches.dispatch(workspace, 'create', {'name': '工业立面实测监理'})
    batch = batches.dispatch(workspace, 'run', dict(id=batch['id'], revision=batch['revision'], stage='authoring'))
    ids = dict(batch_id=batch['id'], run_id=batch['runs'][0]['id'])

    def call(action, session=None, **params):
        request = dict(protocol_version=1, method='authoring.' + action, request_id=uuid4().hex, params=dict(ids, **params))
        reply = dispatch(workspace, request, session=session)
        if not reply['ok']:
            raise RuntimeError(reply['error']['code'] + ' ' + reply['error']['message'])
        return reply['data']

    def lease(package, owner):
        context = dict(package_id=package, package_revision=1)
        receipt = call('claim', owner=owner, ttl_seconds=900, **context)
        return dict(context, lease_token=receipt['lease_token'], fence=receipt['lease']['fence'])

    def issue(parent, spec):
        fields = dict(parent, parent_id=parent['package_id'])
        del fields['package_id']
        return call('issue', run_revision=call('inspect')['revision'], packages=[spec], **fields)

    call('create', mode='image_guided', task='按独立概念立面复位外框和檐口')
    registered = call('bind_reference', run_revision=1, pack=dict(images=[
        dict(id='concept', path='concept.png', sha256=reference['image']['sha256'], kind='concept',
             role='工业立面目标', source=dict(kind='imagegen', independent=True))]))
    grant = box((0, 0, 0), (case['size'][0] - 1, case['size'][1] - 1, 3))
    call('bind_baseline', run_revision=registered['revision'], source=frozen['source'],
         source_sha256=frozen['source_sha256'], spaces=[dict(id='front_area', purpose='立面', box=grant)])
    root = lease('root', '一级负责人')
    issue(root, dict(id='area', write_boxes=[grant], read_boxes=[grant], reference_refs=['concept']))
    region = lease('area', '二级负责人')
    children = [dict(id=row['id'], position=row['bounds'][0], intent='恢复已登记的可见边线') for row in regions]
    scopes = {row['id']: box(*row['bounds']) for row in regions}
    issue(region, dict(id='live_leaf', write_boxes=list(scopes.values()), read_boxes=[grant], reference_refs=['concept'],
                       expected_views=['front'], components=children))
    leaf = lease('live_leaf', '三级负责人')
    opened = call('supervision_open', tasks=[
        dict(id=part+'_worker', components=[part], write_box=scope, read_box=scope)
        for part, scope in scopes.items()], **leaf)
    actors = {row['participant']: row for row in opened['invitations']}
    supervisor = actors['supervisor']
    model = runpy.run_path(str(Path(__file__).with_name('facade-supervision-study.py')))
    log = dict(model=args.model, scope='live scoped package', requests=[])

    def checkpoint(round_name, proposals):
        preview = call('supervision_checkpoint', proposals=proposals, **leaf)
        manifests = {key: render_source(workspace, workspace / preview[key]['source'], camera,
                                        workspace / 'renders' / round_name / key, size=size)
                     for key in ('baseline', 'candidate')}
        detail = compare_detail(workspace, dict(reference=reference, candidate=manifests['candidate'], view='front',
                    regions=regions, output=f'nbt_models/_workspaces/reference-reviews/{round_name}'))
        evidence = call('supervision_evidence', **leaf, checkpoint_sha256=preview['sha256'], manifests=manifests,
                        target=dict(ref='concept'), diagnostic=dict(report=detail['report'], sha256=detail['report_sha256']))
        summary = call('supervision_status', supervisor)
        if summary['evidence_status'] != 'verified' or summary['checkpoint']['evidence'] != evidence:
            raise ValueError('监理未取得本轮核验过的证据')
        log[round_name] = dict(report=detail['report'], validation=preview['validation'])
        return detail, dict(checkpoint_sha256=preview['sha256'], evidence_sha256=evidence['sha256'])

    def reviewer(detail, repaired=False):
        folder = Path(detail['report']).parent
        check = model['_model'](args.codex, args.model,
                  model['_prompt'](True, True, detail) + ('这是返工后的候选，独立核对当前画面。' if repaired else ''),
                  [folder / 'reference.png', folder / 'candidate.png'],
                  model['_schema'](dict(frame=['left', 'right', 'aligned', 'unknown'],
                                        roof=['gap', 'continuous', 'unknown'], note=None)))
        log['requests'].append(dict(role='supervisor', **check))
        write_json(workspace / 'live-trial.json', log)
        return check['response']

    first, evidence = checkpoint('first', {})
    diagnosis = reviewer(first)
    note = diagnosis['note']
    items = [dict(id=part, task_id=part+'_worker', pos=scopes[part]['lo'], state='open', severity='required',
                  note=f"{part} {diagnosis[part]}。{note}", recheck='用原机位与概念图复验')
             for part in scopes if diagnosis[part] in ('left', 'right', 'gap')]
    if {item['id'] for item in items} != set(scopes):
        raise AssertionError('监理未指出两处已植入问题')
    call('supervision_review', supervisor, **evidence, status='needs_changes', note=note, findings=items)
    crops = model['_crops'](workspace, first, regions)
    before = geometry(case, shift=case['direction'], missing=True)
    proposals, combined = {}, []
    for part in scopes:
        actor = actors[part+'_worker']
        inbox = call('supervision_status', actor)['issues']
        if [item['id'] for item in inbox] != [part]:
            raise ValueError('执行者接收到跨写区意见')
        context = call('supervision_context', actor)
        reply = model['_actor'](args.codex, args.model, part,
                                 {part: diagnosis[part], 'note': inbox[0]['note']}, crops[part])
        log['requests'].append(dict(role=part, **reply))
        operation = reply['response']['action']
        if part == 'frame':
            shift = case['direction'] + (1 if operation == 'left' else -1 if operation == 'right' else 0)
            altered = geometry(case, shift=shift, missing=True)
        else:
            altered = geometry(case, shift=case['direction'], missing=operation != 'fill')
        patches = [dict(pos=list(p), before=[before.get(p), False], after=[altered.get(p), False])
                   for p in sorted(before.blocks.keys() | altered.blocks.keys()) if before.get(p) != altered.get(p)]
        result = call('supervision_propose', actor, task_revision=context['revision'],
                      depends_on=context['depends_on'], patches=patches)
        proposals[part+'_worker'] = result['sha256']
        combined.extend(patches)
    final, evidence = checkpoint('repaired', proposals)
    checks = reviewer(final, repaired=True)
    if checks['frame'] != 'aligned' or checks['roof'] != 'continuous':
        raise AssertionError('监理未同意关闭两个返工问题')
    review = call('supervision_review', supervisor, **evidence, status='accepted', note=checks['note'],
                  findings=[dict(issue, state='resolved', note=checks['note']) for issue in items])
    context = call('context', **leaf)
    candidate = call('submit', **leaf, read_sha256=context['read_sha256'], page_receipts=[context['page_receipt']],
                     patches=combined, components=[dict(id=part, status='complete') for part in scopes],
                     supervision_review_sha256=review['sha256'])
    merge = call('plan_merge', **root, run_revision=call('inspect')['revision'],
                 parent_source_sha256=frozen['source_sha256'],
                 candidates=[dict(package_id=candidate['package_id'], sha256=candidate['candidate_sha256'])])
    actual, actual_walls = read_master(workspace / merge['source'])
    expected, expected_walls = read_master(workspace / 'answer.snbt')
    if actual.blocks != expected.blocks or actual_walls != expected_walls:
        raise AssertionError('正式合模与冻结的正确方块状态有差异')
    log.update(review=review, submission=candidate, merge_sha256=merge['merge_sha256'], exact_repair=True)
    write_json(workspace / 'live-trial.json', log)
    return log


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--codex', type=Path, required=True)
    parser.add_argument('--model', default='gpt-6.2-sol')
    args = parser.parse_args()
    data = run(args)
    print(data['merge_sha256'])
