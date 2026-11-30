"""Exercise the scoped semantic placement protocol and reading-room geometry."""
import json
from copy import deepcopy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import Inn, box
from nbt_agent.machine import dispatch
from nbt_assembly import Volume
from nbt_project.batches import sha
from nbt_refine import read_master, save_master


class ReadingRoom(Inn):
    def furnish(self, *, obstacle=None, protected=None):
        self.model = Volume((16, 8, 12))
        self.model.box((0, 0, 0), (15, 0, 11), 'polished_andesite')
        wall = {(x, y, 0) for x in range(16) for y in range(1, 6)}
        for p in wall:
            x, y, _ = p
            self.model.put(p, 'glass' if 3 <= x <= 5 and 3 <= y <= 4 else 'stone_bricks')
        if obstacle:
            self.model.put(*obstacle)
        save_master(self.source, self.model, wall)
        self.parent_hash = sha(self.source)
        (self.source.parents[1] / 'coordinates.json').write_text(json.dumps(dict(
            mode='standalone', openings=[], require_enclosure=False,
            start=[5.5, 1, 10.5], targets={'reading': [7.5, 1, 5.5], 'storage': [11.5, 1, 4.5]})),
            encoding='utf8')
        self.call('create', mode='existing_draft', task='Furnish a reading nook')
        self.call('bind_baseline', run_revision=1, source=str(self.source), source_sha256=self.parent_hash,
                  spaces=[dict(id='reading', purpose='Read and browse books', box=box((1, 1, 1), (14, 5, 10)))],
                  protected_boxes=protected or [])
        root = self.claim('root', owner='lead')
        scope = dict(write_boxes=[box((1, 1, 1), (14, 5, 8))],
                     read_boxes=[box((0, 0, 0), (15, 6, 9))])
        self.issue(root, dict(id='room', **scope))
        region = self.claim('room', owner='region')
        self.spec = dict(id='nook', components=[
            dict(id='desk', intent='Writing', position=[4, 1, 3]),
            dict(id='seat', intent='Sit facing the desk', position=[4, 1, 6]),
            dict(id='light', intent='Light the desk', position=[3, 3, 2]),
            dict(id='books', intent='Browse from the room', position=[10, 1, 2])], **scope)
        issue = self.issue(region, self.spec)
        self.invite = issue['invitations'][0]
        self.leaf = self.claim('nook', owner='component')
        self.root, self.region = root, region
        context = self.call('context', **self.leaf)
        self.binding = dict(read_sha256=context['read_sha256'], page_receipts=[context['page_receipt']])
        return self.leaf

    @staticmethod
    def plan():
        def attach(kind, target, **extra):
            return dict(kind=kind, target=target, **extra)

        return dict(surfaces=[dict(id='floor', face='up', **box((2, 0, 1), (7, 0, 5))),
                              dict(id='wall', face='south', **box((9, 1, 0), (11, 4, 0)))],
                    items=[
                        dict(id='desk', object=dict(kind='table', size=[3, 2, 3], style='open',
                                                    material='spruce_planks', accent='dark_oak_planks'),
                             relation=attach('on', 'floor'), near=[4, 2, 3]),
                        dict(id='seat', object=dict(state='spruce_stairs[facing=north]'),
                             relation=attach('at_use_side', 'desk', gap=1)),
                        dict(id='light', object=dict(state='sea_lantern'),
                             relation=attach('on', 'desk'), near=[3, 3, 2]),
                        dict(id='books', object=dict(kind='shelf', size=[3, 4, 3],
                                                     material='dark_oak_planks', accent='bookshelf'),
                             relation=attach('against', 'wall'))])

    def trial(self, plan=None, error=None):
        return self.call('try_place', error=error, plan=plan or self.plan(), **self.binding, **self.leaf)

    def submit_plan(self, trial, plan=None, error=None):
        return self.call('submit', error=error, plan=plan or self.plan(), trial_sha256=trial['trial_sha256'],
                         **self.binding, **self.leaf)

    def test_furnishes_and_merges_one_scene(self):
        self.furnish()
        trial = self.trial()
        self.assertEqual(trial, self.trial())
        self.assertTrue(trial['ready_to_submit'], trial)
        self.assertEqual(sha(self.source), self.parent_hash)
        self.assertEqual(trial['routes']['status'], 'passed')
        self.assertEqual(trial['visual_review'], 'pending')
        placements = {row['id']: row for row in trial['placements']}
        self.assertEqual(placements['desk']['origin'], [3, 1, 2])
        self.assertEqual(placements['seat']['origin'], [4, 1, 6])
        self.assertEqual(placements['seat']['facing'], 'north')
        self.assertEqual(placements['light']['origin'], [3, 3, 2])
        self.assertEqual(placements['books']['bounds']['lo'], [9, 1, 1])
        self.assertGreater(placements['books']['contact_half_faces']['wall'], 0)
        changed = self.plan()
        changed['items'][2]['near'] = [4, 3, 2]
        self.submit_plan(trial, changed, 'PLACEMENT_TRIAL_CHANGED')
        submitted = self.submit_plan(trial)
        feedback = self.call('brief', section='feedback', **self.region)
        self.assertEqual(feedback['children'][0]['placement'], trial)
        result = self.call('plan_merge', **self.merge_params(self.root, self.select(submitted)))
        candidate, walls = read_master(self.workspace / result['source'])
        self.assertEqual(len(candidate.blocks) - len(self.model.blocks), trial['changed_positions'])
        self.assertEqual(candidate.get((3, 3, 2)), 'minecraft:sea_lantern')
        self.assertIn('facing=south', candidate.get((4, 1, 6)))
        self.assertEqual(candidate.get((10, 3, 1)), 'minecraft:dark_oak_planks')
        self.assertIn(candidate.get((10, 3, 3)), ('air', 'minecraft:air'))
        self.assertIn((3, 3, 0), walls)
        self.assertTrue(result['validation']['whole_model']['routes']['passed'])
        self.assertEqual(result['visual_review'], 'pending')

    def test_backtracks_when_a_later_item_has_only_one_spot(self):
        self.furnish()
        plan = self.plan()
        plan['surfaces'].extend([
            dict(id='flexible', face='up', **box((7, 0, 2), (8, 0, 2))),
            dict(id='fixed', face='up', **box((7, 0, 2), (7, 0, 2))),
        ])
        plan['items'][2:] = [
            dict(id='light', object=dict(state='sea_lantern'),
                 relation=dict(kind='on', target='flexible'), near=[7, 1, 2]),
            dict(id='books', object=dict(state='bookshelf'), relation=dict(kind='on', target='fixed')),
        ]
        trial = self.trial(plan)
        self.assertTrue(trial['ready_to_submit'], trial)
        poses = {row['id']: row['origin'] for row in trial['placements']}
        self.assertEqual(poses['light'], [8, 1, 2])
        self.assertEqual(poses['books'], [7, 1, 2])
        self.assertEqual(trial['routes']['status'], 'passed')
        submitted = self.submit_plan(trial, plan)
        merged = self.call('plan_merge', **self.merge_params(self.root, self.select(submitted)))
        candidate, _ = read_master(self.workspace / merged['source'])
        self.assertEqual(candidate.get((8, 1, 2)), 'minecraft:sea_lantern')
        self.assertEqual(candidate.get((7, 1, 2)), 'minecraft:bookshelf')

    def test_rejects_mixing_submit_input_forms(self):
        self.furnish()
        trial = self.trial()
        self.assertTrue(trial['ready_to_submit'], trial)
        for extra in (dict(components=[]), dict(patches=[]), dict(edit_groups=[])):
            self.call('submit', error='INVALID_REQUEST', plan=self.plan(), trial_sha256=trial['trial_sha256'],
                      **extra, **self.binding, **self.leaf)
        self.submit_plan(trial)

    def test_skips_occupied_and_protected_poses(self):
        self.furnish(obstacle=((4, 1, 6), 'stone'), protected=[box((3, 3, 2), (3, 3, 2))])
        trial = self.trial()
        self.assertTrue(trial['ready_to_submit'], trial)
        placed = {row['id']: row['origin'] for row in trial['placements']}
        self.assertNotEqual(placed['seat'], [4, 1, 6])
        self.assertNotEqual(placed['light'], [3, 3, 2])

    def test_rejects_unknown_support_without_claiming_success(self):
        self.furnish(obstacle=((2, 0, 1), 'oak_fence'))
        plan = self.plan()
        plan['surfaces'][0].update(box((2, 0, 1), (4, 0, 3)))
        trial = self.trial(plan)
        self.assertFalse(trial['ready_to_submit'])
        self.assertIsNone(trial['trial_sha256'])
        self.assertEqual(trial['blocker']['component'], 'desk')
        self.assertIn('UNKNOWN_CLEARANCE', trial['blocker']['rejected'])
        plan = self.plan()
        plan['items'][2]['object']['state'] = 'lantern'
        trial = self.trial(plan)
        self.assertEqual(trial['blocker']['code'], 'UNKNOWN_OBJECT_SHAPE')

    def test_refuses_half_block_gaps(self):
        self.furnish(obstacle=((2, 0, 1), 'stone_slab[type=bottom]'))
        plan = self.plan()
        plan['surfaces'][0].update(box((2, 0, 1), (4, 0, 3)))
        trial = self.trial(plan)
        self.assertEqual(trial['blocker']['rejected'], {'CONTACT_MISSING': 1})

    def test_preflight_blocks_route_destination(self):
        self.furnish()
        plan = self.plan()
        plan['surfaces'][0].update(box((7, 0, 3), (9, 0, 5)))
        plan['surfaces'][1].update(box((11, 1, 0), (13, 4, 0)))
        trial = self.trial(plan)
        self.assertEqual(trial['blocker']['code'], 'ROUTE_FAILED', trial)
        self.assertFalse(trial['ready_to_submit'])

    def test_a_new_lease_requires_a_new_trial(self):
        self.furnish()
        old = self.trial()
        self.call('release', **self.leaf)
        self.leaf = self.claim('nook', owner='new-component')
        context = self.call('context', **self.leaf)
        self.binding = dict(read_sha256=context['read_sha256'], page_receipts=[context['page_receipt']])
        self.submit_plan(old, error='PLACEMENT_TRIAL_CHANGED')
        self.assertNotEqual(old['trial_sha256'], self.trial()['trial_sha256'])

    def test_respects_scope_and_required_components(self):
        self.furnish()
        plan = self.plan()
        plan['items'].pop()
        self.trial(plan, 'REQUIRED_COMPONENT_DEFERRED')
        plan = self.plan()
        plan['surfaces'][0]['hi'][2] = 10
        self.trial(plan, 'VALIDATION_ERROR')
        request = self.request('try_place', plan=self.plan(), **self.binding)
        region_session = dict(self.ids, **self.region)
        self.assertEqual(dispatch(self.workspace, request, session=region_session)['error']['code'],
                         'PACKAGE_ACCESS_DENIED')
        reply = dispatch(self.workspace, request, session=dict(self.ids, **self.leaf))
        self.assertTrue(reply['ok'], reply)
        self.assertTrue(reply['data']['ready_to_submit'], reply)
        stale = dict(self.binding, page_receipts=[])
        self.call('try_place', error='READ_PAGE_REQUIRED', plan=self.plan(), **stale, **self.leaf)
        invalid = deepcopy(self.plan())
        invalid['items'][3]['object']['source'] = 'other.snbt'
        self.trial(invalid, 'VALIDATION_ERROR')


if __name__ == '__main__':
    import unittest
    unittest.main()
