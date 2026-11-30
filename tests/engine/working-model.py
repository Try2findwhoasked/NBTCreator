"""Whole-host composition, three-way updates and immutable draft publication."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / '.agents/skills/minecraft-nbt-modeler/scripts'
sys.path.insert(0, str(SCRIPTS))
from nbt_composition.working_model import WorkingModel, ModelConflict, model_hash, value_at, verify_version, file_hash
from nbt_refine import read_master


def block_recipe(width=2, material='stone', wall=False):
    return dict(tool='structure', arguments=dict(name='可替换嵌板', size=[width, 2, 1], anchor=[0, 0, 0],
        operations=[dict(kind='box', label='实际嵌板', classification='wall' if wall else 'body',
            lo=[0, 0, 0], hi=[width-1, 1, 0], state=material)]))


class WorkingModels(unittest.TestCase):
    def test_synthesized_bearing_fits_two_block_gap_and_replays_protection(self):
        context = dict(mode='standalone',openings=[],start=[2.5,2,3.5],
                       targets={'walk':[5.5,2,3.5]},require_routes=True)
        m = self.new(context=context)
        m.model.box((2,1,3),(7,1,3),'stone')
        m.model.box((7,2,3),(7,4,3),'stone')
        m.model.put((4,4,3),'spruce_slab[type=top]')
        m.open_declared()
        before = m.model.fingerprint()
        self.assertEqual(m.support_audit(synthesize=dict(max_gap=1))['synthesis']['status'],'no_verified_repair')
        report = m.support_audit(synthesize=dict(slab='dark_oak_slab',stair='dark_oak_stairs'))
        self.assertEqual(report['counts']['disconnected'],1)
        slab,stepped = report['synthesis']['profiles']
        for profile in (slab,stepped):
            one, = profile['candidates']
            self.assertEqual([row['pos'] for row in one['patches']],[[5,4,3],[6,4,3]])
            self.assertEqual(one['contacts'][0]['wall'],[7,4,3])
            self.assertTrue(one['validation']['whole_routes_passed'])
        stair = stepped['candidates'][0]
        self.assertIn('type=top',stair['patches'][0]['after'][0])
        self.assertIn('facing=east,half=top',stair['patches'][1]['after'][0])
        self.assertEqual(m.model.fingerprint(),before)
        m.context['protected_boxes']=[dict(lo=[6,4,3],hi=[6,4,3])]
        denied = m.support_audit(synthesize={})['synthesis']
        self.assertEqual(denied['status'],'no_verified_repair')
        self.assertTrue(all(row['rejected']=={'PROTECTED_SPACE':1} for row in denied['profiles']))
        del m.context['protected_boxes']
        self.assertEqual(m.patch(stair['patches'])['model_sha256'],stair['model_sha256'])
        self.assertEqual(m.support_audit()['counts']['disconnected'],0)

    def test_synthesized_bearing_rejects_a_bridge_that_blocks_a_required_route(self):
        m = self.new(context=dict(mode='standalone',openings=[],start=[2.5,2,5.5],
                                  targets={'east':[9.5,2,5.5]},require_routes=True))
        m.model.box((2,1,5),(10,1,5),'stone')
        m.model.box((6,1,6),(6,3,6),'stone')
        m.model.put((6,3,4),'spruce_slab[type=top]')
        m.open_declared()
        self.assertTrue(m.validate()['whole_model']['routes']['passed'])
        result = m.support_audit(synthesize={})['synthesis']
        self.assertEqual(result['status'],'no_verified_repair')
        self.assertTrue(all(row['rejected']=={'ROUTE_FAILED':1} for row in result['profiles']))
        self.assertEqual(m.model.get((6,3,5)),'minecraft:air')

    def test_reference_audit_recovers_a_contiguous_missing_chain_and_preserves_new_work(self):
        context=dict(mode='standalone',openings=[],start=[2.5,2,2.5],targets={'walk':[6.5,2,2.5]},require_routes=True)
        m=self.new(context=context)
        m.model.box((2,1,2),(7,1,2),'stone')
        m.model.box((7,2,2),(7,3,2),'stripped_spruce_log')
        m.model.put((7,4,2),'spruce_slab[type=bottom]')
        m.open_declared()
        history=m.save_draft('枝架参考')
        reference=dict(source=history['source'],source_sha256=history['source_sha256'])
        for p in ((7,2,2),(7,3,2)):
            self.put(m,list(p),'minecraft:air')
        self.put(m,[4,1,2],'minecraft:andesite')
        edited=m.save_draft()
        working=WorkingModel.open(self.root,edited['source'],source_sha256=edited['source_sha256'])
        report=working.support_audit(reference=reference)
        self.assertEqual(report['counts']['disconnected'],1)
        candidate,=report['repair']['candidates']
        self.assertEqual([row['pos'] for row in candidate['patches']],[[7,2,2],[7,3,2]])
        self.assertEqual(candidate['validation']['reattached_fine_blocks'],1)
        self.assertEqual(working.model.get((7,2,2)),'minecraft:air')
        with self.assertRaisesRegex(ModelConflict,'STALE_SOURCE'):
            working.support_audit(reference=dict(reference,source_sha256='0'*64))
        applied=working.patch(candidate['patches'])
        self.assertEqual(applied['model_sha256'],candidate['model_sha256'])
        self.assertEqual(working.model.get((4,1,2)),'minecraft:andesite')
        self.assertEqual(working.support_audit()['counts']['attached'],1)

        protected=self.new(context=dict(context,protected_boxes=[dict(lo=[7,2,2],hi=[7,2,2])]))
        protected.model.blocks=dict(read_master(edited['source'])[0].blocks)
        protected.open_declared()
        denied=protected.support_audit(reference=reference)['repair']
        self.assertEqual(denied['status'],'no_verified_repair')
        self.assertEqual(denied['rejected'],{'PROTECTED_SPACE':1})


    def test_route_repair_proposes_anchored_tiles_without_crossing_protection(self):
        from nbt_building.detail_bearing import FULL, _geometry
        from nbt_building.support_audit import _component, footing

        m = self.new(context=dict(mode='standalone',openings=[],start=[2.5,1,2.5],
                                  targets={'entry':[2.5,1,3.5]},require_routes=True))
        m.model.box((2,0,2),(8,0,4),'stone')
        m.model.box((4,1,2),(4,2,4),'stone')
        m.open_declared()
        target, bounds = [6.5,1,2.5], dict(lo=[2,0,1],hi=[8,0,1])
        source = m.model.fingerprint()
        proposal = m.route_repair(bounds,target)
        self.assertEqual(proposal['status'],'candidates_ready')
        pick = min(proposal['candidates'],key=lambda row:row['added_tiles'])
        self.assertEqual(m.model.fingerprint(),source)
        self.assertEqual({tuple(row['pos']) for row in pick['patches']},{(x,0,1) for x in (3,4,5)})
        capped = m.route_repair(bounds,target,max_tiles=1)
        self.assertEqual(capped['status'],'no_verified_repair')
        self.assertEqual(set(capped['rejected']),{'TILE_BUDGET'})
        m.context['protected_boxes']=[dict(lo=[4,0,1],hi=[4,0,1])]
        denied = m.route_repair(bounds,target)
        self.assertEqual(denied['status'],'no_verified_repair')
        del m.context['protected_boxes']
        self.assertEqual(m.patch(pick['patches'])['model_sha256'],pick['model_sha256'])
        roots = footing(m.model,m.context['start'],None)
        grounded, _ = _component(m.model,roots,set())
        self.assertTrue(all(tuple(row['pos']) in grounded and _geometry(m.model.get(tuple(row['pos'])))==FULL
                            for row in pick['patches']))
        ready = m.route_repair(bounds,target)
        self.assertEqual(ready['status'],'already_reachable')
        self.assertFalse(ready['candidates'])

    def test_fixture_support_keeps_native_mounts_separate_from_their_grounded_carriers(self):
        from nbt_building.fixture_support import lantern_mount

        start = [2.5, 2, 3.5]
        m = self.new(context=dict(mode='standalone', openings=[], start=start, targets={'entry':[2.5,2,2.5]}))
        m.model.box((2,1,2),(6,1,5),'stone')
        m.model.box((6,2,3),(6,6,3),'stone')
        m.model.box((4,6,3),(5,6,3),'stone')
        self.put(m,[4,5,3],'chain[axis=y]')
        self.put(m,[4,4,3],'chain[axis=y]')
        self.put(m,[4,3,3],'lantern[hanging=true]')
        self.put(m,[5,2,4],'lectern')
        self.put(m,[3,2,3],'spruce_trapdoor[facing=south,open=true]')
        self.put(m,[3,2,4],'light_gray_stained_glass_pane[east=false,north=false,south=false,west=false,waterlogged=false]')
        self.put(m,[11,2,4],'oak_fence')
        self.put(m,[11,3,4],'lantern[hanging=false]')
        self.assertFalse(lantern_mount('lantern[hanging=true]', 'oak_leaves'))
        self.assertTrue(lantern_mount('lantern[hanging=true]', 'chain[axis=y]'))
        self.assertFalse(lantern_mount('lantern[hanging=true]', 'chain[axis=x]'))
        intact = m.support_audit()['fixtures']
        self.assertEqual(intact['counts'],dict(attached=6,disconnected=0,unverified=1))

        m.open_declared()
        saved = m.save_draft('悬灯承托参考')
        reference = {key:saved[key] for key in ('source','source_sha256')}
        self.put(m,[4,5,3],'air')
        old = m.model.fingerprint()
        report = m.support_audit(reference=reference)
        self.assertEqual(report['fixtures']['counts'],dict(attached=3,disconnected=2,unverified=1))
        lamp, = [row for row in report['fixtures']['findings'] if row['position']==[4,3,3]]
        self.assertEqual(lamp['required_carrier'],[4,4,3])
        self.assertEqual(lamp['reason'],'carrier_not_grounded')
        picks = report['fixture_repair']
        repair, = picks['candidates']
        self.assertEqual([row['pos'] for row in repair['patches']],[[4,5,3]])
        self.assertEqual(repair['reattached_positions'],[[4,3,3],[4,4,3]])
        self.assertEqual(m.model.fingerprint(),old)
        protected = self.new(context=dict(m.context,protected_boxes=[dict(lo=[4,5,3],hi=[4,5,3])]))
        protected.model.blocks = dict(m.model.blocks)
        protected.open_declared()
        blocked = protected.support_audit(reference=reference)['fixture_repair']
        self.assertEqual(blocked['rejected'],{'PROTECTED_SPACE':1})
        self.assertEqual(m.patch(repair['patches'])['model_sha256'],repair['model_sha256'])
        self.assertEqual(m.support_audit()['fixtures'],intact)




    def test_explicit_fence_support_uses_real_footing_and_preserves_legacy_fixture_counts(self):
        m = self.new(context=dict(mode='standalone',openings=[],start=[2.5,2,3.5],targets={}))
        m.model.box((2,1,2),(6,1,5),'stone')
        explicit = 'oak_fence[north=false,east=false,south=false,west=false,waterlogged=false]'
        self.put(m,[3,2,3],explicit)
        self.put(m,[11,2,5],explicit)
        self.put(m,[11,2,3],'oak_fence')
        fixtures = m.support_audit()['fixtures']
        self.assertEqual(fixtures['by_kind']['fence'],dict(attached=1,disconnected=1))
        self.assertEqual(fixtures['findings'][0]['position'],[11,2,5])
        self.assertEqual(fixtures['findings'][0]['reason'],'no_verified_contact')

    def test_fixture_validation_gates_new_floating_shapes_without_reclassifying_old_damage(self):
        from nbt_assembly import Volume
        from nbt_building.fixture_support import FixtureSupportBaseline

        base = Volume((12,7,10))
        base.box((0,0,0),(11,0,9),'stone')
        base.put((5,4,4),'lantern[hanging=true]')
        baseline = FixtureSupportBaseline(base,[2.5,1,2.5])
        staged = Volume(base.size)
        staged.blocks = dict(base.blocks)
        new = (8,4,4)
        staged.put(new,'lantern[hanging=true]')
        _, failure = baseline.audit(staged,{new:'finisher'})
        self.assertEqual([row['position'] for row in failure['findings']],[list(new)])
        self.assertEqual(failure['findings'][0]['reason'],'new_fixture_disconnected')
        _, hidden = baseline.audit(staged,{new:'finisher'},visible=lambda pos: False)
        self.assertEqual(hidden['findings'],[])
        self.assertTrue(hidden['outside_read_scope'])

    def test_managed_relocation_cannot_strand_a_lantern_through_remote_bearer(self):
        m = self.new(context=dict(mode='standalone', openings=[], start=[2.5,1,2.5]))
        m.model.box((2,0,2),(8,0,7),'stone')
        m.install('pier',block_recipe(1),[4,1,5])
        m.model.box((4,3,5),(6,3,5),'stone')
        self.put(m,[6,2,5],'lantern[hanging=true]')
        before = m.inspect()
        position = dict(position=[8,1,5])
        preflight = m.preflight_update('pier',transform=position)
        self.assertFalse(preflight['applicable'])
        self.assertEqual(preflight['problems'][0]['code'],'FIXTURE_SUPPORT_LOST')
        with self.assertRaisesRegex(ModelConflict,'FIXTURE_SUPPORT_LOST'):
            m.update('pier',transform=position)
        self.assertEqual(m.inspect(),before)

    def test_fixture_faces_distinguish_contact_from_the_wrong_half_and_missing_pane_arm(self):
        m = self.new(context=dict(mode='standalone',openings=[],start=[2.5,2,4.5]))
        m.model.box((2,1,4),(8,1,9),'stone')
        m.model.box((2,2,8),(2,3,8),'stone')
        self.put(m,[5,2,5],'spruce_stairs[facing=north,half=bottom]')
        self.put(m,[5,3,5],'spruce_trapdoor[facing=south,open=true]')
        pane = 'glass_pane[east=true,north=false,south=false,waterlogged=false,west=true]'
        self.put(m,[3,3,8],pane)
        self.put(m,[4,3,8],pane.replace('east=true','east=false'))
        report = m.support_audit()['fixtures']
        self.assertEqual(report['counts'],dict(attached=3,disconnected=0,unverified=0))

        self.put(m,[5,3,5],'spruce_trapdoor[facing=north,open=true]')
        self.put(m,[3,3,8],pane.replace('east=true','east=false'))
        report = m.support_audit()['fixtures']
        self.assertEqual(report['counts'],dict(attached=1,disconnected=2,unverified=0))
        self.assertEqual({tuple(row['position']) for row in report['findings']},{(4,3,8),(5,3,5)})

    def test_support_audit_traces_to_the_declared_footing_and_groups_detached_details(self):
        m = self.new(context=dict(mode='standalone',openings=[],start=[2.5,2.5,2.5]))
        m.model.put((2,2,2),'spruce_slab[type=bottom]')
        m.model.put((3,2,2),'spruce_slab[type=bottom]')
        # The left unit meets the footing assembly; the top slab beside it
        # occupies the opposite half and lacks the contact.
        m.model.put((4,2,2),'spruce_slab[type=top]')
        m.model.put((10,7,5),'stone')
        m.model.put((11,7,5),'stone_brick_slab[type=bottom]')
        m.model.put((12,7,5),'stone_brick_slab[type=bottom]')
        # Fence geometry may reach a top slab from below its block boundary.
        m.model.put((15,6,5),'oak_fence')
        m.model.put((15,7,5),'stone_brick_slab[type=top]')
        sha = m.model.fingerprint()
        report = m.support_audit(limit=2)
        self.assertEqual(report['anchor_sample'],[[2,2,2]])
        self.assertEqual(report['counts'],dict(attached=2,disconnected=3,unverified=1))
        self.assertEqual(report['component_count'],3)
        self.assertTrue(report['truncated'])
        self.assertEqual(report['findings'][0]['bounds'],[[10,7,5],[12,7,5]])
        self.assertEqual(report['findings'][0]['component_blocks'],3)
        self.assertEqual(m.support_audit()['findings'][-1]['unknown_neighbours'],[[15,6,5]])
        self.assertEqual(m.model.fingerprint(),sha)
        explicit = m.support_audit(anchors=[dict(lo=[10,7,5],hi=[10,7,5])])
        self.assertEqual(explicit['basis'],'explicit_footing_boxes')
        self.assertEqual(explicit['counts']['attached'],2)
        with self.assertRaisesRegex(ValueError,'must contain'):
            m.support_audit(anchors=[dict(lo=[0,5,0],hi=[0,5,0])])
        m.context['start'] = [2.5,3,2.5]
        self.assertEqual(m.support_audit()['status'],'footing_not_bound')

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def new(self, **kw):
        return WorkingModel(self.root, [64 if kw.get('kind') == 'component' else 96, 12, 16], **kw)

    def put(self, m, pos, material, wall=False):
        p = tuple(pos)
        return m.patch([dict(pos=list(p), before=value_at(m.model, m.walls, p), after=[material, wall])])

    def test_compose_across_storage_seam_without_changing_free_geometry(self):
        m = self.new()
        self.put(m, [2, 1, 2], 'oak_planks')
        m.install('seam', block_recipe(4), [46, 1, 4])
        self.assertEqual([m.model.get((x, 1, 4)) for x in range(46, 50)], ['minecraft:stone'] * 4)
        m.update('seam', block_recipe(2, 'quartz_block'))
        self.assertEqual(m.model.get((2, 1, 2)), 'minecraft:oak_planks')
        self.assertEqual(m.model.get((48, 1, 4)), 'minecraft:air')
        self.assertEqual(m.inspect('seam')['instances']['seam']['owned_positions'], 4)

    def test_embedded_replacement_restores_each_original_material_and_wall(self):
        m = self.new()
        self.put(m, [46, 1, 4], 'sandstone', True)
        self.put(m, [47, 1, 4], 'diorite', False)
        m.install('inlay', block_recipe(2), [46, 1, 4], overwrite=True)
        m.update('inlay', block_recipe(1))
        self.assertEqual(value_at(m.model, m.walls, (47, 1, 4)), ['minecraft:diorite', False])
        m.remove('inlay')
        self.assertEqual(value_at(m.model, m.walls, (46, 1, 4)), ['minecraft:sandstone', True])

    def test_manual_air_and_wall_changes_report_three_values_and_are_atomic(self):
        for after in (['minecraft:air', False], ['minecraft:stone', True]):
            m = self.new()
            m.install('panel', block_recipe(), [46, 1, 4])
            self.put(m, [46, 1, 4], *after)
            before, instances = model_hash(m.model, m.walls), deepcopy(m.instances)
            with self.assertRaises(ModelConflict) as error:
                m.update('panel', block_recipe(1, 'quartz_block'))
            conflict = error.exception.conflicts[0]
            self.assertEqual(conflict['pos'], [46, 1, 4])
            self.assertEqual(conflict['current'], after)
            self.assertEqual(model_hash(m.model, m.walls), before)
            self.assertEqual(m.instances, instances)
            m.detach('panel')
            self.assertEqual(value_at(m.model, m.walls, (46, 1, 4)), after)

    def test_equal_new_result_merges_and_moving_cannot_destroy_unrelated_solids(self):
        m = self.new()
        m.install('panel', block_recipe(), [46, 1, 4])
        self.put(m, [46, 1, 4], 'quartz_block')
        m.update('panel', block_recipe(2, 'quartz_block'))
        self.put(m, [60, 1, 4], 'gold_block')
        before = model_hash(m.model, m.walls)
        with self.assertRaises(ModelConflict):
            m.update('panel', transform=dict(position=[60, 1, 4]))
        self.assertEqual(model_hash(m.model, m.walls), before)

    def test_managed_placement_catches_host_pane_arm_changes_atomically(self):
        m = self.new()
        pane = 'glass_pane[east=false,north=false,south=false,waterlogged=false,west=false]'
        self.put(m, [9, 3, 4], pane)
        before = m.inspect()
        with self.assertRaisesRegex(ModelConflict, 'PANE_UPDATE_DRIFT') as raised:
            m.install('jamb', block_recipe(1), [10, 3, 4])
        finding, = raised.exception.conflicts
        self.assertEqual(finding['position'], [9, 3, 4])
        self.assertEqual(finding['neighbour'], [10, 3, 4])
        self.assertIn('east=true', finding['suggested_state'])
        self.assertEqual(m.inspect(), before)

        m.install('jamb', block_recipe(1), [11, 3, 4])
        before = m.inspect()
        transform = dict(position=[10, 3, 4])
        preflight = m.preflight_update('jamb', transform=transform)
        self.assertFalse(preflight['applicable'])
        self.assertEqual(preflight['problems'][0]['code'], 'PANE_UPDATE_DRIFT')
        with self.assertRaisesRegex(ModelConflict, 'PANE_UPDATE_DRIFT'):
            m.update('jamb', transform=transform)
        self.assertEqual(m.inspect(), before)

        self.put(m, [9, 3, 4], pane.replace('east=false', 'east=true'))
        self.assertTrue(m.preflight_update('jamb', transform=transform)['applicable'])
        m.update('jamb', transform=transform)
        with self.assertRaisesRegex(ModelConflict, 'PANE_UPDATE_DRIFT'):
            m.remove('jamb')
        self.assertEqual(m.model.get((10, 3, 4)), 'minecraft:stone')

    def test_managed_placement_rechecks_existing_fence_arms_before_writing(self):
        m = self.new()
        fence = 'oak_fence[east=false,north=false,south=false,waterlogged=false,west=false]'
        self.put(m,[9,3,4],fence)
        before = m.inspect()
        with self.assertRaisesRegex(ModelConflict,'FENCE_UPDATE_DRIFT') as error:
            m.install('post',block_recipe(1),[10,3,4])
        finding, = error.exception.conflicts
        self.assertEqual(finding['position'],[9,3,4])
        self.assertEqual(finding['neighbour'],[10,3,4])
        self.assertIn('east=true',finding['suggested_state'])
        self.assertEqual(m.inspect(),before)
        self.put(m,[9,3,4],fence.replace('east=false','east=true'))
        installed = m.install('post',block_recipe(1),[10,3,4])
        self.assertEqual(installed['placement_neighbours']['fences']['checked_sides'],1)

    def test_managed_placement_cannot_leave_a_stone_wall_with_stale_arms(self):
        m = self.new()
        wall = 'stone_brick_wall[east=none,north=none,south=none,up=true,west=none]'
        self.put(m,[9,3,4],wall)
        before = m.inspect()
        with self.assertRaisesRegex(ModelConflict,'WALL_UPDATE_DRIFT') as error:
            m.install('post',block_recipe(1),[10,3,4])
        finding, = error.exception.conflicts
        self.assertEqual(finding['position'],[9,3,4])
        self.assertEqual(finding['resolved'],{'east':'low'})
        self.assertEqual(m.inspect(),before)
        self.put(m,[9,3,4],wall.replace('east=none','east=low'))
        installed = m.install('post',block_recipe(1),[10,3,4])
        self.assertEqual(installed['placement_neighbours']['walls']['checked_walls'],1)

    def test_managed_stair_placement_checks_its_existing_neighbours(self):
        m = self.new()
        stair = 'stone_brick_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]'
        self.put(m, [4, 3, 4], stair)
        before = m.inspect()
        with self.assertRaisesRegex(ModelConflict, 'STAIR_UPDATE_DRIFT'):
            m.install('turn', block_recipe(1, stair.replace('east', 'north')), [5, 3, 4])
        self.assertEqual(m.inspect(), before)

    def test_update_preflight_reports_height_and_binds_the_exact_selection(self):
        m = self.new()
        m.install('palace', block_recipe(), [6, 3, 4])
        before = m.inspect()
        transform = dict(position=[6, 7, 4])
        result = m.preflight_update('palace', block_recipe(4), transform)
        self.assertTrue(result['applicable'])
        self.assertEqual(m.inspect(), before)
        self.assertEqual(result['instance_bounds']['before'], dict(lo=[6, 3, 4], hi=[7, 4, 4]))
        self.assertEqual(result['instance_bounds']['after'], dict(lo=[6, 7, 4], hi=[9, 8, 4]))
        self.assertEqual(result['host_bounds']['after']['hi'][1], 8)
        self.assertEqual(result['routes']['status'], 'not_declared')
        self.assertFalse(result['approval_created'])
        token = result['preflight_sha256']
        with self.assertRaisesRegex(ModelConflict, 'STALE_UPDATE_PREFLIGHT'):
            m.update('palace', block_recipe(4), dict(position=[6, 8, 4]), preflight_sha256=token)
        with self.assertRaisesRegex(ModelConflict, 'STALE_UPDATE_PREFLIGHT'):
            m.update('palace', block_recipe(3), transform, preflight_sha256=token)
        self.assertEqual(m.inspect(), before)
        self.put(m, [2, 1, 2], 'sandstone', True)
        with self.assertRaisesRegex(ModelConflict, 'STALE_UPDATE_PREFLIGHT'):
            m.update('palace', block_recipe(4), transform, preflight_sha256=token)
        current = m.preflight_update('palace', block_recipe(4), transform)
        selected = m.update('palace', block_recipe(4), transform, preflight_sha256=current['preflight_sha256'])
        self.assertEqual(selected['preflight_sha256'], current['preflight_sha256'])
        self.assertEqual(selected['model_sha256'], current['candidate_model_sha256'])

    def test_update_preflight_reports_invalid_canvas_and_both_blocked_routes(self):
        context = dict(mode='standalone', openings=[], require_routes=True, start=[1.5, 1, 2.5],
                       targets={'upper': [8.5, 1, 2.5]}, route_legs=[
                           dict(name='return', start=[8.5, 1, 2.5], targets={'entry': [1.5, 1, 2.5]})
                       ])
        m = self.new(context=context)
        m.apply_operations([dict(kind='box', label='路径地板', classification='body',
                                 lo=[1, 0, 2], hi=[8, 0, 2], state='stone')])
        m.install('palace', block_recipe(), [2, 3, 4])
        original = m.inspect()
        invalid = m.preflight_update('palace', transform=dict(position=[2, 11, 4]))
        self.assertFalse(invalid['applicable'])
        self.assertEqual(invalid['placement_bounds']['after']['hi'][1], 12)
        self.assertEqual(invalid['routes']['status'], 'not_checked')
        blocked = m.preflight_update('palace', transform=dict(position=[5, 1, 2]))
        self.assertFalse(blocked['applicable'])
        self.assertNotIn('preflight_sha256', blocked)
        self.assertCountEqual([row['name'] for row in blocked['routes']['affected']], ['host', 'return'])
        self.assertTrue(all(row['before']['passed'] and not row['after']['passed']
                            for row in blocked['routes']['affected']))
        self.assertEqual(m.inspect(), original)

    def test_update_preflight_moves_named_interface_and_binds_shared_and_frozen_candidate(self):
        from nbt_exposure import apply
        m = self.new()
        panel = dict(id='support', lo=[0, 0, 0], recipe=block_recipe(),
                     interfaces=[dict(id='seat', face='up', lo=[0, 1, 0], hi=[1, 1, 0])])
        graph = dict(schema_version=1, name='具名承托', size=[8, 6, 8], objects=[panel])
        m.install('palace', dict(tool='scene_compile', arguments=dict(graph=graph)), [4, 1, 4])
        baseline = m.save_draft('装配尺寸预检')
        source = dict(source=baseline['source'], source_sha256=baseline['source_sha256'])
        file = self.root / 'preflight.json'
        action = dict(method='preflight_update', identifier='palace', transform=dict(position=[4, 4, 4]))
        file.write_text(json.dumps(dict(source, actions=[action])), encoding='utf8')
        run = subprocess.run(['node', str(ROOT / 'scripts/cli.mjs'), '--workspace', str(self.root),
                              'model', '--request', str(file)], capture_output=True, text=True, encoding='utf8', timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        report = json.loads(run.stdout)['result']['actions'][0]
        self.assertTrue(report['applicable'])
        self.assertEqual(report['interfaces']['checked_after'], 1)
        moved = report['interfaces']['affected'][0]
        self.assertEqual(moved['interface'], 'seat')
        self.assertEqual(moved['after']['surface']['bounds_half']['hi'][1] -
                         moved['before']['surface']['bounds_half']['hi'][1], 6)
        selected = dict(action, method='update', preflight_sha256=report['preflight_sha256'])
        file.write_text(json.dumps(dict(source, actions=[selected], save_draft={})), encoding='utf8')
        apply(self.root, dict(schema_version=1, enabled_groups=['core', 'modelling'], custom_knowledge=[]))
        facade = self.root / '.agents/skills/nbtcreator-workspace/nbt.py'
        preview = self.root / 'nbt_models/_workspaces/update-preview'
        run = subprocess.run([sys.executable, str(facade), 'model', '--request', str(file), '--output', str(preview)],
                             cwd=self.root, capture_output=True, text=True, encoding='utf8', timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        result = json.loads(run.stdout)['result']
        receipt = result['preview']['assembly_preflight']
        self.assertEqual(file_hash(receipt['file']), receipt['sha256'])
        proof = json.loads(Path(receipt['file']).read_text(encoding='utf8'))
        self.assertEqual(proof['source_sha256'], file_hash(result['preview']['source']))
        self.assertEqual(proof['snapshot_sha256'], file_hash(result['preview']['snapshot']))
        self.assertEqual(proof['decisions']['palace']['sha256'], report['preflight_sha256'])
        self.assertFalse(proof['approval_created'])
        self.assertEqual(file_hash(source['source']), source['source_sha256'])
        saved = WorkingModel.open(self.root, result['saved']['source'])
        self.assertEqual(saved.inspect('palace')['instances']['palace']['preflight'], proof['decisions']['palace'])

    def test_same_value_install_does_not_acquire_existing_host_blocks(self):
        m = self.new()
        self.put(m,[46,1,4],'stone')
        m.install('same',block_recipe(1),[46,1,4])
        self.assertEqual(m.inspect('same')['instances']['same']['owned_positions'],1)
        with self.assertRaisesRegex(ModelConflict,'INSTANCE_EDIT_CONFLICT'):
            m.update('same',block_recipe(1,'quartz_block'))
        m.remove('same')
        self.assertEqual(m.model.get((46,1,4)),'minecraft:stone')

    def test_global_budget_combines_multiple_individually_small_installs(self):
        m = self.new(limits=dict(max_changed_positions=6))
        m.install('first', block_recipe(), [46, 1, 4])
        before = model_hash(m.model, m.walls)
        with self.assertRaisesRegex(ValueError, '超过上限'):
            m.install('second', block_recipe(), [50, 1, 4])
        self.assertEqual(model_hash(m.model, m.walls), before)
        self.assertNotIn('second', m.instances)

    def test_idempotent_writes_and_wall_only_changes_have_separate_budgets(self):
        m = self.new(limits=dict(max_changed_positions=10, max_written_positions=2))
        self.put(m, [46, 1, 4], 'stone')
        operation = dict(kind='box', label='重复写入', classification='body', lo=[46, 1, 4], hi=[46, 1, 4], state='stone')
        with self.assertRaisesRegex(ValueError, '操作写入量'):
            m.apply_operations([operation] * 3)
        result = self.put(m, [46, 1, 4], 'stone', True)
        self.assertEqual(result['changed_blocks'], 0)
        self.assertEqual(result['wall_membership_changes'], 1)

    def test_protection_reserved_space_and_explicit_patch_before_values(self):
        m = self.new(context=dict(mode='standalone', openings=[], protected_boxes=[dict(lo=[46, 1, 4], hi=[46, 2, 4])]))
        with self.assertRaisesRegex(ValueError, '保护'):
            m.install('panel', block_recipe(), [46, 1, 4])
        self.assertFalse(m.instances)
        with self.assertRaisesRegex(ModelConflict, 'PATCH_BASE_MISMATCH'):
            m.patch([dict(pos=[1, 1, 1], before=['minecraft:stone', False], after=['minecraft:air', False])])
        m.context['reserved_boxes'] = [dict(lo=[10, 1, 1], hi=[10, 3, 1])]
        with self.assertRaisesRegex(ModelConflict, 'RESERVED_SPACE'):
            m.install('reserved', block_recipe(), [10, 1, 1])

    def test_draft_roundtrip_reopens_managed_instances_and_never_exports(self):
        m = self.new(kind='component')
        m.install('panel', block_recipe(), [46, 1, 4])
        saved = m.save_draft('测试组合')
        version = Path(saved['output'])
        self.assertFalse(saved['history_pending'], saved)
        verify_version(version)
        self.assertFalse(list(version.rglob('*.nbt')))
        self.assertFalse((self.root / 'nbt_models/_exports').exists())
        actual, walls = read_master(saved['source'])
        self.assertEqual(model_hash(actual, walls), model_hash(m.model, m.walls))
        reopened = WorkingModel.open(self.root, saved['source'])
        reopened.update('panel', block_recipe(1))
        next_version = reopened.save_draft()
        self.assertNotEqual(next_version['revision'], saved['revision'])
        self.assertEqual(WorkingModel.open(self.root, next_version['source']).model.get((47, 1, 4)), 'minecraft:air')

    def test_same_voxels_different_recipe_produce_distinct_immutable_versions(self):
        m = self.new(kind='component')
        m.install('panel', block_recipe(), [46, 1, 4])
        first = m.save_draft('配方版本')
        original = Path(first['source']).read_bytes()
        reopened = WorkingModel.open(self.root, first['source'])
        recipe = block_recipe()
        recipe['arguments']['name'] = '同形状的新配方说明'
        reopened.update('panel', recipe)
        second = reopened.save_draft()
        self.assertEqual(Path(second['source']).read_bytes(), original)
        self.assertNotEqual(first['revision'], second['revision'])
        self.assertNotEqual(first['history']['version']['id'], second['history']['version']['id'])
        verify_version(Path(first['output']))

    def test_stale_parent_and_tampered_core_are_rejected(self):
        m = self.new(kind='component')
        first = m.save_draft('并发版本')
        a = WorkingModel.open(self.root, first['source'])
        b = WorkingModel.open(self.root, first['source'])
        self.put(a, [46, 1, 4], 'stone')
        self.put(b, [47, 1, 4], 'stone')
        a.save_draft()
        with self.assertRaisesRegex(ModelConflict, 'STALE_PARENT'):
            b.save_draft()
        (Path(first['output']) / 'coordinates.json').write_text('{}', encoding='utf8')
        with self.assertRaisesRegex(ValueError, '文件已变化'):
            WorkingModel.open(self.root, first['source'])

    def test_history_failure_is_retryable_without_duplicate_version(self):
        m = self.new(kind='component')
        with patch('nbt_project.history.record_produced_version', side_effect=ValueError('synthetic history failure')):
            first = m.save_draft('恢复测试')
        self.assertTrue(first['history_pending'])
        second = m.save_draft('恢复测试')
        self.assertFalse(second['history_pending'])
        self.assertEqual(first['revision'], second['revision'])
        self.assertEqual(len(list((self.root / 'nbt_models/standalone/恢复测试').glob('v_model_*'))), 1)
        self.put(m,[3,1,3],'stone')
        self.assertFalse(m.save_draft()['history_pending'])
        with patch('nbt_project.history.record_produced_version',return_value=dict(recorded=False,error='synthetic unavailable history')):
            pending = self.new(kind='component').save_draft('真实返回错误封装')
        self.assertTrue(pending['history_pending'])

    def test_failure_before_publication_exposes_no_partial_version(self):
        m = self.new(kind='component')
        with patch('nbt_project.model_versions.os.rename', side_effect=OSError('synthetic rename failure')):
            with self.assertRaises(OSError):
                m.save_draft('发布失败')
        self.assertFalse(list((self.root / 'nbt_models').rglob('*.snbt')))
        self.assertFalse(list((self.root / '.nbtcreator/model-staging').iterdir()))

    def room(self):
        context = dict(mode='standalone',openings=[dict(id='entry',lo=[5,1,0],hi=[6,3,0],facing='north')],
            interior_probes=[[5,2,5]],start=[5.5,1,1.5],targets={'far':[5.5,1,8.5]},cameras=[
                dict(role='whole',eye=[20,15,20],target=[6,3,6]),
                dict(role='entry',eye=[5.5,2.62,1.5],target=[5.5,2.62,8.5])])
        m = WorkingModel(self.root,[12,8,12],context)
        m.apply_operations([dict(kind='box',label='真实外壳',classification='wall',lo=[0,0,0],hi=[11,7,11],state='stone'),
            dict(kind='box',label='内部空间',classification='body',lo=[1,1,1],hi=[10,6,10],state='air')])
        m.install('panel',block_recipe(),[2,1,5])
        m.seal()
        m.open_declared()
        return m

    def test_complete_building_keeps_preopening_source_and_checks_real_routes(self):
        from nbt_finalize import finalize

        m = self.room()
        saved = m.save_draft('封闭开洞测试')
        version = Path(saved['output'])
        self.assertTrue((version/'master/preopening.snbt').is_file())
        closed,_ = read_master(version/'master/preopening.snbt')
        self.assertEqual(closed.get((5,1,0)),'minecraft:stone')
        self.assertEqual(read_master(saved['source'])[0].get((5,1,0)),'minecraft:air')
        self.assertTrue(m.validate()['whole_model']['routes']['passed'])
        release = finalize(self.root, saved['source'], register_history=False)
        checks = json.loads((Path(release['output'])/'validation/whole_model.json').read_text(encoding='utf8'))
        self.assertEqual(checks['phase'], 'opened')
        self.assertTrue(checks['original_preopening_proof'])
        self.assertEqual(checks['preopening']['geometry_sha256'], closed.fingerprint())
        self.assertEqual(read_master(release['nbt_master'])[0].blocks, m.model.blocks)

    def test_finalize_rejects_managed_buildings_before_the_opened_phase(self):
        from nbt_finalize import finalize, release_path, inspect_inputs
        from nbt_composition.whole_validation import validate_whole

        context = dict(mode='standalone', openings=[], require_enclosure=True, interior_probes=[[3,2,3]],
                       start=[2.5,1,2.5], targets={'inside':[5.5,1,5.5]})
        model = WorkingModel(self.root, [8,6,8], context)
        model.apply_operations([
            dict(kind='box', label='外壳', classification='wall', lo=[0,0,0], hi=[7,5,7], state='stone'),
            dict(kind='box', label='内部空间', classification='body', lo=[1,1,1], hi=[6,4,6], state='air')])
        self.assertFalse(validate_whole(model.model, context)['original_preopening_proof'])

        def assert_rejected(saved, phase):
            target = release_path(self.root, saved['source'])
            inputs = inspect_inputs(self.root,saved['source'])
            run = subprocess.run([sys.executable,'-B',str(SCRIPTS/'nbt_finalize.py'),
                '--workspace',str(self.root),'--source',saved['source'],'--source-sha256',inputs['source_sha256'],
                '--inputs-sha256',inputs['inputs_sha256']],capture_output=True,text=True,encoding='utf8')
            self.assertEqual(run.returncode, 1, run.stdout+run.stderr)
            self.assertIn(phase, json.loads(run.stdout)['error'])
            self.assertFalse(target.exists())

        assert_rejected(model.save_draft('阶段检查'), 'design')
        model.seal()
        assert_rejected(model.save_draft(), 'sealed')
        model.open_declared()
        opened = model.save_draft()
        self.assertTrue(finalize(self.root, opened['source'],register_history=False)['binary_roundtrip'])

    def test_draft_rejects_invalid_interior_probe_even_without_enclosure(self):
        model = self.new(context=dict(mode='standalone', require_enclosure=False,
                                      interior_probes=[[2.5, 1, 2.5]]))
        self.put(model, [1, 0, 1], 'stone')
        with self.assertRaisesRegex(ValueError, 'interior_probes.*整数XYZ'):
            model.save_draft('开放样坯')
        self.assertFalse((self.root / 'nbt_models').exists())

    def test_open_air_courtyard_can_save_reopen_and_finalize_without_seal(self):
        from nbt_finalize import finalize

        context = dict(mode='standalone', require_enclosure=False, openings_policy='none',
                       start=[3.5,1,1.5], targets={'court':[3.5,1,6.5]}, allow_empty_wall_mask=True)
        model = WorkingModel(self.root, [8,6,8], context)
        model.apply_operations([dict(kind='box', label='庭院铺地', classification='body',
                                     lo=[0,0,0], hi=[7,0,7], state='stone')])
        self.assertEqual(model.open_declared()['changes'], [])
        saved = model.save_draft('露天庭院')
        self.assertFalse((Path(saved['output'])/'master/preopening.snbt').exists())
        reopened = WorkingModel.open(self.root, saved['source'])
        checks = reopened.validate()['whole_model']
        self.assertIsNone(checks['recapped_seal'])
        self.assertTrue(checks['routes']['passed'])
        self.assertEqual(reopened.model.get((3,5,3)), 'minecraft:air')
        release = finalize(self.root, saved['source'], register_history=False)
        self.assertTrue(release['binary_roundtrip'])
        self.assertEqual(read_master(release['nbt_master'])[0].blocks, model.model.blocks)

    def test_open_air_conversion_finalizes_with_only_an_overview_camera(self):
        from nbt_detail_control import default_settings
        from nbt_web_revision import convert_web_json

        context = dict(mode='standalone', require_enclosure=False, allow_empty_wall_mask=True,
                       start=[3.5,1,1.5], targets={'court':[3.5,1,6.5]})
        for draft_only in (False, True):
            with self.subTest(draft_only=draft_only):
                model = WorkingModel(self.root,[8,6,8],context)
                model.apply_operations([dict(kind='box',label='地面',classification='body',
                    lo=[0,0,0],hi=[7,0,7],state='stone')])
                model.open_declared()
                first = model.save_draft('露天回导另行定稿' if draft_only else '露天回导同时定稿')
                settings = default_settings()
                settings['operations'] = [dict(kind='box',label='更换铺装',classification='body',
                    lo=[1,0,1],hi=[1,0,1],state='stone_bricks')]
                request = self.root/'courtyard.json'
                request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),
                    context=str(Path(first['output'])/'coordinates.json'),settings=settings,draft_only=draft_only)),encoding='utf8')
                result = convert_web_json(request)
                source = Path(result['master'])
                coords = json.loads((Path(result['output'])/'coordinates.json').read_text(encoding='utf8'))
                self.assertEqual([camera['role'] for camera in coords['cameras']],['whole'])
                if draft_only:
                    self.assertEqual(result['delivery_nbt'],0)
                    from nbt_finalize import inspect_inputs
                    inputs = inspect_inputs(self.root,source)
                    run = subprocess.run([sys.executable,'-B',str(SCRIPTS/'nbt_finalize.py'),
                        '--workspace',str(self.root),'--source',str(source),'--source-sha256',inputs['source_sha256'],
                        '--inputs-sha256',inputs['inputs_sha256']],capture_output=True,text=True,encoding='utf8')
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                    result = json.loads(run.stdout)
                else:
                    self.assertTrue(result['finalized'])
                self.assertEqual(read_master(result['nbt_master'])[0].blocks,read_master(source)[0].blocks)

    def test_adjustable_aperture_is_checked_without_a_seal_and_fails_atomically(self):
        opening = dict(id='gate', lo=[2,1,0], hi=[4,4,0], facing='north')
        context = dict(mode='standalone', require_enclosure=False, openings_policy='required',
                       opening_size=[2,4], openings=[opening],
                       start=[3.5,1,0.5], targets={'court':[3.5,1,6.5]})
        model = WorkingModel(self.root, [8,6,8], context)
        model.apply_operations([
            dict(kind='box', label='庭院地面', classification='body', lo=[0,0,0], hi=[7,0,7], state='stone'),
            dict(kind='box', label='围墙', classification='wall', lo=[0,1,0], hi=[7,4,0], state='stone')])
        before = model.model.fingerprint(), set(model.walls)
        with self.assertRaisesRegex(ValueError, 'width and height'):
            model.open_declared()
        self.assertEqual((model.model.fingerprint(), model.walls), before)
        self.assertEqual(model.phase, 'design')
        model.context['opening_size'] = [3,4]
        opened = model.open_declared()
        self.assertEqual(len(opened['changes']), 12)
        self.assertFalse(opened['validation']['sealed_before_opening'])
        self.assertTrue(model.validate()['whole_model']['routes']['passed'])

    def test_desktop_save_preserves_instances_and_stales_another_working_copy(self):
        from nbt_web_revision import convert_web_json
        from nbt_detail_control import default_settings
        m = self.room()
        first = m.save_draft('桌面共用保存')
        other = WorkingModel.open(self.root,first['source'])
        settings = default_settings()
        settings['operations'] = [dict(kind='box',label='人工改动实例',classification='body',lo=[2,1,5],hi=[2,1,5],state='gold_block')]
        request = self.root/'desktop-request.json'
        request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),
            context=str(Path(first['output'])/'coordinates.json'),settings=settings,draft_only=True)),encoding='utf8')
        saved = convert_web_json(request)
        self.assertTrue(saved['draft_only'])
        self.assertFalse(saved['history_pending'])
        edited = WorkingModel.open(self.root,saved['master'])
        self.assertIn('panel',edited.instances)
        with self.assertRaisesRegex(ModelConflict,'INSTANCE_EDIT_CONFLICT'):
            edited.update('panel',block_recipe(1,'quartz_block'))
        self.put(other,[8,1,8],'gold_block')
        with self.assertRaisesRegex(ModelConflict,'STALE_PARENT'):
            other.save_draft()

    def test_reviewed_refinement_preserves_managed_constraints_and_instances(self):
        from nbt_detail_control import apply_approved, create_review, default_settings, export_plan
        from nbt_refine import prepare, record_user_approval, refine

        model = self.room()
        model.context['reserved_boxes'] = [dict(lo=[8,1,8],hi=[8,1,8])]
        saved = model.save_draft('受管精修')
        source = Path(saved['source'])
        bad_config = dict(model.context, reserved_boxes=[])
        with self.assertRaisesRegex(ValueError,'坐标或保护约束不一致'):
            prepare(source,bad_config,self.root/'invalid-review')

        settings = default_settings()
        settings['operations'] = [dict(kind='box',label='调整墙面',classification='inherit',
                                       lo=[0,2,6],hi=[0,2,6],state='stone_bricks')]
        request = dict(source=str(source),source_sha256=file_hash(source),
                       context=str(Path(saved['output'])/'coordinates.json'),settings=settings)
        review = self.root/'review'
        bundle = export_plan(request,self.root/'plan')['bundle']
        create_review(request,review)
        record_user_approval(review,'Synthetic review for this test fixture only',True)
        blocked = dict(style_note='保留留白',operations=[
            dict(kind='box',label='占用留白',lo=[8,1,8],hi=[8,1,8],state='stone_bricks')])
        with self.assertRaisesRegex(ModelConflict,'RESERVED_SPACE'):
            refine(review,blocked,self.root/'blocked')
        result = apply_approved(request,bundle,review,self.root/'evidence')
        revised = WorkingModel.open(self.root,result['preview_source'])
        self.assertEqual(revised.instances,model.instances)
        self.assertEqual(revised.context['reserved_boxes'],model.context['reserved_boxes'])
        self.assertEqual(revised.model.get((0,2,6)),'minecraft:stone_bricks')
        self.assertFalse(list(self.root.rglob('*.nbt')))
        from shutil import copytree
        from nbt_refine import _current_review
        destination=self.root/'moved'
        copytree(self.root/'nbt_models',destination/'nbt_models')
        for portable in (True,False):
            with self.subTest(portable=portable):
                moved=destination/('review-relative' if portable else 'review-legacy')
                copytree(review,moved)
                if not portable:
                    metadata=json.loads((moved/'review.json').read_text(encoding='utf8'))
                    metadata['source']=str(source)
                    (moved/'review.json').write_text(json.dumps(metadata),encoding='utf8')
                    (moved/'approval.json').unlink()
                    record_user_approval(moved,'Synthetic legacy fixture',True)
                approval=(moved/'approval.json').read_bytes()
                checked=_current_review(moved,json.loads(approval)['review_sha256'])
                self.assertEqual(Path(checked['source']),destination.resolve()/source.relative_to(self.root.resolve()))
                self.assertEqual((moved/'approval.json').read_bytes(),approval)

    def test_same_session_can_save_twice_and_retry_head_publication(self):
        m = self.new(kind='component')
        first = m.save_draft('连续制作')
        self.put(m,[46,1,4],'stone')
        second = m.save_draft()
        self.assertNotEqual(first['revision'],second['revision'])
        self.assertEqual(m.save_draft()['revision'],second['revision'])
        another = self.new(kind='component')
        with patch('nbt_composition.object_scene.atomic',side_effect=OSError('synthetic head failure')):
            with self.assertRaises(OSError):
                another.save_draft('指针恢复')
        retried = another.save_draft('指针恢复')
        self.assertFalse(retried['history_pending'])
        self.assertEqual(len(list((self.root/'nbt_models/standalone/指针恢复').glob('v_model_*'))),1)

    def test_cli_uses_shared_api_and_rejects_stale_source_requests(self):
        request = self.root / 'request.json'
        request.write_text(json.dumps(dict(size=[12, 8, 12], kind='component', actions=[dict(method='install', identifier='pillar',
            recipe=block_recipe(), position=[4, 1, 4])], save_draft=dict(name_zh='接口测试'))), encoding='utf8')
        run = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'nbt_working_model.py'), '--workspace', str(self.root), '--request', str(request)], capture_output=True, text=True, encoding='utf8')
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertFalse(json.loads(run.stdout)['result']['saved']['history_pending'],run.stdout)
        source = json.loads(run.stdout)['result']['saved']['source']
        request.write_text(json.dumps(dict(source=source, source_sha256='0'*64)), encoding='utf8')
        run = subprocess.run([sys.executable, '-B', str(SCRIPTS / 'nbt_working_model.py'), '--workspace', str(self.root), '--request', str(request)], capture_output=True, text=True, encoding='utf8')
        self.assertEqual(json.loads(run.stdout)['code'], 'STALE_SOURCE')

    def test_actual_node_and_frozen_workspace_entry_share_the_model_contract(self):
        from nbt_exposure import apply
        request=self.root/'request.json'
        footing=dict(method='support_audit',anchors=[dict(lo=[4,1,4],hi=[4,1,4])])
        cap=dict(method='patch',changes=[dict(pos=[5,3,4],before=['minecraft:air',False],
                                              after=['minecraft:spruce_slab[type=bottom]',False])])
        request.write_text(json.dumps(dict(size=[12,8,12],kind='component',actions=[dict(method='install',identifier='panel',
            recipe=block_recipe(),position=[4,1,4]),cap,footing],save_draft=dict(name_zh='完整入口'))),encoding='utf8')
        run=subprocess.run(['node',str(ROOT/'scripts/cli.mjs'),'--workspace',str(self.root),'model','--request',str(request)],capture_output=True,text=True,encoding='utf8')
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        first_result=json.loads(run.stdout)['result']
        first=first_result['saved']
        self.assertEqual(first_result['actions'][-1]['counts']['attached'],1)
        apply(self.root,dict(schema_version=1,enabled_groups=['core','modelling'],custom_knowledge=[]))
        facade=self.root/'.agents/skills/nbtcreator-workspace/nbt.py'
        request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),actions=[dict(method='update',identifier='panel',recipe=block_recipe(1)),footing],save_draft={})),encoding='utf8')
        run=subprocess.run([sys.executable,'-B',str(facade),'model','--request',str(request)],cwd=self.root,capture_output=True,text=True,encoding='utf8')
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        second_result=json.loads(run.stdout)['result']
        second=second_result['saved']
        self.assertEqual(second_result['actions'][-1]['counts']['disconnected'],1)
        self.assertEqual(second_result['actions'][-1]['findings'][0]['positions'][0]['pos'],[5,3,4])
        self.assertNotEqual(first['revision'],second['revision'])
        self.assertIn('working-model.md', (facade.parent/'knowledge.md').read_text(encoding='utf8'))

    def test_two_processes_from_the_same_parent_publish_only_one_head(self):
        from concurrent.futures import ThreadPoolExecutor
        m=self.new(kind='component')
        first=m.save_draft('并发进程')
        requests=[]
        for number in (1,2):
            request=self.root/f'request-{number}.json'
            request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),actions=[dict(method='install',identifier=f'panel{number}',
                recipe=block_recipe(),position=[40+number*4,1,4])],save_draft={})),encoding='utf8')
            requests.append(request)
        def execute(request):
            return subprocess.run([sys.executable,'-B',str(SCRIPTS/'nbt_working_model.py'),'--workspace',str(self.root),'--request',str(request)],capture_output=True,text=True,encoding='utf8')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(execute,requests))
        self.assertEqual(sorted(run.returncode for run in results),[0,1],[run.stdout+run.stderr for run in results])
        failed=next(json.loads(run.stdout) for run in results if run.returncode)
        self.assertEqual(failed['code'],'STALE_PARENT')
        self.assertEqual(failed['recovery']['input'],'source, source_sha256')
        self.assertIn('当前制作版',failed['recovery']['next_check'])


    def test_unowned_manual_equal_result_never_becomes_owned(self):
        m = self.new(kind='component')
        for y in (1, 2):
            self.put(m, [1,y,1], 'stone', True)
        m.install('panel', block_recipe(1, wall=True), [1,1,1])
        for y in (1, 2):
            self.put(m, [1,y,1], 'gold_block')
        result = m.update('panel', block_recipe(1, 'gold_block'))
        self.assertEqual(result['changed_positions'], 0)
        self.assertEqual(m.inspect('panel')['instances']['panel']['owned_positions'], 0)
        saved = m.save_draft('宿主归属')
        reopened = WorkingModel.open(self.root, saved['source'])
        reopened.remove('panel')
        self.assertEqual(value_at(reopened.model, reopened.walls, (1,1,1)), ['minecraft:gold_block', False])

    def test_bound_constraints_cannot_be_replaced_or_mutated(self):
        context = dict(mode='standalone', openings=[], max_changed_blocks=1,
            protected_boxes=[dict(lo=[1,1,1],hi=[1,1,1])])
        first = self.new(kind='component', context=context).save_draft('保护约束')
        with self.assertRaisesRegex(ValueError, 'CONTEXT'):
            WorkingModel.open(self.root, first['source'], dict(mode='standalone', openings=[]))
        m = WorkingModel.open(self.root, first['source'])
        m.context['protected_boxes'] = []
        with self.assertRaisesRegex(ValueError, 'CONTEXT'):
            self.put(m, [1,1,1], 'stone')

    def test_replaying_an_old_result_never_rewinds_either_head(self):
        m = self.new(kind='component')
        a = m.save_draft('重放旧版')
        self.put(m, [1,1,1], 'stone')
        b = m.save_draft()
        self.put(m, [2,1,1], 'stone')
        c = m.save_draft()
        replay = WorkingModel.open(self.root, a['source'])
        self.put(replay, [1,1,1], 'stone')
        self.assertEqual(replay.save_draft()['revision'], b['revision'])
        self.assertEqual(m._read_head(m._building)['revision'], c['revision'])
        self.assertEqual(m._history_source(m._building), Path(c['source']).relative_to(m.workspace).as_posix())

    def test_pending_history_ancestors_are_recorded_before_children(self):
        from nbt_project.history import History
        m = self.new(kind='component')
        a = m.save_draft('待补历史')
        self.put(m, [1,1,1], 'stone')
        with patch('nbt_project.history.record_produced_version', return_value=dict(recorded=False,error='offline')):
            b = m.save_draft()
        self.assertTrue(b['history_pending'])
        self.put(m, [2,1,1], 'stone')
        c = m.save_draft()
        self.assertFalse(c['history_pending'])
        data = History(self.root).list(c['source'])
        versions = {item['absolute_source']:item for item in data['versions']}
        self.assertEqual(versions[b['source']]['parent'], a['history']['version']['id'])
        self.assertEqual(versions[c['source']]['parent'], versions[b['source']]['id'])
        self.assertIn(versions[c['source']]['id'], data['current'].values())
        retry = WorkingModel.open(self.root, a['source'])
        self.put(retry, [1,1,1], 'stone')
        self.assertFalse(retry.save_draft()['history_pending'])

    def test_history_selection_and_derive_invalidate_old_model_head(self):
        from nbt_project.history import History
        m = self.new(kind='component')
        a = m.save_draft('历史切头')
        self.put(m, [1,1,1], 'stone')
        b = m.save_draft()
        history = History(self.root)
        derived = history.derive(a['history']['version']['id'])
        stale = WorkingModel.open(self.root, b['source'])
        self.put(stale, [2,1,1], 'stone')
        with self.assertRaisesRegex(ModelConflict, 'STALE_PARENT'):
            stale.save_draft()
        continued = WorkingModel.open(self.root, derived['source'])
        self.put(continued, [3,1,1], 'stone')
        c = continued.save_draft()
        self.assertFalse(c['history_pending'])
        history.current(a['history']['version']['id'])
        self.assertEqual(continued._read_head(continued._building)['source'],
            Path(a['source']).relative_to(continued.workspace).as_posix())

    def legacy_room(self):
        from nbt_refine import save_master
        m = self.room()
        version = self.root / 'nbt_models/standalone/旧房/v01'
        source = version / 'master/model.snbt'
        save_master(source, m.model, m.walls)
        (version/'coordinates.json').write_text(json.dumps(m.context), encoding='utf8')
        (version/'room_description.json').write_text(json.dumps(dict(name_zh='旧房',shape='standalone',mode='standalone')), encoding='utf8')
        return source

    def test_history_derivation_and_cli_publication_share_one_building_head(self):
        from concurrent.futures import ThreadPoolExecutor
        from nbt_project.history import History

        model = self.new(kind='component')
        original = model.save_draft('历史派生并发')
        identifier = original['history']['version']['id']
        request = self.root/'derive-race.json'
        request.write_text(json.dumps(dict(source=original['source'], source_sha256=file_hash(original['source']),
            actions=[dict(method='patch', changes=[dict(pos=[3, 2, 3], before=['minecraft:air', False],
                after=['minecraft:stone', False])])], save_draft={})), encoding='utf8')
        command = [sys.executable, '-B', str(SCRIPTS/'nbt_working_model.py'), '--workspace', str(self.root), '--request', str(request)]
        history = History(self.root)
        with ThreadPoolExecutor(max_workers=2) as pool:
            writer = pool.submit(subprocess.run, command, capture_output=True, text=True, encoding='utf8', timeout=30)
            derived = pool.submit(history.derive, identifier).result(timeout=30)
            cli = writer.result(timeout=30)

        self.assertEqual(derived['version']['parent'], identifier)
        self.assertEqual(model._read_head(model._building)['source'], model._history_source(model._building))
        self.assertEqual(Path(self.root/model._history_source(model._building)).resolve(), Path(derived['source']))
        self.assertEqual(file_hash(derived['source']), file_hash(original['source']))
        if cli.returncode:
            self.assertEqual(json.loads(cli.stdout)['code'], 'STALE_PARENT', cli.stdout+cli.stderr)
        else:
            saved = json.loads(cli.stdout)['result']['saved']
            self.assertNotEqual(saved['source'], derived['source'])
            self.assertEqual(WorkingModel.open(self.root, saved['source']).model.get((3, 2, 3)), 'minecraft:stone')

    def test_history_selection_recovers_on_either_side_of_git_commit(self):
        from nbt_project.history import History
        from nbt_project.model_versions import VersionStore

        model = self.new(kind='component')
        self.put(model, [1, 1, 1], 'stone')
        first = model.save_draft('历史切换中断')
        self.put(model, [2, 1, 1], 'stone')
        second = model.save_draft()
        history = History(self.root)
        first_id = first['history']['version']['id']
        building = model._building
        with patch.object(history, 'commit', side_effect=OSError('Git ref update interrupted')):
            with self.assertRaises(OSError):
                history.current(first_id)
        reopened = VersionStore(self.root)
        self.assertEqual(reopened.read_head(building)['source'], reopened.history_source(building))
        self.assertEqual((self.root / reopened.read_head(building)['source']).resolve(), Path(second['source']))

        with patch('nbt_project.model_versions._write_head', side_effect=OSError('head cleanup interrupted')):
            with self.assertRaises(OSError):
                history.current(first_id)
        reopened = VersionStore(self.root)
        self.assertEqual(reopened.read_head(building)['source'], reopened.history_source(building))
        self.assertEqual((self.root / reopened.read_head(building)['source']).resolve(), Path(first['source']))
        continued = WorkingModel.open(self.root, first['source'])
        self.put(continued, [3, 1, 1], 'stone')
        self.assertFalse(continued.save_draft()['history_pending'])

    def test_legacy_desktop_advances_head_with_git_unavailable(self):
        from nbt_detail_control import default_settings
        from nbt_project.history import History
        from nbt_web_revision import convert_web_json
        import os

        source = self.legacy_room()
        history = History(self.root)
        original = history.record(dict(source=str(source), set_current=True))
        settings = default_settings()
        settings['operations'] = [dict(kind='box', label='修改', classification='body',
                                      lo=[6, 2, 6], hi=[6, 2, 6], state='stone')]
        request = self.root / 'desktop-request.json'

        def save_from(master):
            request.write_text(json.dumps(dict(source=str(master), source_sha256=file_hash(master),
                context=str(Path(master).parent.parent / 'coordinates.json'), settings=settings, draft_only=True)),
                encoding='utf8')
            return convert_web_json(request)

        with patch.dict(os.environ, {'NBTCREATOR_GIT': str(self.root / 'missing-git.exe')}):
            first = save_from(source)
            self.assertTrue(first['history_pending'])
            with self.assertRaisesRegex(ModelConflict, 'STALE_PARENT'):
                save_from(source)
            second = save_from(first['master'])
            self.assertTrue(second['history_pending'])
        self.assertEqual([Path(row['output']).name for row in (first, second)], ['v02', 'v03'])

        repaired = history.record(dict(source=second['master'], set_current=True))
        parent = history.get(repaired['version']['parent'])['version']
        self.assertEqual(Path(parent['absolute_source']), Path(first['master']))
        self.assertEqual(parent['parent'], original['version']['id'])

    def test_history_archive_does_not_hold_the_workspace_task_lock(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from nbt_agent import tasks
        from nbt_project import history

        first = self.new(kind='component')
        first.save_draft('甲楼')
        other = self.new(kind='component').save_draft('乙楼')
        task = tasks.dispatch(self.root, 'create', dict(source=other['source'],
            source_sha256=other['source_sha256'], name='乙楼修改'))
        self.put(first, [1, 1, 1], 'stone')
        entered, release = Event(), Event()
        archive = history.record_produced_version

        def pause_archive(*args, **kwargs):
            entered.set()
            if not release.wait(15):
                raise TimeoutError('test archive was not released')
            return archive(*args, **kwargs)

        with patch.object(history, 'record_produced_version', side_effect=pause_archive):
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(first.save_draft)
                try:
                    self.assertTrue(entered.wait(15))
                    claimed = tasks.dispatch(self.root, 'claim', dict(id=task['id'], owner='乙楼制作'))
                    self.assertEqual(claimed['status'], 'in_progress')
                finally:
                    release.set()
                self.assertFalse(pending.result(timeout=15)['history_pending'])

    def test_legacy_desktop_cannot_publish_from_a_stale_parent(self):
        from nbt_web_revision import convert_web_json
        from nbt_detail_control import default_settings
        source = self.legacy_room()
        m = WorkingModel.open(self.root, source)
        self.put(m, [3,2,3], 'gold_block')
        first = m.save_draft()
        settings = default_settings()
        settings['operations'] = [dict(kind='box',label='修改',classification='body',lo=[6,2,6],hi=[6,2,6],state='stone')]
        request = self.root/'manual.json'
        request.write_text(json.dumps(dict(source=str(source),source_sha256=file_hash(source),
            context=str(source.parent.parent/'coordinates.json'),settings=settings,draft_only=True)),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'STALE_PARENT'):
            convert_web_json(request)
        self.assertEqual(m._read_head(m._building)['revision'], first['revision'])
        self.assertFalse((source.parent.parent.parent/'v02').exists())

    def test_managed_identity_cannot_fall_back_to_legacy_or_evidence_source(self):
        m = self.room()
        first = m.save_draft('受管身份')
        version = Path(first['output'])
        with self.assertRaisesRegex(ValueError,'SOURCE'):
            WorkingModel.open(self.root, version/'master/preopening.snbt')
        (version/'model-version.json').unlink()
        with self.assertRaisesRegex(ValueError,'清单'):
            WorkingModel.open(self.root, first['source'])

    def test_finalize_rejects_a_damaged_managed_version_before_export(self):
        from nbt_finalize import finalize
        first = self.room().save_draft('定稿绑定')
        (Path(first['output'])/'model-instances.json').write_text('{}', encoding='utf8')
        with self.assertRaisesRegex(ValueError,'文件已变化'):
            finalize(self.root, first['source'])
        self.assertFalse((self.root/'nbt_models/_exports').exists())

    def test_saved_free_voxels_enforce_reserved_space_and_required_routes(self):
        m = self.new(context=dict(mode='standalone',openings=[],
            reserved_boxes=[dict(lo=[2,1,2],hi=[2,1,2])]))
        m.model.put((2,1,2), 'stone')
        with self.assertRaisesRegex(ValueError,'RESERVED'):
            m.save_draft('留白检查')
        m = WorkingModel(self.root,[6,5,3],context=dict(mode='standalone',openings=[],
            require_routes=True,start=[1.5,1,1.5],targets={'end':[4.5,1,1.5]}))
        m.model.box((0,0,0),(5,0,2),'stone')
        m.model.box((3,1,0),(3,4,2),'stone')
        with self.assertRaisesRegex(ValueError,'ROUTE'):
            m.save_draft('路线检查')

    def test_candidate_validation_uses_saved_managed_reserved_space(self):
        from nbt_review.candidate import validate_candidate
        from nbt_detail_control import default_settings,preview_effect

        model=self.room()
        model.context['reserved_boxes']=[dict(lo=[8,1,8],hi=[8,1,8])]
        source=model.save_draft('候选检查留白')
        settings=default_settings()
        settings['operations']=[dict(kind='box',label='Test reserved space',
            lo=[8,1,8],hi=[8,1,8],state='stone',classification='body')]
        request=dict(source=source['source'],context=str(Path(source['output'])/'coordinates.json'),settings=settings)
        preview=preview_effect(request,self.root/'preview')
        result=validate_candidate(request,preview['snapshot'],self.root/'validation')
        self.assertFalse(result['passed'])
        self.assertIn('RESERVED_SPACE',result['checks']['candidate_geometry']['error'])
        self.assertTrue(read_master(source['source'])[0].get((8,1,8)).endswith(':air'))

    def test_legacy_floor_context_protection_is_effective(self):
        source = self.legacy_room()
        context = source.parent.parent/'coordinates.json'
        data = json.loads(context.read_text(encoding='utf8'))
        data['floor_context'] = dict(protected_boxes=[dict(lo=[3,1,3],hi=[3,1,3])])
        context.write_text(json.dumps(data),encoding='utf8')
        m = WorkingModel.open(self.root,source)
        with self.assertRaisesRegex(ValueError,'保护'):
            self.put(m,[3,1,3],'gold_block')

    def test_sealed_draft_reopens_and_carves_through_real_cli(self):
        m = WorkingModel(self.root,[7,6,7],context=dict(mode='standalone',
            openings=[dict(id='door',lo=[3,1,0],hi=[3,3,0],facing='north')],interior_probes=[[3,2,3]]))
        m.apply_operations([dict(kind='box',label='外壳',classification='wall',lo=[0,0,0],hi=[6,5,6],state='stone'),
            dict(kind='box',label='内部',classification='body',lo=[1,1,1],hi=[5,4,5],state='air')])
        m.seal()
        first = m.save_draft('封闭接续')
        request = self.root/'open.json'
        request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),
            actions=[dict(method='open_declared')],positions=[[3,1,0]])),encoding='utf8')
        run = subprocess.run([sys.executable,'-B',str(SCRIPTS/'nbt_working_model.py'),'--workspace',str(self.root),'--request',str(request)],capture_output=True,text=True,encoding='utf8')
        self.assertEqual(run.returncode,0,run.stdout+run.stderr)
        self.assertEqual(json.loads(run.stdout)['result']['model']['samples'][0]['value'],['minecraft:air',False])

    def test_binary_wall_sidecar_changes_invalidate_the_working_copy(self):
        from nbt_assembly import Volume
        from nbt_snbt import write_binary
        model = Volume([4,4,4])
        model.put((1,1,1),'stone')
        source = self.root/'external/model.nbt'
        write_binary(source,model,{(1,1,1)})
        working = WorkingModel.open(self.root,source,kind='component')
        file = source.parent/'wall_mask.json'
        data = json.loads(file.read_text(encoding='utf8'))
        data['wall_positions'] = []
        file.write_text(json.dumps(data),encoding='utf8')
        with self.assertRaisesRegex(ValueError,'STALE_SOURCE'):
            working.save_draft('墙层失效')

    def test_desktop_component_draft_uses_component_validation(self):
        from nbt_web_revision import convert_web_json
        from nbt_review.candidate import validate_candidate
        from nbt_detail_control import default_settings,preview_effect
        m = self.new(kind='component')
        m.install('panel',block_recipe(),[4,1,4])
        first = m.save_draft('独立构件')
        settings = default_settings()
        settings['operations'] = [dict(kind='box',label='添格',classification='body',lo=[8,1,4],hi=[8,1,4],state='gold_block')]
        request = self.root/'component.json'
        request.write_text(json.dumps(dict(source=first['source'],source_sha256=file_hash(first['source']),
            context=str(Path(first['output'])/'coordinates.json'),settings=settings,draft_only=True)),encoding='utf8')
        from nbt_detail_control import inspect_source, source_snapshot
        self.assertTrue(inspect_source(first['source'])['editing_ready'])
        baseline = source_snapshot(json.loads(request.read_text(encoding='utf8')),self.root/'baseline')
        self.assertFalse(baseline['read_only_view'])
        payload=json.loads(request.read_text(encoding='utf8'))
        preview=preview_effect(payload,self.root/'preview')
        result=validate_candidate(payload,preview['snapshot'],self.root/'validation')
        self.assertTrue(result['passed'],result)
        from nbt_project.queues import check_source
        batch=check_source(Path(first['source']))
        self.assertTrue(batch['passed'],batch)
        self.assertEqual(batch['checks']['geometry_routes']['details']['whole_model'],'not_applicable_to_component')
        result = convert_web_json(request)
        reopened = WorkingModel.open(self.root,result['master'])
        self.assertEqual(reopened.kind,'component')
        self.assertIn('panel',reopened.instances)
        self.assertEqual(reopened.model.get((8,1,4)),'minecraft:gold_block')
        self.assertFalse((self.root/'nbt_models/_exports').exists())

    def test_flat_legacy_source_uses_its_version_description(self):
        from nbt_refine import save_master
        source = self.legacy_room()
        flat = source.parent.parent/'building.master.json.gz'
        model,walls = read_master(source)
        save_master(flat,model,walls)
        result = WorkingModel.open(self.root,flat).save_draft()
        self.assertFalse(result['history_pending'])

    def test_standalone_48_draft_can_be_derived_with_instances(self):
        from nbt_project.history import History
        m = WorkingModel(self.root,[48,6,48],kind='component')
        m.install('panel',block_recipe(),[4,1,4])
        first = m.save_draft('方形独立构件')
        # Older managed drafts recorded mode only in coordinates.json.
        description = Path(first['output'])/'room_description.json'
        metadata = json.loads(description.read_text(encoding='utf8'))
        metadata.pop('mode',None)
        description.write_text(json.dumps(metadata),encoding='utf8')
        m.save_draft()
        result = History(self.root).derive(first['history']['version']['id'])
        reopened = WorkingModel.open(self.root,result['source'])
        self.assertIn('panel',reopened.instances)
        self.assertEqual(reopened.context['mode'],'standalone')
        self.assertNotEqual(reopened.parent_revision,first['revision'])

    def test_old_pending_history_with_missing_parent_is_repaired_from_manifest(self):
        from nbt_project.history import History
        m = self.new(kind='component')
        a = m.save_draft('修复历史父链')
        self.put(m,[1,1,1],'stone')
        b = m.save_draft()
        history = History(self.root)
        with history.lock():
            data,head = history.state()
            data['versions'][b['history']['version']['id']]['parent'] = None
            history.commit(data,head,'simulate legacy interrupted ancestry')
        retried = m.save_draft()
        self.assertFalse(retried['history_pending'])
        self.assertEqual(history.get(b['history']['version']['id'])['version']['parent'],a['history']['version']['id'])

    def test_constraints_and_budget_survive_cli_reopen(self):
        m = self.new(kind='component',limits=dict(max_changed_positions=2))
        first = m.save_draft('跨会话预算')
        m = WorkingModel.open(self.root,first['source'],limits=dict(max_changed_positions=100))
        self.assertEqual(m.limits['max_changed_positions'],2)
        self.put(m,[1,1,1],'stone')
        self.put(m,[2,1,1],'stone')
        with self.assertRaisesRegex(ValueError,'上限'):
            self.put(m,[3,1,1],'stone')

    def test_interrupted_head_retry_cannot_rewind_another_publication(self):
        m = self.new(kind='component')
        a = m.save_draft('中断重放')
        self.put(m,[1,1,1],'stone')
        with patch('nbt_composition.object_scene.atomic',side_effect=OSError('head interrupted')):
            with self.assertRaises(OSError):
                m.save_draft()
        other = WorkingModel.open(self.root,a['source'])
        self.put(other,[2,1,1],'stone')
        c = other.save_draft()
        retried = m.save_draft()
        self.assertFalse(retried['history_pending'])
        self.assertEqual(m._read_head(m._building)['revision'],c['revision'])
        self.assertEqual(m._history_source(m._building),Path(c['source']).relative_to(m.workspace).as_posix())

    def test_history_selection_preflights_managed_files_before_committing(self):
        from nbt_project.history import History
        m = self.new(kind='component')
        a = m.save_draft('选择版本检查')
        self.put(m,[1,1,1],'stone')
        b = m.save_draft()
        history = History(self.root)
        before = history.state()[1]
        (Path(a['output'])/'model-instances.json').write_text('{}',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'文件已变化'):
            history.current(a['history']['version']['id'])
        self.assertEqual(history.state()[1],before)
        self.assertEqual(m._read_head(m._building)['revision'],b['revision'])

    def test_failed_history_restore_never_exposes_a_version_directory(self):
        from nbt_project.history import History
        from unittest.mock import patch

        original = self.new(kind='component').save_draft('中断恢复')
        history = History(self.root)
        before = history.state()[1]
        building = Path(original['output']).parent
        folders = set(building.iterdir())
        with patch('nbt_project.history.history_source', side_effect=ValueError('restore roundtrip failed')):
            with self.assertRaisesRegex(ValueError, 'restore roundtrip failed'):
                history.derive(original['history']['version']['id'])
        self.assertEqual(history.state()[1], before)
        self.assertEqual(set(building.iterdir()), folders)
        restored = history.derive(original['history']['version']['id'])
        self.assertNotEqual(restored['source'], original['source'])

    def test_desktop_and_cli_from_the_same_parent_have_one_winner(self):
        from concurrent.futures import ThreadPoolExecutor
        from nbt_detail_control import default_settings
        m = self.room()
        a = m.save_draft('桌面命令并发')
        cli_request = self.root/'cli-race.json'
        cli_request.write_text(json.dumps(dict(source=a['source'],source_sha256=file_hash(a['source']),
            actions=[dict(method='patch',changes=[dict(pos=[8,1,8],before=['minecraft:air',False],after=['minecraft:gold_block',False])])],
            save_draft={})),encoding='utf8')
        settings = default_settings()
        settings['operations'] = [dict(kind='box',label='桌面并发',classification='body',lo=[7,1,7],hi=[7,1,7],state='stone')]
        desktop_request = self.root/'desktop-race.json'
        desktop_request.write_text(json.dumps(dict(source=a['source'],source_sha256=file_hash(a['source']),
            context=str(Path(a['output'])/'coordinates.json'),settings=settings,draft_only=True)),encoding='utf8')
        commands = [
            [sys.executable,'-B',str(SCRIPTS/'nbt_working_model.py'),'--workspace',str(self.root),'--request',str(cli_request)],
            [sys.executable,'-B',str(SCRIPTS/'nbt_web_revision.py'),'--input',str(desktop_request)]]
        def execute(command):
            return subprocess.run(command,capture_output=True,text=True,encoding='utf8')
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(execute,commands))
        self.assertEqual(sorted(item.returncode for item in results),[0,1],[item.stdout+item.stderr for item in results])
        failed = next(item for item in results if item.returncode)
        self.assertIn('STALE_PARENT',failed.stdout)
        head = m._read_head(m._building)
        self.assertEqual(head['source'],m._history_source(m._building))
        reopened = WorkingModel.open(self.root,head['source'])
        self.assertIn('panel',reopened.instances)
        # The rejected request is still available after the publishing process exits.
        # Reopen the winning source explicitly before applying the independent edit.
        if results[0].returncode:
            rejected = json.loads(cli_request.read_text(encoding='utf8'))
            change, = rejected['actions'][0]['changes']
            reopened.patch([change])
            recovered = reopened.save_draft()
        else:
            rejected = json.loads(desktop_request.read_text(encoding='utf8'))
            rejected.update(source=str(reopened.source),source_sha256=reopened.source_sha256,
                context=str(reopened.source.parent.parent/'coordinates.json'))
            desktop_request.write_text(json.dumps(rejected),encoding='utf8')
            retry = execute(commands[1])
            self.assertEqual(retry.returncode,0,retry.stdout+retry.stderr)
            recovered = reopened._read_head(reopened._building)
        latest = WorkingModel.open(self.root,recovered['source'])
        self.assertEqual(latest.model.get((7,1,7)),'minecraft:stone')
        self.assertEqual(latest.model.get((8,1,8)),'minecraft:gold_block')


if __name__ == '__main__':
    unittest.main(verbosity=2)
