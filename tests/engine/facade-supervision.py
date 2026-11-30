"""Run two scoped facade executors through a real-render supervised repair."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch as mock_patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import Inn, box
from detail_fixture import EAVE, VIEW, WINDOW, annotated_reference, model, render_source, sha, write_json
from nbt_agent.machine import dispatch
from nbt_project import batches
from nbt_refine import read_master
from nbt_review.authoring_supervision import check_evidence
from nbt_review.detail_diagnostics import compare_detail
from nbt_snbt import save_snbt


OUTPUT = None


class FacadeSupervision(Inn):
    def setUp(self):
        if OUTPUT is None:
            temp = tempfile.TemporaryDirectory(prefix='nbt-facade-supervision-')
            self.addCleanup(temp.cleanup)
            self.workspace = Path(temp.name).resolve()
        else:
            self.workspace = OUTPUT.resolve()
            self.workspace.mkdir(parents=True)
        batch = batches.dispatch(self.workspace, 'create', {'name': '窗跨与檐口试验'})
        batch = batches.dispatch(self.workspace, 'run', dict(id=batch['id'], revision=batch['revision'], stage='authoring'))
        self.ids = dict(batch_id=batch['id'], run_id=batch['runs'][0]['id'])

    def actor(self, session, method, **params):
        reply = dispatch(self.workspace, self.request(method, **params), session=session)
        self.assertTrue(reply['ok'], reply)
        return reply['data']

    def test_window_and_eave_share_one_leaf_with_a_reviewed_repair(self):
        target = model('reference')
        baseline = model('damaged')
        # Both renders share exactly the read box; the floor lies outside it.
        granted = box((1, 0, 0), (16, 13, 3))
        source = self.workspace / 'nbt_models' / 'standalone' / 'facade' / 'v01' / 'master' / 'model.snbt'
        source.parent.mkdir(parents=True)
        baseline.box((2, 0, 4), (15, 0, 7), 'stone')
        save_snbt(source, baseline, set())
        self.parent_hash = sha(source)
        write_json(source.parents[1] / 'coordinates.json', dict(
            mode='standalone', openings=[], openings_policy='optional', require_enclosure=False,
            require_routes=True, start=[3.5, 1, 6.5], targets={'far_end': [14.5, 1, 6.5]}))
        target_source = self.workspace / 'target.snbt'
        save_snbt(target_source, target, set())
        camera = self.workspace / 'front.json'
        write_json(camera, [VIEW])
        design = render_source(self.workspace, target_source, camera, self.workspace / 'views' / 'target')
        picture = self.workspace / 'views' / 'target' / 'front.png'
        self.call('create', mode='image_guided', task='恢复窗套位置和中段檐口')
        reference = self.call('bind_reference', run_revision=1, pack=dict(images=[
            dict(id='front_target', path=picture.relative_to(self.workspace).as_posix(), sha256=sha(picture),
                 kind='orthographic', role='受控立面目标', source=dict(kind='synthetic_renderer'))]))
        self.call('bind_baseline', run_revision=reference['revision'], source=str(source), source_sha256=self.parent_hash,
                  spaces=[dict(id='facade', purpose='立面', box=granted)],
                  protected_boxes=[box((2, 0, 4), (15, 0, 7))])
        root = self.claim('root', '全楼负责人')
        self.call('heartbeat', ttl_seconds=240, **root)
        window_box = box((4, 3, 1), (13, 10, 2))
        eave_box = box((1, 11, 0), (16, 13, 2))
        self.issue(root, dict(id='front_area', write_boxes=[granted], read_boxes=[granted], reference_refs=['front_target']))
        region = self.claim('front_area', '区域负责人')
        self.issue(region, dict(id='facade_components', write_boxes=[window_box, eave_box], read_boxes=[granted],
                   reference_refs=['front_target'], expected_views=['front'], components=[
                       dict(id='window', intent='窗套和洞口对齐', position=[5, 4, 2]),
                       dict(id='eave', intent='补齐三道檐口', position=[8, 11, 2])]))
        leaf = self.claim('facade_components', '构件包负责人')
        self.call('heartbeat', ttl_seconds=240, **leaf)
        opened = self.call('supervision_open', **leaf, tasks=[
            dict(id='window_worker', components=['window'], write_box=window_box, read_box=window_box),
            dict(id='eave_worker', components=['eave'], write_box=eave_box, read_box=eave_box)])
        actors = {row['participant']: row for row in opened['invitations']}
        supervisor = actors['supervisor']
        self.assertEqual(self.actor(supervisor, 'supervision_status')['references'][0]['ref'], 'front_target')

        def propose(name, patches):
            worker = actors[name]
            context = self.actor(worker, 'supervision_context')
            return self.actor(worker, 'supervision_propose', task_revision=context['revision'],
                              depends_on=context['depends_on'], patches=patches)['sha256']

        def patch(position, value):
            return dict(pos=list(position), before=[baseline.get(position), False], after=[value, False])

        edits = [patch(p, target.get(p)) for p in sorted(baseline.blocks.keys() | target.blocks.keys())
                 if baseline.get(p) != target.get(p) and p[1] > 0]
        eave_edits = [row for row in edits if row['pos'][1] >= 11]
        window_edits = [row for row in edits if row['pos'][1] < 11]
        proposed = dict(window_worker=propose('window_worker', [patch((8, 4, 2), 'minecraft:spruce_planks')]),
                        eave_worker=propose('eave_worker', eave_edits))

        def evidence(round_name, *, concept=False):
            checkpoint = self.call('supervision_checkpoint', **leaf, proposals=proposed)
            self.assertEqual(checkpoint['validation']['required_routes'], 'passed')
            renders = {key: render_source(self.workspace, self.workspace / checkpoint[key]['source'],
                       camera, self.workspace / 'views' / round_name / key) for key in ('baseline', 'candidate')}
            reference = annotated_reference(self.workspace, picture) if concept else design
            detail = compare_detail(self.workspace, dict(reference=reference, candidate=renders['candidate'], view='front',
                        regions=[WINDOW, EAVE], output=f'nbt_models/_workspaces/reference-reviews/{round_name}'))
            target = dict(ref='front_target') if concept else dict(design, ref='front_target')
            bound = self.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'], manifests=renders,
                              diagnostic=dict(report=detail['report'], sha256=detail['report_sha256']),
                              target=target)
            return detail, dict(checkpoint_sha256=checkpoint['sha256'], evidence_sha256=bound['sha256']), renders

        search = dict(nodes=[dict(id='window_trim', box=[[5, 4, 2], [5, 4, 2]], variants=[
                      dict(id='slab', blocks=[[[5, 4, 2], 'stone_slab[type=bottom]']]),
                      dict(id='solid', blocks=[[[5, 4, 2], 'spruce_planks']])])],
                      hosts={'wall': [[5, 4, 3], [5, 4, 3]]},
                      contacts=[dict(part='window_trim', target='wall', face='south')])
        first, context, first_renders = evidence('first')
        self.assertEqual([row['status'] for row in first['regions']], ['shifted', 'matched'])
        genuine = Path(first['report'])
        forged = genuine.with_name('forged-levels.json')
        altered = json.loads(genuine.read_bytes())
        altered['regions'][0]['detail_level']['bands'][0].update(status='too_much', delta=.9)
        write_json(forged, altered)
        inputs = dict(leaf, manifests=first_renders, checkpoint_sha256=context['checkpoint_sha256'],
                      target=dict(design, ref='front_target'))
        forged_binding = dict(report=str(forged), sha256=sha(forged))
        self.call('supervision_evidence', **inputs, diagnostic=forged_binding, error='EVIDENCE_INVALID')
        self.assertEqual(self.call('supervision_status', **leaf)['checkpoint']['evidence']['sha256'],
                         context['evidence_sha256'])
        # A checkpoint created by an older build may already contain such a report.
        def legacy_check(*args, **kwargs):
            return check_evidence(*args)

        with mock_patch('nbt_review.authoring_supervision.check_evidence', side_effect=legacy_check):
            legacy = self.call('supervision_evidence', **inputs, diagnostic=forged_binding)
        self.call('supervision_detail_search', **leaf, search=search, task_map=dict(window_trim='window_worker'),
                  feedback=dict(checkpoint_sha256=context['checkpoint_sha256'], evidence_sha256=legacy['sha256'],
                                nodes=dict(window_trim=dict(region='window', variants=dict(
                                    solid=dict(action='reduce', bands=[[1, 2]]))))), error='EVIDENCE_INVALID')
        restored = self.call('supervision_evidence', **inputs,
                             diagnostic=dict(report=first['report'], sha256=first['report_sha256']))
        self.assertEqual(restored['sha256'], context['evidence_sha256'])
        forged.unlink()
        observation = dict(id='align-window', task_id='window_worker', pos=[5, 4, 2], state='open', severity='required',
                           note='窗套比参考沿全局 +X 偏一格。', recheck='同机位核对窗套与洞口。')
        self.actor(supervisor, 'supervision_review', **context, status='needs_changes',
                   note='檐口复验通过，窗套需要复位。', findings=[observation])
        self.assertEqual(self.actor(actors['window_worker'], 'supervision_status')['issues'][0]['id'], 'align-window')
        self.assertEqual(self.actor(actors['eave_worker'], 'supervision_status')['issues'], [])
        proposed['window_worker'] = propose('window_worker', window_edits)
        final, context, _ = evidence('repaired', concept=True)
        self.assertEqual([row['status'] for row in final['regions']], ['matched', 'matched'])
        options = self.call('supervision_detail_search', **leaf, search=search,
                            task_map=dict(window_trim='window_worker'),
                            feedback=dict(context, nodes=dict(window_trim=dict(
                                region='window', variants=dict(solid=dict(action='add', bands=[[1, 2]]))))))
        self.assertEqual(options['status'], 'candidates_ready')
        self.assertEqual(len(options['candidates']), 2)
        self.assertEqual(options['feedback']['mappings'][0]['status'], 'advisory')
        self.assertEqual(options['feedback']['mappings'][0]['preferred'], [])
        review = self.actor(supervisor, 'supervision_review', **context, status='accepted',
                            note='原机位核对窗套与檐口，几何边缘均匹配。',
                            findings=[dict(observation, state='resolved', note='窗套已沿原方向复位。')])
        read = self.call('context', **leaf)
        submitted = self.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=[read['page_receipt']],
                    patches=edits, components=[dict(id=id, status='complete') for id in ('window', 'eave')],
                    supervision_review_sha256=review['sha256'])
        merge = self.call('plan_merge', **self.merge_params(root, self.select(submitted)))
        merged, _ = read_master(self.workspace / merge['source'])
        self.assertEqual(merged.get((10, 0, 6)), 'minecraft:stone')
        self.assertTrue(all(merged.get(pos) == state for pos, state in target.blocks.items()))
        write_json(self.workspace / 'supervision-trial.json', dict(
            kind='scripted_integration', first=first['report'], repaired=final['report'],
            review=review, submission=submitted, merge_sha256=merge['merge_sha256'], protected_floor='preserved',
            model_benchmark=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    args, remaining = parser.parse_known_args()
    OUTPUT = args.output
    unittest.main(argv=[sys.argv[0], *remaining])
