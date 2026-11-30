from pathlib import Path
import sys
import json
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import Inn, box
from nbt_assembly import Volume
from nbt_building.detail_door_hood import compile_door_hood
from nbt_building.detail_counters import compile_counter_run
from nbt_building.detail_bearing import BearingBaseline, audit_bearing
from nbt_building.stair_states import audit_stair_updates
from nbt_collision import check_routes
from nbt_composition.route_diagnosis import diagnose_access
from nbt_composition.working_model import WorkingModel, model_hash
from nbt_project.batches import sha
from nbt_refine import read_master, save_master


class Merge(Inn):
    def test_two_locally_stable_edits_can_change_a_wall_arm_at_merge(self):
        self.baseline()
        root = self.claim('root','lead')
        area = box((6,0,2),(9,3,4))
        self.issue(root,dict(id='stonework',read_boxes=[area],write_boxes=[area]))
        parent = self.claim('stonework','region')
        wall,host = [7,1,3],[8,1,3]
        specs = [dict(id=key,read_boxes=[box((p[0],0,p[2]),(p[0],2,p[2]))],write_boxes=[box(p,p)],
                      components=[dict(id=key+'_edge',intent='Shape the opening',position=p)])
                 for key,p in (('wall',wall),('host',host))]
        self.issue(parent,*specs)
        air = ['minecraft:air',False]
        state = 'minecraft:stone_brick_wall[east=none,north=none,south=none,up=true,west=none]'
        left = self.submit(self.claim('wall'),specs[0],[dict(pos=wall,before=air,after=[state,False])])
        right = self.submit(self.claim('host'),specs[1],[dict(pos=host,before=air,after=['minecraft:stone',False])])
        failed = self.call('plan_merge',error='WALL_UPDATE_DRIFT',**self.merge_params(root,self.select(left,right)))
        mismatch, = failed['details']['findings']
        self.assertEqual(mismatch['position'],wall)
        self.assertEqual(mismatch['resolved'],{'east':'low'})
        self.assertEqual(mismatch['neighbours'],[dict(position=host,owner='host')])
        self.assertEqual(sha(self.source),self.parent_hash)

    def test_wall_replay_distinguishes_ceiling_coverage_from_post_override(self):
        from nbt_building.wall_states import audit_wall_updates

        p,top = (3,1,3),(3,2,3)
        old,new = Volume((8,5,8)),Volume((8,5,8))
        old.put(p,'stone_brick_wall[east=none,north=low,south=low,up=false,west=none]')
        old.put((3,1,2),'stone')
        old.put((3,1,4),'stone')
        new.blocks = dict(old.blocks)
        new.put(top,'stone_brick_slab[type=bottom]')
        _,bad = audit_wall_updates(old,new,{top:'lintel'})
        item, = bad['findings']
        self.assertEqual(item['resolved'],dict(north='tall',south='tall'))
        self.assertEqual(item['neighbours'],[dict(position=list(top),owner='lintel')])
        _,redacted = audit_wall_updates(old,new,{top:'lintel'},visible=lambda q:q==p)
        self.assertEqual(redacted,dict(findings=[],outside_read_scope=True))
        new.put(top,'torch')
        _,bad = audit_wall_updates(old,new,{top:'light'})
        self.assertEqual(bad['findings'][0]['resolved'],{'up':'true'})
        new.put(top,'stone_slab[type=top]')
        proof,failure = audit_wall_updates(old,new,{top:'lintel'})
        self.assertIsNone(failure)
        self.assertEqual(proof['checked_walls'],1)
        new.put(top,'end_rod')
        proof,failure = audit_wall_updates(old,new,{top:'unknown_shape'})
        self.assertIsNone(failure)
        self.assertEqual(proof['unverified_examples'],[list(p)])
        _,strict = audit_wall_updates(old,new,{top:'unknown_shape'},require_proof=[p])
        self.assertEqual(strict,dict(unverified_required_walls=[list(p)],outside_read_scope=False))
        _,redacted = audit_wall_updates(old,new,{top:'unknown_shape'},visible=lambda q:q==p,require_proof=[p])
        self.assertEqual(redacted,dict(unverified_required_walls=[],outside_read_scope=True))

    def test_local_fences_recheck_their_material_family_after_merge(self):
        left,right = [7,2,3],[8,2,3]
        self.model.box((7,1,3),(8,2,3),'stone')
        save_master(self.source,self.model,{(3,5,3)})
        self.parent_hash = sha(self.source)
        self.baseline()
        root = self.claim('root','lead')
        area = box((7,1,2),(8,2,3))
        self.issue(root,dict(id='guard',write_boxes=[area],read_boxes=[area]))
        region = self.claim('guard','region')
        specs = [dict(id=key,write_boxes=[box(pos,pos)],read_boxes=[box((pos[0],1,2),pos)],
                      components=[dict(id=key+'_fence',intent='Build guard',position=pos)])
                 for key,pos in (('wood',left),('brick',right))]
        self.issue(region,*specs)
        left_edit = dict(pos=left,before=['minecraft:stone',False],after=[
            'minecraft:spruce_fence[east=true,north=false,south=false,west=false]',False])
        right_edit = dict(pos=right,before=['minecraft:stone',False],after=[
            'minecraft:nether_brick_fence[east=false,north=false,south=false,west=true]',False])
        wood = self.submit(self.claim('wood'),specs[0],[left_edit])
        brick = self.submit(self.claim('brick'),specs[1],[right_edit])
        self.assertTrue(wood['fence_updates']['checked_sides'])
        self.assertTrue(brick['fence_updates']['checked_sides'])
        error = self.call('plan_merge',error='FENCE_UPDATE_DRIFT',
                          **self.merge_params(root,self.select(wood,brick)))
        self.assertEqual([(item['position'],item['owner'],item['neighbour_owner'],item['direction'])
                          for item in error['details']['findings']],
                         [(left,'wood','brick','east'),(right,'brick','wood','west')])
        self.assertTrue(all(item['saved_connection'] and not item['resolved_connection']
                            for item in error['details']['findings']))
        self.assertEqual(sha(self.source),self.parent_hash)
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')),[])

        parent = dict(region,parent_id='guard')
        del parent['package_id']
        self.call('reissue',**parent,run_revision=self.call('inspect')['revision'],target_id='brick',
                  target_revision=1,package=specs[1])
        right_edit['after'][0] = right_edit['after'][0].replace('nether_brick','oak')
        corrected = self.submit(self.claim('brick',revision=2),specs[1],[right_edit])
        selection = self.select(wood,corrected)
        merged = self.call('plan_merge',**self.merge_params(root,selection))
        saved = self.call('save_draft',**self.merge_params(root,selection),
                          merge_sha256=merged['merge_sha256'],technical_trial='pending_visual_review')
        attachment = (self.workspace/saved['source']).parents[1]/'editing/authoring-run.json'
        self.assertEqual(json.loads(attachment.read_bytes())['fence_updates'],merged['validation']['fence_updates'])

    def test_fence_audit_checks_family_changes_without_disclosing_an_unread_host(self):
        from nbt_connections import audit_fence_updates

        old,new = Volume((8,5,8)),Volume((8,5,8))
        p,q = (3,1,3),(4,1,3)
        old.put(p,'spruce_fence[east=true,north=false,south=false,west=false]')
        old.put(q,'oak_fence[east=false,north=false,south=false,west=true]')
        new.blocks = dict(old.blocks)
        new.put(p,'nether_brick_fence[east=true,north=false,south=false,west=false]')
        _,error = audit_fence_updates(old,new,{p:'builder'})
        self.assertEqual([(item['position'],item['direction']) for item in error['findings']],
                         [(list(p),'east'),(list(q),'west')])
        _,redacted = audit_fence_updates(old,new,{p:'builder'},visible=lambda pos:pos==p)
        self.assertEqual(redacted,dict(findings=[],outside_read_scope=True))
        old.put(q,'air')
        new.blocks = dict(old.blocks)
        new.put(p,'oak_fence[east=true,north=false,south=false,west=false]')
        self.assertEqual(audit_fence_updates(old,new,{p:'builder'}),(None,None))

    def test_fence_side_rechecks_a_gate_rotation_but_accepts_its_opening(self):
        from nbt_connections import audit_fence_updates

        old,new = Volume((8,5,8)),Volume((8,5,8))
        p,q = (3,1,3),(4,1,3)
        old.put(p,'spruce_fence[east=true,north=false,south=false,west=false]')
        old.put(q,'spruce_fence_gate[facing=north,open=false]')
        new.blocks = dict(old.blocks)
        new.put(q,'spruce_fence_gate[facing=north,open=true]')
        proof,failure = audit_fence_updates(old,new,{q:'gate'})
        self.assertIsNone(failure)
        self.assertEqual(proof['checked_sides'],1)
        new.put(q,'spruce_fence_gate[facing=east,open=true]')
        _,error = audit_fence_updates(old,new,{q:'gate'})
        item, = error['findings']
        self.assertEqual((item['position'],item['direction'],item['neighbour_owner']),(list(p),'east','gate'))
        self.assertTrue(item['saved_connection'])
        self.assertFalse(item['resolved_connection'])

    def test_half_faces_and_unknown_neighbours_do_not_fake_bearing(self):
        model = Volume((10,7,10))
        model.box((4,0,4),(4,1,4),'stone')
        model.put((4,2,4),'stone_brick_slab[type=bottom]')
        after = Volume(model.size)
        after.blocks = dict(model.blocks)
        p = (5,2,4)
        after.put(p,'stone_brick_slab[type=top]')
        frozen = BearingBaseline(model)
        _, failure = audit_bearing(frozen,after,{p:'finisher'})
        self.assertEqual(failure['code'],'DETAIL_UNANCHORED')
        self.assertEqual(failure['findings'][0]['fine_positions'],[list(p)])
        after.put(p,'stone_brick_slab[type=bottom]')
        proof, failure = audit_bearing(frozen,after,{p:'finisher'})
        self.assertIsNone(failure)
        self.assertEqual(proof['checked_new_fine_blocks'],1)
        after.put(p,'stone_brick_slab[type=top]')
        after.put((5,1,4),'glass_pane')
        # This bounded pane is below the top slab with a real gap.
        _, failure = audit_bearing(frozen,after,{p:'finisher'})
        self.assertEqual(failure['code'],'DETAIL_UNANCHORED')
        after.put((6,2,4),'oak_fence')
        _, failure = audit_bearing(frozen,after,{p:'finisher'})
        self.assertEqual(failure['code'],'DETAIL_BEARING_UNVERIFIED')
        self.assertEqual(failure['findings'][0]['unknown_contacts'],[[6,2,4]])


    def test_merge_rejects_lantern_only_after_both_remote_bearers_are_cut(self):
        self.model.put((4,5,4),'minecraft:air')
        for x in (7,10):
            self.model.box((x,1,6),(x,3,6),'stone')
        self.model.box((8,3,6),(9,3,6),'stone')
        lamp = [8,2,6]
        self.model.put(lamp,'lantern[hanging=true]')
        save_master(self.source,self.model,{(3,5,3)})
        self.parent_hash = sha(self.source)
        self.baseline()
        root = self.claim('root','lead')
        area = box((7,1,6),(10,3,6))
        self.issue(root,dict(id='roof', write_boxes=[area], read_boxes=[area]))
        region = self.claim('roof','region')
        specs = []
        for key,pos in (('left',[7,2,6]),('right',[10,2,6])):
            scope = box(pos,pos)
            specs.append(dict(id=key,write_boxes=[scope],read_boxes=[scope],components=[
                dict(id=key+'_remove',intent='Remove timber bearer',position=pos)]))
        self.issue(region,*specs)
        receipts = []
        for spec in specs:
            pos = spec['write_boxes'][0]['lo']
            row = self.submit(self.claim(spec['id']),spec,
                              [dict(pos=pos,before=['minecraft:stone',False],after=['minecraft:air',False])])
            self.assertNotIn('fixture_support',row)
            receipts.append(row)
        one = self.call('plan_merge',**self.merge_params(root,self.select(receipts[0])))
        self.assertEqual(one['validation']['fixture_support']['checked_fixtures'],1)
        rejected = self.call('plan_merge',error='FIXTURE_SUPPORT_LOST',**self.merge_params(root,self.select(*receipts)))
        fault, = rejected['details']['findings']
        self.assertEqual(fault['position'],lamp)
        self.assertEqual(fault['previous_carrier'],[8,3,6])
        self.assertEqual(fault['reason'],'lost_grounded_support')
        self.assertEqual(fault['detached_at'],[
            dict(position=[7,2,6],owner='left'),dict(position=[10,2,6],owner='right')])
        self.assertEqual(sha(self.source),self.parent_hash)

    def test_merge_detects_a_full_block_bearing_cut_behind_two_touching_slabs(self):
        self.model.box((7,5,6),(7,7,6),'stone')
        self.model.put((8,7,6),'stone')
        save_master(self.source,self.model,{(3,5,3)})
        self.parent_hash = sha(self.source)
        self.baseline()
        root = self.claim('root','lead')
        self.issue(root,dict(id='canopy',write_boxes=[box((7,6,6),(10,7,6))]))
        region = self.claim('canopy','region')
        a,b,cut = [9,7,6],[10,7,6],[7,6,6]
        verge = dict(id='tiles',write_boxes=[box(a,b)],read_boxes=[box(a,b)],components=[
            dict(id='tile_run',intent='Extend the stone coping',position=a)])
        pier = dict(id='pier',write_boxes=[box(cut,cut)],read_boxes=[box(cut,cut)],components=[
            dict(id='beam_cut',intent='Potential notch in the pier',position=cut)])
        self.issue(region,verge,pier)
        air = ['minecraft:air',False]
        edits = [dict(pos=p,before=air,after=['minecraft:stone_brick_slab[type=bottom]',False]) for p in (a,b)]
        built = self.submit(self.claim('tiles'),verge,edits)
        self.assertEqual(built['detail_bearing']['checked_new_fine_blocks'],2)
        notched = self.submit(self.claim('pier'),pier,[dict(pos=cut,before=['minecraft:stone',False],after=air)])
        rejected = self.call('plan_merge',error='DETAIL_UNANCHORED',
                             **self.merge_params(root,self.select(built,notched)))
        failure, = rejected['details']['findings']
        self.assertEqual(failure['fine_positions'],[a,b])
        self.assertEqual(failure['component_blocks'],4)
        self.assertEqual(failure['detached_faces'],[dict(position=cut,owner='pier')])
        repair = rejected['details']['repair']
        self.assertEqual(repair['status'],'candidates_ready')
        proposed, = repair['candidates']
        self.assertEqual(proposed['restores'],[dict(position=cut,owner='pier',value=['minecraft:stone',False])])
        self.assertEqual(proposed['contact_distribution'],dict(farthest_face_steps=3,total_face_steps=5,fine_blocks=2))
        self.assertEqual(proposed['writes_remaining'],2)
        self.assertTrue(proposed['validation']['whole_routes_passed'])
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')),[])
        selected = self.select(built)
        receipt = self.call('plan_merge',**self.merge_params(root,selected))
        self.assertEqual(receipt['model_sha256'],proposed['model_sha256'])
        saved = self.call('save_draft',**self.merge_params(root,selected),merge_sha256=receipt['merge_sha256'],
                          technical_trial='pending_visual_review',name_zh='合成旅店')
        attachment = (self.workspace/saved['source']).parents[1]/'editing/authoring-run.json'
        self.assertEqual(json.loads(attachment.read_bytes())['detail_bearing'],receipt['validation']['detail_bearing'])

    def test_stair_audit_redacts_unreadable_geometry_and_carries_legacy_shapes(self):
        p, q = (3,2,3), (4,2,3)
        before, after = Volume((8,5,8)), Volume((8,5,8))
        before.put(p,'oak_stairs[facing=east]')
        after.blocks = dict(before.blocks)
        after.put(q,'spruce_stairs[facing=north]')
        _, error = audit_stair_updates(before,after,{q:'operator'},visible=lambda pos: pos==q)
        self.assertEqual(error,dict(findings=[],outside_read_scope=True))

        before.put(p,'oak_stairs[facing=east,shape=inner_right]')
        before.put(q,'spruce_stairs[facing=east]')
        after.blocks = dict(before.blocks)
        after.put(q,'dark_oak_stairs[facing=east]')
        self.assertEqual(audit_stair_updates(before,after,{q:'operator'}),(None,None))
        after.put(q,'dark_oak_stairs[facing=west]')
        proof, error = audit_stair_updates(before,after,{q:'operator'})
        self.assertIsNone(error)
        self.assertEqual(proof['checked_stairs'],2)

    def test_two_locally_stable_stairs_cannot_merge_into_an_unintended_corner(self):
        self.baseline()
        root = self.claim('root', 'lead')
        self.issue(root, dict(id='verge', write_boxes=[box((6,5,5),(12,5,8))]))
        region = self.claim('verge', 'region')
        first, trigger, remote = [7,5,6], [8,5,6], [12,5,8]
        left = dict(id='slope', write_boxes=[box(first,first)], read_boxes=[box(first,first)],
                    components=[dict(id='main_tile', intent='Keep the main slope straight', position=first)])
        right = dict(id='return', write_boxes=[box(trigger,trigger),box(remote,remote)],
                     read_boxes=[box(trigger,trigger),box(remote,remote)],
                     components=[dict(id='end_tile', intent='Blend in the return', position=trigger)])
        self.issue(region, left, right)
        air = ['minecraft:air', False]
        main = dict(pos=first,before=air,after=['minecraft:stone_brick_stairs[facing=east]',False])
        side = dict(pos=trigger,before=air,after=['minecraft:spruce_stairs[facing=north]',False])
        trim = dict(pos=remote,before=air,after=['minecraft:stone',False])
        slope = self.submit(self.claim('slope'),left,[main])
        return_tiles = self.submit(self.claim('return'),right,[side,trim])
        error = self.call('plan_merge', error='STAIR_UPDATE_DRIFT',
                          **self.merge_params(root,self.select(slope,return_tiles)))
        finding, = error['details']['findings']
        self.assertEqual(finding['position'], first)
        self.assertEqual(finding['saved_shape'], 'straight')
        self.assertEqual(finding['resolved_shape'], 'outer_left')
        self.assertEqual(finding['owner'], 'slope')
        self.assertEqual(finding['restoring_neighbours'], [dict(position=trigger, owner='return')])
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')), [])

        parent = dict(region, parent_id=region['package_id'])
        del parent['package_id']
        self.call('reissue', **parent, run_revision=self.call('inspect')['revision'], target_id='return',
                  target_revision=1, package=right)
        side['after'][0] = 'minecraft:spruce_stairs[facing=east]'
        corrected = self.submit(self.claim('return',revision=2),right,[side,trim])
        selected = self.select(slope, corrected)
        receipt = self.call('plan_merge', **self.merge_params(root,selected))
        proof = receipt['validation']['stair_updates']
        self.assertEqual(proof['checked_stairs'], 2)
        saved = self.call('save_draft', **self.merge_params(root,selected), merge_sha256=receipt['merge_sha256'],
                          technical_trial='pending_visual_review', name_zh='合成旅店')
        attachment = (self.workspace/saved['source']).parents[1]/'editing/authoring-run.json'
        self.assertEqual(json.loads(attachment.read_bytes())['stair_updates'], proof)

    def test_operating_stop_stays_connected_to_entrance_after_other_package_edits(self):
        for z in range(self.model.size[2]):
            if z != 5:
                self.model.box((8,1,z),(8,3,z),'stone')
        save_master(self.source,self.model,{(3,5,3)})
        self.parent_hash = sha(self.source)
        config = self.source.parents[1]/'coordinates.json'
        context = json.loads(config.read_bytes())
        context.update(targets={'hall':[5.5,1,6.5]}, require_routes=True)
        config.write_text(json.dumps(context),encoding='utf8')
        self.baseline()
        root = self.claim('root','lead')
        self.issue(root,dict(id='ground',write_boxes=[box((6,1,3),(15,3,8))]))
        region = self.claim('ground','region')
        recipe = dict(start=[11,1,6],end=[14,1,6],visitor_face='north')
        stop = dict(id='visitor',box=[[12,2,6],[12,2,6]],face='north',
                    feet=[12.5,1,5.5],height=1.25,max_distance=1)
        counter = dict(id='counter',write_boxes=[box((11,1,6),(14,2,6))],
                       read_boxes=[box((10,0,4),(15,3,8))],
                       components=[dict(id='desk',intent='Reach the service face',position=[11,1,6])],
                       detail_checks=[dict(id='service_counter',counter_run=recipe,use_stops=[stop])])
        door = dict(id='door',write_boxes=[box((8,1,5),(8,1,5)),box((7,1,8),(7,1,8))],
                    components=[dict(id='divider',intent='Edit the partition',position=[8,1,5])])
        self.issue(region,counter,door)
        blocks = compile_counter_run(recipe)['blocks']
        patches = [dict(pos=pos,before=['minecraft:air',False],after=[value,False]) for pos,value in blocks]
        installed = self.submit(self.claim('counter'),counter,patches)
        self.assertEqual(installed['detail_checks'][0]['use_stops'][0]['id'],'visitor')
        blocked = self.submit(self.claim('door'),door,[
            dict(pos=[8,1,5],before=['minecraft:air',False],after=['minecraft:stone',False]),
            dict(pos=[7,1,8],before=['minecraft:air',False],after=['minecraft:stone',False])])
        failure = self.call('plan_merge',error='DETAIL_ACCESS_FAILED',
                            **self.merge_params(root,self.select(installed,blocked)))
        self.assertEqual(failure['details']['inaccessible'][0]['name'],'counter/service_counter/visitor')
        self.assertEqual(failure['details']['inaccessible'][0]['feet'],stop['feet'])
        diagnosed = failure['details']['diagnosis']
        self.assertEqual(diagnosed['status'],'verified_route_recovery')
        self.assertEqual(diagnosed['checked_stances'],2)
        self.assertEqual(diagnosed['positions'],[dict(pos=[8,1,5],package_id='door',
                                                    before='minecraft:air',after='minecraft:stone')])
        selected = self.select(installed)
        merge = self.call('plan_merge',**self.merge_params(root,selected))
        access = merge['validation']['detail_access']
        self.assertEqual(access['start'],[2.5,1,2.5])
        self.assertTrue(access['stops'][0]['reachable'])
        saved = self.call('save_draft',**dict(self.merge_params(root,selected),
                          merge_sha256=merge['merge_sha256'],technical_trial='pending_visual_review',
                          name_zh='合成旅店'))
        attachment = (self.workspace/saved['source']).parents[1]/'editing/authoring-run.json'
        self.assertEqual(json.loads(attachment.read_bytes())['detail_access'],access)

    def test_route_diagnosis_handles_paired_blockers_and_preserves_newly_opened_access(self):
        for initially_closed in (False, True):
            with self.subTest(initially_closed=initially_closed):
                before = Volume((14,5,9))
                before.box((0,0,0),(13,0,8),'stone')
                pair = ((4,1,4),(8,1,4))
                for x,_,_ in pair:
                    for z in range(9):
                        if z != 4:
                            before.box((x,1,z),(x,3,z),'stone')
                if initially_closed:
                    before.put(pair[0],'stone')
                after = Volume(before.size)
                after.blocks = dict(before.blocks)
                after.put(pair[0],'air' if initially_closed else 'stone')
                after.put(pair[1],'stone')
                after.put((7,1,7),'stone')
                changes = {pos:(owner,dict(before=[before.get(pos),False],after=[after.get(pos),False]))
                           for owner,pos in zip(('first','second','elsewhere'),(*pair,(7,1,7)),strict=True)}
                start, feet = (2.5,1,4.5), (11.5,1,4.5)
                self.assertFalse(check_routes(after,start,{'desk':feet})['passed'])
                snapshot = after.fingerprint()
                proof = diagnose_access(before,after,start,{'desk':feet},{feet},changes)
                self.assertEqual(proof['status'],'verified_route_recovery')
                self.assertEqual([tuple(row['pos']) for row in proof['positions']],
                                 [pair[1]] if initially_closed else list(pair))
                self.assertEqual(after.fingerprint(),snapshot)

    def test_declared_hood_is_replayed_at_submission_and_checks_the_combined_backing(self):
        self.model.put((4,8,7), 'stone')
        self.model.put((8,8,7), 'stone')
        save_master(self.source, self.model, {(3,5,3)})
        self.parent_hash = sha(self.source)
        self.baseline()
        root = self.claim('root', 'lead')
        self.issue(root, dict(id='entry',write_boxes=[box((2,4,3),(13,9,9))]))
        region = self.claim('entry', 'region')
        recipe = dict(opening=[[5,5,7],[7,7,7]],face='north')
        hood = dict(id='hood',write_boxes=[box((4,8,5),(8,9,6))],
                    read_boxes=[box((3,5,4),(9,9,7))],
                    components=[dict(id='awning',intent='Cover the approach',position=[4,8,6])],
                    detail_checks=[dict(id='entry_structure',door_hood=recipe)])
        underscoped = dict(hood,read_boxes=[box((3,5,4),(9,9,6))])
        self.issue(region,underscoped,error='SCOPE_EXCEEDED')
        backing = dict(id='backing',write_boxes=[box((4,8,7),(4,8,7))],
                       components=[dict(id='header',intent='Maintain the backing',position=[4,8,7])])
        coating = dict(id='coating',write_boxes=[box((8,8,7),(8,8,7))],
                       components=[dict(id='finish',intent='Change backing colour',position=[8,8,7])])
        self.issue(region,hood,backing,coating)
        lease = self.claim('hood')
        blocks = compile_door_hood(recipe)['blocks']
        patches = [dict(pos=pos,before=['minecraft:air',False],after=[value,False]) for pos,value in blocks]
        missing = self.submit(lease,hood,patches[1:],error='DETAIL_CHECK_FAILED')
        self.assertEqual(missing['details']['code'],'DETAIL_STATE_MISMATCH')
        installed = self.submit(lease,hood,patches)
        self.assertEqual(len(installed['detail_checks'][0]['pads']),2)
        moved = self.submit(self.claim('backing'),backing,[
            dict(pos=[4,8,7],before=['minecraft:stone',False],after=['minecraft:air',False])])
        conflict = self.call('plan_merge',error='DETAIL_CHECK_FAILED',
                             **self.merge_params(root,self.select(installed,moved)))
        self.assertEqual(conflict['details']['code'],'DOOR_HOOD_PAD_UNBACKED')
        self.assertEqual(conflict['details']['host'],[4,8,7])
        repainted = self.submit(self.claim('coating'),coating,[
            dict(pos=[8,8,7],before=['minecraft:stone',False],after=['minecraft:andesite',False])])
        self.call('plan_merge',error='READ_DEPENDENCY_CHANGED',
                  **self.merge_params(root,self.select(installed,repainted)))
        selected = self.select(installed)
        merge = self.call('plan_merge',**self.merge_params(root,selected))
        self.assertEqual(merge['validation']['detail_checks'],installed['detail_checks'])
        saved = self.call('save_draft',**dict(self.merge_params(root,selected),
                          merge_sha256=merge['merge_sha256'],technical_trial='pending_visual_review',
                          name_zh='合成旅店'))
        self.assertFalse(saved['approval_created'])
        attachment = (self.workspace/saved['source']).parents[1]/'editing/authoring-run.json'
        self.assertEqual(json.loads(attachment.read_bytes())['detail_checks'],installed['detail_checks'])

    def candidates(self, **options):
        root, _, left, right = self.delegate(**options)
        first = self.submit(self.claim(left['id']), left)
        second = self.submit(self.claim(right['id']), right)
        return root, self.select(first, second)

    def test_atomic_merge_roundtrip_and_parent_race(self):
        self.cli = True
        root, selected = self.candidates()
        merge = self.call('plan_merge', **self.merge_params(root, selected))
        self.assertEqual(merge['visual_review'], 'pending')
        params = dict(self.merge_params(root, selected), merge_sha256=merge['merge_sha256'], name_zh='合成旅店')
        self.call('save_draft', error='VISUAL_REVIEW_REQUIRED', **params)
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')), [])
        request = self.request('save_draft', technical_trial='pending_visual_review', **params)
        saved = self.send(request)
        self.assertTrue(saved['ok'], saved)
        self.assertEqual(saved, self.send(request))
        self.assertEqual(len(list(self.source.parents[2].glob('v_model_*'))), 1)
        model, walls = read_master(self.workspace / saved['data']['source'])
        self.assertEqual(model_hash(model, walls), merge['model_sha256'])
        self.assertNotIn((3, 5, 3), walls)
        self.assertEqual(model.get((9, 5, 3)), 'minecraft:spruce_planks')
        self.assertFalse(saved['data']['approval_created'])

    def test_parent_advance_blocks_entire_merge(self):
        root, selected = self.candidates()
        params = self.merge_params(root, selected)
        merge = self.call('plan_merge', **params)
        other = WorkingModel.open(self.workspace, self.source)
        other.patch([dict(pos=[0, 5, 0], before=['minecraft:oak_planks', False], after=['minecraft:stone', False])])
        other.save_draft(name_zh='合成旅店')
        self.call('save_draft', error='STALE_PARENT', **dict(self.merge_params(root, selected),
                  merge_sha256=merge['merge_sha256'], technical_trial='pending_visual_review', name_zh='合成旅店'))
        self.assertEqual(len(list(self.source.parents[2].glob('v_model_*'))), 1)

    def test_dependency_change_blocks_entire_merge(self):
        root, selected = self.candidates(gap=1)
        reply = self.call('plan_merge', error='READ_DEPENDENCY_CHANGED', **self.merge_params(root, selected))
        self.assertEqual(reply['details']['dependencies'][0]['reader'], 'desk_batch')
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')), [])

    def test_route_diagnosis_locates_a_sufficient_rollback_without_publishing(self):
        import json
        from nbt_assembly import Volume
        from nbt_project.batches import sha
        from nbt_refine import save_master

        model = Volume((16, 10, 12))
        model.box((0,0,0), (15,0,11), 'stone')
        model.box((7,1,0), (7,2,11), 'stone')
        openings = [(2,3), (8,9)]
        for start, end in openings:
            model.box((7,1,start), (7,2,end), 'air')
        save_master(self.source, model, set())
        self.parent_hash = sha(self.source)
        file = self.source.parents[1] / 'coordinates.json'
        file.write_text(json.dumps(dict(mode='standalone', openings=[], require_enclosure=False,
                                        require_routes=True, start=[2.5,1,5.5], targets={'east':[12.5,1,5.5]})),
                        encoding='utf8')
        self.call('create', mode='existing_draft', task='Furnish both passages')
        self.call('bind_baseline', run_revision=1, source=str(self.source), source_sha256=self.parent_hash,
                  spaces=[dict(id='hall', purpose='Cross the hall', box=box((0,1,0),(15,2,11)))])
        root = self.claim('root')
        self.issue(root, dict(id='hall', write_boxes=[box((6,1,1),(8,3,10))]))
        region = self.claim('hall')
        receipts = []
        for index, (start, end) in enumerate(openings):
            key = f'passage-{index}'
            spec = dict(id=key, write_boxes=[box((7,1,start),(7,2,end))],
                        components=[dict(id=f'obstacle-{index}', intent='Place an obstacle', position=[7,1,start])])
            self.issue(region, spec)
            edits = [dict(pos=[7,y,z], before=['minecraft:air',False], after=['minecraft:stone',False])
                     for y in (1,2) for z in range(start,end+1)]
            receipts.append(self.submit(self.claim(key), spec, edits))
        params = self.merge_params(root, self.select(*receipts))
        failed = self.call('plan_merge', error='ROUTE_FAILED', **params)
        self.assertNotIn('route_diagnosis', failed['details'])
        diagnosed = self.call('plan_merge', error='ROUTE_FAILED', diagnose_routes=True, **params)
        report = diagnosed['details']['route_diagnosis']
        self.assertEqual(report['status'], 'verified_route_recovery')
        self.assertEqual(report['route'], 'host')
        self.assertLessEqual(report['position_count'], 4)
        self.assertEqual(len({row['package_id'] for row in report['positions']}), 1)
        self.assertEqual(sha(self.source), self.parent_hash)
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')), [])

    def test_old_wall_layer_and_protected_position(self):
        _, _, left, _ = self.delegate(protected=[box((4, 5, 3), (4, 5, 3))])
        worker = self.claim(left['id'])
        edits = [dict(pos=[3, 5, 3], before=['minecraft:oak_planks', False], after=['minecraft:stone', False])]
        self.submit(worker, left, edits, error='PATCH_BASE_MISMATCH')
        edits[0].update(pos=[4, 5, 3], before=['minecraft:air', False])
        self.submit(worker, left, edits, error='PROTECTED_POSITION')

    def test_union_budget_and_duplicate_candidate_rejected(self):
        import json
        file = self.source.parents[1] / 'coordinates.json'
        coordinates = json.loads(file.read_bytes())
        file.write_text(json.dumps(dict(coordinates, max_changed_blocks=5)), encoding='utf8')
        root, selected = self.candidates()
        reply = self.call('plan_merge', error='CHANGE_BUDGET', **self.merge_params(root, selected))
        self.assertEqual(reply['details']['total'], 6)
        self.call('plan_merge', error='CANDIDATE_CHANGED', **self.merge_params(root, [selected[0]] * 2))
        self.assertEqual(list(self.source.parents[2].glob('v_model_*')), [])


if __name__ == '__main__':
    unittest.main()
