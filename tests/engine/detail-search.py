
import json
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import ENGINE
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_assembly import Volume
from nbt_building.contact_seam import compile_contact_seam, verify_contact_seam
from nbt_building.contact_seam_repair import (
    contact_repair_bounds, contact_repair_combinations, contact_repair_domains, joint_contact_repair_domains,
)
from nbt_building.detail_books import compile_book_wall
from nbt_building.detail_counters import compile_counter_run
from nbt_building.detail_door_hood import compile_door_hood
from nbt_building.detail_reading import compile_reading_bay
from nbt_building.display_wall import compile_display_wall, verify_display_wall
from nbt_collision import collision_cells
from nbt_building.detail_effect import verify_variant_geometry
from nbt_building.floor_inlay import compile_floor_inlay
from nbt_building.focus_visibility import compile_focus_visibility, verify_focus_visibility
from nbt_building.operation_route import compile_operation_route, verify_operation_route
from nbt_building.detail_search import search_bound_details, search_details
from nbt_building.detail_selection import diverse_cohort
from nbt_building.work_surface import compile_work_surface, verify_work_surface
from nbt_building.worktop_step import layered_worktop_options, worktop_step_options
from nbt_building.worktop_trim import worktop_trim_options
from nbt_review.seam_template import SeamReferenceError, derive_seam_template, open_repair_reference, open_repair_references
from nbt_snbt import save_snbt
from nbt_composition.working_model import ModelConflict, WorkingModel, file_hash
from nbt_registry import effective


class DetailSearch(unittest.TestCase):
    def test_approach_repair_discovers_second_layer_after_removing_first_blocker(self):
        from nbt_building.operation_route import compile_operation_route,verify_operation_route
        from nbt_building.operation_visibility_repair import approach_repair_options,compile_approach_replacements

        model = Volume((14,8,14))
        model.box((0,0,0),(13,0,13),'stone')
        front,rear = (6,2,6),(7,2,7)
        for pos in (front,rear):
            model.put(pos,'oak_planks')
        model.put((10,2,9),'bookshelf')
        route = dict(room=[[0,0,0],[13,5,13]],stops={'from':[5.5,1,5.5],'to':[6,1,5.5]},
                     order=['from','to'],max_length=2)
        approach = dict(leg=1,target=dict(id='shelf',position=[10,2,9],face='west',min_percent=100),
                        look_back=.5,min_run=.5,fov=100)
        walking,issue = verify_operation_route(model,compile_operation_route(route,model.size))
        self.assertIsNone(issue)
        effect = compile_operation_route(dict(route,approaches=[approach]),model.size)
        rules = compile_approach_replacements([{'from':'oak_planks','to':['air']}])
        options,stats,_,_ = approach_repair_options(model,effect,walking,rules,writable=lambda p:True,
                                                   max_writes=2,max_trials=8)
        candidate, = options
        self.assertEqual(candidate['edits'],{front:'minecraft:air',rear:'minecraft:air'})
        self.assertEqual(stats['trials'],2)
        self.assertEqual([(row['position'],row['revealed_after']) for row in stats['blockers']],
                         [(list(front),[]),(list(rear),[list(front)])])
        none,limited,_,_ = approach_repair_options(model,effect,walking,rules,writable=lambda p:True,
                                                  max_writes=2,max_trials=1)
        self.assertEqual(none,[])
        self.assertTrue(limited['search_truncated'])
        none,blocked,_,_ = approach_repair_options(model,effect,walking,rules,writable=lambda p:p!=rear,
                                                  max_writes=2,max_trials=8)
        self.assertEqual(none,[])
        self.assertIn(dict(position=list(rear),reason='outside_write_or_target'),blocked['exclusions'])
        with self.assertRaisesRegex(ValueError,'remove outline volume'):
            compile_approach_replacements([{'from':'oak_slab[type=bottom]','to':['oak_slab[type=top]']}])

    def test_approach_repair_preserves_the_path_and_each_segment_clearance(self):
        from nbt_agent.authoring_approach_repair import approach_route_preserved

        def route(path,widths):
            return dict(legs=[dict(path=path,segment_widths=widths)])

        path = [[2,1,3],[2.5,1,3],[3,1,3]]
        before = route(path,[1,1.4])
        self.assertTrue(approach_route_preserved(before,route(path,[1,1.5])))
        self.assertFalse(approach_route_preserved(before,route(path,[1,1.3])))
        self.assertFalse(approach_route_preserved(before,route([[2,1,3],[2.5,1,3.5],[3,1,3]],[1,1.4])))

    def test_route_approach_measures_visible_run_without_relaxing_walking_or_heading(self):
        from nbt_building.operation_route import compile_operation_route,verify_operation_route

        model = Volume((13,7,11))
        model.box((0,0,0),(12,0,10),'stone')
        model.put((10,2,7),'bookshelf')
        route = dict(room=[[0,0,0],[12,5,10]],stops={'from':[1.5,1,5.5],'to':[9.5,1,5.5]},
                     order=['from','to'],max_length=9)
        target = dict(id='shelf',position=[10,2,7],face='west',min_percent=50)
        approach = dict(leg=1,target=target,look_back=7,min_run=2)
        signed = compile_operation_route(dict(route,approaches=[approach]),model.size)
        original,issue = verify_operation_route(model,signed)
        self.assertIsNone(issue)
        self.assertGreater(original['approaches'][0]['longest_visible_run'],2)
        self.assertEqual(original,json.loads(json.dumps(original)))
        model.box((5,2,6),(9,2,6),'stone')
        walk,issue = verify_operation_route(model,compile_operation_route(route,model.size))
        self.assertIsNone(issue)
        self.assertEqual(walk['legs'][0]['path'],original['legs'][0]['path'])
        _,failure = verify_operation_route(model,signed)
        self.assertEqual(failure['code'],'OPERATION_APPROACH_HIDDEN')
        self.assertTrue(any([5,2,6]==blocker['position'] for row in failure['failures'][0]['intervals']
                            for blocker in row['blockers']))
        model.box((5,2,6),(9,2,6),'stone_slab[type=bottom]')
        low,issue = verify_operation_route(model,signed)
        self.assertIsNone(issue)
        self.assertEqual(low['legs'][0]['path'],walk['legs'][0]['path'])
        reversed_route = compile_operation_route(dict(route,order=['to','from'],approaches=[approach]),model.size)
        _,failure = verify_operation_route(model,reversed_route)
        self.assertEqual(failure['failures'][0]['longest_visible_run'],0)
        self.assertTrue(all(set(row['reasons'])=={'outside_frame'} for row in failure['failures'][0]['intervals']))
        model.put((10,2,7),'air')
        _,unknown = verify_operation_route(model,signed)
        self.assertEqual(unknown['code'],'OPERATION_APPROACH_UNVERIFIED')

    def test_joint_profile_repair_deduplicates_and_rejects_an_already_met_conflicting_claim(self):
        from nbt_agent.authoring_profile_repair import _joint_edits

        model = Volume((10,8,10))
        p = (4,5,4)
        current = 'birch_slab[type=top]'
        model.put(p,current)
        eave = 'spruce_slab[type=bottom]'
        window = 'stone_brick_slab[type=bottom]'
        selected = dict(eaves=('eave_course',dict(course={p:eave})),
            window=('window_assembly',dict(course={p:window},roles={p:'surround'})))
        scope = dict(lo=[3,4,3],hi=[5,6,5])
        other = dict(lo=[6,4,3],hi=[7,6,5])
        assignments = dict(eaves=dict(id='roofer',write_box=scope,read_box=scope),
                           window=dict(id='joiner',write_box=other,read_box=scope))
        rows = {p:[('eaves',dict(expected=eave)),('window',dict(expected=window))]}
        planned,issue = _joint_edits(model,selected,rows,assignments,[],[effective(current)])
        self.assertIsNone(issue)
        writes,owners,shared = planned
        self.assertEqual(list(writes),[p])
        self.assertEqual(effective(writes[p]),effective('birch_slab[type=bottom]'))
        self.assertEqual(owners,{p:'roofer'})
        self.assertEqual(shared[0]['checks'],['eaves','window'])
        selected['window'][1]['course'][p] = current
        rows[p].pop()
        plan,issue = _joint_edits(model,selected,rows,assignments,[],[])
        self.assertIsNone(plan)
        self.assertEqual(issue['code'],'PROFILE_REPAIR_CONFLICT')
        self.assertEqual(issue['position'],list(p))
        self.assertEqual([row['check'] for row in issue['checks']],['eaves','window'])

    def test_signed_eave_course_checks_turns_layers_and_bracket_recesses(self):
        from nbt_building.detail_eaves import (
            compile_eave_course, eave_footprint, verify_eave_backing, verify_eave_course,
        )
        from nbt_building.detail_occupancy import slab_profile_state

        model = Volume((16,10,16))
        outline = [[3,3],[12,3],[12,7],[8,7],[8,12],[3,12]]
        _,_,footprint = eave_footprint(outline,model.size)
        for x,z in footprint:
            for y in (5,6):
                model.put((x,y,z),'stone_bricks')
        effect = compile_eave_course(dict(outline=outline,y=6,profile='bracketed',max_unbacked_span=0),model.size)
        for pos,value in effect['course'].items():
            model.put(pos,value)
        outer_corners = {row['kind']:row['position'] for row in effect['corner_links'] if row['course']=='outer'}
        missing = outer_corners['convex']
        raised = outer_corners['concave']
        fill = effect['open_recesses'][0]
        model.put(raised,'birch_slab[type=bottom]')
        good,issue = verify_eave_course(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(json.loads(json.dumps(good)),good)
        self.assertEqual(len(good['corners']),12)
        self.assertTrue(all(len(row['connections'])==2 and all(face['area']==.5 for face in row['connections'])
                            for row in good['corners']))
        model.put(missing,'air')
        model.put(raised,'birch_slab[type=top]')
        model.put(fill,'stone_bricks')
        self.assertIsNone(verify_eave_backing(model,effect)[1])
        _,failure = verify_eave_course(model,effect)
        self.assertEqual(failure['code'],'EAVE_COURSE_PROFILE')
        self.assertEqual({tuple(row['position']):row['reason'] for row in failure['positions']},
            {missing:'missing',raised:'profile_mismatch',fill:'filled_recess'})
        restored = slab_profile_state(model.get(raised),effect['course'][raised])
        self.assertEqual(effective(restored),effective('birch_slab[type=bottom]'))

    def test_signed_window_assembly_checks_one_pane_plane_and_clear_exterior(self):
        from itertools import product
        from nbt_building.detail_windows import PLANES, transparent_aperture
        from nbt_building.window_assembly import compile_window_assembly, verify_window_assembly, window_repair_value
        from nbt_model import state

        for face in PLANES:
            with self.subTest(face=face):
                model = Volume((18,12,18))
                axis,outward,_ = PLANES[face]
                lo = [6,4,6]
                hi = lo.copy()
                hi[2-axis],hi[1] = 9,6
                effect = compile_window_assembly(dict(surround=dict(opening=[lo,hi],face=face,profile='cornice'),
                    glazing=dict(mullions=[1],sill_material='stone_brick_slab[type=double]')),model.size)
                for p in product(*(range(a-1,b+2) for a,b in zip(lo,hi,strict=True))):
                    if p[axis]==lo[axis]:
                        model.put(p,'stone_bricks')
                for p,value in effect['course'].items():
                    model.put(p,value)
                pane = tuple(lo)
                ghost = list(lo)
                ghost[axis] += 2*outward
                ghost = tuple(ghost)
                expected = effect['course'][pane]
                model.put(pane,window_repair_value('blue_stained_glass_pane',expected))
                good,issue = verify_window_assembly(model,effect)
                self.assertIsNone(issue)
                self.assertEqual(good,json.loads(json.dumps(good)))
                self.assertEqual(good['open_reveal_cells'],24)
                self.assertEqual(good['glazing']['mullion_cells'],3)
                self.assertEqual([row['contact_area'] for row in good['jambs']],[3,3])
                name,props = effective(model.get(pane))
                disconnect = 'east' if axis==2 else 'south'
                model.put(pane,state(dict(Name=name,Properties=dict(props,**{disconnect:'false'}))))
                model.put(ghost,'glass')
                self.assertTrue(transparent_aperture(model.get(ghost)))
                _,failure = verify_window_assembly(model,effect)
                self.assertEqual({tuple(row['position']):row['reason'] for row in failure['positions']},
                                 {pane:'pane_state_mismatch',ghost:'filled_reveal'})
                self.assertEqual(effective(window_repair_value(model.get(pane),expected)),(name,props))

    def test_material_repair_uses_connected_authorized_state_pairs(self):
        from nbt_agent.authoring_material_repair import material_palette, select_repair_positions

        pair, = material_palette([['polished_deepslate','deepslate_tiles']])
        self.assertEqual(pair,('minecraft:polished_deepslate','minecraft:deepslate_tiles'))
        with self.assertRaisesRegex(ValueError,'占用'):
            material_palette([['stone','stone_slab[type=bottom]']])
        with self.assertRaisesRegex(ValueError,'占用'):
            material_palette([['stone_brick_wall[north=low]','stone_brick_wall[north=tall]']])

        a,b,c,d,e = [(x,10,8) for x in range(5)]
        changes = dict.fromkeys((a,b,c,e),pair)
        changes[d] = ('minecraft:stone','minecraft:polished_andesite')
        rows = [dict(position=list(p),delta=delta,samples=100)
                for p,delta in zip((a,b,c,d,e),(.5,.1,.9,.6,.8),strict=True)]
        self.assertEqual(select_repair_positions(rows,changes,2),[c,b])
        self.assertEqual(select_repair_positions(list(reversed(rows)),changes,5),[c,b,a,e,d])

    def test_material_trial_portfolio_covers_distinct_connected_segments(self):
        from nbt_agent.authoring_material_repair import repair_position_sets

        positions = [(0,0,z) for z in range(6)]
        changes = dict.fromkeys(positions,('a','b'))
        rows = [dict(position=list(p),delta=(10-p[2])/10,samples=100) for p in positions]
        trials = repair_position_sets(rows,changes,3,3)
        self.assertEqual(trials,repair_position_sets(list(reversed(rows)),changes,3,3))
        self.assertEqual(trials[:2],[frozenset(positions[:3]),frozenset(positions[3:])])
        self.assertEqual(len(set(trials)),3)
        for trial in trials:
            run = sorted(p[2] for p in trial)
            self.assertEqual(run,list(range(run[0],run[0]+3)))
        self.assertEqual(repair_position_sets(rows,changes,6,3),[frozenset(positions)])

    def test_material_preview_requires_original_sample_support_and_improvement(self):
        from nbt_agent.authoring_material_preview import qualify_trials

        seen,hidden = [0,0,0],[1,0,0]
        def trial(pos):
            return dict(visual_observations=[dict(position=pos,samples=80)],repair_patches=[],candidate_sha256='x')
        rows = dict(best=trial(seen),same=trial(seen),misleading=trial(hidden),missing=trial(seen))
        base = dict(id='before',placement_errors=[.2],bands=[dict(placement=dict(
            supported_positions=[dict(position=seen,samples=40),dict(position=hidden,samples=39)]))])
        measurement = dict(profiles=[base,*[dict(id=key,placement_errors=[score])
            for key,score in [('best',.1),('same',.2),('misleading',.01)]]])
        results,best = qualify_trials(rows,measurement)
        self.assertEqual(best,['best'])
        self.assertEqual([row['status'] for row in results],
                         ['improved','no_improvement','incomplete_common_evidence','incomplete_common_evidence'])
        self.assertEqual(results[2]['unsupported_edit_positions'],[hidden])

    def test_material_multiview_preview_prefers_the_best_worst_angle(self):
        from nbt_agent.authoring_material_preview import combine_view_trials

        ids = ('primary_only','balanced','regression','missing','flat')
        candidates = dict.fromkeys(ids,dict(repair_patches=[],candidate_sha256='x'))
        def view(before, values):
            return [dict(id=key,before_error=before,after_error=after,unsupported_edit_positions=[],
                         status='incomplete_common_evidence' if after is None else
                         'improved' if after<before else 'no_improvement')
                    for key,after in zip(ids,values,strict=True)]

        trials,best = combine_view_trials(candidates,dict(primary=view(.5,[.1,.25,.1,.1,.5]),
            side=view(.25,[.24,.15,.26,None,.25]),already_matching=view(0,[0,0,0,0,0])))
        self.assertEqual(best,['balanced'])
        self.assertEqual(trials[1]['worst_relative_improvement'],.4)
        self.assertEqual(trials[0]['worst_relative_improvement'],.04)
        self.assertEqual([row['status'] for row in trials],
            ['improved','improved','regressed','incomplete_common_evidence','no_improvement'])

    def test_material_validation_view_preserves_its_own_evidence(self):
        from nbt_agent.authoring_material_preview import qualify_trials

        front,behind = [0,0,0],[1,0,0]
        rows = dict(fix=dict(visual_observations=[dict(position=p,samples=90) for p in (front,behind)],
                             repair_patches=[],candidate_sha256='x'))
        def base(samples, side_samples):
            return dict(id='before',placement_errors=[.2],bands=[dict(samples=samples,placement=dict(
                supported_positions=[dict(position=front,samples=side_samples)]))])
        original = dict(profiles=[base(200,40)])
        candidate = dict(id='fix',placement_errors=[.1])
        verified,best = qualify_trials(rows,dict(profiles=[base(100,20),candidate]),original=original)
        self.assertEqual(best,['fix'])
        self.assertEqual(verified[0]['initially_visible_edits'],1)
        reduced,best = qualify_trials(rows,dict(profiles=[base(99,19),candidate]),original=original)
        self.assertEqual(best,[])
        self.assertEqual(reduced[0]['unsupported_edit_positions'],[front])
        self.assertFalse(reduced[0]['region_support_retained'])

    def test_shape_repair_recovers_wall_outline_without_a_collision_change(self):
        from nbt_building.detail_occupancy import equivalent_geometry
        from nbt_building.detail_shape_repair import plan_shape_values, shape_changes_in_region
        from nbt_building.missing_detail_repair import restored_support_issue

        target,current = Volume((10,8,9)),Volume((10,8,9))
        pos = (4,1,4)
        high = 'stone_brick_wall[east=none,north=tall,south=tall,up=false,west=none]'
        low = 'cobblestone_wall[east=none,north=low,south=low,up=false,west=none]'
        target.put(pos,high)
        current.put(pos,low)
        self.assertIs(equivalent_geometry(low,high),True)
        bounds = [[3,1,3],[5,2,5]]
        changes = shape_changes_in_region(target.blocks,current.blocks,bounds,set())
        outline = {(pos,(5/16,14/16,0,11/16,1,1))}
        self.assertEqual(changes,{pos:dict(outline=dict(removed=outline,added=set()))})
        permitted = dict(readable=lambda p:True,writable=lambda p:True)
        wrong_channel = {'west':dict(removed=outline,added=set())}
        values,_,issue = plan_shape_values(current,{pos},target,changes,{},fixture_views=wrong_channel,**permitted)
        self.assertFalse(values)
        self.assertEqual(issue['code'],'SHAPE_REPAIR_VISIBLE_CONFIRMATION_REQUIRED')
        values,records,issue = plan_shape_values(current,{pos},target,changes,{},outline_views=wrong_channel,**permitted)
        self.assertIsNone(issue)
        self.assertEqual(records[0]['restore_outline_boxes'],1)
        self.assertEqual(effective(values[pos][0]),effective(high.replace('stone_brick','cobblestone')))
        self.assertTrue(values[pos][1])
        absent,_,issue = plan_shape_values(current,{pos},target,changes,{},outline_views=wrong_channel,
                                           readable=lambda p:p==pos,writable=permitted['writable'])
        self.assertFalse(absent)
        self.assertEqual(issue['code'],'WALL_UPDATE_UNVERIFIED')
        current.box((0,0,0),(9,0,8),'stone')
        self.assertIsNone(restored_support_issue(current,values,[7.5,1,2.5]))
        current.put((4,0,4),'air')
        self.assertEqual(restored_support_issue(current,values,[7.5,1,2.5])['code'],'MISSING_REPAIR_UNSUPPORTED')

    def test_fixture_shape_repair_traces_fence_overhang_to_its_owner(self):
        from nbt_building.detail_shape_repair import plan_shape_values, shape_changes_in_region

        target,current = Volume((12,8,9)),Volume((12,8,9))
        pane,fence = (4,3,4),(8,3,4)
        target.put(pane,'glass_pane[east=true,north=true,south=false,west=false]')
        current.put(pane,'blue_stained_glass_pane[east=true,north=false,south=false,west=false]')
        target.put(fence,'oak_fence[east=true,north=true,south=false,west=false]')
        current.put(fence,'spruce_fence[east=true,north=false,south=false,west=false]')
        changes = shape_changes_in_region(target.blocks,current.blocks,[[3,3,3],[9,4,5]],set())
        self.assertEqual(set(changes),{pane,fence})
        overhang = {entry for entry in changes[fence]['boxes']['removed'] if entry[0]==(8,4,4)}
        self.assertTrue(overhang)
        self.assertTrue(changes[pane]['boxes']['removed'])
        permitted = dict(readable=lambda p:True,writable=lambda p:True)
        visible = {'front':dict(added=set(),removed=changes[pane]['boxes']['removed']),
                   'upper':dict(added=set(),removed=overhang)}
        edits,records,issue = plan_shape_values(current,{pane},target,changes,{},fixture_views=visible,**permitted)
        self.assertIsNone(issue)
        self.assertEqual(effective(edits[pane][0]),effective('blue_stained_glass_pane[east=true,north=true,south=false,west=false]'))
        self.assertTrue(edits[pane][1])
        self.assertEqual(effective(edits[fence][0]),effective('spruce_fence[east=true,north=true,south=false,west=false]'))
        self.assertEqual(records[1]['confirmed_views'],{'reference':['upper']})
        self.assertNotIn((8,4,4),edits)
        edits,_,issue = plan_shape_values(current,set(),target,changes,{},fixture_views={'front':visible['front']},
                                         **permitted)
        self.assertFalse(edits)
        self.assertEqual(issue['positions'],[list(fence)])

    def test_shape_repair_uses_distinct_half_cells_and_retains_a_compatible_palette(self):
        from nbt_building.detail_shape_repair import plan_shape_values, shape_changes_in_region

        target,current = Volume((12,7,8)),Volume((12,7,8))
        slab,stairs,paint = (4,3,4),(6,3,4),(8,3,4)
        target.put(slab,'stone_brick_slab[type=bottom]')
        current.put(slab,'dark_oak_slab[type=top]')
        target.put(stairs,'stone_brick_stairs[facing=east]')
        current.put(stairs,'oak_stairs[facing=west]')
        target.put(paint,'stone_brick_slab[type=top]')
        current.put(paint,'spruce_slab[type=top]')
        changes = shape_changes_in_region(target.blocks,current.blocks,[[3,3,4],[9,3,4]],set())
        self.assertEqual(set(changes),{slab,stairs})
        permitted = dict(readable=lambda p:True,writable=lambda p:True)
        views = {'front':dict(added={(p,min(change['added'])) for p,change in changes.items()},removed=set()),
                 'side':dict(added=set(),removed={(p,min(change['removed'])) for p,change in changes.items()})}
        edits,_,issue = plan_shape_values(current,{slab},target,changes,{'front':views['front']},**permitted)
        self.assertFalse(edits)
        self.assertEqual(issue['code'],'SHAPE_REPAIR_VISIBLE_CONFIRMATION_REQUIRED')
        self.assertEqual(issue['unconfirmed_blocks'],2)
        edits,records,issue = plan_shape_values(current,{slab},target,changes,views,**permitted)
        self.assertIsNone(issue)
        self.assertEqual(effective(edits[slab][0]),effective('dark_oak_slab[type=bottom]'))
        self.assertEqual(effective(edits[stairs][0]),effective('oak_stairs[facing=east]'))
        self.assertTrue(edits[slab][1])
        self.assertEqual(records[0]['confirmed_views'],{'reference':['side'],'candidate':['front']})
        self.assertNotIn(paint,edits)

    def test_excess_repair_requires_visible_owners_and_preserves_existing_support(self):
        from nbt_building.excess_detail_repair import excess_positions, plan_excess_values, removal_support_issue

        model,reference = Volume((8,6,8)),Volume((8,6,8))
        for level in (model,reference):
            level.box((0,0,0),(7,0,7),'stone')
            level.put((2,2,2),'oak_slab[type=bottom]')
        pillar,cap,moved,loose = (2,1,2),(2,2,2),(5,1,5),(4,1,3)
        model.put(pillar,'stone')
        model.put(loose,'spruce_slab[type=bottom]')
        model.put(moved,'stone_bricks')
        components = [((1,0,0),{(4,1,5)},{moved})]
        positions = excess_positions(reference.blocks,model.blocks,[[1,1,1],[6,4,6]],components)
        self.assertEqual(positions,{pillar,loose})
        confirmed = {pillar:['front'],loose:['side']}
        full = lambda p: True
        values,_,issue = plan_excess_values(model,reference,positions,{pillar:['front']},readable=full,writable=full)
        self.assertFalse(values)
        self.assertEqual(issue['code'],'EXCESS_REPAIR_VISIBLE_CONFIRMATION_REQUIRED')
        _,_,issue = plan_excess_values(model,reference,positions,confirmed,readable=full,writable=lambda p:p!=loose)
        self.assertEqual(issue['code'],'EXCESS_REPAIR_OUTSIDE_WRITE')
        values,groups,issue = plan_excess_values(model,reference,positions,confirmed,readable=full,writable=full)
        self.assertIsNone(issue)
        self.assertEqual(values,{pillar:['minecraft:air',False],loose:['minecraft:air',False]})
        self.assertEqual(sum(row['confirmed_blocks'] for row in groups),2)
        foot = [1.5,1,1.5]
        self.assertEqual(removal_support_issue(model,values,foot)['positions'],[list(cap)])
        self.assertIsNone(removal_support_issue(model,{loose:values[loose]},foot))

    def test_shape_finish_is_limited_to_an_authorized_already_repaired_cell(self):
        from nbt_agent.authoring_alignment_repair import shape_finish_values
        from nbt_agent.authoring_material_repair import material_palette

        repaired,untouched = (1,2,3),(2,2,3)
        old = 'minecraft:spruce_slab[type=bottom]'
        new = 'minecraft:oak_slab[type=bottom]'
        target = Volume((8,8,8))
        for pos in (repaired,untouched):
            target.put(pos,new)
        values = {repaired:[old,True],untouched:[old,False]}
        updates,rows = shape_finish_values(values,{repaired},target,material_palette([[old,new]]))
        self.assertEqual(updates,{repaired:[new,True]})
        self.assertEqual(rows,[dict(position=list(repaired),shape_only_state=old,finished_state=new)])
        self.assertEqual(values[repaired],[old,True])
        self.assertEqual(shape_finish_values(values,{repaired},target,material_palette(
            [[old,'minecraft:birch_slab[type=bottom]']])),({},[]))
        explicit = 'minecraft:spruce_slab[type=bottom,waterlogged=false]'
        self.assertEqual(shape_finish_values({repaired:[explicit,True]},{repaired},target,
            material_palette([[old,new]]))[0],{repaired:[new,True]})
        with self.assertRaises(ValueError):
            material_palette([['spruce_slab[type=top]','oak_slab[type=bottom]']])

    def test_joint_reference_repair_fills_a_cell_vacated_by_alignment(self):
        from nbt_agent.authoring_alignment_repair import plan_alignment_values
        from nbt_building.missing_detail_repair import missing_positions, plan_missing_values, restored_support_issue
        from nbt_review.local_alignment import translated_components

        reference,current = Volume((10,6,8)),Volume((10,6,8))
        for model in (reference,current):
            model.box((0,0,0),(9,0,7),'stone')
        reference.box((2,1,4),(4,1,4),'oak_planks')
        reference.put((5,1,4),'stone')
        current.box((3,1,4),(5,1,4),'oak_planks')
        # At least one new cell is strictly outside the modeled reference;
        # this lets the exact translation be recognized before backfilling.
        reference.put((2,2,4),'oak_planks')
        current.put((3,2,4),'oak_planks')
        old,new = reference.blocks,current.blocks
        bounds = [[1,1,3],[7,3,5]]
        components = translated_components(old,new,bounds,2)
        self.assertEqual(len(components),1)
        _,target,shifted = components[0]
        vacancy = (5,1,4)
        self.assertIn(vacancy,shifted-target)
        known = {vacancy:['front']}
        positions = missing_positions(old,new,bounds,2,components=components,vacated=shifted-target)
        self.assertEqual(positions,{vacancy})
        scope = dict(readable=lambda p:True,writable=lambda p:True)
        fill,_,issue = plan_missing_values(current,set(),reference,set(),positions,known,
                                           vacated=shifted-target,**scope)
        self.assertIsNone(issue)
        moved,_,issue = plan_alignment_values(current,set(),reference,set(),components,backfill=fill,**scope)
        self.assertIsNone(issue)
        joint = moved|fill
        self.assertEqual(joint[vacancy],['minecraft:stone',False])
        self.assertIsNone(restored_support_issue(current,joint,[7.5,1,2.5]))

    def test_missing_detail_repair_keeps_shifted_components_out_of_the_fill(self):
        from nbt_building.missing_detail_repair import missing_positions, plan_missing_values, restored_support_issue

        original,current = Volume((16,8,10)),Volume((16,8,10))
        for model in (original,current):
            model.box((0,0,0),(15,0,9),'stone')
            model.box((2,1,5),(5,4,5),'stone')
            model.box((10,1,5),(14,4,5),'stone')
        original.box((2,4,4),(5,4,4),'oak_planks')
        original.box((10,4,4),(12,4,4),'oak_planks')
        current.box((11,4,4),(13,4,4),'oak_planks')
        walls = {(2,4,4)}
        missing = missing_positions(original.blocks,current.blocks,[[1,3,3],[14,5,5]],2)
        expected = {(x,4,4) for x in range(2,6)}
        self.assertEqual(missing,expected)
        scope = dict(readable=lambda p:True,writable=lambda p:True)
        visible = {p:['front'] for p in expected}
        visible[(4,4,4)] = []
        values,components,issue = plan_missing_values(current,set(),original,walls,missing,visible,**scope)
        self.assertFalse(values)
        self.assertEqual(issue['code'],'MISSING_REPAIR_VISIBLE_CONFIRMATION_REQUIRED')
        self.assertEqual(components[0]['confirmed_blocks'],3)
        visible[(4,4,4)] = ['side']
        values,components,issue = plan_missing_values(current,set(),original,walls,missing,visible,**scope)
        self.assertIsNone(issue)
        self.assertEqual(set(values),expected)
        self.assertEqual(values[(2,4,4)],['minecraft:oak_planks',True])
        self.assertEqual(components[0]['views'],{'front':3,'side':1})
        self.assertIsNone(restored_support_issue(current,values,[2.5,1,1.5]))
        floating = {(7,5,7):['minecraft:oak_planks',False]}
        self.assertEqual(restored_support_issue(current,floating,[2.5,1,1.5])['code'],'MISSING_REPAIR_UNSUPPORTED')

    def test_alignment_repair_joins_confirmation_by_component_not_direction(self):
        from nbt_agent.authoring_alignment_repair import alignment_confirmations

        def movement(x,confirmed):
            return dict(basis='modeled_blocks',world_blocks=[1,0,0],
                        visual_confirmation='confirmed' if confirmed else 'unseen',location=dict(
                            reference_blocks=dict(lo=[x,2,3],hi=[x+2,5,3]),
                            candidate_blocks=dict(lo=[x+1,2,3],hi=[x+3,5,3])))

        left = dict(truncated=False,translations=[movement(3,True),movement(10,False)])
        right = dict(truncated=False,translations=[movement(10,True),movement(3,False)])
        coverage,issue = alignment_confirmations([('near',left),('far',right)])
        self.assertIsNone(issue)
        self.assertEqual(list(coverage.values()),[['near'],['far']])
        _,issue = alignment_confirmations([('near',left),('repeat',left)])
        self.assertEqual(issue,'ALIGNMENT_REPAIR_VISIBLE_CONFIRMATION_REQUIRED')
        _,issue = alignment_confirmations([('near',left),('far',dict(right,translations=[movement(10,True),movement(4,False)]))])
        self.assertEqual(issue,'ALIGNMENT_REPAIR_COMPONENTS_DISAGREE')

    def test_alignment_repair_reverses_opposite_translations_atomically(self):
        from copy import copy
        from nbt_agent.authoring_alignment_repair import plan_alignment_values
        from nbt_review.local_alignment import translated_components

        reference,current = Volume((16,7,9)),Volume((16,7,9))
        old_walls,new_walls = set(),set()
        for start,offset in ((2,1),(11,-1)):
            for x in range(start,start+3):
                p,q = (x,3,4),(x+offset,3,4)
                reference.put(p,'oak_planks')
                current.put(q,'oak_planks')
                if x==start:
                    old_walls.add(p)
                    new_walls.add(q)
        groups = translated_components(reference.blocks,current.blocks,[[0,0,0],[15,6,8]],2)
        self.assertEqual(len(groups),2)
        permitted = dict(readable=lambda p:True,writable=lambda p:True)
        values,movements,issue = plan_alignment_values(current,new_walls,reference,old_walls,groups,**permitted)
        self.assertIsNone(issue)
        self.assertEqual({tuple(row['translation']) for row in movements},{(-1,0,0),(1,0,0)})
        self.assertEqual(values[(2,3,4)],['minecraft:oak_planks',True])
        self.assertEqual(values[(3,3,4)],['minecraft:oak_planks',False])
        self.assertEqual(values[(5,3,4)],['minecraft:air',False])
        self.assertEqual(len(values),6)
        self.assertEqual(current.get((2,3,4)),'minecraft:air')
        self.assertIn((3,3,4),new_walls)

        denied = dict(permitted,writable=lambda p:p!=(2,3,4))
        edits,_,issue = plan_alignment_values(current,new_walls,reference,old_walls,groups,**denied)
        self.assertFalse(edits)
        self.assertEqual(issue['code'],'ALIGNMENT_REPAIR_OUTSIDE_WRITE')
        plugged = copy(current)
        plugged.blocks = dict(current.blocks)
        plugged.put((2,3,4),'stone')
        edits,_,issue = plan_alignment_values(plugged,new_walls,reference,old_walls,groups,**permitted)
        self.assertFalse(edits)
        self.assertEqual(issue['code'],'ALIGNMENT_REPAIR_DESTINATION_OCCUPIED')
        edits,_,issue = plan_alignment_values(current,set(),reference,old_walls,groups,**permitted)
        self.assertFalse(edits)
        self.assertEqual(issue['code'],'ALIGNMENT_REPAIR_COMPONENT_CHANGED')

    def test_support_bridge_uses_existing_middle_segment_without_writing_it(self):
        from copy import copy
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-support-relay-') as temp:
            workspace = Path(temp)
            model = Volume((14,8,12))
            model.box((0,0,0),(13,0,11),'stone')
            slab = 'minecraft:dark_oak_slab[type=top]'
            target,host = (4,4,5),(9,4,5)
            left,right = (6,4,5),(7,4,5)
            gaps = [[5,4,5],[8,4,5]]
            model.box((9,1,5),host,'stone')
            for pos in (target,left,right):
                model.put(pos,slab)
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,8.5]}))
            work.model = model
            work.walls.add(left)
            work.open_declared()
            read = dict(lo=[0,0,0],hi=[13,7,11])
            bound = dict(lo=gaps[0],hi=gaps[1])
            package = dict(id='support',revision=1,source_binding={},read_boxes=[read],write_boxes=[bound],
                           protected_boxes=[dict(lo=list(left),hi=list(right))])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=read,write_box=bound)},fence=1)
            check = dict(id='relay-bearing',support_contact=dict(bounds=dict(lo=list(target),hi=list(host)),
                targets=[list(target)],anchors=[list(host)],min_half_faces=2))
            spec = dict(target=dict(pos=list(target),before=[slab,False]),bounds=bound,max_writes=2,max_trials=1,
                        slab='dark_oak_slab',allow_double=False)

            def search(*checks,max_writes=2,active=work):
                return search_package_details(workspace,active,dict(package,detail_checks=list(checks)),team,
                    dict(task_map={'support_bridge':'fix'},search=dict(support_bridge=dict(spec,max_writes=max_writes))))

            for checks in ((),(check,)):
                result = search(*checks)
                self.assertEqual(result['status'],'candidates_ready',result)
                self.assertEqual(result['attempted'],1)
                candidate, = result['candidates']
                self.assertEqual(candidate['path'],gaps)
                self.assertEqual(candidate['minimum_half_faces'],2)
                self.assertEqual(candidate['existing_relay_segments'],[[list(left),list(right)]])
                self.assertEqual([row['pos'] for row in candidate['patches']],gaps)
            short = search(max_writes=1)
            self.assertEqual(short['status'],'budget_exhausted')
            self.assertEqual(short['planning']['minimum_writes_bound'],2)
            self.assertEqual(short['attempted'],0)
            for invalid in (slab.replace('type=top','type=bottom'),slab.replace(']',',waterlogged=true]')):
                changed = copy(work)
                changed.model = copy(work.model)
                changed.model.blocks = dict(work.model.blocks)
                changed.model.put(left,invalid)
                for checks in ((),(check,)):
                    impossible = search(*checks,active=changed)
                    self.assertFalse(impossible['candidates'])
                    self.assertEqual(impossible['attempted'],0)
            self.assertIn(left,work.walls)
            self.assertEqual(work.model.get(left),slab)
            self.assertEqual(work.model.get(right),slab)

    def test_signed_support_search_finds_shared_branch_with_one_formal_trial(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-shared-signed-support-') as temp:
            workspace = Path(temp)
            model = Volume((13,8,11))
            model.box((0,0,0),(12,0,10),'stone')
            slab = 'minecraft:dark_oak_slab[type=top]'
            targets = [(6,4,4),(7,4,5)]
            shared = (6,4,5)
            first_hosts = [(4,4,4),(6,4,2),(6,4,6)]
            for pos in first_hosts:
                model.box((pos[0],1,pos[2]),pos,'stone')
            model.box((8,1,4),(8,5,4),'stone')
            model.box((6,5,4),(8,5,5),'stone')
            for pos in targets:
                model.put(pos,slab)
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,7.5]}))
            work.model = model
            work.open_declared()
            read = dict(lo=[0,0,0],hi=[12,7,10])
            bound = dict(lo=[5,4,3],hi=[6,4,5])
            checks = [
                dict(id='first-bearing',support_contact=dict(bounds=dict(lo=[4,4,2],hi=[6,4,6]),
                    targets=[list(targets[0])],anchors=[list(p) for p in first_hosts],min_half_faces=2)),
                dict(id='second-bearing',support_contact=dict(bounds=dict(lo=[6,4,5],hi=[7,4,6]),
                    targets=[list(targets[1])],anchors=[[6,4,6]],min_half_faces=2)),
            ]
            package = dict(id='support',revision=1,source_binding={},read_boxes=[read],write_boxes=[bound],
                           protected_boxes=[],detail_checks=checks)
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=read,write_box=bound)},fence=1)
            pins = [dict(pos=list(p),before=[slab,False]) for p in targets]
            spec = dict(targets=pins,bounds=bound,max_writes=1,max_trials=1,slab='dark_oak_slab',allow_double=False)

            for order in (checks,list(reversed(checks))):
                result = search_package_details(workspace,work,dict(package,detail_checks=order),team,
                    dict(task_map={'support_bridge':'fix'},search=dict(support_bridge=spec)))
                self.assertEqual(result['status'],'candidates_ready',result)
                candidate, = result['candidates']
                self.assertEqual(result['attempted'],1)
                self.assertEqual([row['pos'] for row in candidate['patches']],[list(shared)])
                self.assertEqual(candidate['shared_positions'],[list(shared)])
                self.assertEqual(candidate['reattached_fine_blocks'],0)
                self.assertEqual({(tuple(row['target']),tuple(row['path'][0]))
                                  for row in candidate['signed_support_paths']},
                                 {(target,shared) for target in targets})
                self.assertEqual([row['measurements'][0]['minimum_half_faces']
                                  for row in candidate['detail_checks']],[2,2])
            exhausted = search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                search=dict(support_bridge=dict(spec,max_states=1))))
            self.assertEqual(exhausted['status'],'budget_exhausted')
            self.assertTrue(exhausted['search_truncated'])
            self.assertEqual(exhausted['planning']['signed_states'],1)
            self.assertEqual(exhausted['attempted'],0)
            self.assertEqual(work.model.get(shared),'minecraft:air')


    def test_signed_support_search_combines_two_local_reinforcements(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-multiple-signed-supports-') as temp:
            workspace = Path(temp)
            model = Volume((15,8,11))
            model.box((0,0,0),(14,0,10),'stone')
            slab = 'minecraft:dark_oak_slab[type=top]'
            checks,targets = [],[]
            for x in (4,9):
                model.box((x,1,2),(x,3,2),'stone')
                model.put((x,4,2),'stone_brick_stairs[facing=east,half=bottom]')
                model.put((x,4,3),slab)
                model.put((x,4,4),slab)
                model.box((x,1,6),(x,4,6),'stone')
                targets.append(dict(pos=[x,4,4],before=[slab,False]))
                checks.append(dict(id=f'bearing-{x}',support_contact=dict(
                    bounds=dict(lo=[x,4,4],hi=[x,4,6]),targets=[[x,4,4]],anchors=[[x,4,6]],min_half_faces=2)))
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,7.5]}))
            work.model = model
            work.open_declared()
            read = dict(lo=[0,0,0],hi=[14,7,10])
            bound = dict(lo=[4,4,5],hi=[9,4,5])
            package = dict(id='support',revision=1,source_binding={},read_boxes=[read],write_boxes=[bound],
                           protected_boxes=[],detail_checks=checks)
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=read,write_box=bound)},fence=1)
            spec = dict(targets=targets,bounds=bound,max_writes=2,max_trials=1,slab='dark_oak_slab')
            result = search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                search=dict(support_bridge=spec)))
            candidate, = result['candidates']
            self.assertEqual(result['attempted'],1)
            self.assertEqual([row['pos'] for row in candidate['patches']],[[4,4,5],[9,4,5]])
            self.assertEqual(candidate['reinforced_targets'],[[4,4,4],[9,4,4]])
            self.assertEqual([row['measurements'][0]['minimum_half_faces']
                              for row in candidate['detail_checks']],[2,2])
            self.assertEqual(work.model.get((4,4,5)),'minecraft:air')

    def test_support_contact_requires_each_path_edge_to_meet_the_signed_minimum(self):
        from copy import copy
        from nbt_agent import protocol
        from nbt_agent.authoring_detail_search import search_package_details
        from nbt_building.detail_requirements import compile_detail_checks

        with tempfile.TemporaryDirectory(prefix='nbt-bearing-contact-') as temp:
            workspace = Path(temp)
            model = Volume((13,8,11))
            model.box((0,0,0),(12,0,10),'stone')
            model.box((6,1,2),(6,3,2),'stone')
            weak,strong,target = (6,4,2),(6,4,6),(6,4,4)
            model.put(weak,'stone_brick_stairs[facing=east,half=bottom]')
            model.box((6,1,6),strong,'stone')
            slab = 'minecraft:dark_oak_slab[type=top]'
            model.put(target,slab)
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,7.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,7,10])
            bound = dict(lo=[6,4,3],hi=[6,4,5])
            package = dict(id='bearing',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            team = dict(tasks={'fix':task},fence=1)
            check = dict(id='wide-contact',support_contact=dict(bounds=dict(lo=list(weak),hi=list(strong)),
                targets=[list(target)],anchors=[list(weak),list(strong)],min_half_faces=2))

            def search(minimum=1,checks=(),active=work,trials=32,discover=False,**scope):
                selector = (dict(discover=dict(bounds=dict(lo=list(target),hi=list(target)))) if discover
                            else dict(target=dict(pos=list(target),before=[slab,False])))
                spec = dict(bounds=bound,max_writes=1,slab='dark_oak_slab',allow_double=False,
                            min_half_faces=minimum,max_trials=trials,**selector)
                signed = dict(package,detail_checks=list(checks),**scope)
                return search_package_details(workspace,active,signed,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=spec)))

            baseline = search()
            paths = {tuple(row['anchor']):row for row in baseline['candidates']}
            self.assertEqual({p:row['minimum_half_faces'] for p,row in paths.items()},{weak:1,strong:2})
            stronger = search(2)
            self.assertEqual(stronger['required_half_faces'],2)
            self.assertEqual([row['anchor'] for row in stronger['candidates']],[list(strong)])
            self.assertEqual(stronger['attempted'],1)
            checked = search(checks=[check])
            self.assertEqual([row['anchor'] for row in checked['candidates']],[list(strong)])
            self.assertTrue(any(row.get('check_code')=='SUPPORT_CONTACT_TOO_NARROW' for row in checked['issues']))
            proof, = checked['candidates'][0]['detail_checks']
            self.assertEqual(proof['required_half_faces'],2)
            self.assertEqual(proof['measurements'][0]['minimum_half_faces'],2)
            self.assertEqual(proof['measurements'][0]['anchor'],list(strong))
            self.assertEqual(proof['measurements'][0]['face_steps'],2)
            tight = search(checks=[check],trials=1)
            self.assertEqual(tight['attempted'],1)
            self.assertEqual(tight['planning']['signed_preflight_rejected'],1)
            self.assertEqual(tight['candidates'][0]['anchor'],list(strong))

            reinforced = copy(work)
            reinforced.patch(paths[weak]['patches'])
            self.assertEqual(search(active=reinforced)['status'],'no_change_needed')
            self.assertEqual(search(2,active=reinforced)['candidates'][0]['anchor'],list(strong))
            local = dict(id='local-only',support_contact=dict(check['support_contact'],
                bounds=dict(lo=list(target),hi=list(strong)),anchors=[list(strong)]))
            repaired = search(active=reinforced,checks=[local],trials=1)
            self.assertEqual(repaired['candidates'][0]['anchor'],list(strong))
            self.assertEqual(repaired['candidates'][0]['reinforced_targets'],[list(target)])
            self.assertEqual(repaired['candidates'][0]['reattached_fine_blocks'],0)
            discovered = search(active=reinforced,checks=[local],trials=1,discover=True)
            self.assertEqual(discovered['discovery']['signed_reinforcement_targets'],[list(target)])
            self.assertEqual(discovered['candidates'][0]['patches'],repaired['candidates'][0]['patches'])
            unavailable = dict(local,support_contact=dict(local['support_contact'],anchors=[[6,4,5]]))
            unverified = search(active=reinforced,checks=[unavailable],discover=True)
            self.assertEqual(unverified['status'],'evidence_incomplete')
            self.assertEqual(unverified['issues'][0]['check_code'],'SUPPORT_CONTACT_ANCHOR_UNVERIFIED')
            wet = copy(work)
            patch, = paths[weak]['patches']
            wet.patch([dict(patch,after=[patch['after'][0].replace('waterlogged=false','waterlogged=true'),False])])
            dry_check = dict(check,support_contact=dict(check['support_contact'],min_half_faces=1))
            dry = search(active=wet,checks=[dry_check],trials=1)
            self.assertEqual(dry['candidates'][0]['anchor'],list(strong))
            self.assertEqual(dry['candidates'][0]['reinforced_targets'],[list(target)])
            self.assertFalse(search(minimum=3)['candidates'])
            with self.assertRaises(protocol.ProtocolError) as clipped:
                compile_detail_checks([check],[bound],[dict(lo=[0,0,0],hi=[12,7,5])],whole)
            self.assertEqual(clipped.exception.code,'SCOPE_EXCEEDED')
            self.assertEqual(work.model.get(target),slab)

    def test_discovered_support_repairs_reachable_clusters_and_accounts_for_skipped_ones(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-discovered-support-') as temp:
            workspace = Path(temp)
            model = Volume((14,9,11))
            model.box((0,0,0),(13,0,10),'stone')
            model.box((6,1,5),(6,3,5),'stone')
            left,right,unreachable,unknown,near_edge = (5,4,4),(7,4,4),(10,4,7),(10,4,3),(12,5,9)
            slab = 'minecraft:dark_oak_slab[type=top]'
            for p in (left,right,unreachable,unknown,near_edge,(13,5,9)):
                model.put(p,slab)
            model.put((10,4,2),'chain')
            model.put((11,6,7),'dark_oak_slab[type=top,waterlogged=true]')
            model.put((4,1,8),'dark_oak_slab[type=bottom]')
            read = dict(lo=[0,0,0],hi=[12,8,10])
            bound = dict(lo=[5,3,3],hi=[7,4,5])
            region = dict(lo=[4,1,3],hi=[12,6,9])
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,7.5]}))
            work.model,work.walls = model,{left,right}
            work.open_declared()
            package = dict(id='auto-support',revision=1,source_binding={},read_boxes=[read],
                           write_boxes=[bound],protected_boxes=[])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=read,write_box=bound)},fence=1)

            def search(scan=region,limit=8):
                request = dict(discover=dict(bounds=scan,max_components=limit),bounds=bound,max_writes=2,
                               slab='dark_oak_slab')
                return search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=request)))

            result = search()
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            scan = result['discovery']
            self.assertEqual(scan['scanned_fine_blocks'],7)
            self.assertEqual(scan['already_grounded_fine_blocks'],1)
            self.assertEqual(scan['unsupported_fine_blocks'],1)
            self.assertEqual(scan['verified_detached_components'],3)
            self.assertEqual(scan['unverified_components'],2)
            self.assertEqual(scan['skipped_examples'],[
                dict(position=list(unknown),reason='unverified_contacts'),
                dict(position=list(near_edge),reason='outside_read_scope')])
            self.assertEqual(scan['bindings'],[
                dict(pos=list(left),before=[slab,True]),dict(pos=list(right),before=[slab,True]),
                dict(pos=list(unreachable),before=[slab,False])])
            candidate = result['candidates'][0]
            self.assertEqual(candidate['reattached_fine_blocks'],2)
            self.assertEqual(candidate['remaining_targets'],[list(unreachable)])
            self.assertEqual([path['target'] for path in candidate['support_paths']],[list(left),list(right)])
            self.assertEqual(len(candidate['shared_positions']),2)
            self.assertFalse(result['selection']['pool_complete'])
            limited = search(limit=1)
            self.assertEqual(limited['discovery']['deferred_components'],2)
            self.assertTrue(limited['search_truncated'])
            self.assertEqual(search(scan=dict(lo=[4,1,8],hi=[4,1,8]))['status'],'no_change_needed')
            self.assertEqual(search(scan=dict(lo=list(near_edge),hi=list(near_edge)))['status'],'evidence_incomplete')
            self.assertEqual(work.walls,{left,right})

    def test_shared_support_repairs_disconnected_slabs_under_one_write_budget(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-shared-support-') as temp:
            workspace = Path(temp)
            model = Volume((14,8,11))
            model.box((0,0,0),(13,0,10),'stone')
            for x,z in ((6,5),(5,2),(7,6)):
                model.box((x,1,z),(x,3,z),'stone')
            left,right = (5,4,4),(7,4,4)
            slab = 'minecraft:dark_oak_slab[type=top]'
            for p in (left,right):
                model.put(p,slab)
            whole = dict(lo=[0,0,0],hi=[13,7,10])
            bound = dict(lo=[5,3,3],hi=[7,4,5])
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,7.5]}))
            work.model,work.walls = model,{left,right}
            work.open_declared()
            package = dict(id='shared-support',revision=1,source_binding={},read_boxes=[whole],
                           write_boxes=[bound],protected_boxes=[])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
            targets = [dict(pos=list(p),before=[slab,True]) for p in (left,right)]

            def search(writes=2,checks=(),**selection):
                spec = dict(bounds=bound,max_writes=writes,slab='dark_oak_slab',
                            **(selection or dict(targets=targets)))
                scope = dict(package,**({'detail_checks':list(checks)} if checks else {}))
                return search_package_details(workspace,work,scope,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=spec)))

            self.assertEqual([len(search(target=row)['candidates'][0]['patches']) for row in targets],[2,2])
            result = search()
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            self.assertEqual(result['planning']['detached_components'],2)
            candidate = next(row for row in result['candidates'] if row['shared_positions']==[[6,3,4],[6,4,4]])
            self.assertEqual(candidate['reattached_fine_blocks'],2)
            self.assertEqual(candidate['shared_positions'],[[6,3,4],[6,4,4]])
            self.assertEqual(len(candidate['patches']),2)
            self.assertEqual(candidate['added_volume'],1.5)
            self.assertEqual([trace['target'] for trace in candidate['support_paths']],[list(left),list(right)])
            self.assertEqual([trace['anchor'] for trace in candidate['support_paths']],[[6,3,5]]*2)
            self.assertEqual([trace['path'] for trace in candidate['support_paths']],[[[6,4,4],[6,3,4]]]*2)
            self.assertEqual(search(writes=1)['status'],'budget_exhausted')
            tight = search(writes=3,targets=targets,max_states=21)
            self.assertTrue(tight['search_truncated'])
            self.assertGreaterEqual(tight['planning']['complete_paths'],4)

            guard = dict(id='shared-void',contact_seam=dict(max_gap=0,max_missing_area=0,
                strips=[dict(lo=[5,2,2],hi=[5.5,2,2.5],face='up',along='x')],
                empty_strips=[dict(lo=[6,4,4],hi=[6,5,5],face='east',along='y',side='second')]))
            constrained = search(writes=4,checks=[guard])
            self.assertEqual(constrained['status'],'candidates_ready',(constrained['issues'],constrained['planning']))
            self.assertTrue(any(row.get('check_code')=='CONTACT_SEAM_VOID_FILLED' for row in constrained['issues']))
            self.assertTrue(all(candidate['reattached_fine_blocks']==2 and
                                [6,4,4] not in [row['pos'] for row in candidate['patches']]
                                for candidate in constrained['candidates']))
            self.assertEqual(work.walls,{left,right})
            self.assertEqual([work.model.get(p) for p in (left,right)],[slab,slab])

    def test_support_bridge_preserves_floating_slab_and_finds_vertical_detour(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-support-bridge-') as temp:
            workspace = Path(temp)
            model = Volume((13,8,10))
            model.box((0,0,0),(12,0,9),'stone')
            model.box((7,1,3),(7,3,3),'stone')
            model.box((7,1,5),(7,3,5),'stone')
            target = (6,4,4)
            slab = 'minecraft:dark_oak_slab[type=top]'
            model.put(target,slab)
            whole = dict(lo=[0,0,0],hi=[12,7,9])
            bound = dict(lo=[6,3,3],hi=[6,4,5])
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,6.5]}))
            work.model,work.walls = model,{target}
            work.open_declared()
            package = dict(id='bridge',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)

            def search(writes=2,checks=(),protected=(),**options):
                spec = dict(target=dict(pos=list(target),before=[slab,True]),bounds=bound,max_writes=writes,
                            slab='dark_oak_slab',**options)
                scope = dict(package,protected_boxes=list(protected),**({'detail_checks':list(checks)} if checks else {}))
                return search_package_details(workspace,work,scope,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=spec)))

            result = search()
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            selected = {tuple(row['anchor']):row for row in result['candidates']}
            self.assertEqual(set(selected),{(7,3,3),(7,3,5)})
            for candidate in selected.values():
                self.assertEqual(candidate['member'],list(target))
                self.assertEqual(candidate['added_volume'],1.5)
                self.assertEqual(candidate['minimum_half_faces'],2)
                self.assertEqual(candidate['reattached_fine_blocks'],1)
                self.assertTrue(all(row['before']==['minecraft:air',False] and row['pos']!=list(target)
                                    for row in candidate['patches']))
            self.assertTrue(result['selection']['pool_complete'])
            capped_writes = search(writes=1)
            self.assertEqual(capped_writes['status'],'budget_exhausted')
            self.assertEqual(capped_writes['planning']['minimum_writes_bound'],2)
            self.assertEqual(capped_writes['planning']['states'],0)
            self.assertFalse(search(allow_double=False)['candidates'])
            keep_empty = dict(id='walkway-void',contact_seam=dict(max_gap=0,max_missing_area=0,
                strips=[dict(lo=[7,2,3],hi=[7.5,2,3.5],face='up',along='x')],
                empty_strips=[dict(lo=[6,4,3],hi=[6,4.5,3.5],face='east',along='y',side='second')]))
            guarded = search(checks=[keep_empty])
            self.assertEqual([row['anchor'] for row in guarded['candidates']],[[7,3,5]])
            self.assertTrue(any(row.get('check_code')=='CONTACT_SEAM_VOID_FILLED' for row in guarded['issues']))
            protected = search(protected=[dict(lo=[6,4,3],hi=[6,4,3])])
            self.assertEqual([row['anchor'] for row in protected['candidates']],[[7,3,5]])
            capped = search(max_states=1)
            self.assertTrue(capped['search_truncated'])
            self.assertEqual(capped['status'],'budget_exhausted')
            self.assertEqual(work.model.get(target),slab)
            self.assertEqual(work.walls,{target})

    def test_support_bridge_reseats_only_authorized_dry_connectors_and_preserves_existing_support(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-resupport-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,10))
            model.box((0,0,0),(11,0,9),'stone')
            model.box((8,1,4),(8,3,4),'stone')
            connector,near,far,dependent = (7,3,4),(6,3,4),(5,3,4),(7,4,4)
            top = 'minecraft:dark_oak_slab[type=top]'
            lower = 'minecraft:dark_oak_slab[type=bottom]'
            whole = dict(lo=[0,0,0],hi=[11,7,9])
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                start=[2.5,1,1.5],targets={'seat':[2.5,1,6.5]}))
            model.put(connector,top)
            work.model,work.walls = model,{connector}
            work.open_declared()
            model = work.model
            allow = [dict(pos=list(connector),before=[top,True])]

            def run(target,writes=1,*,gap=False,protected=(),**options):
                bound = dict(lo=[6 if gap else 7,3,4],hi=[7,3,4])
                package = dict(id='bridge',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                               protected_boxes=list(protected))
                team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
                spec = dict(target=dict(pos=list(target),before=[lower,False]),bounds=bound,max_writes=writes,
                            slab='dark_oak_slab',allow_double=False,**options)
                return search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=spec)))

            model.put(near,lower)
            self.assertFalse(run(near)['candidates'])
            direct = run(near,reseats=allow,min_half_faces=2)
            self.assertEqual(direct['status'],'candidates_ready',direct)
            pick, = direct['candidates']
            self.assertEqual(pick['patches'][0]['pos'],list(connector))
            self.assertEqual(pick['patches'][0]['after'],['minecraft:dark_oak_slab[type=bottom,waterlogged=false]',True])
            self.assertEqual((pick['added_volume'],pick['minimum_half_faces']),(0,2))
            self.assertEqual(pick['reseated_positions'],[list(connector)])
            self.assertEqual(pick['path'],[list(connector)])
            model.box((6,1,4),(6,2,4),'stone')
            self.assertEqual(run(near,reseats=allow,min_half_faces=2)['status'],'no_change_needed')
            for y in (1,2):
                model.put((6,y,4),'air')
            stale = run(near,reseats=[dict(pos=list(connector),before=[lower,True])])
            self.assertEqual(stale['issues'][0]['code'],'PATCH_BASE_MISMATCH')
            protected = run(near,reseats=allow,protected=[dict(lo=list(connector),hi=list(connector))])
            self.assertEqual(protected['issues'][0]['code'],'SUPPORT_RESEAT_OUTSIDE_WRITE')
            with self.assertRaises(ValueError):
                run(near,reseats=[dict(pos=list(connector),before=['dark_oak_slab[type=top,waterlogged=true]',True])])

            model.put(dependent,lower)
            reject = run(near,reseats=allow)
            self.assertFalse(reject['candidates'])
            self.assertEqual(reject['planning']['reseat']['rejected'],{'SUPPORT_RESEAT_EXISTING_CONTACT_LOST':1})
            model.put(dependent,'air')
            model.put(near,'air')
            model.put(far,lower)
            self.assertFalse(run(far,writes=2,gap=True)['candidates'])
            hybrid = run(far,writes=2,gap=True,reseats=allow)
            self.assertEqual(hybrid['status'],'candidates_ready',hybrid)
            pick, = hybrid['candidates']
            self.assertEqual({tuple(row['pos']) for row in pick['patches']},{near,connector})
            self.assertEqual((pick['added_volume'],pick['minimum_half_faces']),(.5,2))
            self.assertEqual(model.get(connector),top)
            self.assertEqual(model.get(near),'minecraft:air')

    def test_support_discovery_prioritizes_actual_floating_over_thin_contact(self):
        from nbt_agent.authoring_support_bridge import _discover
        from nbt_building.support_audit import _component

        model = Volume((10,8,8))
        model.box((0,0,0),(9,0,7),'stone')
        model.box((4,1,4),(4,3,4),'stone')
        model.put((3,3,4),'spruce_slab[type=top]')
        model.put((3,4,4),'spruce_slab[type=bottom]')
        floating = (6,3,4)
        model.put(floating,'spruce_slab[type=bottom]')
        root = {(4,0,4)}
        physical,_ = _component(model,root,set())
        required,_ = _component(model,root,set(),min_half_faces=3)
        self.assertTrue({(3,3,4),(3,4,4)}<=physical)
        self.assertFalse({(3,3,4),(3,4,4),floating}&required)
        found,report = _discover(model,required,dict(lo=[2,3,3],hi=[7,4,5]),model.in_bounds,1,3,physical=physical)
        self.assertEqual([pos for pos,_,_ in found],[floating])
        self.assertEqual((report['verified_floating_components'],report['subthreshold_components']),(1,1))
        self.assertEqual(report['priority'],[dict(pos=list(floating),status='floating')])

    def test_support_bridge_ranks_verified_contact_distribution_before_its_trial_limit(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-support-spread-') as temp:
            workspace = Path(temp)
            model = Volume((13,9,10))
            model.box((0,0,0),(12,0,9),'stone')
            model.box((3,1,5),(9,4,5),'stone')
            slab = 'minecraft:spruce_slab[type=bottom]'
            model.box((3,4,3),(9,4,3),slab)
            whole = dict(lo=[0,0,0],hi=[12,8,9])
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                start=[2.5,1,1.5],targets={'seat':[2.5,1,6.5]}))
            work.model = model
            work.open_declared()

            def run(writes,*,radius=(3,9),max_trials=32,protect=()):
                lo,hi = radius
                bound = dict(lo=[lo,4,4],hi=[hi,4,4])
                package = dict(id='bridge',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                               protected_boxes=list(protect))
                team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
                spec = dict(target=dict(pos=[6,4,3],before=[slab,False]),bounds=bound,max_writes=writes,
                            min_half_faces=2,allow_double=False,max_trials=max_trials)
                return search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                    search=dict(support_bridge=spec)))

            edge = run(1,radius=(3,3))['candidates'][0]
            best = run(1,max_trials=1)
            pick, = best['candidates']
            self.assertEqual(best['attempted'],1)
            self.assertEqual(pick['patches'][0]['pos'],[6,4,4])
            self.assertEqual([c['contact_distribution']['farthest_face_steps'] for c in (edge,pick)],[8,5])
            self.assertEqual([c['contact_distribution']['total_face_steps'] for c in (edge,pick)],[35,26])
            self.assertEqual(pick['contact_distribution']['farthest_positions'],[[3,4,3],[9,4,3]])
            self.assertEqual(pick['contact_distribution']['support_points'],
                             [dict(connector=[6,4,4],anchor=[6,4,5],fine_blocks=7)])
            self.assertEqual(pick['contact_distribution']['single_support_failure']['worst_detached_fine_blocks'],7)
            protected = run(1,max_trials=1,protect=[dict(lo=[6,4,4],hi=[6,4,4])])
            self.assertEqual(protected['candidates'][0]['contact_distribution']['farthest_face_steps'],6)
            two = run(2)
            economical = [row for row in two['candidates'] if len(row['patches'])==1]
            spaced = [row for row in two['candidates'] if len(row['patches'])==2]
            self.assertTrue(economical and spaced,two['selection'])
            self.assertTrue(all(row['contact_distribution']['farthest_face_steps']==4 for row in spaced))
            self.assertTrue(all(len(row['contact_distribution']['support_points'])==2 for row in spaced))
            self.assertTrue(all(row['contact_distribution']['single_support_failure']['guaranteed_supported_fine_blocks']==7
                                for row in spaced))

    def test_support_failure_follows_existing_relays_and_respects_the_read_scope(self):
        from nbt_building.support_contact import measure_support_failure

        model = Volume((12,5,7))
        slab = 'minecraft:spruce_slab[type=bottom]'
        targets = {(x,2,0) for x in range(2,9)}
        body = {(x,2,4) for x in range(2,9)}
        common = {(5,2,3),(4,2,2),(5,2,2),(6,2,2)}
        independent = {(2,2,2),(2,2,3)}
        for p in body:
            model.put(p,'stone')
        for p in targets|common|independent|{(4,2,1),(6,2,1)}:
            model.put(p,slab)
        measured = measure_support_failure(model,body,targets,model.in_bounds,2)
        self.assertEqual(measured['status'],'verified')
        self.assertEqual(measured['guaranteed_supported_fine_blocks'],0)
        self.assertEqual(measured['worst_detached_fine_blocks'],7)
        self.assertEqual(measured['critical_supports'],[
            dict(position=[5,2,2],detached_fine_blocks=7),dict(position=[5,2,3],detached_fine_blocks=7)])

        model.put((4,2,1),'air')
        model.put((2,2,1),slab)
        backed = measure_support_failure(model,body,targets,model.in_bounds,2)
        self.assertEqual(backed['guaranteed_supported_fine_blocks'],7)
        self.assertFalse(backed['critical_supports'])
        scope = lambda p: model.in_bounds(p) and p[2]<4
        unknown = measure_support_failure(model,body,targets,scope,2)
        self.assertEqual((unknown['status'],unknown['unverified_fine_blocks']),('incomplete_body_evidence',7))
        self.assertEqual(unknown['guaranteed_supported_fine_blocks'],0)

    def test_signed_single_loss_check_searches_a_bypass_for_an_already_grounded_span(self):
        from copy import copy
        from nbt_agent.authoring_detail_search import search_package_details
        from nbt_building.support_contact import compile_support_contact, verify_support_contact

        with tempfile.TemporaryDirectory(prefix='nbt-signed-backup-') as temp:
            workspace = Path(temp)
            model = Volume((13,8,10))
            model.box((0,0,0),(12,0,9),'stone')
            model.box((4,1,5),(8,4,5),'stone')
            slab = 'minecraft:spruce_slab[type=bottom]'
            existing = (6,4,4)
            target = (6,4,3)
            trim = [(x,4,3) for x in range(4,9)]
            model.put(existing,slab)
            for p in trim:
                model.put(p,slab)
            start = [2.5,1,1.5]
            raw = dict(bounds=dict(lo=[4,4,3],hi=[8,4,5]),targets=[list(p) for p in trim],
                       anchors=[[4,4,5],[6,4,5],[8,4,5]],min_half_faces=2,min_after_single_loss=5)
            effect = compile_support_contact(raw,model.size)
            self.assertEqual(verify_support_contact(model,model,effect,start)[1]['code'],'SUPPORT_CONTACT_SINGLE_LOSS')
            old_rule = dict(raw)
            old_rule.pop('min_after_single_loss')
            self.assertIsNone(verify_support_contact(model,model,compile_support_contact(old_rule,model.size),start)[1])
            with self.assertRaises(ValueError):
                compile_support_contact(dict(raw,min_after_single_loss=6),model.size)
            misleading = compile_support_contact(dict(raw,anchors=[list(existing)]),model.size)
            self.assertEqual(verify_support_contact(model,model,misleading,start)[1]['code'],
                             'SUPPORT_CONTACT_ANCHOR_UNVERIFIED')

            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],start=start,
                                targets={'seat':[2.5,1,7.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,7,9])
            bound = dict(lo=[4,4,4],hi=[8,4,4])
            package = dict(id='support',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[],detail_checks=[dict(id='backup',support_contact=raw)])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
            spec = dict(target=dict(pos=list(target),before=[slab,False]),bounds=bound,max_writes=1,
                        max_trials=1,min_half_faces=2,allow_double=False)
            result = search_package_details(workspace,work,package,team,dict(task_map={'support_bridge':'fix'},
                search=dict(support_bridge=spec)))
            self.assertEqual(result['status'],'candidates_ready',result)
            candidate, = result['candidates']
            self.assertEqual(result['attempted'],1)
            self.assertEqual(candidate['reattached_fine_blocks'],0)
            self.assertEqual(candidate['reinforced_targets'],[list(target)])
            proof, = candidate['detail_checks']
            self.assertEqual(proof['required_after_single_loss'],5)
            self.assertEqual(proof['single_support_failure']['guaranteed_supported_fine_blocks'],5)
            self.assertNotEqual(candidate['patches'][0]['pos'],list(existing))
            replay = copy(model)
            replay.blocks = dict(model.blocks)
            for patch in candidate['patches']:
                replay.put(tuple(patch['pos']),patch['after'][0])
            self.assertIsNone(verify_support_contact(model,replay,effect,start)[1])
            self.assertEqual(verify_support_contact(model,model,effect,start)[1]['code'],'SUPPORT_CONTACT_SINGLE_LOSS')

    def test_support_contact_does_not_discard_a_shorter_prefix_at_a_wide_detour(self):
        from nbt_building.support_contact import compile_support_contact, measure_contact_paths, measure_support_contact

        model = Volume((5,4,4))
        root,join,end = (0,1,0),(2,1,0),(3,1,0)
        model.put(root,'stone')
        model.put(join,'spruce_slab[type=double]')
        model.put((1,1,0),'spruce_slab[type=bottom]')
        model.put(end,'spruce_slab[type=bottom]')
        model.box((0,1,1),(2,1,1),'stone')
        rows,_,unreachable = measure_contact_paths(model,[root],[join,end],model.in_bounds,required_width=2)
        self.assertFalse(unreachable)
        self.assertEqual([(row['minimum_half_faces'],row['face_steps'],row['shortest_qualified_face_steps'])
                          for row in rows],[(4,4,2),(2,3,3)])
        self.assertEqual(rows[1]['weakest_contact'],[list(end),list(join)])
        raw = dict(bounds=dict(lo=[0,1,0],hi=[3,1,1]),targets=[list(join)],anchors=[list(root)],
                   min_half_faces=2,max_face_steps=2)
        proof,issue = measure_support_contact(model,compile_support_contact(raw,model.size))
        self.assertIsNone(issue)
        self.assertEqual(proof['measurements'][0]['shortest_qualified_face_steps'],2)
        failed = compile_support_contact(dict(raw,min_half_faces=3),model.size)
        self.assertEqual(measure_support_contact(model,failed)[1]['code'],'SUPPORT_CONTACT_TOO_LONG')

    def test_signed_contact_length_limit_searches_a_two_tile_shortcut(self):
        from nbt_agent.authoring_detail_search import search_package_details
        from nbt_building.support_contact import compile_support_contact, verify_support_contact

        with tempfile.TemporaryDirectory(prefix='nbt-contact-distance-') as temp:
            workspace = Path(temp)
            model = Volume((13,8,10))
            model.box((0,0,0),(12,0,9),'stone')
            model.box((4,1,4),(7,4,4),'stone')
            slab = 'minecraft:spruce_slab[type=bottom]'
            target = (7,4,1)
            model.box((4,4,1),target,slab)
            model.box((4,4,2),(4,4,3),slab)
            start = [2.5,1,1.5]
            raw = dict(bounds=dict(lo=[4,4,1],hi=[7,4,4]),targets=[list(target)],anchors=[[4,4,4],[7,4,4]],
                       min_half_faces=2,max_face_steps=3)
            effect = compile_support_contact(raw,model.size)
            _,issue = verify_support_contact(model,model,effect,start)
            self.assertEqual(issue['code'],'SUPPORT_CONTACT_TOO_LONG')
            self.assertEqual(issue['measurements'][0]['shortest_qualified_face_steps'],6)
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],start=start,
                                targets={'seat':[2.5,1,7.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,7,9])
            bound = dict(lo=[7,4,2],hi=[7,4,3])
            package = dict(id='support',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[],detail_checks=[dict(id='reach',support_contact=raw)])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
            spec = dict(target=dict(pos=list(target),before=[slab,False]),bounds=bound,max_writes=2,
                        max_trials=1,min_half_faces=2,allow_double=False)
            params = dict(task_map={'support_bridge':'fix'},search=dict(support_bridge=spec))
            result = search_package_details(workspace,work,package,team,params)
            self.assertEqual(result['status'],'candidates_ready',result)
            candidate, = result['candidates']
            self.assertEqual(result['attempted'],1)
            self.assertEqual([row['pos'] for row in candidate['patches']],[[7,4,2],[7,4,3]])
            proof, = candidate['detail_checks']
            self.assertEqual(proof['measurements'][0]['shortest_qualified_face_steps'],3)
            spec['max_writes'] = 1
            blocked = search_package_details(workspace,work,package,team,params)
            self.assertEqual(blocked['status'],'budget_exhausted',blocked)

    def test_stair_relocation_search_keeps_near_and_low_write_options(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-stair-relocation-') as temp:
            workspace = Path(temp)
            model = Volume((13,6,9))
            model.box((0,0,0),(12,1,8),'stone')
            origin,near,far = (3,2,4),(5,2,4),(8,2,4)
            model.put((4,1,4),'air')
            stair = 'minecraft:spruce_stairs[facing=north,half=top]'
            model.put(origin,stair)
            model.put((6,2,4),'stone_brick_stairs[facing=east,half=top]')
            model.put((6,2,3),'blue_stained_glass_pane[east=false,north=false,south=false,west=false]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,2,1.5],targets={'seat':[2.5,2,6.5]}))
            work.model,work.walls = model,{origin}
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,5,8])
            write = dict(lo=[3,2,3],hi=[9,2,4])
            landing = dict(lo=[4,2,4],hi=[9,2,4])
            protected = dict(lo=[7,2,4],hi=[7,2,4])
            package = dict(id='landing',revision=1,source_binding={},read_boxes=[whole],
                           write_boxes=[write],protected_boxes=[protected])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=write)},fence=1)

            def search(writes=4,trials=32,checks=(),**options):
                spec = dict(bounds=write,landing=landing,source=dict(pos=list(origin),before=[stair,True]),
                            max_writes=writes,max_trials=trials,**options)
                scope = dict(package,**({'detail_checks':checks} if checks else {}))
                return search_package_details(workspace,work,scope,team,dict(task_map={'stair_relocation':'fix'},
                    search=dict(stair_relocation=spec)))

            result = search()
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            self.assertEqual(result['planning']['excluded'],dict(occupied=1,outside_write_or_protected=1))
            self.assertEqual(result['planning']['rejected'],dict(DETAIL_UNANCHORED=1))
            self.assertEqual(result['planning']['checked'],4)
            options = {tuple(row['landing']['position']):row for row in result['candidates']}
            self.assertEqual(set(options),{near,far})
            self.assertEqual([len(options[p]['patches']) for p in (near,far)],[4,2])
            self.assertTrue(all(next(row for row in options[p]['patches'] if tuple(row['pos'])==p)['after'][1]
                                for p in options))
            self.assertTrue(result['selection']['pool_complete'])
            self.assertEqual(result['selection']['non_dominated_candidates'],2)
            self.assertEqual(result['selection']['examined_legal_candidates'],3)
            self.assertEqual(result['candidates'],search()['candidates'])

            cheap = search(writes=2,trials=1)
            self.assertEqual(cheap['attempted'],1)
            self.assertEqual(cheap['candidates'][0]['landing']['position'],list(far))
            self.assertEqual(cheap['planning']['rejected']['FIXTURE_REPAIR_WRITE_BUDGET'],1)
            self.assertTrue(cheap['search_truncated'])

            guard = dict(id='keep-clear',contact_seam=dict(max_gap=0,max_missing_area=0,
                strips=[dict(lo=[2,1,2],hi=[2.5,1,2.5],face='up',along='x')],
                empty_strips=[dict(lo=[5,2.5,4],hi=[5,3,4.5],face='east',along='y',side='second')]))
            signed = search(trials=2,checks=[guard])
            self.assertEqual(signed['attempted'],2)
            self.assertEqual(signed['candidates'][0]['landing']['position'],list(far))
            self.assertTrue(any(row.get('check_code')=='CONTACT_SEAM_VOID_FILLED' for row in signed['issues']))
            planning_cut = search(max_plans=1,facings=['south','north'])
            self.assertEqual(planning_cut['status'],'budget_exhausted')
            self.assertTrue(planning_cut['search_truncated'])
            self.assertEqual(planning_cut['planning']['possible_placements'],8)
            self.assertEqual(work.model.get(origin),stair)
            self.assertEqual(work.walls,{origin})

    def test_explicit_stair_move_repairs_both_ends_and_closed_neighbours(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-explicit-stair-move-') as temp:
            workspace = Path(temp)
            model = Volume((16,6,11))
            model.box((0,0,0),(15,1,10),'stone')
            source,dest = (4,2,5),(9,2,5)
            west,east = (5,2,5),(10,2,5)
            pane,fence = (5,2,4),(10,2,6)
            anchor = 'minecraft:spruce_stairs[facing=north,half=top]'
            model.put(source,anchor)
            model.put(west,'stone_brick_stairs[facing=east,half=top,shape=inner_left]')
            model.put(east,'deepslate_tile_stairs[facing=east,half=top]')
            model.put(pane,'blue_stained_glass_pane[east=false,north=false,south=true,west=false]')
            model.put(fence,'dark_oak_fence[east=false,north=false,south=false,west=false]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,2,1.5],targets={'seat':[2.5,2,4.5]}))
            work.model,work.walls = model,{source}
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[15,5,10])
            bound = dict(lo=[4,2,4],hi=[10,2,6])
            package = dict(id='move',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            team = dict(tasks={'fix':task},fence=1)
            air = ['minecraft:air',False]
            moved = 'minecraft:spruce_stairs[facing=south,half=top,shape=outer_left]'
            move = [dict(pos=list(source),before=[anchor,True],after=air),
                    dict(pos=list(dest),before=air,after=[moved,True])]

            def search(limit,edits=move,region=bound,**package_overrides):
                return search_package_details(workspace,work,dict(package,**package_overrides),team,
                    dict(task_map={'stair_edit':'fix'},search=dict(stair_edit=dict(
                        bounds=region,max_writes=limit,edits=edits))))

            result = search(6)
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            candidate, = result['candidates']
            states = {tuple(row['pos']):row['after'] for row in candidate['patches']}
            self.assertEqual(set(states),{source,dest,west,east,pane,fence})
            self.assertEqual(states[source],air)
            self.assertTrue(states[dest][1])
            self.assertEqual(effective(states[dest][0])[1]['shape'],'straight')
            self.assertEqual(effective(states[west][0])[1]['shape'],'straight')
            self.assertEqual(effective(states[east][0])[1]['shape'],'inner_right')
            self.assertEqual(effective(states[pane][0])[1]['south'],'false')
            self.assertEqual(effective(states[fence][0])[1]['north'],'true')
            proof = {tuple(row['position']):row for row in candidate['induced_changes']}
            self.assertEqual(proof[west]['induced_by'],[list(source)])
            self.assertEqual(proof[east]['induced_by'],[list(dest)])
            self.assertEqual(proof[pane]['induced_by'],[list(west)])
            self.assertEqual(proof[fence]['induced_by'],[list(east)])
            self.assertEqual(candidate['geometry_effect']['introduced_half_cells'],0)
            self.assertEqual(candidate['requested_positions'],[list(source),list(dest)])
            self.assertEqual(candidate['candidate_sha256'],search(6)['candidates'][0]['candidate_sha256'])

            capped = search(5)
            self.assertEqual((capped['status'],capped['issues'][0]['minimum_writes']),('budget_exhausted',6))
            protected = search(6,protected_boxes=[dict(lo=list(pane),hi=list(pane))])
            self.assertEqual(protected['issues'][0]['code'],'FIXTURE_REPAIR_PROTECTED_POSITION')
            outside = search(6,region=dict(lo=[4,2,4],hi=[9,2,6]))
            self.assertEqual(outside['issues'][0]['code'],'FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_BOUNDS')
            hidden = search(6,region=dict(lo=[4,2,4],hi=[9,2,6]),
                            read_boxes=[dict(lo=[0,0,0],hi=[9,5,10])])
            self.assertEqual(hidden['status'],'evidence_incomplete')
            self.assertEqual(hidden['issues'],[dict(code='STAIR_EDIT_OUTSIDE_READ',outside_read_scope=True)])
            stale = search(6,edits=[dict(move[0],before=[anchor,False]),move[1]])
            self.assertEqual(stale['issues'][0]['code'],'PATCH_BASE_MISMATCH')
            seam = dict(id='retain-bearing',contact_seam=dict(
                strips=[dict(lo=[5,2,5],hi=[5.5,2,5.5],along='z',face='up')],
                max_missing_area=0,max_gap=0))
            rejected = search(6,detail_checks=[seam])
            self.assertEqual(rejected['issues'][0]['check_code'],'CONTACT_SEAM_GAP')
            self.assertFalse(rejected['candidates'])
            turn = search(3,edits=[dict(move[0],after=[moved,True])])
            self.assertEqual({tuple(row['pos']) for row in turn['candidates'][0]['patches']},{source,west,pane})
            redundant = search(3,edits=[dict(move[0],after=[anchor[:-1]+',shape=inner_left]',True])])
            self.assertEqual(redundant['status'],'no_change_needed')
            self.assertEqual(work.model.get(source),anchor)
            self.assertEqual(work.walls,{source})

    def test_stair_planning_marks_untried_interacting_combinations(self):
        from nbt_agent.authoring_fixture_repair import _stair_bundles

        model = Volume((16,4,4))
        sites = {}
        for x in range(2,14):
            pos = (x,1,2)
            model.put(pos,'stone_brick_stairs[facing=north,shape=inner_left]')
            sites[pos] = dict(value='minecraft:stone_brick_stairs[facing=north,shape=straight]',
                              geometry_effect=dict(resolved_half_cells=1))
        bundles,issues,planning = _stair_bundles(model,sites,lambda pos:True,lambda pos:None,2,1)
        self.assertEqual((planning['components'],planning['closure_checks'],planning['truncated']),(1,76,True))
        self.assertFalse(issues)
        self.assertEqual(bundles[0][0],((2,1,2),(3,1,2)))
        self.assertEqual(len(bundles),2)

    def test_stair_corner_repairs_glazing_fence_and_wall_as_one_budgeted_patch(self):
        from nbt_agent.authoring_detail_search import search_package_details
        from nbt_building.wall_states import FIELDS, _expected, _neighbors
        from nbt_registry import normalize

        with tempfile.TemporaryDirectory(prefix='nbt-stair-connected-fixtures-') as temp:
            workspace = Path(temp)
            model = Volume((15,8,11))
            model.box((0,0,0),(14,0,10),'stone')
            stair, other = (6,3,5),(10,3,5)
            pane, fence, upper, lower = (10,3,4),(6,3,6),(6,3,4),(6,2,4)
            for x,z in ((6,5),(6,6),(5,5),(10,4),(10,5),(9,5)):
                model.box((x,1,z),(x,2,z),'stone')
            model.box((6,1,3),(6,3,3),'stone')
            model.put((6,1,4),'stone')
            for pos in (stair,other):
                model.put(pos,'deepslate_tile_stairs[facing=east,half=top,shape=inner_left]')
                x,y,z = pos
                model.put((x-1,y,z),'spruce_stairs[facing=south,half=top]')
            model.put(pane,'blue_stained_glass_pane[east=false,north=false,south=true,west=false]')
            model.put(fence,'dark_oak_fence[east=false,north=false,south=false,west=false]')
            for pos in (upper,lower):
                x,y,z = pos
                initial = _expected(model,('none','none','none','none','true'),
                                    _neighbors(pos),FIELDS[:-1],(x,y+1,z))
                model.put(pos,normalize(dict(Name='stone_brick_wall',Properties=initial)))
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[2.5,1,1.5],targets={'seat':[2.5,1,4.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[14,7,10])
            bound = dict(lo=[6,2,4],hi=[10,3,6])
            stacked = dict(lo=[6,2,4],hi=[6,3,6])
            package = dict(id='stair',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)

            def search(limit,bounds=bound,protected=(),max_trials=32,checks=()):
                spec = dict(bounds=bounds,derive='stair_corners',max_writes=limit,max_trials=max_trials)
                scope = dict(package,protected_boxes=protected)
                if checks:
                    scope['detail_checks'] = checks
                return search_package_details(workspace,work,scope,team,
                    dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=spec)))

            result = search(6)
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            candidate, = result['candidates']
            changes = {tuple(row['position']):row for row in candidate['property_changes']}
            self.assertEqual(set(changes),{stair,other,pane,fence,upper,lower})
            self.assertEqual(changes[stair]['shape_change']['after'],'inner_right')
            self.assertEqual(changes[pane]['values'],dict(south=dict(before='true',after='false')))
            self.assertEqual(changes[fence]['values'],dict(north=dict(before='false',after='true')))
            self.assertEqual(changes[upper]['values'],dict(south=dict(before='low',after='none'),
                                                         up=dict(before='false',after='true')))
            self.assertEqual(changes[lower]['values'],dict(south=dict(before='tall',after='low'),
                                                         up=dict(before='false',after='true')))
            self.assertEqual(changes[upper]['induced_by'],[list(stair)])
            self.assertEqual(changes[lower]['induced_by'],[list(upper)])
            self.assertEqual(changes[pane]['induced_by'],[list(other)])
            self.assertEqual(changes[fence]['induced_by'],[list(stair)])
            self.assertEqual(candidate['geometry_effect']['introduced_half_cells'],0)
            self.assertEqual(candidate['remaining_eligible_positions'],0)
            self.assertEqual(len(candidate['patches']),6)
            self.assertEqual(effective(work.model.get(stair))[1]['shape'],'inner_left')

            insufficient = search(3,stacked)
            self.assertEqual(insufficient['status'],'budget_exhausted')
            self.assertEqual(insufficient['issues'][0]['minimum_writes'],4)
            self.assertEqual(insufficient['candidates'],[])
            partial = search(3)
            self.assertEqual(partial['candidates'][0]['remaining_eligible_positions'],1)
            self.assertEqual({tuple(row['pos']) for row in partial['candidates'][0]['patches']},{other,pane})
            one_trial = search(3,max_trials=1)
            self.assertEqual(one_trial['attempted'],1)
            self.assertEqual(one_trial['planning'],dict(components=2,closure_checks=2,
                                                       over_budget_closures=1,truncated=False))
            self.assertEqual(one_trial['candidates'][0]['patches'],partial['candidates'][0]['patches'])
            seam = dict(id='stair-bearing',contact_seam=dict(
                strips=[dict(lo=[6,3,5],hi=[6.5,3,5.5],along='z',face='up')],
                max_missing_area=0,max_gap=0))
            fallback = search(6,max_trials=2,checks=[seam])
            self.assertEqual(fallback['attempted'],2)
            self.assertEqual(fallback['issues'][0]['check_code'],'CONTACT_SEAM_GAP')
            self.assertEqual(fallback['candidates'][0]['patches'],partial['candidates'][0]['patches'])
            protected = search(4,stacked,protected=[dict(lo=list(fence),hi=list(fence))])
            self.assertEqual(protected['issues'][0]['code'],'FIXTURE_REPAIR_PROTECTED_POSITION')
            self.assertEqual(protected['candidates'],[])
            clipped = search(4,bounds=dict(lo=list(stair),hi=list(stair)))
            self.assertEqual(clipped['issues'][0]['code'],'FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_BOUNDS')
            self.assertEqual(clipped['candidates'],[])

    def test_stair_budget_counts_a_wall_shared_by_two_repairs_only_once(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-shared-stair-wall-') as temp:
            workspace = Path(temp)
            model = Volume((13,6,11))
            model.box((0,0,0),(12,0,10),'stone')
            west,wall,east = (5,1,5),(6,1,5),(7,1,5)
            model.put(west,'stone_brick_stairs[facing=north,half=top,shape=inner_right]')
            model.put(east,'deepslate_tile_stairs[facing=north,half=top,shape=inner_left]')
            model.put(wall,'stone_brick_wall[east=low,north=none,south=none,up=false,west=low]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[3.5,1,1.5],targets={'seat':[3.5,1,4.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,5,10])
            bound = dict(lo=list(west),hi=list(east))
            package = dict(id='shared',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            team = dict(tasks={'fix':task},fence=1)

            def search(writes):
                return search_package_details(workspace,work,package,team,
                    dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                        bounds=bound,derive='stair_corners',max_writes=writes,max_trials=1))))

            result = search(3)
            self.assertEqual(result['status'],'candidates_ready',result['issues'])
            self.assertEqual(result['attempted'],1)
            self.assertEqual(result['planning']['components'],1)
            self.assertEqual(result['planning']['closure_checks'],3)
            candidate, = result['candidates']
            self.assertEqual(candidate['stair_shape_effect'],dict(resolved_positions=2,induced_positions=1))
            self.assertEqual([tuple(row['pos']) for row in candidate['patches']],[west,wall,east])
            self.assertEqual(candidate['property_changes'][-1]['induced_by'],[list(west),list(east)])
            self.assertEqual(effective(candidate['patches'][1]['after'][0])[1],
              dict(east='none',north='none',south='none',up='true',west='none',waterlogged='false'))
            self.assertEqual(search(2)['candidates'][0]['stair_shape_effect'],
                             dict(resolved_positions=1,induced_positions=1))

    def test_stair_corner_derivation_uses_only_decisive_granted_neighbours(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-stair-corner-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,10))
            model.box((0,0,0),(11,0,9),'stone')
            p = (5,2,5)
            model.put((5,1,5),'stone')
            model.put(p,'deepslate_tile_stairs[facing=east]')
            model.put((6,2,5),'spruce_stairs[facing=south]')
            model.put((5,2,4),'stone')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[9.5,1,1.5],targets={'seat':[9.5,1,3.5]}))
            work.model = model
            work.open_declared()
            bound = dict(lo=list(p),hi=list(p))
            decisive = dict(lo=[5,1,4],hi=[6,2,5])
            missing = dict(lo=[5,1,4],hi=[5,2,5])
            package = dict(id='eave',revision=1,source_binding={},write_boxes=[bound],protected_boxes=[])
            request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                bounds=bound,derive='stair_corners',max_writes=1)))

            def search(read,**extra):
                team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=read,write_box=bound)},fence=1)
                return search_package_details(workspace,work,dict(package,read_boxes=[read],**extra),team,request)

            best, = search(decisive)['candidates']
            change, = best['property_changes']
            self.assertEqual(change['properties'],['shape'])
            self.assertEqual(change['shape_change'],dict(before='straight',after='outer_right',neighbours=[
                dict(side='east',position=[6,2,5],direction=['south','bottom']),
                dict(side='north',position=[5,2,4],direction=None)]))
            patch, = best['patches']
            self.assertEqual(patch['after'][0],'minecraft:deepslate_tile_stairs[facing=east,shape=outer_right]')
            self.assertEqual(effective(patch['after'][0]),('minecraft:deepslate_tile_stairs',
                dict(facing='east',half='bottom',shape='outer_right',waterlogged='false')))
            self.assertEqual(best['geometry_effect']['resolved_half_cells'],1)
            self.assertEqual(best['geometry_effect']['introduced_half_cells'],0)

            denied = search(missing)
            self.assertEqual(denied['status'],'evidence_incomplete')
            self.assertEqual(denied['issues'],[dict(code='FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ',
                                                    side='east',position=list(p))])
            check = dict(id='keep-bearing',contact_seam=dict(
                strips=[dict(lo=[5.5,2.5,5],hi=[6,3,5],along='x',face='south')],
                max_missing_area=0,max_gap=0))
            rejected = search(decisive,detail_checks=[check])
            self.assertEqual(rejected['candidates'],[])
            self.assertEqual(rejected['issues'][0],dict(code='DETAIL_CHECK_FAILED',positions=[list(p)],
                check='keep-bearing',kind='contact_seam',check_code='CONTACT_SEAM_GAP'))
            self.assertEqual(work.model.get(p),'minecraft:deepslate_tile_stairs[facing=east]')

    def test_wall_derivation_repairs_coupled_levels_without_splitting_the_write_budget(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-wall-derivation-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,8))
            model.box((0,0,0),(11,0,7),'stone')
            p,q = (4,1,4),(4,2,4)
            for z in (3,5):
                model.box((4,1,z),(4,2,z),'stone')
            model.put((3,2,4),'stone')
            wall = 'stone_brick_wall[east=none,north=low,south=low,up=false,west=none]'
            model.put(p,wall.replace('=low','=tall'))
            model.put(q,wall)
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[6.5,1,1.5],targets={'seat':[6.5,1,3.5]}))
            work.model = model
            work.open_declared()
            box = lambda lo,hi:dict(lo=list(lo),hi=list(hi))
            whole = box((0,0,0),(11,7,7))
            bound = box(p,q)
            package = dict(id='wall',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            team = dict(tasks={'fix':task},fence=1)

            def search(limit,bounds=bound,override=None):
                return search_package_details(workspace,work,override or package,team,
                    dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                        bounds=bounds,derive='wall_connections',max_writes=limit))))

            result = search(2)
            best, = result['candidates']
            self.assertEqual(best['wall_state_effect'],dict(resolved_properties=3,remaining_properties=0))
            self.assertEqual([row['pos'] for row in best['patches']],[list(p),list(q)])
            self.assertEqual(best['wall_updates']['checked_walls'],2)
            self.assertEqual(best['geometry_effect']['introduced_half_cells'],0)
            capped = search(1)
            self.assertEqual(capped['status'],'budget_exhausted')
            self.assertEqual(capped['issues'][0]['minimum_writes'],2)
            self.assertEqual(capped['candidates'],[])
            protected = search(2,override=dict(package,protected_boxes=[box(p,p)]))
            self.assertEqual(protected['issues'][0]['coupled_positions'],[list(q),list(p)])
            self.assertEqual(protected['candidates'],[])
            clipped = search(2,bounds=box(q,q))
            self.assertEqual(clipped['candidates'],[])
            failure, = clipped['issues']
            self.assertEqual(failure['wall_updates']['findings'][0]['position'],list(p))

    def test_wall_derivation_repairs_low_to_tall_even_with_equal_collision(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-wall-tall-arm-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,8))
            model.box((0,0,0),(11,0,7),'stone')
            p = (4,1,4)
            for z in (3,5):
                model.put((4,1,z),'stone')
            model.put(p,'stone_brick_wall[east=none,north=low,south=low,up=false,west=none]')
            model.put((4,2,4),'stone_brick_slab[type=bottom]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[6.5,1,1.5],targets={'seat':[6.5,1,3.5]}))
            work.model = model
            work.open_declared()
            bound = dict(lo=list(p),hi=list(p))
            whole = dict(lo=[0,0,0],hi=[11,7,7])
            package = dict(id='wall',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)
            request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                           bounds=bound,derive='wall_connections',max_writes=1)))
            result = search_package_details(workspace,work,package,team,request)
            best, = result['candidates']
            self.assertEqual(best['geometry_effect']['status'],'same_error')
            self.assertEqual(best['wall_state_effect']['resolved_properties'],2)
            change, = best['property_changes']
            self.assertEqual(change['properties'],['north','south'])


    def test_fence_derived_repair_counts_the_upper_world_cell_and_respects_its_read_grant(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-fence-geometry-repair-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,8))
            model.box((0,0,0),(11,0,7),'stone')
            fence = (4,1,4)
            model.put(fence,'spruce_fence[east=false,north=false,south=false,west=true]')
            model.put((5,1,4),'oak_fence[east=false,north=false,south=false,west=true]')
            model.put((3,1,4),'nether_brick_fence[east=false,north=false,south=false,west=false]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[6.5,1,1.5],targets={'seat':[6.5,1,3.5]}))
            work.model = model
            work.open_declared()
            bound = dict(lo=list(fence),hi=list(fence))
            whole = dict(lo=[0,0,0],hi=[11,7,7])
            package = dict(id='guard',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                bounds=bound,derive='fence_connections',max_writes=1)))

            def search(read=whole):
                return search_package_details(workspace,work,package,
                    dict(tasks={'fix':dict(task,read_box=read)},fence=1),request)

            full = search()
            self.assertEqual(full['derivation'],'dry-fence-neighbours-1.20.1-v1')
            best, = full['candidates']
            self.assertEqual(best['geometry_effect']['resolved_half_cells'],2.25)
            self.assertEqual(best['geometry_effect']['improvements'],[
                dict(position=[4,1,4],half_cells=1.5),dict(position=[4,2,4],half_cells=.75)])
            proof, = best['property_changes']
            self.assertEqual([(r['side'],r['before'],r['after']) for r in proof['connections']],
                             [('east',False,True),('west',True,False)])
            unavailable = search(dict(lo=[0,0,0],hi=[11,1,7]))
            self.assertEqual(unavailable['status'],'evidence_incomplete')
            self.assertFalse(unavailable['candidates'])
            self.assertEqual(unavailable['issues'][0]['geometry_effect']['unverified_examples'],[[4,2,4]])

            work.model.put((4,2,4),'stone_brick_slab[type=bottom]')
            union = search()['candidates'][0]['geometry_effect']
            self.assertEqual(union['resolved_half_cells'],1.5)
            self.assertEqual(union['improved_positions'],1)

    def test_fence_derived_repair_refuses_to_close_a_required_walk_gap(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-fence-blocked-route-') as temp:
            workspace = Path(temp)
            model = Volume((10,8,10))
            model.box((0,0,0),(9,0,9),'stone')
            for x in (3,6):
                model.box((x,1,0),(x,3,9),'stone')
            model.put((4,1,4),'spruce_fence[east=false,north=false,south=false,west=true]')
            model.put((5,1,4),'spruce_fence[east=true,north=false,south=false,west=false]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],require_routes=True,
                                start=[5,1,2.5],targets={'through':[5,1,6.5]}))
            work.model = model
            work.open_declared()
            self.assertTrue(work.validate()['whole_model']['routes']['passed'])
            bound = dict(lo=[4,1,4],hi=[4,1,4])
            whole = dict(lo=[0,0,0],hi=[9,7,9])
            package = dict(id='guard',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=whole,write_box=bound)
            request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                bounds=bound,derive='fence_connections',max_writes=1)))
            result = search_package_details(workspace,work,package,dict(tasks={'fix':task},fence=1),request)
            self.assertFalse(result['candidates'])
            self.assertIn('ROUTE_FAILED',{row['code'] for row in result['issues']})

    def test_pane_repair_derives_known_arms_and_leaves_unverified_sides_for_review(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-pane-connection-repair-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,8))
            model.box((0,0,0),(11,0,7),'stone')
            model.box((4,1,4),(4,2,4),'stone_bricks')
            model.put((3,2,3),'spruce_trapdoor[open=false]')
            pane = (3,2,4)
            before = 'blue_stained_glass_pane[east=false,north=true,south=true,west=false]'
            model.put(pane,before)
            context = dict(mode='standalone',openings=[],start=[6.5,1,1.5],targets={'seat':[6.5,1,3.5]})
            work = WorkingModel(workspace,model.size,context)
            work.model = model
            work.open_declared()
            scope = dict(lo=[3,0,2],hi=[11,7,7])
            point_scope = dict(lo=list(pane),hi=list(pane))
            package = dict(id='glazing',revision=1,source_binding={},read_boxes=[scope],write_boxes=[scope],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=scope,write_box=scope)
            team = dict(tasks={'fix':task},fence=1)
            request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                bounds=point_scope,derive='pane_connections',max_writes=1)))
            result = search_package_details(workspace,work,package,team,request)
            self.assertEqual(result['status'],'candidates_ready')
            self.assertNotIn('reference',result)
            self.assertEqual(result['derivation'],'dry-pane-neighbours-1.20.1-v1')
            best, = result['candidates']
            patch, = best['patches']
            name,props = effective(patch['after'][0])
            self.assertEqual(name,'minecraft:blue_stained_glass_pane')
            self.assertEqual([props[k] for k in ('east','north','south','west')],['true','true','false','false'])
            proof, = best['property_changes']
            self.assertEqual([(r['side'],r['before'],r['after']) for r in proof['connections']],
                             [('east',False,True),('south',True,False)])
            self.assertEqual(best['geometry_effect']['resolved_half_cells'],.875)
            self.assertEqual(best['geometry_effect']['introduced_half_cells'],0)
            self.assertEqual([(row['side'],row['code']) for row in result['issues']],[
                ('north','FIXTURE_REPAIR_NEIGHBOUR_UNVERIFIED'),
                ('west','FIXTURE_REPAIR_NEIGHBOUR_OUTSIDE_READ'),
            ])
            self.assertNotIn('neighbour_state',result['issues'][1])
            work.patch(best['patches'])
            second = search_package_details(workspace,work,package,team,request)
            self.assertEqual(second['candidates'],[])
            self.assertEqual(second['status'],'evidence_incomplete')

    def test_fixture_repair_transfers_shape_and_retains_authored_material(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-fixture-repair-') as temp:
            workspace = Path(temp)
            model,reference = Volume((12,8,8)),Volume((12,8,8))
            positions = [(3,2,4),(8,2,4)]
            authored = 'blue_stained_glass_pane[east=false,north=false,south=false,west=false]'
            goal = 'green_stained_glass_pane[east=true,north=false,south=false,west=false]'
            model.box((0,0,0),(11,0,7),'stone')
            for x,y,z in positions:
                model.box((x+1,1,z),(x+1,y,z),'stone_bricks')
                model.put((x,y,z),authored)
            reference.blocks = dict(model.blocks)
            for pos in positions:
                reference.put(pos,goal)
            path = workspace/'reference.snbt'
            save_snbt(path,reference,set())
            context = dict(mode='standalone',openings=[],start=[6.5,1,1.5],targets={'seat':[6.5,1,3.5]})
            work = WorkingModel(workspace,model.size,context)
            work.model = model
            work.open_declared()
            block = lambda pos:dict(lo=list(pos),hi=list(pos))
            scope = dict(lo=[0,0,0],hi=[11,7,7])
            package = dict(id='detail',revision=1,source_binding={},read_boxes=[scope],write_boxes=[scope],
                           protected_boxes=[])
            task = dict(id='fix',revision=1,read_box=scope,write_box=scope)
            team = dict(tasks={'fix':task},fence=1)
            source = dict(source=str(path),source_sha256=file_hash(path))

            def search(writes,*,override=None,reference=source):
                request = dict(task_map={'fixture_repair':'fix'},search=dict(fixture_repair=dict(
                    bounds=scope,reference=reference,max_writes=writes)))
                return search_package_details(workspace,work,override or package,team,request)

            full = search(2)
            self.assertEqual(full['status'],'candidates_ready')
            best, = full['candidates']
            self.assertEqual(best['geometry_effect']['after_half_cells'],0)
            self.assertEqual(best['geometry_effect']['resolved_half_cells'],.875)
            self.assertEqual(best['geometry_effect']['introduced_half_cells'],0)
            for patch in best['patches']:
                self.assertEqual(effective(patch['after'][0])[0],'minecraft:blue_stained_glass_pane')
            self.assertEqual([row['properties'] for row in best['property_changes']],[['east'],['east']])
            self.assertEqual(effective(work.model.get(positions[0]))[1]['east'],'false')
            partial = search(1)['candidates'][0]
            self.assertEqual(partial['geometry_effect']['after_half_cells'],.4375)
            self.assertEqual(partial['remaining_eligible_positions'],1)
            protected = search(2,override=dict(package,protected_boxes=[block(positions[0])]))
            self.assertEqual(protected['issues'][0]['code'],'FIXTURE_REPAIR_PROTECTED_POSITION')
            self.assertEqual(protected['candidates'][0]['patches'][0]['pos'],list(positions[1]))

            reference.put(positions[0],goal.replace('north=false','north=true'))
            bad = workspace/'conflicting.snbt'
            save_snbt(bad,reference,set())
            conflict = search(2,reference=dict(source=str(bad),source_sha256=file_hash(bad)))
            self.assertEqual(conflict['issues'][0]['code'],'FIXTURE_REPAIR_HOST_CONFLICT')
            self.assertEqual(conflict['issues'][0]['neighbour'],[3,2,3])

    def test_fixture_repair_changes_only_properties_needed_for_trapdoor_occupancy(self):
        from nbt_agent.authoring_fixture_repair import _shape_state

        authored = 'spruce_trapdoor[facing=east,half=bottom,open=true,powered=false]'
        reference = 'oak_trapdoor[facing=north,half=top,open=false,powered=false]'
        value,keys = _shape_state(authored,reference,'trapdoor')
        name,props = effective(value)
        self.assertEqual(name,'minecraft:spruce_trapdoor')
        self.assertEqual(keys,('open','half'))
        self.assertEqual((props['facing'],props['powered']),('east','false'))

    def test_reference_seam_preserves_the_declared_empty_sides(self):
        reference = Volume((8,6,6))
        reference.box((1,1,2),(2,1,2),'stone')
        reference.put((1,2,2),'stone')
        reference.put((3,2,2),'stone')
        regions = [dict(lo=[1,2,2],hi=[5,2,3],along='x',face='down')]
        result = derive_seam_template(reference,regions,resolution=2,translation=[1,0,0],preserve_voids=True)
        self.assertEqual(result['status'],'template_ready')
        template = result['contact_seam']
        self.assertEqual({row['lo'][0]:row['side'] for row in template['empty_strips']},
                         {3:'first',4:'second',5:'both'})
        target = Volume(reference.size)
        target.blocks = {(x+1,y,z):value for (x,y,z),value in reference.blocks.items()}
        effect = compile_contact_seam(template,target.size)
        proof,issue = verify_contact_seam(target,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['guarded_empty_area'],3)
        target.put((3,2,2),'stone')
        _,issue = verify_contact_seam(target,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_VOID_FILLED')
        self.assertEqual((issue['contact_area'],issue['intruded_area'],issue['longest_intrusion']),(1,1,1))
        self.assertEqual(issue['block_defects']['blocks'],[
            dict(position=[3,2,2],state='minecraft:stone',faces=[dict(kind='filled_void',face='down',area=1)])])
        target.put((3,2,2),'torch')
        _,issue = verify_contact_seam(target,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_VOID_UNVERIFIED')
        self.assertEqual(issue['empty_unverified_area'],1)
        self.assertEqual(issue['block_defects']['positions_by_kind'],{'void_unverified':1})

    def test_contact_defect_preview_keeps_totals_when_more_than_128_blocks_are_affected(self):
        model = Volume((132,4,3))
        model.box((1,1,1),(130,1,1),'stone')
        effect = compile_contact_seam(dict(
            strips=[dict(lo=[1,2,1],hi=[131,2,2],face='up',along='x')],
            max_missing_area=0,max_gap=0),model.size)
        _,issue = verify_contact_seam(model,effect)
        census = issue['block_defects']
        self.assertFalse(census['complete'])
        self.assertEqual(census['position_count'],130)
        self.assertEqual(census['positions_by_kind'],{'missing_contact':130})
        self.assertEqual(len(census['blocks']),128)
        self.assertEqual(census['blocks'][-1]['position'],[128,2,1])
        self.assertEqual(len(issue['examples']),16)
        self.assertEqual(len({tuple(row['positions'][1]) for row in issue['examples']}),16)

    def test_reference_seam_template_retains_a_hole_after_translation(self):
        model = Volume((8,6,8))
        model.box((1,1,1),(4,1,4),'spruce_slab[type=top]')
        model.box((1,2,1),(4,2,4),'stone_bricks')
        model.put((2,2,2),'air')
        regions = [dict(lo=[1,2,1],hi=[5,2,5],along='x',face='up')]
        result = derive_seam_template(model,regions,resolution=2,translation=[1,0,1])
        self.assertEqual(result['status'],'template_ready')
        self.assertEqual(result['measurements']['contact_area'],15)
        self.assertEqual(result['measurements']['noncontact_area'],1)
        target = Volume(model.size)
        target.box((2,1,2),(5,1,5),'spruce_slab[type=top]')
        target.box((2,2,2),(5,2,5),'stone_bricks')
        target.put((3,2,3),'air')
        effect = compile_contact_seam(result['contact_seam'],target.size)
        self.assertEqual(verify_contact_seam(target,effect)[0]['contact_area'],15)
        target.put((4,2,3),'air')
        self.assertEqual(verify_contact_seam(target,effect)[1]['missing_area'],1)
        model.put((2,2,2),'torch')
        unknown = derive_seam_template(model,regions,resolution=2)
        self.assertEqual(unknown['status'],'reference_unverified')
        self.assertEqual(unknown['measurements']['unverified_area'],1)
        self.assertNotIn('contact_seam',unknown)

    def test_sixteenth_seam_resolves_thin_panes_and_refuses_off_grid_contacts(self):
        model = Volume((6,6,6))
        pane = 'glass_pane[east=true,north=false,south=false,west=true,waterlogged=false]'
        model.put((2,3,3),pane)
        model.put((2,2,3),'stone_brick_stairs[facing=east]')
        spec = dict(strips=[dict(lo=[2,3,3.4375],hi=[3,3,3.5625],face='up',along='x')],
                    resolution=16,max_missing_area=0,max_gap=0)
        with self.assertRaisesRegex(ValueError,'selected grid'):
            compile_contact_seam(dict(spec,resolution=2),model.size)
        effect = compile_contact_seam(spec,model.size)
        _, issue = verify_contact_seam(model,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_GAP')
        self.assertEqual(issue['expected_area'],.125)
        self.assertEqual(issue['missing_area'],.0625)
        self.assertEqual(issue['longest_gap'],.5)
        rules = [{'from':'stone_brick_stairs[facing=east]','to':['stone_bricks']}]
        domains,_,_,_ = contact_repair_domains(model,effect,rules,writable=lambda p:True)
        repaired, = contact_repair_combinations(domains,1)
        self.assertEqual(verify_contact_seam(model,effect,edits=repaired)[0]['contact_area'],.125)
        model.put((2,3,3),'chain[axis=y]')
        _, issue = verify_contact_seam(model,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_UNVERIFIED')
        self.assertEqual(issue['unverified_area'],.125)

    def test_contact_seam_compares_equal_areas_and_merges_adjacent_strips(self):
        model = Volume((8,6,6))
        model.box((1,1,3),(5,1,3),'spruce_slab[type=top]')
        model.box((1,2,3),(5,2,3),'stone_bricks')
        spec = dict(strips=[dict(lo=[1,2,3],hi=[3,2,3.5],along='x',face='up'),
                            dict(lo=[3,2,3],hi=[6,2,3.5],along='x',face='up')],
                    max_missing_area=1,max_gap=1)
        effect = compile_contact_seam(spec,model.size)
        for x in (2,3):
            model.put((x,2,3),'stone_brick_slab[type=top]')
        _, issue = verify_contact_seam(model,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_GAP')
        self.assertEqual(issue['missing_area'],1)
        self.assertEqual(issue['gaps'],[dict(along='x',start=[2,2,3.25],end=[4,2,3.25],length=2)])
        model.put((3,2,3),'stone_bricks')
        model.put((4,2,3),'stone_brick_slab[type=top]')
        proof, issue = verify_contact_seam(model,effect)
        self.assertIsNone(issue)
        self.assertEqual((proof['missing_area'],proof['longest_gap'],proof['gap_count']),(1,1,2))
        self.assertEqual(proof['missing_by_side'],{'second_missing':4})

    def test_contact_seam_tracks_signed_vertical_faces_and_unknowns(self):
        model = Volume((6,6,6))
        model.put((2,2,3),'stone_brick_slab[type=bottom]')
        model.put((3,2,3),'stone_bricks')
        spec = dict(strips=[dict(lo=[3,2.5,3],hi=[3,3,4],along='z',face='west')],
                    max_missing_area=.5,max_gap=1)
        effect = compile_contact_seam(spec,model.size)
        proof, _ = verify_contact_seam(model,effect)
        self.assertEqual(proof['contact_area'],0)
        self.assertEqual(proof['missing_by_side'],{'second_missing':2})
        model.put((2,2,3),'torch')
        _, issue = verify_contact_seam(model,effect)
        self.assertEqual(issue['code'],'CONTACT_SEAM_UNVERIFIED')
        self.assertEqual(issue['unverified_area'],.5)
        self.assertEqual(issue['missing_area'],0)

    def test_contact_seam_repair_combines_both_sides_without_losing_lower_contact(self):
        model = Volume((6,6,6))
        model.box((2,2,3),(3,2,3),'stone_brick_slab[type=bottom]')
        effect = compile_contact_seam(dict(strips=[dict(lo=[3,2,3],hi=[3,3,4],along='y',face='east')],
                                           max_missing_area=0,max_gap=0),model.size)
        replacements = [{'from':'stone_brick_slab','to':['stone_brick_slab[type=top]','stone_bricks']}]
        domains,required,issue,_ = contact_repair_domains(model,effect,replacements,writable=lambda p:True)
        self.assertIsNone(issue)
        self.assertFalse(required)
        self.assertEqual(domains,{(2,2,3):('minecraft:stone_bricks',),(3,2,3):('minecraft:stone_bricks',)})
        candidates = list(contact_repair_combinations(domains,2))
        self.assertEqual([len(row) for row in candidates],[2,1,1])
        self.assertEqual(verify_contact_seam(model,effect,edits=candidates[0])[0]['missing_area'],0)
        self.assertTrue(all(verify_contact_seam(model,effect,edits=row)[1]['missing_area']==.5
                            for row in candidates[1:]))
        self.assertEqual(model.get((2,2,3)),'minecraft:stone_brick_slab[type=bottom]')
        locked,_,_,sites = contact_repair_domains(model,effect,replacements,writable=lambda p:p==(2,2,3))
        self.assertEqual(set(locked),{(2,2,3)})
        denied = next(row for row in sites if 'code' in row)
        self.assertEqual((denied['code'],denied['position']),('SEAM_REPAIR_OUTSIDE_WRITE',[3,2,3]))

    def test_joint_seam_replacement_preserves_the_void_of_an_already_closed_check(self):
        model = Volume((6,6,6))
        pos = (3,2,3)
        model.put(pos,'stone_brick_slab[type=top]')
        model.put((3,1,3),'stone_bricks')
        model.put((2,2,3),'stone_bricks')
        fixed = dict(max_missing_area=0,max_gap=0)
        underneath = compile_contact_seam(dict(fixed,strips=[
            dict(lo=[3.5,2,3],hi=[4,2,4],face='up',along='z')]),model.size)
        alongside = compile_contact_seam(dict(fixed,resolution=16,strips=[
            dict(lo=[3,2.5,3],hi=[3,3,4],face='east',along='z')],empty_strips=[
            dict(lo=[3,2,3],hi=[3,2.5,4],face='east',along='z',side='second')]),model.size)
        good = 'stone_brick_stairs[facing=east,half=top]'
        rules = [{'from':'stone_brick_slab[type=top]','to':['stone_bricks',good]}]
        single = contact_repair_domains(model,underneath,rules,writable=lambda p:True)
        self.assertEqual(len(single.choices[pos]),2)
        self.assertIsNotNone(verify_contact_seam(model,alongside)[0])
        joint = joint_contact_repair_domains(model,dict(underneath=underneath,alongside=alongside),
                                             rules,writable=lambda p:True)
        self.assertIsNone(joint.issue)
        value, = joint.choices[pos]
        self.assertEqual(value,'minecraft:'+good)
        rejection, = joint.sites[0]['rejected_states']
        self.assertEqual((rejection['check'],rejection['code']),('alongside','SEAM_REPLACEMENT_FILLS_VOID'))
        self.assertEqual(rejection['filled_void'],[dict(face='west',area=.5)])
        self.assertTrue(all(verify_contact_seam(model,effect,edits={pos:value})[1] is None
                            for effect in (underneath,alongside)))

    def test_contact_repair_bounds_preserve_legal_combinations_with_gaps_on_both_sides(self):
        model = Volume((6,6,7))
        model.box((2,2,1),(3,2,4),'stone_bricks')
        deficient = {(2,2,1),(2,2,2),(3,2,2),(2,2,4),(3,2,4)}
        for pos in deficient:
            model.put(pos,'stone_brick_slab[type=bottom]')
        spec = dict(strips=[dict(lo=[3,2,1],hi=[3,3,3],face='east',along='z'),
                            dict(lo=[3,2,4],hi=[3,3,5],face='east',along='z')])
        rules = [{'from':'stone_brick_slab[type=bottom]',
                  'to':['stone_bricks','stone_brick_stairs[facing=north]','stone_brick_stairs[facing=south]']}]

        def legal(effect,edits):
            return {tuple(sorted(patch.items())) for patch in edits
                    if verify_contact_seam(model,effect,edits=patch)[1] is None}

        for area,gap,locked in ((0,0,None),(3,0,None),(1,1,None),(1,1,(3,2,2)),
                                (.25,.5,(3,2,2)),(1.5,1.5,None)):
            with self.subTest(area=area,gap=gap,locked=locked):
                effect = compile_contact_seam(dict(spec,max_missing_area=area,max_gap=gap),model.size)
                domains,required,_,_ = contact_repair_domains(model,effect,rules,writable=lambda p:p!=locked)
                plan = contact_repair_bounds(model,effect,domains,required)
                exhaustive = legal(effect,contact_repair_combinations(domains,5))
                pruned = () if plan.issue else contact_repair_combinations(plan.domains,5,
                            required=plan.required,minimum_writes=plan.minimum_writes)
                self.assertEqual(legal(effect,pruned),exhaustive)
                if gap==0:
                    self.assertEqual((len(plan.required),plan.minimum_writes,plan.proof['filtered_states']),(5,5,10))
                    self.assertEqual(len(exhaustive),1)
                if area==.25:
                    self.assertEqual(plan.issue,'CONTACT_SEAM_GAP')
                    self.assertEqual(plan.proof['missing_area_floor'],.5)

    def test_contact_seam_repair_requires_all_intruding_sides_and_preserves_contact(self):
        model = Volume((8,6,6))
        keeper,removable,gap = (2,2,3),(3,2,3),(4,1,3)
        for pos in (keeper,removable,(2,1,3),(3,1,3),(4,2,3)):
            model.put(pos,'stone')
        spec = dict(strips=[dict(lo=[2,2,3],hi=[3,2,3.5],face='down',along='x'),
                            dict(lo=[4,2,3],hi=[5,2,4],face='down',along='x')],
                    empty_strips=[dict(lo=[3,2.5,3],hi=[3,3,4],face='west',along='z',side='both')],
                    max_missing_area=0,max_gap=0)
        effect = compile_contact_seam(spec,model.size)
        rules = [{'from':'stone','to':['air','stone_slab[type=bottom]']},
                 {'from':'air','to':['stone']}]
        domains,required,issue,sites = contact_repair_domains(model,effect,rules,writable=lambda p:True)
        self.assertIsNone(issue)
        self.assertEqual(required,(keeper,removable))
        self.assertEqual(domains[keeper],('minecraft:stone_slab[type=bottom]',))
        self.assertEqual(domains[removable],('minecraft:air','minecraft:stone_slab[type=bottom]'))
        keeper_site = next(row for row in sites if row['position']==list(keeper))
        self.assertEqual(keeper_site['rejected_states'][0]['code'],'SEAM_REPLACEMENT_LOSES_CONTACT')
        self.assertEqual(keeper_site['rejected_states'][0]['lost_contact'],[dict(face='down',area=.5)])
        self.assertFalse(list(contact_repair_combinations(domains,1,required=required)))
        edits = list(contact_repair_combinations(domains,3,required=required))
        self.assertEqual(len(edits),4)
        self.assertTrue(all(set(required)<=row.keys() for row in edits))
        first = edits[0]
        self.assertEqual(first[gap],'minecraft:stone')
        before = verify_contact_seam(model,effect)[1]
        self.assertEqual((before['missing_area'],before['intruded_area']),(1,.5))
        self.assertEqual(verify_contact_seam(model,effect,edits=first)[0]['intruded_area'],0)
        model.box((0,0,0),(7,0,5),'stone')
        self.model = model
        self.persist(walls=[removable])
        working = WorkingModel.open(self.root,self.source,source_sha256=self.binding['source_sha256'])
        scope = dict(lo=[0,0,0],hi=[7,5,5])
        package = dict(id='wall',read_boxes=[scope],write_boxes=[scope],
                       detail_checks=[dict(id='lining',contact_seam=spec)])
        candidate = validate_detail_edits(working,package,'lining',first)
        removal = next(row for row in candidate['patches'] if row['pos']==list(removable))
        self.assertEqual((removal['before'],removal['after']),
                         (['minecraft:stone',True],['minecraft:air',False]))
        _,_,issue,sites = contact_repair_domains(model,effect,rules,writable=lambda p:p!=removable,
                                                scope_issue=lambda p:'SEAM_REPAIR_PROTECTED_POSITION')
        self.assertEqual(issue,'CONTACT_SEAM_VOID_FILLED')
        denied = next(row for row in sites if 'code' in row)
        self.assertEqual((denied['code'],denied['position']),('SEAM_REPAIR_PROTECTED_POSITION',list(removable)))
        model.put(removable,'torch')
        _,_,issue,_ = contact_repair_domains(model,effect,rules,writable=lambda p:True)
        self.assertEqual(issue,'CONTACT_SEAM_VOID_UNVERIFIED')

    def test_reference_repair_matches_translated_positions_instead_of_global_states(self):
        for x,half in ((2,'bottom'),(3,'top')):
            self.model.put((x,2,2),'stone')
            self.model.put((x,2,3),f'stone_slab[type={half}]')
        self.persist()
        target = Volume(self.model.size)
        target.box((3,2,2),(5,2,3),'stone')
        spec = dict(strips=[dict(lo=[3,2,3],hi=[4,2.5,3],along='x',face='south'),
                            dict(lo=[4,2.5,3],hi=[5,3,3],along='x',face='south')],
                    empty_strips=[dict(lo=[3,2.5,3],hi=[4,3,3],along='x',face='south',side='second'),
                                  dict(lo=[4,2,3],hi=[5,2.5,3],along='x',face='south',side='second')],
                    max_missing_area=0,max_gap=0)
        effect = compile_contact_seam(spec,target.size)
        binding = dict(self.binding,translation=[1,0,0])
        _,states,evidence = open_repair_reference(self.root,binding,effect)
        self.assertEqual((evidence['read_positions'],evidence['contact_area'],evidence['guarded_empty_area']),(4,1,1))
        domains,required,issue,_ = contact_repair_domains(target,effect,writable=lambda p:True,reference_states=states)
        self.assertIsNone(issue)
        edits, = contact_repair_combinations(domains,2,required=required)
        self.assertEqual(edits,{(3,2,3):'minecraft:stone_slab[type=bottom]',(4,2,3):'minecraft:stone_slab[type=top]'})
        self.assertIsNone(verify_contact_seam(target,effect,edits=edits)[1])
        with self.assertRaisesRegex(ValueError,'signed contact and empty faces'):
            open_repair_reference(self.root,self.binding,effect)
        with self.assertRaisesRegex(ValueError,'outside its reference model'):
            open_repair_reference(self.root,dict(binding,translation=[100,0,0]),effect)
        with self.assertRaises(ModelConflict) as stale:
            open_repair_reference(self.root,dict(binding,source_sha256='0'*64),effect)
        self.assertEqual(stale.exception.code,'STALE_SOURCE')

    def test_mirrored_yaw_transfers_signed_sixteenth_faces_and_pane_connections(self):
        self.model = Volume((8,6,6))
        pane = 'glass_pane[east=true,north=false,south=false,west=false,waterlogged=false]'
        self.model.put((2,2,3),pane)
        self.model.put((3,2,3),'stone')
        self.model.put((2,1,2),'oak_slab')
        self.persist()
        coarse = [dict(lo=[3,2,3.25],hi=[3,3,3.6875],face='east',along='z')]
        orientation = dict(quarter_turns=1,mirror='x',translation=[1,0,-1])
        template = derive_seam_template(self.model,coarse,preserve_voids=True,**orientation)
        claim = template['contact_seam']
        self.assertEqual(claim['strips'],[dict(lo=[3.4375,2,4],hi=[3.5625,3,4],face='north',along='x')])
        self.assertEqual({row['side'] for row in claim['empty_strips']},{'first'})
        self.assertEqual(sorted((row['lo'][0],row['hi'][0]) for row in claim['empty_strips']),
                         [(3.3125,3.4375),(3.5625,3.75)])
        target = Volume((6,6,8))
        target.put((3,2,4),'glass')
        target.put((3,2,3),'stone')
        effect = compile_contact_seam(claim,target.size)
        _,states,proof = open_repair_reference(self.root,dict(self.binding,**orientation),effect)
        self.assertEqual(proof['guarded_empty_area'],.3125)
        match = dict(self.binding,quarter_turns=1,mirror='x',
                     match=dict(source_box=dict(lo=[2,2,3],hi=[3,2,3])))
        _,matched_states,receipt = open_repair_reference(self.root,match,effect)
        self.assertEqual(matched_states,states)
        self.assertEqual(receipt['translation'],[1,0,-1])
        options = [dict(quarter_turns=n) for n in range(4)]+[dict(quarter_turns=1,mirror='x')]
        plain = dict(self.binding,match=dict(source_box=dict(lo=[2,2,3],hi=[3,2,3]),orientations=options))
        with self.assertRaises(SeamReferenceError) as ambiguous:
            open_repair_reference(self.root,plain,effect)
        self.assertEqual(ambiguous.exception.code,'SEAM_REFERENCE_AMBIGUOUS')
        self.assertEqual({(row['quarter_turns'],row['mirror']) for row in ambiguous.exception.details['matches']},
                         {(3,None),(1,'x')})
        area = dict(lo=[2,1,2],hi=[3,2,3])
        anchored = dict(self.binding,match=dict(source_box=area,orientations=options,anchors=[[4,1,4]]))
        _,rotated,alignment = open_repair_reference(self.root,anchored,effect,
                                                     anchor_state=lambda p:'minecraft:oak_slab')
        self.assertEqual(rotated,states)
        self.assertEqual((alignment['quarter_turns'],alignment['mirror'],alignment['translation']),(1,'x',[1,0,-1]))
        self.assertEqual(sum(row['offsets_tested'] for row in alignment['match']['orientations']),
                         alignment['match']['offsets_tested'])
        duplicate = dict(plain,match=dict(plain['match'],orientations=[options[-1],dict(quarter_turns=3,mirror='z')]))
        with self.assertRaisesRegex(ValueError,'geometrically distinct'):
            open_repair_reference(self.root,duplicate,effect)
        domains,positions,issue,_ = contact_repair_domains(target,effect,writable=lambda p:True,reference_states=states)
        self.assertIsNone(issue)
        edits, = contact_repair_combinations(domains,1,required=positions)
        name,properties = effective(edits[(3,2,4)])
        self.assertEqual(name,'minecraft:glass_pane')
        self.assertEqual([p for p in ('east','north','south','west') if properties[p]=='true'],['north'])
        self.assertIsNone(verify_contact_seam(target,effect,edits=edits)[1])
        with self.assertRaisesRegex(ValueError,'optional x or z mirror'):
            open_repair_reference(self.root,dict(self.binding,quarter_turns=True),effect)

    def test_seam_orientation_search_applies_one_budget_to_all_candidates(self):
        self.model = Volume((47,4,47))
        self.persist()
        seam = compile_contact_seam(dict(strips=[dict(lo=[3,2,3],hi=[4,2,4],face='up',along='x')],
                                        max_missing_area=0,max_gap=0),self.model.size)
        request = dict(self.binding,match=dict(source_box=dict(lo=[0,1,0],hi=[46,2,46]),
                                               orientations=[dict(quarter_turns=n) for n in (0,1)]))
        with self.assertRaises(SeamReferenceError) as rejected:
            open_repair_reference(self.root,request,seam)
        info = rejected.exception.details
        self.assertEqual(rejected.exception.code,'SEAM_REFERENCE_RANGE_TOO_LARGE')
        self.assertEqual(info['offsets'],2*47**2)
        self.assertTrue(all(row['offsets']<info['offset_budget'] for row in info['orientations']))

    def test_reference_region_reports_ambiguous_and_unverified_offsets(self):
        self.model = Volume((9,7,8))
        for x in (2,5):
            self.model.put((x,2,3),
                           'glass_pane[east=true,north=false,south=false,west=false,waterlogged=false]')
            self.model.put((x+1,2,3),'stone')
        self.model.put((5,1,3),'oak_slab')
        self.persist()
        coarse = [dict(lo=[3,2,3],hi=[3,3,4],face='east',along='z')]
        template = derive_seam_template(self.model,coarse,preserve_voids=True)
        effect = compile_contact_seam(template['contact_seam'],self.model.size)
        area = dict(lo=[2,1,3],hi=[6,2,3])
        request = dict(self.binding,match=dict(source_box=area))
        with self.assertRaises(SeamReferenceError) as ambiguous:
            open_repair_reference(self.root,request,effect)
        self.assertEqual(ambiguous.exception.code,'SEAM_REFERENCE_AMBIGUOUS')
        self.assertEqual({tuple(row['translation']) for row in ambiguous.exception.details['matches']},
                         {(-3,0,0),(0,0,0)})
        anchored = dict(request,match=dict(source_box=area,anchors=[[2,1,3]]))
        _,_,record = open_repair_reference(self.root,anchored,effect,anchor_state=lambda p:'minecraft:oak_slab')
        self.assertEqual(record['translation'],[-3,0,0])
        self.assertEqual(record['match']['anchor_rejected'],3)
        self.model.put((5,2,3),'torch')
        self.persist()
        with self.assertRaises(SeamReferenceError) as uncertain:
            open_repair_reference(self.root,dict(self.binding,match=request['match']),effect)
        self.assertEqual(uncertain.exception.code,'SEAM_REFERENCE_UNVERIFIED')
        self.assertEqual(uncertain.exception.details['matching_offsets'],1)
        self.assertGreater(uncertain.exception.details['unresolved_offsets'],0)

    def test_joint_reference_alignment_uses_all_checks_to_eliminate_uncertain_offsets(self):
        self.model = Volume((12,6,8))
        for x,z in ((1,2),(4,2),(8,2),(4,4),(9,4)):
            self.model.box((x,1,z),(x,2,z),'stone')
        self.model.put((7,1,2),'stone')
        self.model.put((7,2,2),'torch')
        self.persist()
        effects = {key:compile_contact_seam(dict(
            strips=[dict(lo=[4,2,z],hi=[5,2,z+1],face='up',along='x')],
            max_missing_area=0,max_gap=0),self.model.size)
            for key,z in (('lower',2),('upper',4))}
        area = dict(lo=[1,1,2],hi=[10,2,4])
        binding = dict(self.binding,match=dict(source_box=area))
        for effect in effects.values():
            with self.assertRaises(SeamReferenceError) as alone:
                open_repair_reference(self.root,binding,effect)
            self.assertEqual(alone.exception.code,'SEAM_REFERENCE_AMBIGUOUS')
        _,values,records,match = open_repair_references(self.root,binding,effects)
        self.assertEqual({tuple(row['translation']) for row in records.values()},{(0,0,0)})
        self.assertEqual((len(values),match['offsets_tested'],match['matching_offsets'],match['unresolved_offsets']),
                         (4,10,1,0))
        self.assertEqual({name:(row['matching'],row['unresolved']) for name,row in match['checks'].items()},
                         {'lower':(3,1),'upper':(2,0)})
        self.model.box((7,1,4),(7,2,4),'stone')
        self.persist()
        with self.assertRaises(SeamReferenceError) as blocked:
            open_repair_references(self.root,dict(self.binding,match=binding['match']),effects)
        self.assertEqual(blocked.exception.code,'SEAM_REFERENCE_UNVERIFIED')
        self.assertEqual((blocked.exception.details['matching_offsets'],blocked.exception.details['unresolved_offsets']),(1,1))

    def test_pareto_keeps_area_and_edit_tradeoffs_under_preview_budget(self):
        self.model = Volume((9,7,8))
        self.model.box((0,0,0),(8,0,7),'stone')
        self.persist()
        working = WorkingModel.open(self.root,self.source,source_sha256=self.binding['source_sha256'])
        surface = compile_work_surface(dict(xz=[[3,4],[7,5]],y=1.5,clear_height=.5,min_size=[1,1]),
                                       self.model.size)
        def slab(x):
            return ((x,1,4),'spruce_slab')
        variants = [
            self.variant('short',[slab(x) for x in (3,4)]),
            self.variant('medium',[slab(x) for x in (3,4,5)]),
            self.variant('long',[slab(x) for x in (3,4,5,6)]),
            self.variant('extra',[slab(x) for x in (3,4,7)]),
        ]
        request = dict(nodes=[dict(id='desk',box=[[3,1,4],[7,1,4]],variants=variants)],
                       hosts=dict(floor=[[3,0,4],[7,0,4]]),
                       contacts=[dict(part='desk',target='floor',face='down')],
                       selection='pareto',objectives=[dict(metric='changed_blocks'),
                                                       dict(metric='work_surface_area',check='usable')])
        checks = [('usable','work_surface',surface,[])]
        result = search_bound_details(working,request,limits=dict(candidates=2),layout_checks=checks,package_id='desk')
        self.assertEqual([c['choices']['desk'] for c in result['candidates']],['short','long'])
        report = result['selection']
        self.assertEqual(report['examined_legal_candidates'],4)
        self.assertEqual(report['non_dominated_candidates'],3)
        self.assertTrue(report['pool_complete'])
        self.assertFalse(report['preview_complete'])
        entries = {tuple(row['values']):row for row in report['entries']}
        self.assertEqual(entries[3,2]['dominated_by'],entries[2,2]['candidate_sha256'])
        self.assertFalse(entries[3,3]['previewed'])
        bounded = search_bound_details(working,request,limits=dict(candidates=2,states=1),
                                       layout_checks=checks,package_id='desk')
        self.assertFalse(bounded['selection']['pool_complete'])
        with self.assertRaisesRegex(ValueError,'evaluated work_surface'):
            search_bound_details(working,request)
        for x in (3,4):
            self.model.put((x,1,4),'spruce_slab')
        self.persist()
        working = WorkingModel.open(self.root,self.source,source_sha256=self.binding['source_sha256'])
        narrow = search_bound_details(working,dict(request,mode='repair'),limits=dict(candidates=1),
                                      layout_checks=checks,package_id='desk')
        self.assertEqual(narrow['candidates'][0]['patches'],[])
        self.assertEqual(narrow['status'],'candidates_ready')
        self.assertFalse(narrow['selection']['preview_complete'])

    def test_focus_visibility_distinguishes_frame_occlusion_and_the_authored_face(self):
        model = Volume((10,7,8))
        model.box((0,0,0),(9,0,7),'stone')
        model.put((4,2,4),'bookshelf')
        view = dict(id='entry',feet=[7.5,1,4.5],look_at=[4.5,2.5,4.5],fov=70)
        target = dict(id='books',position=[4,2,4],face='east',min_percent=75,state='bookshelf')
        effect = compile_focus_visibility(dict(views=[view],targets=[target]),model.size)
        proof, issue = verify_focus_visibility(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['measurements'][0]['visible_percent'],100)
        model.put((6,2,4),'stone')
        _, issue = verify_focus_visibility(model,effect)
        self.assertEqual(issue['failures'][0]['blockers'],[dict(position=[6,2,4],samples=16)])
        model.put((6,2,4),'air')
        wrong_face = compile_focus_visibility(dict(views=[view],targets=[dict(target,face='west')]),model.size)
        self.assertEqual(verify_focus_visibility(model,wrong_face)[1]['failures'][0]['reasons'],{'other_face':16})
        wrong_frame = compile_focus_visibility(dict(views=[dict(view,look_at=[9,2.5,4.5])],targets=[target]),model.size)
        self.assertEqual(verify_focus_visibility(model,wrong_frame)[1]['failures'][0]['reasons'],{'outside_frame':16})

    def test_display_wall_preserves_the_backing_and_exact_recesses(self):
        self.model.box((1,1,7),(6,4,7),'stone_bricks')
        self.persist()
        spec = dict(start=[1,1,6],end=[6,1,6],face='north',height=4,bays=['display','books'])
        request = dict(**self.binding,nodes=[dict(id='display',box=[[1,1,6],[6,4,6]],
                          variants=[dict(id='open',display_wall=spec)])],
                       hosts=dict(wall=[[1,1,7],[6,4,7]]),contacts=[dict(part='display',target='wall',face='south')])
        result = search_details(self.root,request)
        found, = result['candidates']
        proof, = found['display_wall_checks']
        self.assertEqual(proof['sections'],[dict(role='display',first=1,last=2),dict(role='books',first=3,last=4)])
        self.assertEqual(proof['exposed_half_cells'],24)
        candidate = Volume(self.model.size)
        candidate.blocks = dict(self.model.blocks)
        for patch in found['patches']:
            candidate.put(patch['pos'],patch['after'][0])
        self.assertEqual(effective(candidate.get((2,1,6)))[1]['facing'],'north')
        effect = compile_display_wall(spec)
        candidate.put((2,3,6),'stone')
        _, issue = verify_display_wall(self.model,candidate,effect)
        self.assertEqual(issue['code'],'DISPLAY_RECESS_BLOCKED')
        self.model.put((2,3,7),'glass')
        self.persist()
        rejected = search_details(self.root,dict(request,**self.binding))
        self.assertFalse(rejected['candidates'])
        self.assertEqual(rejected['issues'][0]['code'],'DISPLAY_BACKING_REQUIRED')

    def test_operation_route_rejects_a_detour_even_with_reachable_stops(self):
        model = Volume((8,5,6))
        model.box((0,0,0),(7,0,5),'stone')
        spec = dict(room=[[0,0,1],[7,3,3]],stops=dict(near=[1.5,1,2.5],far=[6.5,1,2.5]),
                    order=['near','far','near'],max_length=10)
        effect = compile_operation_route(spec,model.size)
        proof, issue = verify_operation_route(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['length'],10)
        self.assertEqual(proof['legs'][1]['path'][-1],spec['stops']['near'])
        model.put((4,1,2),'barrel')
        _, issue = verify_operation_route(model,effect)
        self.assertEqual(issue['code'],'OPERATION_ROUTE_TOO_LONG')
        self.assertEqual(issue['length'],14)
        self.assertEqual([leg['length'] for leg in issue['legs']],[7,7])
        model.box((4,1,1),(4,1,3),'barrel')
        _, issue = verify_operation_route(model,effect)
        self.assertEqual(issue['code'],'OPERATION_ROUTE_BLOCKED')

    def test_operation_route_measures_thin_fixture_bottleneck_at_the_same_length(self):
        model = Volume((8,6,9))
        model.box((0,0,0),(7,0,8),'stone')
        for x in (2,4):
            model.box((x,1,1),(x,2,7),'stone')
        spec = dict(room=[[1,0,1],[6,4,7]],stops=dict(start=[3.5,1,1.5],finish=[3.5,1,6.5]),
                    order=['start','finish'],max_length=5)
        effect = compile_operation_route(spec,model.size)
        plain,issue = verify_operation_route(model,effect)
        self.assertIsNone(issue)
        self.assertEqual((plain['length'],plain['minimum_width'],plain['clearance_margin']),(5,1,.4))
        model.put((3,1,4),'oak_trapdoor[facing=east,half=bottom,open=true,powered=false,waterlogged=false]')
        measured,issue = verify_operation_route(model,effect)
        self.assertIsNone(issue)
        self.assertEqual((measured['length'],measured['minimum_width'],measured['clearance_margin']),(5,.625,.025))
        self.assertEqual(measured['legs'][0]['path'],plain['legs'][0]['path'])
        blocker = measured['bottleneck']['blocker']
        self.assertEqual((blocker['kind'],blocker['position']),('fixture',[3,1,4]))
        self.assertEqual(blocker['box'],[3,1,4,3.1875,2,5])
        self.assertIn(.625,measured['legs'][0]['segment_widths'])
        _,issue = verify_operation_route(model,compile_operation_route(dict(spec,clearance_width=.75),model.size))
        self.assertEqual(issue['code'],'OPERATION_ROUTE_BLOCKED')

    def test_operation_route_selects_a_wider_equally_short_route_and_limits_turns(self):
        model = Volume((9,5,9))
        model.box((0,0,0),(8,0,8),'stone')
        model.put((4,1,2),'oak_trapdoor[facing=south,half=bottom,open=true,powered=false,waterlogged=false]')
        spec = dict(room=[[1,0,1],[7,3,7]],stops=dict(start=[2.5,1,2.5],end=[5.5,1,4.5]),
                    order=['start','end'],max_length=5)
        ordinary,issue = verify_operation_route(model,compile_operation_route(spec,model.size))
        self.assertIsNone(issue)
        selected = compile_operation_route(dict(spec,path_selection='shortest_widest'),model.size)
        plan,issue = verify_operation_route(model,selected)
        self.assertIsNone(issue)
        self.assertEqual((ordinary['length'],ordinary['minimum_width']),(5,.625))
        self.assertEqual((plan['length'],plan['minimum_width'],plan['turns']),(5,2,1))
        self.assertNotEqual(ordinary['legs'][0]['path'],plan['legs'][0]['path'])
        self.assertEqual(verify_operation_route(model,selected)[0],plan)
        model.put((7,2,7),'torch')
        _,issue = verify_operation_route(model,selected)
        self.assertEqual(issue['code'],'OPERATION_ROUTE_UNVERIFIED')

    def test_worktop_trim_measures_and_orients_thin_panels_without_writing_source(self):
        model = Volume((7,6,7))
        model.put((3,2,2),'polished_andesite_stairs[facing=east]')
        model.put((3,2,3),'polished_andesite_slab')
        model.put((4,2,3),'oak_planks')
        effect = compile_work_surface(dict(xz=[[3,2],[4,4]],y=2.5,clear_height=.5,min_size=[.5,1]),model.size)
        spec = dict(slab='polished_andesite_slab',stair='polished_andesite_stairs',panel='dark_oak_trapdoor',
                    faces=['east','west'],lengths=[1,2],level=[[3,2,2]])
        before = dict(model.blocks)
        candidates, issues = worktop_trim_options(model,effect,spec,writable=lambda p:True,readable=model.in_bounds)
        panel = next(row for row in candidates if row['form']=='panel' and row['face']=='east')
        self.assertEqual(panel['length'],1)
        self.assertEqual(panel['width'],3/16)
        self.assertEqual(panel['relief_volume'],3/32)
        self.assertEqual(effective(panel['edits'][4,2,2])[1]['facing'],'east')
        self.assertEqual(panel['edits'][3,2,2],'minecraft:polished_andesite_slab')
        stair = next(row for row in candidates if row['form']=='stair' and row['face']=='east' and row['length']==2)
        self.assertEqual(stair['relief_volume'],.5)
        self.assertTrue(any(row['code']=='WORKTOP_TRIM_OCCUPIED' and row['length']==2 for row in issues))
        self.assertEqual(model.blocks,before)

    def test_worktop_needs_a_continuous_full_depth_rectangle(self):
        model = Volume((8,6,8))
        model.box((2,2,4),(4,2,4),'stone_brick_slab')
        effect = compile_work_surface(dict(xz=[[2,4],[5,5]],y=2.5,clear_height=.5,min_size=[2,1]),model.size)
        before, issue = verify_work_surface(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(before['size'],[3,1])
        model.put((2,2,4),'stone_brick_stairs[facing=south]')
        proof, issue = verify_work_surface(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['xz'],[[3,4],[5,5]])
        self.assertEqual(proof['usable_half_cells'],10)
        model.put((4,2,4),'stone_brick_stairs[facing=south]')
        _, issue = verify_work_surface(model,effect)
        self.assertEqual(issue['code'],'WORK_SURFACE_TOO_SMALL')
        self.assertEqual(issue['usable_half_cells'],8)
        self.assertEqual(issue['available_size'],[3,.5])

    def test_stepped_worktop_selects_two_rectangles_with_a_real_shared_edge(self):
        model = Volume((9,6,8))
        model.box((2,2,3),(4,2,5),'spruce_slab')
        model.box((6,1,3),(6,1,5),'stone')
        base = dict(xz=[[2,3],[6,6]],y=2.5,clear_height=.5,min_size=[1,1])
        tier = dict(xz=[[6,3],[7,6]],y=2,clear_height=.5,min_size=[1,1])
        spec = dict(base,step=dict(face='east',min_edge=1,surface=tier))
        effect = compile_work_surface(spec,model.size)
        self.assertIsNotNone(verify_work_surface(model,compile_work_surface(base,model.size))[0])
        self.assertIsNotNone(verify_work_surface(model,compile_work_surface(tier,model.size))[0])
        _,issue = verify_work_surface(model,effect)
        self.assertEqual((issue['code'],issue['longest_usable_edge']),('WORK_SURFACE_STEP_DISCONNECTED',0))
        model.put((5,2,5),'spruce_slab')
        proof,issue = verify_work_surface(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['xz'],[[2,5],[6,6]])
        self.assertEqual(proof['size'],[4,1])
        self.assertEqual(proof['step']['edge_span'],[5,6])
        self.assertEqual((proof['step']['height_delta'],proof['step']['shared_edge']),(-.5,1))
        with self.assertRaisesRegex(ValueError,'adjacent footprints'):
            compile_work_surface(dict(base,step=dict(spec['step'],face='west')),model.size)

    def test_worktop_step_placement_respects_exact_clearance_and_signed_bearing(self):
        model = Volume((8,6,8))
        model.box((3,2,3),(4,2,3),'spruce_slab')
        model.put((2,0,3),'stone')
        model.put((2,2,3),'oak_slab')
        base = dict(xz=[[3,3],[5,4]],y=2.5,clear_height=.5,min_size=[2,1])
        tier = dict(xz=[[2,3],[3,5]],y=2,clear_height=.5,min_size=[1,1])
        effect = compile_work_surface(dict(base,step=dict(face='west',min_edge=1,surface=tier,
                                                            support=[[2,0,3],[2,0,3]])),model.size)
        spec = dict(palettes=[dict(id='oak',field='oak_planks')],replace=[],clear=[])
        all_sites = dict(writable=lambda p:True,readable=lambda p:True)
        disabled,issues = worktop_step_options(model,effect,spec,**all_sites)
        self.assertFalse(disabled)
        self.assertEqual({issue['code'] for issue in issues},{'WORKTOP_STEP_CLEARANCE_OCCUPIED'})
        options,issues = worktop_step_options(model,effect,dict(spec,clear=['oak_slab']),**all_sites)
        self.assertFalse(issues)
        self.assertEqual({tuple(row['xz'][1]) for row in options},{(3,4),(3,5)})
        edged = dict(spec,clear=['oak_slab'],palettes=[dict(id='oak',field='oak_planks',edge='oak_stairs')],sizes=[[1,2]])
        generated,_ = worktop_step_options(model,effect,edged,**all_sites)
        placed, = generated
        self.assertEqual(effective(placed['edits'][(2,1,3)])[1]['facing'],'east')
        self.assertEqual(placed['edits'][(2,1,4)],'minecraft:oak_planks')
        wide = next(row for row in options if row['xz'][1]==[3,5])
        for pos,value in wide['edits'].items():
            model.put(pos,value)
        proof,issue = verify_work_surface(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['step']['supported_positions'],[[2,1,3],[2,1,4]])
        model.put((2,0,3),'air')
        proof,issue = verify_work_surface(model,effect)
        self.assertIsNone(proof)
        self.assertEqual(issue['code'],'WORK_SURFACE_STEP_UNSUPPORTED')

    def test_layered_worktop_measures_the_combined_surface_and_shares_the_write_budget(self):
        model = Volume((9,6,8))
        model.box((0,0,0),(8,0,7),'stone')
        model.box((3,1,3),(5,1,3),'stone')
        model.box((3,2,3),(5,2,3),'polished_andesite_slab')
        top = dict(xz=[[3,3],[6,4]],y=2.5,clear_height=.5,min_size=[3,1])
        low = dict(xz=[[2,3],[3,4]],y=2,clear_height=.5,min_size=[1,1])
        effect = compile_work_surface(dict(top,step=dict(face='west',min_edge=1,surface=low,
                                                            support=[[2,0,3],[2,0,3]])),model.size)
        recipe = dict(palettes=[dict(id='oak',field='oak_planks')],replace=[],clear=[])
        trim = dict(faces=['south'],lengths=[2],slab='polished_andesite_slab',
                    stair='polished_andesite_stairs',panel='dark_oak_trapdoor',level=[])
        scope = dict(writable=lambda p:True,readable=model.in_bounds)
        steps,_ = worktop_step_options(model,effect,recipe,**scope)
        before = dict(model.blocks)
        blocked,issues,_ = layered_worktop_options(model,effect,steps,trim,budget=2,**scope)
        self.assertFalse(blocked)
        self.assertTrue(all(issue['required_writes']==3 for issue in issues))
        options,_,cut = layered_worktop_options(model,effect,steps,trim,budget=3,**scope)
        self.assertEqual({row['trim']['form'] for row in options},{'stair','panel'})
        self.assertFalse(cut)
        for row in options:
            copy = Volume(model.size)
            copy.blocks = before|row['edits']
            proof,issue = verify_work_surface(copy,effect)
            if row['trim']['form']=='stair':
                self.assertEqual(issue['code'],'WORK_SURFACE_TOO_SMALL')
            else:
                self.assertIsNone(issue)
                self.assertEqual(proof['size'],[3,1])
                self.assertEqual(proof['step']['size'],[1,1])
                self.assertEqual(row['trim']['width'],3/16)
        self.assertEqual(model.blocks,before)
        model.put((2,1,3),'oak_planks')
        existing,_ = worktop_step_options(model,effect,recipe,**scope,include_existing=True)
        self.assertEqual(existing[0]['edits'],{})
        options,_,_ = layered_worktop_options(model,effect,existing,trim,budget=2,**scope)
        self.assertEqual(len(options[0]['edits']),2)

    def test_signed_worktop_step_distinguishes_narrow_and_ungrounded_carriers(self):
        model = Volume((8,7,8))
        model.box((0,0,0),(7,0,7),'stone')
        model.put((3,3,3),'spruce_slab')
        host,tile = (2,1,3),(2,2,3)
        model.put(host,'stone_brick_stairs[facing=north,half=bottom]')
        model.put(tile,'oak_stairs[facing=east,half=top]')
        top = dict(xz=[[3,3],[4,4]],y=3.5,clear_height=.5,min_size=[1,1])
        lower = dict(xz=[[2,3],[3,4]],y=3,clear_height=.5,min_size=[1,1])
        step = dict(face='west',min_edge=1,surface=lower)
        bounds = [list(host),list(host)]
        legacy = compile_work_surface(dict(top,step=dict(step,support=bounds)),model.size)
        self.assertIsNone(verify_work_surface(model,legacy)[1])
        signed = compile_work_surface(dict(top,step=dict(step,support=dict(bounds=bounds,min_half_faces=2))),
                                      model.size)
        start = [5.5,1,1.5]
        _,issue = verify_work_surface(model,signed,start=start)
        self.assertEqual(issue['code'],'WORK_SURFACE_STEP_UNSUPPORTED')
        proof = issue['bearing']
        self.assertEqual(proof['required_half_faces'],2)
        self.assertEqual(proof['measurements'][0]['minimum_half_faces'],1)
        self.assertEqual(proof['measurements'][0]['weakest_contact'],[list(tile),list(host)])

        model.put(tile,'oak_planks')
        proof,issue = verify_work_surface(model,signed,start=start)
        self.assertIsNone(issue)
        self.assertEqual(proof['step']['bearing']['measurements'][0]['minimum_half_faces'],2)
        self.assertEqual(proof['step']['bearing']['grounded_carriers'],[list(host)])
        model.put((2,0,3),'air')
        # A separately grounded slab of furniture next to the tray cannot
        # certify the suspended host through the very tray it would support.
        model.put((2,2,4),'stone')
        model.box((2,1,5),(2,2,5),'stone')
        _,issue = verify_work_surface(model,signed,start=start)
        self.assertEqual(issue['code'],'WORK_SURFACE_STEP_CARRIER_UNGROUNDED')
        self.assertEqual(issue['positions'],[list(host)])
        self.assertEqual(verify_work_surface(model,signed)[1]['code'],'WORK_SURFACE_STEP_FOOTING_UNVERIFIED')

        model.put((2,0,3),'stone')
        model.put((2,1,4),'stone_brick_stairs[facing=north,half=bottom]')
        model.put((2,2,4),'oak_stairs[facing=east,half=top]')
        model.put((3,3,4),'spruce_slab')
        deeper = compile_work_surface(dict(top,xz=[[3,3],[4,5]],step=dict(step,
            surface=dict(lower,xz=[[2,3],[3,5]]),
            support=dict(bounds=[list(host),[2,1,4]],min_half_faces=4))),model.size)
        model.put(host,'stone')
        # The first tile has enough bearing for the minimum rectangle, but
        # the other usable part of the declared worktop has a weak joint.
        _,issue = verify_work_surface(model,deeper,start=start)
        self.assertEqual(issue['code'],'WORK_SURFACE_STEP_UNSUPPORTED')
        self.assertEqual(issue['positions'],[[2,2,4]])

    def test_worktop_reach_checks_first_hit_above_the_surface(self):
        model = Volume((8,6,8))
        model.box((0,0,0),(7,0,7),'stone')
        model.put((2,2,4),'stone_brick_slab')
        effect = compile_work_surface(dict(xz=[[2,4],[3,5]],y=2.5,clear_height=.5,min_size=[1,1],
                                           station=dict(feet=[2.5,1,2.5],max_reach=3)),model.size)
        proof, issue = verify_work_surface(model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['usable_half_cells'],4)
        model.put((2,2,3),'stone_brick_slab[type=top]')
        _, issue = verify_work_surface(model,effect)
        self.assertEqual(issue['exclusions'],{'sight_blocked':4})
        self.assertTrue(all(row['position']==[2,2,3] for row in issue['examples']))

    def test_shared_worktop_requires_one_rectangle_both_people_can_reach(self):
        model = Volume((12,6,12))
        model.box((0,0,0),(11,0,11),'stone')
        model.box((4,1,5),(5,1,5),'oak_planks')
        surface = dict(xz=[[4,5],[6,6]],y=2,clear_height=.5,min_size=[1,1])
        stations = dict(lender=dict(feet=[3,1,5.5],max_reach=1.92),
                        reader=dict(feet=[7,1,5.5],max_reach=1.92))
        for station in stations.values():
            own, issue = verify_work_surface(model,compile_work_surface(dict(surface,station=station),model.size))
            self.assertIsNone(issue)
            self.assertEqual(own['size'],[1,1])

        def verify(named):
            return verify_work_surface(model,compile_work_surface(dict(surface,stations=named),model.size))

        _, issue = verify(stations)
        self.assertEqual(issue['code'],'WORK_SURFACE_SHARED_TOO_SMALL')
        self.assertEqual(issue['usable_half_cells'],0)
        self.assertEqual(issue['stations']['lender']['largest_available_xz'],[[4,5],[5,6]])
        self.assertEqual(issue['stations']['reader']['largest_available_xz'],[[5,5],[6,6]])
        self.assertTrue(all(row['usable_half_cells']==4 for row in issue['stations'].values()))
        self.assertTrue(all(row['meets_minimum'] for row in issue['stations'].values()))

        wider = {key:dict(row,max_reach=2.45) for key,row in stations.items()}
        proof, issue = verify(wider)
        self.assertIsNone(issue)
        self.assertEqual(proof['xz'],[[4.5,5],[5.5,6]])
        self.assertEqual(proof['usable_half_cells'],4)
        self.assertEqual(proof['use_stops'],[dict(id=f'worktop-{key}',feet=row['feet'])
                                           for key,row in sorted(wider.items())])
        self.assertEqual(verify(dict(reversed(list(wider.items()))))[0],proof)
        for bad in (dict(surface,stations={'one':wider['reader']}),
                    dict(surface,stations=dict(wider,**{'bad/name':wider['reader']})),
                    dict(surface,stations=wider,station=wider['reader'])):
            with self.assertRaises(ValueError):
                compile_work_surface(bad,model.size)

    def test_shared_worktop_checks_both_approaches_with_the_other_person_in_place(self):
        model = Volume((12,6,10))
        model.box((0,0,0),(11,0,9),'stone')
        model.box((5,1,0),(5,2,9),'stone')
        model.box((5,1,4),(5,2,4),'air')
        model.put((8,1,4),'oak_planks')
        surface = dict(xz=[[8,4],[9,5]],y=2,clear_height=.5,min_size=[1,1],
            stations=dict(clerk=dict(feet=[5.5,1,4.5],max_reach=4),
                          visitor=dict(feet=[7.5,1,5.5],max_reach=3)))
        plain = compile_work_surface(surface,model.size)
        self.assertIsNone(verify_work_surface(model,plain)[1])
        spec = dict(surface,occupied_access=dict(room=[[1,0,1],[10,4,8]],
                    arrivals=dict(clerk=[6.5,1,4.5],visitor=[3.5,1,4.5])))
        signed = compile_work_surface(spec,model.size)
        self.assertEqual(signed['read_box'],[(1,0,1),(10,4,8)])
        with self.assertRaisesRegex(ValueError,'match the signed station IDs'):
            compile_work_surface(dict(spec,occupied_access=dict(spec['occupied_access'],
                                 arrivals=dict(clerk=[6.5,1,4.5]))),model.size)
        _,issue = verify_work_surface(model,signed)
        self.assertEqual((issue['code'],issue['station']),('WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED','visitor'))
        self.assertEqual(issue['held_roles'],['clerk'])
        self.assertEqual(issue['arrival_feet'],[3.5,1,4.5])

        model.box((5,1,5),(5,2,5),'air')
        proof,issue = verify_work_surface(model,signed)
        self.assertIsNone(issue)
        paths = proof['occupied_access']['routes']
        self.assertEqual([r['station'] for r in paths],['clerk','visitor'])
        self.assertTrue(any([5.5,1,5.5]==point for point in paths[1]['path']))
        self.assertGreaterEqual(paths[1]['minimum_width'],.6)
        self.assertEqual({r['id'] for r in proof['use_stops']},
                         {'worktop-clerk','worktop-visitor','worktop-arrival:clerk','worktop-arrival:visitor'})

    def test_occupied_worktop_relocation_only_probes_authorized_furniture_that_reopens_the_route(self):
        from nbt_building.worktop_relocation import compile_relocation, relocation_options
        from nbt_model import AIR

        model = Volume((12,6,10))
        model.box((0,0,0),(11,0,9),'stone')
        model.box((5,1,0),(5,2,9),'stone')
        model.box((5,1,4),(5,2,5),'air')
        model.put((8,1,4),'oak_planks')
        approved = 'minecraft:chiseled_bookshelf[facing=south]'
        cabinet = (5,1,5)
        ornament = (2,1,6)
        model.put(cabinet,approved)
        model.put(ornament,approved)
        model.put((2,0,2),'stone_slab[type=bottom]')
        spec = dict(xz=[[8,4],[9,5]],y=2,clear_height=.5,min_size=[1,1],
            stations=dict(clerk=dict(feet=[5.5,1,4.5],max_reach=4),
                          visitor=dict(feet=[7.5,1,5.5],max_reach=3)),
            occupied_access=dict(room=[[1,0,1],[10,4,8]],
                    arrivals=dict(clerk=[6.5,1,4.5],visitor=[3.5,1,4.5])))
        signed = compile_work_surface(spec,model.size)
        _,issue = verify_work_surface(model,signed)
        self.assertEqual(issue['code'],'WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED')
        req = dict(source_box=[[2,1,5],[5,1,6]],destination_box=[[2,1,2],[3,1,2]],movable=[approved])
        config = compile_relocation(req,model.size)
        before = dict(model.blocks)
        domain = dict(writable=lambda p:True,readable=lambda p:True)
        options,stats = relocation_options(model,signed['occupied_access'],issue,config,**domain)
        self.assertEqual(stats['source_probes'],2)
        none,truncated = relocation_options(model,signed['occupied_access'],issue,config,max_source_probes=1,**domain)
        self.assertFalse(none)
        self.assertTrue(truncated['source_search_truncated'])
        self.assertEqual(truncated['source_probes'],1)
        entry, = stats['blockers']
        self.assertEqual(entry['position'],list(cabinet))
        self.assertTrue(entry['contact_segments'])
        choice, = options
        self.assertEqual(choice['edits'],{cabinet:AIR,(3,1,2):approved})
        self.assertEqual(choice['bearing_half_faces'],4)
        trial = Volume(model.size)
        trial.blocks = dict(before)
        for pos,value in choice['edits'].items():
            trial.put(pos,value)
        proof,issue = verify_work_surface(trial,signed)
        self.assertIsNone(issue)
        self.assertEqual(proof['size'],[1,1])
        _,failure = verify_work_surface(model,signed)
        protected,_ = relocation_options(model,signed['occupied_access'],failure,config,
                                         writable=lambda p:p!=cabinet,readable=lambda p:True)
        self.assertFalse(protected)
        self.assertEqual(model.blocks,before)

    def test_occupied_relocation_moves_the_entire_connected_furniture_pattern(self):
        from nbt_building.worktop_relocation import compile_relocation, relocation_options
        from nbt_model import AIR

        model = Volume((12,6,10))
        model.box((0,0,0),(11,0,9),'stone')
        model.box((5,1,0),(5,2,9),'stone')
        model.box((5,1,4),(5,2,5),'air')
        model.put((8,1,4),'oak_planks')
        cabinet,cap = (5,1,5),(5,2,5)
        front,trim = 'minecraft:chiseled_bookshelf[facing=south]','minecraft:oak_planks'
        model.put(cabinet,front)
        model.put(cap,trim)
        model.put((2,0,2),'stone_slab[type=bottom]')
        spec = dict(xz=[[8,4],[9,5]],y=2,clear_height=.5,min_size=[1,1],
            stations=dict(clerk=dict(feet=[5.5,1,4.5],max_reach=4),
                          visitor=dict(feet=[7.5,1,5.5],max_reach=3)),
            occupied_access=dict(room=[[1,0,1],[10,4,8]],
                    arrivals=dict(clerk=[6.5,1,4.5],visitor=[3.5,1,4.5])))
        signed = compile_work_surface(spec,model.size)
        _,issue = verify_work_surface(model,signed)
        self.assertEqual(issue['code'],'WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED')
        request = dict(source_box=[[5,1,5],[5,2,5]],destination_box=[[2,1,2],[3,2,2]])
        domain = dict(writable=lambda p:True,readable=lambda p:True)
        single = compile_relocation(dict(request,movable=[front,trim]),model.size)
        empty,stats = relocation_options(model,signed['occupied_access'],issue,single,**domain)
        self.assertFalse(empty)
        self.assertEqual(stats['source_probes'],2)

        pattern = dict(id='cabinet',blocks=[[[0,0,0],front],[[0,1,0],trim]])
        grouped = compile_relocation(dict(request,assemblies=[pattern]),model.size)
        options,stats = relocation_options(model,signed['occupied_access'],issue,grouped,**domain)
        self.assertEqual(stats['source_probes'],1)
        blocker, = stats['blockers']
        self.assertEqual(blocker['assembly'],'cabinet')
        self.assertEqual({tuple(row['position']) for row in blocker['members']},{cabinet,cap})
        self.assertTrue(all(row['contact_segments'] for row in blocker['members']))
        choice, = options
        self.assertEqual(choice['edits'],{cabinet:AIR,cap:AIR,(3,1,2):front,(3,2,2):trim})
        self.assertEqual(choice['bearing_half_faces'],4)
        protected,_ = relocation_options(model,signed['occupied_access'],issue,grouped,
                                         writable=lambda p:p!=cap,readable=lambda p:True)
        self.assertFalse(protected)
        broken = dict(pattern,blocks=[[[0,0,0],front],[[0,2,0],trim]])
        with self.assertRaisesRegex(ValueError,'face-connected'):
            compile_relocation(dict(request,assemblies=[broken]),model.size)

    def test_occupied_relocation_counts_only_changed_cells_on_overlapping_footprints(self):
        from nbt_building.worktop_relocation import _placements, compile_relocation
        from nbt_model import AIR

        model = Volume((8,5,8))
        model.box((0,0,0),(7,0,7),'stone')
        model.box((2,1,3),(3,1,3),'oak_planks')
        pattern = dict(id='bench',blocks=[[[0,0,0],'oak_planks'],[[1,0,0],'oak_planks']])
        req = dict(source_box=[[2,1,3],[3,1,3]],destination_box=[[3,1,3],[4,1,3]],assemblies=[pattern])
        config = compile_relocation(req,model.size)
        template, = next(iter(config['templates'].values()))
        source=(2,1,3)
        existing={p:model.get(p) for p in (source,(3,1,3))}
        choice, = _placements(model,source,existing,template,config['destination_box'],
                              writable=lambda p:True,readable=lambda p:True)
        self.assertEqual(choice['edits'],{(2,1,3):AIR,(4,1,3):'minecraft:oak_planks'})
        self.assertEqual(choice['bearing_half_faces'],8)
        self.assertEqual(choice['members'][1]['destination'],[4,1,3])

    def test_occupied_worktop_relocation_combines_two_independent_route_blockers(self):
        from nbt_building.worktop_relocation import compile_relocation, relocation_options
        from nbt_model import AIR

        model = Volume((14,6,10))
        model.box((0,0,0),(13,0,9),'stone')
        model.box((5,1,0),(5,2,9),'stone')
        model.box((5,1,4),(5,2,5),'air')
        model.box((7,1,0),(7,1,9),'stone')
        model.put((7,1,5),'air')
        parts = dict([((5,1,5),'minecraft:chiseled_bookshelf[facing=south]'),
                      ((7,1,5),'minecraft:bookshelf')])
        for pos,value in parts.items():
            model.put(pos,value)
        model.put((9,1,4),'oak_planks')
        surface = dict(xz=[[9,4],[10,5]],y=2,clear_height=.5,min_size=[1,1],stations=dict(
                clerk=dict(feet=[5.5,1,4.5],max_reach=5),visitor=dict(feet=[8.5,1,5.5],max_reach=3)),
            occupied_access=dict(room=[[1,0,1],[12,4,8]],arrivals=dict(clerk=[6.5,1,4.5],visitor=[3.5,1,4.5])))
        signed = compile_work_surface(surface,model.size)
        _,issue = verify_work_surface(model,signed)
        self.assertEqual((issue['code'],issue['station']),('WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED','visitor'))
        config = compile_relocation(dict(source_box=[[5,1,5],[7,1,5]],destination_box=[[2,1,2],[3,1,2]],
                                         movable=list(parts.values())),model.size)
        domain = dict(writable=lambda p:True,readable=lambda p:True)
        single,_ = relocation_options(model,signed['occupied_access'],issue,config,**domain)
        self.assertFalse(single)
        plans,stats = relocation_options(model,signed['occupied_access'],issue,config,max_moved_items=2,**domain)
        self.assertEqual(stats['source_probes'],3)
        blocker, = stats['blockers']
        self.assertEqual({tuple(row['position']) for row in blocker['items']},set(parts))
        self.assertTrue(all(row['contact_segments'] for row in blocker['items']))
        self.assertEqual(len(plans),2)
        for plan in plans:
            self.assertEqual(len(plan['edits']),4)
            self.assertTrue(all(plan['edits'][pos]==AIR for pos in parts))
            self.assertEqual({tuple(row['destination']) for row in plan['items']},{(2,1,2),(3,1,2)})
        preview = Volume(model.size)
        preview.blocks = dict(model.blocks)
        for pos,value in plans[0]['edits'].items():
            preview.put(pos,value)
        proof,final_issue = verify_work_surface(preview,signed)
        self.assertIsNone(final_issue)
        self.assertEqual(proof['size'],[1,1])
        _,bounded = relocation_options(model,signed['occupied_access'],issue,config,max_moved_items=2,
                                        max_layout_probes=1,**domain)
        self.assertEqual(bounded['layout_probes'],1)
        self.assertTrue(bounded['layout_search_truncated'])

        model.box((9,1,0),(9,1,9),'stone')
        third=(9,1,5)
        model.put(third,'stripped_birch_wood[axis=y]')
        model.put((10,1,4),'oak_planks')
        deeper = dict(surface,xz=[[10,4],[11,5]],stations=dict(
            clerk=dict(feet=[5.5,1,4.5],max_reach=6),visitor=dict(feet=[10.5,1,5.5],max_reach=3)),
            occupied_access=dict(surface['occupied_access'],arrivals=dict(clerk=[6.5,1,4.5],visitor=[3.5,1,4.5])))
        signed = compile_work_surface(deeper,model.size)
        _,issue = verify_work_surface(model,signed)
        self.assertEqual((issue['code'],issue['station']),('WORK_SURFACE_OCCUPIED_ROUTE_BLOCKED','visitor'))
        config = compile_relocation(dict(source_box=[[5,1,5],[9,1,5]],destination_box=[[1,1,2],[3,1,2]],
                      movable=[*parts.values(),'stripped_birch_wood[axis=y]']),model.size)
        plans,stats = relocation_options(model,signed['occupied_access'],issue,config,max_moved_items=3,**domain)
        self.assertEqual(stats['source_probes'],7)
        self.assertEqual(len(plans),6)
        self.assertTrue(all(len(plan['items'])==3 and len(plan['edits'])==6 for plan in plans))
        self.assertEqual({tuple(item['position']) for item in stats['blockers'][0]['items']},set(parts)|{third})

    def test_seated_work_surface_checks_actual_seat_pose_and_knees(self):
        model = Volume((8,7,8))
        model.box((0,0,0),(7,0,7),'stone')
        seat = (3,1,2)
        model.put(seat,'spruce_stairs[facing=north,half=bottom]')
        model.put((3,2,4),'stone_brick_slab')
        feet = [2.5,1,3.25]
        top = dict(xz=[[3,4],[4,5]],y=2.5,clear_height=.5,min_size=[1,1])
        stand = dict(feet=feet,max_reach=2)
        standing = compile_work_surface(dict(top,station=stand),model.size)
        self.assertIsNone(verify_work_surface(model,standing)[1])
        seated = dict(stand,seat=dict(position=list(seat),face='south'))
        tight = compile_work_surface(dict(top,station=seated),model.size)
        _, issue = verify_work_surface(model,tight)
        self.assertEqual(issue['code'],'WORK_SURFACE_TOO_SMALL')
        self.assertGreater(issue['exclusions']['out_of_reach'],0)

        ample = compile_work_surface(dict(top,station=dict(seated,max_reach=3)),model.size)
        proof, issue = verify_work_surface(model,ample)
        self.assertIsNone(issue)
        self.assertEqual(proof['station']['seat_y'],1.5)
        self.assertEqual(proof['station']['eye'],[3.5,2.6,2.75])
        self.assertEqual(proof['use_stops'],[dict(id='worktop',feet=feet)])
        mixed = compile_work_surface(dict(top,stations={
            'reader':dict(seated,max_reach=3),'helper':dict(feet=[4.5,1,4.5],max_reach=2)}),model.size)
        mixed_proof, issue = verify_work_surface(model,mixed)
        self.assertIsNone(issue)
        self.assertEqual(mixed_proof['stations']['reader']['seat_y'],1.5)
        self.assertEqual(mixed_proof['stations']['helper']['posture'],'standing')
        in_use = compile_work_surface(dict(top,stations={
            'a_reader':dict(seated,max_reach=3),'helper':dict(feet=[3.5,1,3.5],max_reach=2)},
            occupied_access=dict(room=[[0,0,0],[7,5,7]],
                arrivals=dict(a_reader=[2.5,1,4.5],helper=[4.5,1,3.5]))),model.size)
        _, issue = verify_work_surface(model,in_use)
        self.assertEqual((issue['code'],issue['station'],issue['blocking_role']),
                         ('WORK_SURFACE_OCCUPIED_TRANSFER_BLOCKED','a_reader','helper'))
        model.put((3,1,3),'spruce_slab')
        self.assertIsNone(verify_work_surface(model,standing)[1])
        _, issue = verify_work_surface(model,ample)
        self.assertEqual(issue['code'],'WORK_SURFACE_SEAT_KNEE_BLOCKED')
        self.assertEqual(issue['position'],list(seat))
        _, issue = verify_work_surface(model,mixed)
        self.assertEqual((issue['code'],issue['station']),('WORK_SURFACE_SEAT_KNEE_BLOCKED','reader'))
        model.put((3,1,3),'air')
        model.put(seat,'spruce_stairs[facing=east,half=bottom]')
        _, issue = verify_work_surface(model,ample)
        self.assertEqual(issue['code'],'WORK_SURFACE_SEAT_SURFACE')

    def test_work_surface_checks_disjoint_staff_and_shared_transfer_zones(self):
        model = Volume((13,7,12))
        model.box((0,0,0),(12,0,11),'stone')
        model.box((3,1,4),(7,1,5),'oak_planks')
        model.box((3,2,4),(3,2,5),'oak_slab[type=bottom]')
        staff = dict(feet=[5,1,3],max_reach=3.4)
        visitor = dict(feet=[6.5,1,7],max_reach=2.3)
        primary = dict(xz=[[4,4],[8,6]],y=2,clear_height=.5,min_size=[4,2],
                       stations=dict(staff=staff,visitor=visitor))
        legacy = compile_work_surface(primary,model.size)
        self.assertEqual(verify_work_surface(model,legacy)[1]['code'],'WORK_SURFACE_SHARED_TOO_SMALL')
        zones = dict(staging=dict(xz=[[4,4],[5,5]],min_size=[1,1],stations=['staff']),
                     transfer=dict(xz=[[6,5],[7,5.5]],min_size=[1,.5],stations=['staff','visitor']))
        primary['use_zones'] = zones
        upper = dict(xz=[[3,4],[4,6]],y=2.5,clear_height=.5,min_size=[1,2],station=staff)
        rule = dict(primary,step=dict(face='west',min_edge=1,surface=upper))
        effect = compile_work_surface(rule,model.size)
        proof,issue = verify_work_surface(model,effect)
        self.assertIsNone(issue,issue)
        self.assertEqual(proof['use_zones']['staging']['size'],[1,1])
        self.assertEqual(proof['use_zones']['transfer']['stations'],['staff','visitor'])
        self.assertEqual(proof['step']['height_delta'],.5)
        self.assertEqual(proof['step']['shared_edge'],2)

        model.put((4,2,4),'bookshelf')
        _,issue = verify_work_surface(model,effect)
        self.assertEqual((issue['code'],issue['zone']),('WORK_SURFACE_ZONE_TOO_SMALL','staging'))
        model.put((4,2,4),'air')
        model.box((5,1,4),(5,1,5),'air')
        effect = compile_work_surface(dict(primary,min_size=[1,1]),model.size)
        self.assertEqual(verify_work_surface(model,effect)[1]['code'],'WORK_SURFACE_ZONES_DISCONNECTED')
        with self.assertRaisesRegex(ValueError,'overlap'):
            compile_work_surface(dict(primary,use_zones=dict(zones,copy=dict(zones['staging']))),model.size)

    def test_worktop_level_fits_authorized_half_heights_without_moving_furniture(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-level-worktop-') as temp:
            workspace = Path(temp)
            model = Volume((13,7,12))
            model.box((0,0,0),(12,0,11),'stone')
            model.box((4,1,4),(7,1,5),'spruce_planks')
            model.box((4,2,4),(7,2,5),'spruce_slab[type=bottom]')
            raised = ((4,2,4),(5,2,4))
            for p in raised:
                model.put(p,'spruce_planks')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                start=[9.5,1,2.5],targets={'open':[9.5,1,8.5]}))
            work.model = model
            work.open_declared()
            model = work.model
            whole = dict(lo=[0,0,0],hi=[12,6,11])
            writes = dict(lo=[4,1,4],hi=[7,2,5])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=writes)},fence=1)
            plane = dict(xz=[[4,4],[8,6]],y=2.5,clear_height=.5,min_size=[4,2],stations=dict(
                staff=dict(feet=[5,1,3],max_reach=3.4),visitor=dict(feet=[6.5,1,7],max_reach=2.3)),
                use_zones=dict(staging=dict(xz=[[4,4],[6,5]],min_size=[2,1],stations=['staff']),
                               transfer=dict(xz=[[6,5],[7,5.5]],min_size=[1,.5],stations=['staff','visitor'])))

            def search(budget,*,surface=plane,palette=None,protected=()):
                package = dict(id='worktop',revision=1,source_binding={},read_boxes=[whole],write_boxes=[writes],
                               protected_boxes=list(protected),detail_checks=[dict(id='counter',work_surface=surface)])
                spec = dict(check='counter',max_writes=budget,
                            materials=palette or [dict(cube='spruce_planks',slab='spruce_slab[type=bottom]')])
                return search_package_details(workspace,work,package,team,dict(task_map={'counter':'fix'},
                    search=dict(worktop_level=spec)))

            bounded = search(1)
            self.assertEqual(bounded['status'],'budget_exhausted',bounded)
            result = search(2)
            self.assertEqual(result['status'],'candidates_ready',result)
            pick, = result['candidates']
            self.assertEqual({tuple(row['pos']) for row in pick['patches']},set(raised))
            self.assertTrue(all(row['before'][0]=='minecraft:spruce_planks' and row['after'][0].startswith(
                                'minecraft:spruce_slab[type=bottom') for row in pick['patches']))
            self.assertEqual({row['change'] for row in pick['leveling']},{'lower_half'})
            self.assertEqual(pick['detail_checks'][0]['use_zones']['transfer']['size'],[1,.5])
            protected = dict(lo=list(raised[0]),hi=list(raised[0]))
            self.assertFalse(search(2,protected=[protected])['candidates'])
            self.assertFalse(search(2,palette=[dict(cube='oak_planks',slab='oak_slab')])['candidates'])
            model.put(raised[0],'spruce_slab[type=top,waterlogged=true]')
            self.assertFalse(search(2)['candidates'])

            model.box((4,2,4),(7,2,5),'air')
            model.put(raised[0],'spruce_slab[type=bottom]')
            cap = search(1,surface=dict(plane,y=2))
            self.assertEqual(cap['status'],'candidates_ready',cap)
            pick, = cap['candidates']
            self.assertEqual(pick['patches'][0]['after'],['minecraft:air',False])
            self.assertEqual(pick['leveling'][0]['change'],'remove_half_cap')
            model.put(raised[0],'bookshelf')
            self.assertEqual(search(1,surface=dict(plane,y=2))['status'],'no_verified_leveling')
            model.put(raised[0],'air')
            model.put((4,1,4),'spruce_slab[type=bottom]')
            lift = search(1,surface=dict(plane,y=2))['candidates'][0]
            self.assertEqual(lift['leveling'][0]['change'],'raise_half')
            self.assertIn('type=double',lift['patches'][0]['after'][0])

            model.put((4,1,4),'spruce_planks')
            model.box((4,2,4),(7,2,5),'spruce_slab[type=bottom]')
            model.put(raised[0],'air')
            fill = search(1)['candidates'][0]
            self.assertEqual(fill['leveling'][0]['change'],'add_half_cap')
            self.assertEqual(fill['patches'][0]['pos'],list(raised[0]))

    def test_worktop_level_and_relocation_share_a_budget_and_reprobe_hidden_blockers(self):
        from nbt_agent.authoring_detail_search import search_package_details
        from nbt_building.worktop_relocation import worktop_bearing_faces

        with tempfile.TemporaryDirectory(prefix='nbt-combined-worktop-') as temp:
            workspace = Path(temp)
            model = Volume((13,7,12))
            model.box((0,0,0),(12,0,11),'stone')
            model.box((4,1,4),(7,1,5),'spruce_planks')
            model.box((4,2,4),(7,2,5),'spruce_slab[type=bottom]')
            high,shelf,landing = (4,2,4),(4,3,4),(3,1,4)
            model.put(high,'spruce_planks')
            model.put(shelf,'bookshelf')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                start=[9.5,1,2.5],targets={'open':[9.5,1,8.5]}))
            work.model = model
            work.open_declared()
            whole = dict(lo=[0,0,0],hi=[12,6,11])
            writes = dict(lo=[3,1,4],hi=[4,3,4])
            plane = dict(xz=[[4,4],[8,6]],y=2.5,clear_height=1,min_size=[4,2],stations=dict(
                staff=dict(feet=[5,1,3],max_reach=3.4),visitor=dict(feet=[6.5,1,7],max_reach=2.3)),
                use_zones=dict(staging=dict(xz=[[4,4],[5,5]],min_size=[1,1],stations=['staff']),
                               transfer=dict(xz=[[6,5],[7,5.5]],min_size=[1,.5],stations=['staff','visitor'])))
            package = dict(id='worktop',revision=1,source_binding={},read_boxes=[whole],write_boxes=[writes],
                           protected_boxes=[],detail_checks=[dict(id='counter',work_surface=plane)])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=writes)},fence=1)
            relocate = dict(source_box=[list(shelf)]*2,destination_box=[list(landing)]*2,movable=['bookshelf'])
            spec = dict(check='counter',materials=[dict(cube='spruce_planks',slab='spruce_slab')],max_writes=3)

            def search(**options):
                return search_package_details(workspace,work,package,team,dict(task_map={'counter':'fix'},
                    search=dict(worktop_level=dict(spec,**options))))

            self.assertEqual(search()['status'],'no_verified_leveling')
            limited = search(relocate=relocate,max_writes=2)
            self.assertEqual(limited['status'],'budget_exhausted',limited)
            accepted = search(relocate=relocate)
            self.assertEqual(accepted['status'],'candidates_ready',accepted)
            pick, = accepted['candidates']
            self.assertEqual([row['change'] for row in pick['repairs']],['lower_half','relocate'])
            self.assertEqual(pick['repairs'][1]['blocker_positions'],[list(shelf)])
            self.assertEqual({tuple(row['pos']) for row in pick['patches']},{high,shelf,landing})
            self.assertEqual(pick['detail_checks'][0]['use_zones']['transfer']['size'],[1,.5])
            self.assertEqual(search(relocate=relocate,max_source_probes=1)['status'],'budget_exhausted')
            self.assertEqual(work.model.get(shelf),'minecraft:bookshelf')
            transfer_high = (6,2,5)
            work.model.put(high,'spruce_slab')
            work.model.put(transfer_high,'spruce_planks')
            writes['hi'] = [6,3,5]
            move_first = search(relocate=relocate)
            self.assertEqual(move_first['status'],'candidates_ready',move_first)
            self.assertEqual([row['change'] for row in move_first['candidates'][0]['repairs']],
                             ['relocate','lower_half'])
            foot = (3,0,4)
            footprint = [(foot,{(0,0),(0,1),(1,0),(1,1)})]
            self.assertEqual(worktop_bearing_faces(model,footprint,model.in_bounds),4)
            model.put(foot,'stone_slab[type=bottom]')
            self.assertIsNone(worktop_bearing_faces(model,footprint,model.in_bounds))

    def test_worktop_relocation_follows_zone_obstructions_without_sacrificing_another_zone(self):
        from nbt_agent.authoring_detail_search import search_package_details

        with tempfile.TemporaryDirectory(prefix='nbt-zone-relocation-') as temp:
            workspace = Path(temp)
            model = Volume((13,7,12))
            model.box((0,0,0),(12,0,11),'stone')
            model.box((4,1,4),(7,1,5),'oak_planks')
            shelf,above,transfer = (4,2,4),(4,3,4),(6,2,5)
            model.put(shelf,'bookshelf')
            plane = dict(xz=[[4,4],[8,6]],y=2,clear_height=.5,min_size=[4,2],stations=dict(
                staff=dict(feet=[5,1,3],max_reach=3.4),visitor=dict(feet=[6.5,1,7],max_reach=2.3)),
                use_zones=dict(staging=dict(xz=[[4,4],[5,5]],min_size=[1,1],stations=['staff']),
                               transfer=dict(xz=[[6,5],[7,5.5]],min_size=[1,.5],stations=['staff','visitor'])))
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                start=[9.5,1,2.5],targets={'open':[9.5,1,8.5]}))
            work.model = model
            work.open_declared()
            model = work.model
            whole = dict(lo=[0,0,0],hi=[12,6,11])
            bound = dict(lo=[1,1,4],hi=[6,3,5])
            team = dict(tasks={'fix':dict(id='fix',revision=1,read_box=whole,write_box=bound)},fence=1)

            def search(destination,*,room=plane,count=1,source=[list(shelf),list(shelf)],budget=2):
                package = dict(id='worktop',revision=1,source_binding={},read_boxes=[whole],write_boxes=[bound],
                    protected_boxes=[],detail_checks=[dict(id='counter',work_surface=room)])
                spec = dict(check='counter',source_box=source,destination_box=destination,
                            movable=['bookshelf'],max_writes=budget,max_moved_items=count)
                return search_package_details(workspace,work,package,team,dict(task_map={'counter':'fix'},
                    search=dict(worktop_relocation=spec)))

            wrong = search([list(transfer),list(transfer)])
            self.assertEqual(wrong['status'],'no_verified_relocation',wrong)
            self.assertEqual(wrong['issues'][0]['details']['zone'],'transfer')
            accepted = search([[3,1,4],[3,1,4]])
            self.assertEqual(accepted['status'],'candidates_ready',accepted)
            self.assertEqual([row['position'] for row in accepted['baseline_issue']['blockers']],[list(shelf)])
            self.assertEqual(accepted['baseline_issue']['blockers'][0]['affected_half_cells'],4)
            pick, = accepted['candidates']
            self.assertEqual(pick['relocation']['cleared_zone'],'staging')
            self.assertEqual(pick['relocation']['destination'],[3,1,4])

            model.put(above,'bookshelf')
            stacked = dict(plane,clear_height=2)
            sources = [list(shelf),list(above)]
            destinations = [[1,1,5],[2,1,5]]
            self.assertFalse(search(destinations,room=stacked,source=sources,count=1,budget=4)['candidates'])
            rechecked = search(destinations,room=stacked,source=sources,count=2,budget=4)
            self.assertEqual(rechecked['status'],'candidates_ready',rechecked)
            self.assertEqual(rechecked['source_probes'],2)
            self.assertEqual({tuple(row['position']) for row in rechecked['blockers'][0]['items']},{shelf,above})
            self.assertTrue(all(len(item['patches'])==4 for item in rechecked['candidates']))
            self.assertEqual(model.get(shelf),'minecraft:bookshelf')
            model.put(shelf,'air')
            model.put(above,'air')
            occluder = (5,2,4)
            model.put(occluder,'bookshelf')
            occluded = search([[3,1,4],[3,1,4]],source=[list(occluder)]*2)
            self.assertEqual(occluded['status'],'candidates_ready',occluded)
            self.assertEqual(occluded['baseline_issue']['zone'],'transfer')
            witness, = occluded['baseline_issue']['blockers']
            self.assertEqual(witness['position'],list(occluder))
            self.assertTrue(all(row['reason']=='sight_blocked' and row['stations']==['staff']
                                for row in witness['examples']))

    def test_seated_work_surface_finds_an_entrance_reachable_approach_inside_the_signed_box(self):
        model = Volume((8,7,8))
        model.box((0,0,0),(7,0,7),'stone')
        model.put((3,1,2),'spruce_stairs[facing=north,half=bottom]')
        model.put((3,2,4),'stone_brick_slab')
        station = dict(seat=dict(position=[3,1,2],face='south'),max_reach=3,
                       approach_box=[[2.5,1,3.5],[3.5,1,3.5]])
        spec = dict(xz=[[3,4],[4,5]],y=2.5,clear_height=.5,min_size=[1,1],station=station)
        effect = compile_work_surface(spec,model.size)
        start = [2.5,1,6.5]
        proof,issue = verify_work_surface(model,effect,start=start)
        self.assertIsNone(issue)
        self.assertEqual(proof['station']['approach_feet'],[2.5,1,3.5])
        self.assertEqual(proof['use_stops'],[dict(id='worktop',feet=[2.5,1,3.5])])

        model.put((2,1,3),'stone')
        proof,issue = verify_work_surface(model,effect,start=start)
        self.assertIsNone(issue)
        self.assertEqual(proof['station']['approach_feet'],[3.5,1,3.5])
        self.assertEqual(proof['station']['approach_search']['reachable_poses'],1)
        self.assertEqual(proof['station']['approach_search']['sampled_poses'],3)
        self.assertEqual(proof['size'],[1,1])

        model.box((0,1,5),(7,3,5),'stone')
        _,issue = verify_work_surface(model,effect,start=start)
        self.assertEqual(issue['code'],'WORK_SURFACE_SEAT_APPROACH_UNREACHABLE')
        self.assertEqual(issue['approach_search']['local_usable_poses'],1)
        self.assertEqual(verify_work_surface(model,effect)[1]['code'],'WORK_SURFACE_SEAT_APPROACH_START_REQUIRED')

    def test_stencilled_floor_never_clears_blank_tiles_or_their_ownership(self):
        self.model = Volume((10,7,10))
        self.model.box((0,0,0),(9,0,9),'stone')
        self.model.box((3,1,3),(5,1,4),'spruce_planks')
        self.persist({(3,1,3),(4,1,3)})
        spec = dict(y=1,stencil=dict(origin=[3,3],rows=['A.A','.b.']),
                    materials={'A':'white_terracotta','b':'polished_deepslate'})
        node = dict(id='stamp',box=[[3,1,3],[5,1,4]],replace=[[x,1,z] for x in (3,4,5) for z in (3,4)],
                    variants=[dict(id='paper',floor_inlay=spec)])
        request = dict(**self.binding,nodes=[node],hosts={'bed':[[3,0,3],[5,0,4]]},
                       contacts=[dict(part='stamp',target='bed',face='down')],read_boxes=[[[3,0,3],[5,1,4]]])
        result = search_details(self.root,request)
        row, = result['candidates']
        self.assertEqual([p['pos'] for p in row['patches']],[[3,1,3],[4,1,4],[5,1,3]])
        self.assertTrue(row['patches'][0]['after'][1])
        self.assertEqual(row['floor_inlay_checks'][0]['roles'],{'A':2,'b':1})
        with self.assertRaisesRegex(ValueError,'match all used symbols'):
            compile_floor_inlay(dict(spec,materials={'A':'white_terracotta'}))
        with self.assertRaisesRegex(ValueError,'regular ASCII rows'):
            compile_floor_inlay(dict(spec,stencil=dict(origin=[3,3],rows=['A.A','.b'])))
        with self.assertRaisesRegex(ValueError,'distinct ignoring case'):
            compile_floor_inlay(dict(spec,stencil=dict(origin=[3,3],rows=['A.a']),
                                    materials={'A':'white_terracotta','a':'polished_deepslate'}))
        self.model.put((4,1,4),'spruce_slab')
        self.persist({(3,1,3),(4,1,3)})
        denied = search_details(self.root,dict(request,**self.binding))
        self.assertFalse(denied['candidates'])
        self.assertEqual(denied['issues'][0]['code'],'FLOOR_INLAY_NO_FULL_SUBSTRATE')

    def test_ceiling_lining_profiles_have_the_same_shape_and_need_each_roof_contact(self):
        self.model = Volume((10,9,10))
        self.model.box((0,0,0),(9,0,9),'stone')
        self.model.box((2,1,3),(2,5,7),'stone')
        self.model.box((3,5,3),(6,5,7),'dark_prismarine_slab')
        self.model.put((3,4,3),'spruce_slab[type=top]')
        self.persist({(3,4,3)})
        spec = dict(y=4,bays=[[[3,3],[6,5]],[[3,6],[4,7]]])
        node = dict(id='soffit',box=[[3,4,3],[6,4,7]],replace=[[3,4,3]],variants=[
            dict(id='plain',ceiling_lining=spec),
            dict(id='rim',ceiling_lining=dict(spec,border='dark_oak_slab[type=top]')),
        ])
        request = dict(**self.binding,nodes=[node],hosts={'roof':[[3,5,3],[6,5,7]]},
                       contacts=[dict(part='soffit',target='roof',face='up')],
                       read_boxes=[[[3,4,3],[6,5,7]]],allow_material_variants=True)
        report = search_details(self.root,request)
        rows = {row['choices']['soffit']:row for row in report['candidates']}
        self.assertEqual(set(rows),{'plain','rim'},report['issues'])
        self.assertEqual(rows['plain']['shape_sha256'],rows['rim']['shape_sha256'])
        self.assertEqual(rows['rim']['patches'][0]['after'][1],True)
        proof, = rows['rim']['ceiling_lining_checks']
        self.assertEqual((proof['new_tiles'],proof['contact_half_faces']),(15,64))
        self.model.put((4,5,4),'dark_prismarine_slab[type=top]')
        self.persist({(3,4,3)})
        failed = search_details(self.root,dict(request,**self.binding))
        self.assertFalse(failed['candidates'])
        self.assertEqual({r['code'] for r in failed['issues']},{'CEILING_LINING_UNBACKED'})
        self.assertEqual(failed['issues'][0]['roof'],[4,5,4])

    def test_wall_lamp_checks_full_backing_and_real_headroom(self):
        self.model = Volume((10,10,8))
        self.model.box((0,0,0),(9,0,7),'stone')
        self.model.box((3,1,3),(3,6,3),'stone_bricks')
        self.persist(set())
        spec = dict(backing=[3,6,3],face='east',projection=2,floor_y=0)
        variants = [dict(id=name,wall_lamp=dict(spec,drop=i)) for i,name in enumerate(('direct','chain'))]
        node = dict(id='light',box=[[4,4,3],[5,6,3]],variants=variants)
        request = dict(**self.binding,nodes=[node],hosts={'wall':[[3,6,3],[3,6,3]]},
                       contacts=[dict(part='light',target='wall',face='west')],read_boxes=[[[3,0,3],[5,6,3]]])
        result = search_details(self.root,request)
        choices = {row['choices']['light']:row for row in result['candidates']}
        self.assertEqual(set(choices),{'direct','chain'},result['issues'])
        self.assertNotEqual(choices['direct']['shape_sha256'],choices['chain']['shape_sha256'])
        proof, = choices['chain']['wall_lamp_checks']
        self.assertEqual(proof['arm'],[[4,6,3],[5,6,3]])
        self.assertEqual(proof['fixtures'][0]['clearance'],3)
        self.assertEqual(proof['fixtures'][0]['lantern'],[5,4,3])
        self.model.put((3,6,3),'stone_brick_slab')
        self.persist(set())
        denied = search_details(self.root,dict(request,**self.binding))
        self.assertFalse(denied['candidates'])
        self.assertEqual({row['code'] for row in denied['issues']},{'WALL_LAMP_UNBACKED'})

    def test_rain_chain_reuses_eave_height_and_rejects_an_unbacked_mouth(self):
        self.model = Volume((12,9,10))
        self.model.box((0,0,0),(11,0,9),'stone')
        self.model.box((5,1,3),(5,6,6),'stone')
        self.model.box((6,6,3),(6,6,6),'spruce_slab')
        self.persist(set())
        gutter = [[6,6,3],[6,6,6]]
        variants = [dict(id=f'drop{z}',rain_chain=dict(gutter=gutter,mouth=[6,6,z],floor_y=0,face='east'))
                    for z in (4,5)]
        node = dict(id='rain',box=[[6,1,3],[6,6,6]],replace=[[6,6,z] for z in range(3,7)],variants=variants)
        request = dict(**self.binding,nodes=[node],hosts={'fascia':[[5,5,3],[5,6,6]]},
                       contacts=[dict(part='rain',target='fascia',face='west')],read_boxes=[[[5,0,3],[6,6,6]]])
        result = search_details(self.root,request)
        choices = {row['choices']['rain']:row for row in result['candidates']}
        self.assertEqual(set(choices),{'drop4','drop5'},result['issues'])
        self.assertNotEqual(choices['drop4']['shape_sha256'],choices['drop5']['shape_sha256'])
        proof, = choices['drop4']['rain_chain_checks']
        self.assertEqual(proof['mount_host'],[5,5,4])
        self.assertEqual(proof['footing'],[6,0,4])
        self.assertEqual(proof['chain_links'],3)
        self.assertEqual(len(proof['gutter']),4)
        with self.assertRaisesRegex(ValueError,'read scope'):
            search_details(self.root,dict(request,read_boxes=[[[5,1,3],[6,6,6]]]))

        self.model.put((5,5,4),'air')
        self.persist(set())
        denied = search_details(self.root,dict(request,**self.binding))
        self.assertEqual([row['choices']['rain'] for row in denied['candidates']],['drop5'])
        failure, = denied['issues']
        self.assertEqual((failure['code'],failure['position']),('RAIN_CHAIN_MOUNT_UNBACKED',[5,5,4]))

    def test_sill_seat_checks_both_faces_and_keeps_the_low_seat_between_jambs(self):
        self.model = Volume((12,8,10))
        self.model.box((0,0,0),(11,0,9),'stone')
        self.model.box((4,1,2),(4,4,8),'stone')
        self.model.box((5,2,3),(5,2,7),'stone_brick_slab')
        for z in (3,7):
            self.model.put((5,1,z),'spruce_stairs[facing=west,half=top,shape=straight,waterlogged=false]')
            self.model.put((5,3,z),'stripped_spruce_log[axis=y]')
        self.persist({(5,2,3)})
        spec = dict(jambs=[[5,3,3],[5,3,7]],face='east')
        write = [[5,2,3],[5,2,7]]
        node = dict(id='sill',box=write,replace=[[5,2,3],[5,2,7]],
                    variants=[dict(id=style,sill_seat=dict(spec,profile=style)) for style in ('solid','stepped')])
        request = dict(**self.binding,nodes=[node],hosts={'wall':[[4,2,3],[4,2,7]]},
                       contacts=[dict(part='sill',target='wall',face='west')],read_boxes=[[[4,1,2],[6,3,8]]])
        result = search_details(self.root,request)
        choices = {row['choices']['sill']:row for row in result['candidates']}
        self.assertEqual(set(choices),{'solid','stepped'},result['issues'])
        self.assertNotEqual(choices['solid']['shape_sha256'],choices['stepped']['shape_sha256'])
        for choice,count in [('solid',4),('stepped',2)]:
            result = choices[choice]
            self.assertEqual([row['pos'] for row in result['patches']],[[5,2,3],[5,2,7]])
            self.assertTrue(result['patches'][0]['after'][1])
            proof, = result['sill_seat_checks']
            self.assertEqual([j['lower_half_faces'] for j in proof['joints']],[4,4])
            self.assertEqual([j['upper_half_faces'] for j in proof['joints']],[count,count])
        with self.assertRaisesRegex(ValueError,'read scope'):
            search_details(self.root,dict(request,read_boxes=[write]))

        self.model.put((5,1,3),'stone_brick_slab[type=bottom]')
        self.persist({(5,2,3)})
        denied = search_details(self.root,dict(request,**self.binding))
        self.assertFalse(denied['candidates'])
        self.assertEqual({row['code'] for row in denied['issues']},{'SILL_SEAT_CONTACT_MISSING'})
        self.assertEqual(denied['issues'][0]['backing'],[5,1,3])

    def test_glazing_search_binds_real_shape_repairs_sill_and_preserves_wall_ownership(self):
        self.model = Volume((12, 9, 10))
        self.model.box((0,0,0), (11,0,9), 'stone')
        self.model.box((2,2,4), (8,6,4), 'stone_bricks')
        opening = [[3,3,4],[7,5,4]]
        self.model.box(*opening, 'glass')
        self.model.box((3,2,4), (7,2,4), 'stone_brick_slab[type=bottom]')
        positions = {(x,y,4) for x in range(3,8) for y in range(2,6)}
        self.persist(positions)
        glazing = dict(opening=opening,face='north')
        fixed = dict(glazing,sill_material='stone_brick_slab[type=double]')
        variants = [dict(id='gap',glazing_panel=glazing),dict(id='clear',glazing_panel=fixed),
                    dict(id='gray',glazing_panel=dict(fixed,material='light_gray_stained_glass_pane')),
                    dict(id='split',glazing_panel=dict(fixed,mullions=[2]))]
        write = [[3,2,4],[7,5,4]]
        node = dict(id='bay',box=write,replace=[list(p) for p in sorted(positions)],variants=variants)
        request = dict(**self.binding,nodes=[node],hosts={},contacts=[],read_boxes=[[[2,2,3],[8,6,5]]],
                       selection='diverse',allow_material_variants=True)
        result = search_details(self.root,request)
        options = {r['choices']['bay']:r for r in result['candidates']}
        self.assertEqual(set(options), {'clear','gray','split'})
        for row in options.values():
            proof = row['validation']['fixture_support']
            self.assertEqual(proof['checked_fixtures'], 0)
            self.assertGreater(proof['local_only_new_fixtures'], 0)
        self.assertEqual(options['clear']['shape_sha256'], options['gray']['shape_sha256'])
        self.assertNotEqual(options['gray']['shape_sha256'], options['split']['shape_sha256'])
        self.assertTrue(all(row['after'][1] and tuple(row['pos']) in positions
                            for row in options['gray']['patches']))
        self.assertEqual(len(options['split']['glazing_panel_checks'][0]['sill_positions']),5)
        failure, = [row for row in result['issues'] if row['variant']=='gap']
        self.assertEqual(failure['code'],'GLAZING_FRAME_MISSING')
        self.assertEqual(failure['neighbour'],[3,2,4])
        with self.assertRaisesRegex(ValueError,'read scope'):
            search_details(self.root,dict(request,read_boxes=[write]))
        unapproved = dict(node,replace=[list(p) for p in sorted(positions) if p[1]!=2])
        denied = search_details(self.root,dict(request,nodes=[unapproved]))
        self.assertFalse(denied['candidates'])
        self.assertTrue(any(row['code']=='HOST_OCCUPIED' for row in denied['issues']))


    def test_recessed_glazing_requires_declared_infill_and_protects_reveal_destinations(self):
        self.model = Volume((12,9,11))
        self.model.box((0,0,0),(11,0,10),'stone')
        self.model.box((3,1,6),(9,7,6),'stone_bricks')
        opening = [[5,4,6],[7,4,6]]
        replace = [[x,4,6] for x in range(5,8)]
        self.persist(tuple(map(tuple,replace)))
        spec = dict(opening=opening,face='south',reveal=dict(depth=1,infill='stone_bricks'))
        one = dict(id='shallow',glazing_panel=spec)
        two = dict(id='deep',glazing_panel=dict(spec,reveal=dict(spec['reveal'],depth=2)))
        node = dict(id='reveal',box=[[4,3,4],[8,5,6]],variants=[one,two],replace=replace)
        request = dict(**self.binding,nodes=[node],hosts={},contacts=[],read_boxes=[[[4,3,3],[8,5,6]]])
        options = {row['choices']['reveal']:row for row in search_details(self.root,request)['candidates']}
        self.assertEqual(set(options),{'shallow','deep'})
        for key,depth in (('shallow',1),('deep',2)):
            row = options[key]
            proof, = row['glazing_panel_checks']
            self.assertEqual(proof['reveal']['depth'],depth)
            self.assertEqual(proof['opening'][0],[5,4,6-depth])
            self.assertEqual(row['validation']['fixture_support']['checked_fixtures'],3)
            cleared = [p for p in row['patches'] if p['pos'] in replace]
            self.assertEqual(len(cleared),3)
            self.assertTrue(all(p['before'][1] and p['after']==['minecraft:air',False] for p in cleared))
        denied = search_details(self.root,dict(request,nodes=[dict(node,replace=[])]))
        self.assertEqual({row['code'] for row in denied['issues']},{'HOST_OCCUPIED'})
        wrong = dict(spec,reveal=dict(spec['reveal'],infill='granite'))
        failure = search_details(self.root,dict(request,nodes=[dict(node,variants=[dict(one,glazing_panel=wrong)])]))
        self.assertEqual(failure['issues'][0]['code'],'GLAZING_REVEAL_NOT_CLEAR')
        self.model.put((5,3,5),'granite')
        self.persist(tuple(map(tuple,replace)))
        request.update(self.binding)
        failure = search_details(self.root,request)
        self.assertEqual({row['code'] for row in failure['issues']},{'GLAZING_REVEAL_LINING_BLOCKED'})


    def test_recessed_glazing_moves_inside_on_all_four_faces(self):
        from nbt_building.detail_glazing import plan_glazing_panel, verify_glazing_panel, compile_glazing_panel

        for face,axis,outward in (('north',2,-1),('south',2,1),('west',0,-1),('east',0,1)):
            with self.subTest(face=face):
                tangent = 2-axis
                lo, hi = [5,4,5], [5,4,5]
                hi[tangent] += 2
                model = Volume((12,9,12))
                shell_lo,shell_hi = [5,3,5],[5,5,5]
                shell_lo[tangent] -= 1
                shell_hi[tangent] += 3
                model.box(shell_lo,shell_hi,'stone_bricks')
                spec = dict(opening=[lo,hi],face=face,reveal=dict(depth=2,infill='stone_bricks'))
                effect = compile_glazing_panel(spec)
                proposed = plan_glazing_panel(model,spec)
                after = Volume(model.size)
                after.blocks = dict(model.blocks)
                for pos,value in proposed['states'].items():
                    after.put(pos,value)
                proof, issue = verify_glazing_panel(model,after,effect)
                self.assertIsNone(issue)
                self.assertEqual(proof['opening'][0][axis],5-2*outward)
                self.assertEqual(proof['reveal']['wall_opening'],[lo,hi])
                self.assertEqual(proof['reveal']['recess_cells'],6)

    def test_variant_feedback_measures_fractional_glazing_toward_a_saved_target(self):
        baseline, current, target = (Volume((5,5,5)) for _ in range(3))
        p = (2,2,2)
        pane = '[east=true,north=false,south=false,west=true]'
        baseline.put(p,'glass')
        current.put(p,'glass')
        target.put(p,'glass_pane'+pane)
        variants = {'tint':{p:('light_gray_stained_glass_pane'+pane,True)}}
        proof = verify_variant_geometry(baseline,current,target,[[0,0,0],[4,4,4]],variants)['tint']
        self.assertEqual((proof['status'],proof['before_half_cells'],proof['after_half_cells']),('toward_target',7,0))
        self.assertEqual(proof['improvements'],[dict(position=list(p),half_cells=7)])


    def test_edge_guard_rechecks_ground_and_that_no_unexpected_arm_connects(self):
        self.model = Volume((12,7,12))
        self.model.box((0,0,0),(7,0,11),'stone')
        self.persist()
        spec = dict(y=0,points=[[8,3],[8,7]],profile='baluster')
        node = dict(id='guard',box=[[8,0,3],[8,2,7]],variants=[dict(id='wood',edge_guard=spec)])
        request = dict(self.binding,nodes=[node],hosts={'floor':[[7,0,3],[7,0,7]]},
                       contacts=[dict(part='guard',target='floor',face='west')])
        candidate, = search_details(self.root,request)['candidates']
        proof, = candidate['edge_guard_checks']
        self.assertEqual((proof['fixture_columns'],proof['substrate_contacts']),(3,5))
        self.model.put((9,1,5),'stone_bricks')
        self.persist()
        request.update(self.binding)
        result = search_details(self.root,request)
        issue, = result['issues']
        self.assertEqual(issue['code'],'EDGE_GUARD_FENCE_LINK')
        self.assertEqual(issue['neighbour'],[9,1,5])

    def test_courtyard_planter_keeps_seat_and_leaves_on_existing_full_footing(self):
        from nbt_building.courtyard_planter import compile_courtyard_planter

        self.model = Volume((15,7,13))
        self.model.box((0,0,0),(14,0,12),'stone')
        self.persist()
        leaves = dict(position=[8,5],leaves='flowering_azalea_leaves',height=2)
        spec = dict(rectangle=[[6,4],[10,7]],y=0,seat_face='west',planting=[leaves])
        effect = compile_courtyard_planter(spec)
        self.assertEqual(effect['seat'],[[5,1,5],[5,1,6]])
        self.assertTrue(all('persistent=true' in value for pos,value in effect['blocks'] if (pos[0],pos[2])==(8,5) and pos[1]>0))
        node = dict(id='garden',box=[[5,0,4],[10,2,7]],replace=[p for p,_ in effect['blocks'] if p[1]==0],
                    variants=[dict(id='raised',courtyard_planter=spec)])
        request = dict(self.binding,nodes=[node],hosts={'edge':[[6,0,4],[6,0,7]]},
                       contacts=[dict(part='garden',target='edge',face='any')])
        candidate, = search_details(self.root,request)['candidates']
        proof, = candidate['courtyard_planter_checks']
        self.assertEqual(proof['leaf_cells'],2)
        self.assertEqual(proof['footing_cells'],22)
        self.model.put((10,0,5),'stone_brick_slab[type=bottom]')
        self.persist()
        request.update(self.binding)
        blocked = search_details(self.root,request)
        self.assertIn('PLANTER_FOOTING_MISSING',{row['code'] for row in blocked['issues']})
        with self.assertRaisesRegex(ValueError,'distinct interior'):
            compile_courtyard_planter(dict(spec,planting=[leaves,leaves]))

    def test_floor_inlay_preserves_full_floor_support_and_rejects_substrate_holes(self):
        self.model = Volume((10,7,9))
        self.model.box((0,0,0),(9,0,8),'spruce_planks')
        layout = dict(y=0,rectangle=[[3,3],[5,5]],materials=dict(
                        field='cyan_terracotta',edge='polished_andesite',corner='chiseled_stone_bricks'))
        compiled = compile_floor_inlay(layout)
        self.assertEqual(compiled['roles'],dict(corner=4,edge=4,field=1))
        node = dict(id='panel',box=[[3,0,3],[5,0,5]],replace=[p for p,_ in compiled['blocks']],
                    variants=[dict(id='inlay',floor_inlay=layout)])
        def run():
            self.persist()
            return search_details(self.root,dict(**self.binding,nodes=[node],hosts={'base':[[2,0,3],[2,0,5]]},
                                  contacts=[dict(part='panel',target='base',face='west')]))
        positive, = run()['candidates']
        self.assertEqual(positive['floor_inlay_checks'][0]['flush_blocks'],9)
        self.model.put((4,0,4),'air')
        failure = run()
        self.assertFalse(failure['candidates'])
        finding, = [row for row in failure['issues'] if row['code']=='FLOOR_INLAY_NO_FULL_SUBSTRATE']
        self.assertEqual(finding['position'],[4,0,4])
        with self.assertRaisesRegex(ValueError,'orthogonal'):
            compile_floor_inlay(dict(y=0,ribbon=dict(points=[[0,0],[2,2]],width=3),materials=layout['materials']))


    def test_door_landing_has_two_half_steps_and_a_wider_flat_approach(self):
        from nbt_building.detail_door_hood import compile_door_hood, verify_door_hood

        openings = dict(north=[[4,2,7],[6,5,7]],south=[[4,2,6],[6,5,6]],
                        west=[[7,2,4],[7,5,6]],east=[[6,2,4],[6,5,6]])
        for face,bounds in openings.items():
            with self.subTest(face=face):
                room = Volume((14,10,14))
                spec = dict(opening=bounds,face=face,landing=dict(tread_depth=2,apron=1))
                effect = compile_door_hood(spec)
                for pos,value in effect['blocks']:
                    room.put(pos,value)
                for _,host in effect['pads']:
                    room.put(host,'stone_bricks')
                report, failure = verify_door_hood(room,effect)
                self.assertIsNone(failure)
                proof = report['landing']
                self.assertEqual([p[1] for p in proof['poses']],[1,1.5,2,2])
                self.assertEqual([path['clearance_width'] for path in proof['paths']],[.6,.6,1.2])
                x,y,z = proof['poses'][0]
                room.put((int(x),int(y),int(z)),'stone')
                _, issue = verify_door_hood(room,effect)
                self.assertEqual(issue['code'],'DOOR_LANDING_ROUTE_FAILED')
        with self.assertRaisesRegex(ValueError,'dry supporting shape'):
            compile_door_hood(dict(opening=openings['north'],face='north',
                                  landing=dict(materials={'tread':'stone_brick_slab[type=top]'})))

    def test_generated_ceiling_requires_both_sockets_even_with_one_declared_host(self):
        self.model = Volume((12,9,10))
        self.model.box((0,0,0),(11,0,9),'stone')
        for x in (2,9):
            self.model.box((x,1,5),(x,7,5),'stone')
        self.persist()
        main = dict(start=[3,7,5],end=[8,7,5])
        variants = [dict(id='inset',ceiling_frame=dict(main,start=[4,7,5])),
                    dict(id='spans',ceiling_frame=dict(main,corbel='spruce_stairs'))]
        node = dict(id='beam',box=[[3,6,5],[8,7,5]],variants=variants)
        request = dict(**self.binding,nodes=[node],hosts={'east':[[9,6,5],[9,7,5]]},
                       contacts=[dict(part='beam',target='east',face='east')])
        report = search_details(self.root,request)
        candidate, = report['candidates']
        proof, = candidate['ceiling_frame_checks']
        self.assertEqual(proof['variant'],'spans')
        self.assertEqual(len(proof['bearings']),4)
        failure, = [row for row in report['issues'] if row['code']=='CEILING_SOCKET_UNBACKED']
        self.assertEqual(failure['variant'],'inset')
        self.assertEqual(failure['socket'],[3,7,5])
        with self.assertRaisesRegex(ValueError,'exceed the detail read scope'):
            search_details(self.root,dict(request,read_boxes=[[[3,6,5],[9,7,5]]]))

    def test_door_hood_half_steps_connect_to_both_pads_on_all_faces(self):
        from nbt_building.detail_search import _half_cells, _pieces
        for face, opening in (
                ('north', [[4,2,6],[7,5,6]]), ('south', [[4,2,6],[7,5,6]]),
                ('west', [[6,2,4],[6,5,7]]), ('east', [[6,2,4],[6,5,7]])):
            for projection in range(2,5):
                with self.subTest(face=face, projection=projection):
                    roof = compile_door_hood(dict(opening=opening, face=face, projection=projection))
                    occupied = _half_cells({tuple(pos): (value,False) for pos,value in roof['blocks']},'hood')
                    self.assertEqual(len(list(_pieces(occupied))),1)
                    self.assertEqual(len(roof['pads']),2)
                    self.assertFalse(any(self._inside_test(pos,roof['approach']) for pos,_ in roof['blocks']))

    @staticmethod
    def _inside_test(pos, bounds):
        return all(a<=coordinate<=b for a,coordinate,b in zip(bounds[0],pos,bounds[1]))

    def test_door_hood_rejects_a_single_pad_and_blocks_in_existing_doorway(self):
        self.model = Volume((9, 10, 8))
        self.model.box((0,0,0),(8,0,7),'stone')
        self.model.put((2,5,5),'stone')
        self.persist()
        recipe = dict(opening=[[3,1,5],[5,4,5]],face='north')
        node = dict(id='hood',box=[[2,5,3],[6,6,4]],variants=[dict(id='shed',door_hood=recipe)])

        def run():
            return search_details(self.root,dict(**self.binding,nodes=[node],hosts={'beam':[[2,5,5],[6,5,5]]},
                                  contacts=[dict(part='hood',target='beam',face='south')]))

        self.assertIn('DOOR_HOOD_PAD_UNBACKED',{issue['code'] for issue in run()['issues']})
        self.model.put((6,5,5),'stone')
        self.model.put((4,2,4),'stone')
        self.persist()
        self.assertIn('DOOR_HOOD_APPROACH_BLOCKED',{issue['code'] for issue in run()['issues']})
        self.model.put((4,2,4),'air')
        self.persist()
        candidate, = run()['candidates']
        self.assertEqual(len(candidate['door_hood_checks'][0]['pads']),2)

    def test_book_wall_can_recess_inner_posts_with_only_outer_posts_projected(self):
        book_wall = compile_book_wall(dict(start=[2,1,4], end=[8,1,4], face='north',
                                          bays=[dict(width=2,tiers=1), dict(width=2,tiers=2)],
                                          post_projection=1, projected_posts='outer'))
        positions = {tuple(position) for position, _ in book_wall['blocks']}
        self.assertIn((2,1,3), positions)
        self.assertIn((8,1,3), positions)
        self.assertIn((5,1,4), positions)
        self.assertNotIn((5,1,3), positions)

    def test_book_wall_checks_existing_glazing_and_residual_blocks_above_low_variant(self):
        self.model = Volume((9, 7, 8))
        self.model.box((0, 0, 0), (8, 0, 7), 'stone')
        self.model.put((4, 3, 5), 'glass_pane')
        self.model.put((4, 3, 4), 'bookshelf')
        self.persist()
        recipe = dict(start=[2,1,4], end=[6,1,4], face='north', post_projection=1)
        books = dict(id='books', box=[[2,1,3],[6,4,4]], variants=[
            dict(id='low', book_wall=dict(recipe, bays=[dict(width=3, tiers=0)])),
            dict(id='tall', book_wall=dict(recipe, bays=[dict(width=3, tiers=2)])),
        ])
        request = dict(**self.binding, nodes=[books], hosts={'floor': [[2,0,3],[6,0,4]]},
                       contacts=[dict(part='books', target='floor', face='down')])
        blocked = search_details(self.root, request)
        self.assertEqual(blocked['status'], 'infeasible')
        self.assertIn(dict(code='BOOK_WALL_GLAZING_BLOCKED', part='books', variant='low',
                           position=[4,3,4], glazing=[4,3,5]), blocked['issues'])
        books['replace'] = [[4,3,4]]
        after = search_details(self.root, request)
        chosen, = after['candidates']
        self.assertEqual(chosen['choices'], {'books':'low'})
        self.assertEqual(chosen['book_wall_glazing'][0]['glazing_cells'], 1)
        with self.assertRaisesRegex(ValueError, 'exceed the detail read scope'):
            search_details(self.root, dict(request, read_boxes=[[[0,0,0],[8,6,4]]]))

    def test_reading_bay_rotates_bench_and_reserves_useful_clearance(self):
        layouts = (
            ('south', [2,1,2], [6,1,2], 'north', [4,1,4]),
            ('north', [6,1,6], [2,1,6], 'south', [4,1,4]),
            ('east', [2,1,2], [2,1,6], 'west', [4,1,4]),
            ('west', [6,1,6], [6,1,2], 'east', [4,1,4]),
        )
        for side, start, end, toward_desk, middle in layouts:
            with self.subTest(side=side):
                bay = compile_reading_bay(dict(start=start, end=end, seat_side=side, lamp_end='end'))
                self.assertEqual(bay['seat_face'], toward_desk)
                self.assertIn(middle, bay['seats'])
                self.assertEqual(len(bay['footwell']), 3)
                self.assertEqual(len(bay['passage']), 10)
                values = {tuple(pos): value for pos, value in bay['blocks']}
                self.assertFalse(any(tuple(pos) in values for pos in bay['footwell'] + bay['passage']))
                self.assertIn('facing='+side, values[tuple(middle)])
                self.assertIn('half=top', values[end[0], end[1]+1, end[2]])

    def test_reading_bay_rejects_obstructed_footwell_and_aisle_after_compilation(self):
        self.model = Volume((9, 7, 8))
        self.model.box((0, 0, 0), (8, 0, 7), 'stone')
        self.model.put((3, 1, 2), 'spruce_slab')
        self.model.put((3, 2, 3), 'stone')
        self.persist()
        bay = dict(id='reading', box=[[2,1,2], [4,2,4]], variants=[
            dict(id='trestle', reading_bay=dict(start=[2,1,2], end=[4,1,2], seat_side='south'))])
        request = dict(**self.binding, nodes=[bay], hosts={'floor': [[2,0,2],[4,0,4]]},
                       contacts=[dict(part='reading', target='floor', face='down')])
        for clearance, replacement in (('footwell', []), ('passage', [[3,1,2]])):
            bay['replace'] = replacement
            result = search_details(self.root, request)
            self.assertEqual(result['status'], 'infeasible')
            self.assertIn(clearance, [issue['area'] for issue in result['issues']
                                      if issue['code'] == 'READING_CLEARANCE_BLOCKED'])
        bay['replace'] = [[3,1,2], [3,2,3]]
        candidate, = search_details(self.root, request)['candidates']
        proof, = candidate['reading_clearance']
        self.assertEqual((proof['footwell_cells'], proof['passage_cells']), (1, 6))

    def test_reading_lectern_keeps_exact_support_and_reserves_its_overhang(self):
        self.model = Volume((10, 7, 9))
        self.model.box((0, 0, 0), (9, 0, 8), 'stone')
        spec = dict(start=[2,1,2], end=[6,1,2], seat_side='south', lectern_end='end')
        variant = dict(id='desk', reading_bay=spec)
        node = dict(id='reading', box=[[2,1,2],[6,2,4]], variants=[variant])
        request = dict(nodes=[node], hosts={'floor': [[2,0,2],[6,0,4]]},
                       contacts=[dict(part='reading', target='floor', face='down')])
        self.persist()
        result = search_details(self.root, self.binding | request)
        proof, = result['candidates'][0]['reading_clearance']
        self.assertEqual(proof['lectern'], dict(position=[6,2,2], face='south', support_half_faces=4))
        with self.assertRaisesRegex(ValueError, 'read scope'):
            search_details(self.root, self.binding | request | {'read_boxes': [node['box']]})
        self.model.put((6,3,2), 'spruce_slab[type=bottom]')
        self.persist()
        result = search_details(self.root, self.binding | request)
        self.assertEqual(result['status'], 'infeasible')
        self.assertIn('READING_LECTERN_TOP_BLOCKED', {row['code'] for row in result['issues']})
        with self.assertRaisesRegex(ValueError, 'distinct desk end'):
            compile_reading_bay(spec | {'lamp_end':'end'})

    def test_counter_rotates_recess_and_supports_worktop_while_lowering_service(self):
        from nbt_registry import effective
        layouts = (
            ('north', [2, 2, 4], [6, 2, 4], 'south', (6, 2, 6), 'west'),
            ('south', [6, 2, 4], [2, 2, 4], 'north', (2, 2, 2), 'east'),
            ('west', [4, 2, 2], [4, 2, 6], 'east', (6, 2, 6), 'north'),
            ('east', [4, 2, 6], [4, 2, 2], 'west', (2, 2, 2), 'south'),
        )
        for face, start, end, staff, tip, storage_face in layouts:
            with self.subTest(face=face):
                effect = compile_counter_run(dict(start=start, end=end, visitor_face=face, low_span=[1, 1],
                                                  return_length=2, raised_end='start'))
                values = {tuple(pos): value for pos, value in effect['blocks']}
                self.assertEqual(len(effect['blocks']), len(values))
                self.assertEqual(effect['staff_face'], staff)
                self.assertIn(tip, values)
                storage = effect['return_storage']
                self.assertEqual(storage['face'], storage_face)
                self.assertEqual(effective(values[tuple(storage['position'])])[1]['facing'], storage_face)
                low, _ = map(tuple, effect['low_face_box'])
                self.assertNotIn((low[0], low[1]+1, low[2]), values)
                stairs = [effective(value)[1] for value in values.values() if '_stairs' in value]
                self.assertEqual([(props['facing'], props['half']) for props in stairs], [(staff, 'top')])
                for x, y, z in effect['front_worktops']:
                    support, reason = collision_cells(values[x, y-1, z])
                    self.assertFalse(reason)
                    self.assertEqual(sum(cell[1] == 1 for cell in support), 4)
                self.assertEqual(len(collision_cells(values[start[0], start[1]+1, start[2]])[0]), 8)

    def test_counter_rejects_invalid_axes_offsets_and_unverified_materials(self):
        recipe = dict(start=[0, 2, 0], end=[4, 2, 0], visitor_face='north')
        for invalid in (dict(end=[4, 3, 0]), dict(visitor_face='east'), dict(return_length=True),
                        dict(low_span=[0, 1]), dict(materials=dict(post='lantern')),
                        dict(materials=dict(worktop='spruce_slab[type=top]'))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                compile_counter_run(dict(recipe, **invalid))

    def test_geometry_confirmation_scores_actual_half_cells_against_checkpoint(self):
        baseline, checkpoint, target = [Volume((4, 4, 4)) for _ in range(3)]
        first, second = (1, 2, 1), (2, 2, 1)
        bottom = ['minecraft:stone_slab[type=bottom]', False]
        top = ['minecraft:stone_slab[type=top]', False]
        for model in (checkpoint, target):
            model.put(first, bottom[0])
        target.put(second, bottom[0])
        result = verify_variant_geometry(baseline, checkpoint, target, [[1, 2, 1], [2, 2, 1]], {
            'toward': {first: bottom, second: bottom},
            'same': {second: bottom},
            'wrong_half': {first: bottom, second: top},
        })
        self.assertEqual(result['toward']['status'],'toward_target')
        self.assertEqual((result['same']['status'],result['same']['before_half_cells'],result['same']['after_half_cells']),
                         ('mixed_effect',4,4))
        self.assertEqual(result['same']['regressions'],[dict(position=list(first),half_cells=4)])
        self.assertEqual(result['same']['improvements'],[dict(position=list(second),half_cells=4)])
        self.assertEqual((result['wrong_half']['status'],result['wrong_half']['after_half_cells']),
                         ('away_from_target',8))

    def test_geometry_confirmation_cannot_trade_a_new_defect_for_a_larger_fix(self):
        baseline,checkpoint,target = [Volume((5,5,5)) for _ in range(3)]
        finished,missing = (1,2,1),(2,2,1)
        for model in (checkpoint,target):
            model.put(finished,'stone_slab[type=top]')
        target.put(missing,'stone')
        result = verify_variant_geometry(baseline,checkpoint,target,[[1,2,1],[2,2,1]],{
            'net_gain': {missing:('minecraft:stone',False)},
            'both': {missing:('minecraft:stone',False),finished:('minecraft:quartz_slab[type=top]',False)},
        })
        worse = result['net_gain']
        self.assertEqual((worse['status'],worse['before_half_cells'],worse['after_half_cells']),('mixed_effect',8,4))
        self.assertEqual((worse['resolved_half_cells'],worse['introduced_half_cells']),(8,4))
        self.assertEqual(result['both']['status'],'toward_target')

    def test_geometry_confirmation_detects_a_fractional_error_moving_within_one_block(self):
        baseline,checkpoint,target = [Volume((5,5,5)) for _ in range(3)]
        pos = (2,2,2)
        checkpoint.put(pos,'oak_trapdoor[facing=east,open=true]')
        candidate = 'minecraft:oak_trapdoor[facing=west,open=true]'
        result = verify_variant_geometry(baseline,checkpoint,target,[pos,pos],{'shift':{pos:(candidate,False)}})['shift']
        self.assertEqual((result['status'],result['before_half_cells'],result['after_half_cells']),('mixed_effect',1.5,1.5))
        self.assertEqual((result['introduced_half_cells'],result['resolved_half_cells']),(1.5,1.5))

    def test_geometry_confirmation_counts_world_cell_overlap_and_requires_readable_halo(self):
        baseline,checkpoint,target = [Volume((5,5,5)) for _ in range(3)]
        post,above = (2,1,2),(2,2,2)
        fence = 'oak_fence[east=false,north=false,south=false,west=false,waterlogged=false]'
        for model in (baseline,checkpoint,target):
            model.put(post,fence)
        for model in (baseline,checkpoint):
            model.put(above,'stone')
        variants = {'remove':{above:('minecraft:air',False)}}
        scored = verify_variant_geometry(baseline,checkpoint,target,[above,above],variants)['remove']
        self.assertEqual((scored['status'],scored['before_half_cells'],scored['after_half_cells']),
                         ('toward_target',7.75,0))
        self.assertEqual(scored['improvements'],[dict(position=list(above),half_cells=7.75)])
        denied = verify_variant_geometry(baseline,checkpoint,target,[above,above],variants,
                                         readable=lambda pos:pos==above)['remove']
        self.assertEqual((denied['status'],denied['unverified_examples']),('unverified_geometry',[list(above)]))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'nbt_models/standalone/host/v01/master/model.snbt'
        self.source.parent.mkdir(parents=True)
        (self.source.parents[1] / 'coordinates.json').write_text(json.dumps(dict(
            mode='standalone', openings=[], openings_policy='optional', require_enclosure=False,
            require_routes=True, start=[1.5, 1, 1.5], targets={'end': [7.5, 1, 1.5]})), encoding='utf8')
        self.model = Volume((9, 7, 8))
        self.model.box((0, 0, 0), (8, 0, 7), 'stone')
        self.model.put((3, 2, 4), 'stone_brick_slab')
        self.model.put((4, 2, 4), 'stone_brick_slab')
        self.model.put((5, 2, 2), 'stone')
        self.persist()

    def persist(self, walls=()):
        save_snbt(self.source, self.model, set(walls))
        self.binding = dict(source=str(self.source), source_sha256=file_hash(self.source))

    @staticmethod
    def variant(name, states):
        return dict(id=name, blocks=[[list(pos), material] for pos, material in states])

    def request(self):
        return dict(**self.binding, nodes=[
            dict(id='sill', box=[[3, 2, 3], [4, 2, 3]], variants=[
                self.variant('upper', [((3, 2, 3), 'stone_brick_slab[type=top]')]),
                self.variant('lower', [((3, 2, 3), 'stone_brick_slab')]),
                self.variant('wide', [((3, 2, 3), 'stone_brick_slab'), ((4, 2, 3), 'stone_brick_slab')])]),
        ], hosts={'wall': [[3, 2, 4], [4, 2, 4]]},
            contacts=[dict(part='sill', target='wall', face='south')])

    def hierarchy_request(self):
        self.model = Volume((14, 10, 10))
        self.model.box((0, 0, 0), (13, 0, 9), 'stone')
        self.model.box((1, 2, 7), (12, 8, 7), 'stone')
        self.persist()
        facade = [((x, 4, 6), 'stone') for x in (6, 7, 8)]
        nodes = [
            dict(id='window', box=[[2, 4, 6], [3, 4, 6]], variants=[
                self.variant('sill', [((2, 4, 6), 'stone_brick_slab'), ((3, 4, 6), 'stone_brick_slab')])]),
            dict(id='portal', box=[[6, 4, 5], [8, 6, 6]], variants=[
                self.variant('a_spike', facade + [((7, 4, 5), 'stone'), ((7, 5, 6), 'stone')]),
                self.variant('b_arch', facade + [((x, 4, 5), 'stone') for x in (6, 7, 8)]),
            ]),
            dict(id='eave', box=[[6, 6, 6], [8, 6, 6]], variants=[
                self.variant('drip', [((x, 6, 6), 'stone_brick_slab[type=top]') for x in (6, 7, 8)])]),
        ]
        top = dict(id='rise', face='north', a=dict(part='portal', metric='top', span_half=4),
                   b=dict(part='window', metric='top', span_half=4), min_half=1)
        reach = dict(id='depth', face='north', a=dict(part='portal', metric='front', span_half=4),
                     b=dict(part='window', metric='front', span_half=4), min_half=2)
        headroom = dict(id='headroom', face='north', a=dict(part='eave', metric='bottom', span_half=4),
                        b=dict(part='portal', metric='top', span_half=4), min_half=3)
        return dict(self.binding, nodes=nodes, hosts={'wall': [[1, 2, 7], [12, 8, 7]]},
                    contacts=[dict(part=row['id'], target='wall', face='south') for row in nodes],
                    design_checks=[top, reach, headroom])

    def test_hierarchy_uses_occupied_half_heights_and_rejects_a_narrow_projection(self):
        request = self.hierarchy_request()
        result = search_details(self.root, request)
        candidate, = result['candidates']
        self.assertEqual(candidate['choices']['portal'], 'b_arch')
        measured = {row['id']: row for row in candidate['design_checks']}
        self.assertEqual(measured['rise']['difference_half'], 1)
        self.assertEqual(measured['depth']['difference_half'], 2)
        self.assertEqual(measured['headroom']['difference_half'], 3)
        issue = next(row for row in result['issues'] if row['code'] == 'DESIGN_RULE_CONFLICT')
        self.assertEqual((issue['check'], issue['difference_half']), ('depth', 0))
        self.assertEqual(len(search_details(self.root, dict(request, design_checks=[]))['candidates']), 2)

    def test_hierarchy_does_not_extrapolate_an_unmeasured_lintel_or_read_other_parts(self):
        request = self.hierarchy_request()
        request['design_checks'][0]['a']['span_half'] = 9
        result = search_details(self.root, request)
        self.assertEqual(result['status'], 'infeasible')
        self.assertIn('DESIGN_MEASUREMENT_EMPTY', {row['code'] for row in result['issues']})
        request['design_checks'][0]['a']['box'] = [[6, 4, 5], [10, 6, 7]]
        with self.assertRaisesRegex(ValueError, 'outside its node'):
            search_details(self.root, request)

    def window_surround(self, face='north'):
        self.model = Volume((12, 9, 10))
        self.model.box((0, 0, 0), (11, 0, 9), 'stone')
        if face == 'north':
            opening, wall = [[3, 3, 6], [5, 5, 6]], [[2, 1, 6], [6, 7, 6]]
            write, inward, sill = [[2, 1, 4], [6, 7, 5]], 'south', (4, 2, 5)
        else:
            opening, wall = [[8, 3, 2], [8, 5, 7]], [[8, 1, 1], [8, 7, 8]]
            write, inward, sill = [[9, 1, 1], [10, 7, 8]], 'west', (9, 2, 4)
        self.model.box(*wall, 'stone_bricks')
        self.model.box(*opening, 'glass')
        self.persist()
        variants = [dict(id=key, window_bay=dict(opening=opening, face=face, profile=key))
                    for key in ('lintel', 'cornice', 'corbelled')]
        return dict(self.binding, nodes=[dict(id='frame', box=write, variants=variants)], hosts={'wall': wall},
                    contacts=[dict(part='frame', target='wall', face=inward)]), opening, sill

    def test_generated_windows_scale_and_rotate_while_preserving_the_existing_opening(self):
        spans = []
        for face in ('north', 'east'):
            with self.subTest(face=face):
                request, opening, sill = self.window_surround(face)
                original = file_hash(self.source)
                result = search_details(self.root, request)
                self.assertEqual({row['choices']['frame'] for row in result['candidates']}, {'lintel', 'cornice', 'corbelled'})
                self.assertEqual(len({row['shape_sha256'] for row in result['candidates']}), 3)
                effect = next(row for row in result['candidates'] if row['choices']['frame'] == 'cornice')
                positions = {tuple(row['pos']): row['after'][0] for row in effect['patches']}
                self.assertEqual(effective(positions[sill])[1]['type'], 'bottom')
                stairs = [effective(state)[1] for state in positions.values() if '_stairs' in state]
                self.assertEqual({row['facing'] for row in stairs}, {request['contacts'][0]['face']})
                self.assertEqual(result['generated_windows'][0]['opening'], opening)
                self.assertEqual(file_hash(self.source), original)
                spans.append(len(effect['patches']))
        self.assertGreater(spans[1], spans[0])

    def test_generated_window_reports_local_limits_and_preserves_projection_on_repair(self):
        request, _, sill = self.window_surround()
        request['nodes'][0]['box'][0][2] = 5
        request['nodes'][0]['variants'][0]['window_bay']['sill_material'] = 'stone_brick_slab[type=top]'
        result = search_details(self.root, request)
        candidate, = result['candidates']
        self.assertEqual(candidate['choices']['frame'], 'lintel')
        edits = {tuple(row['pos']): row['after'][0] for row in candidate['patches']}
        self.assertEqual(effective(edits[sill])[1]['type'], 'top')
        self.assertEqual({row['variant'] for row in result['issues'] if row['code'] == 'WINDOW_BAY_OUT_OF_SCOPE'},
                         {'cornice', 'corbelled'})
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][:1]
        request['nodes'][0]['replace'] = [[4, 4, 5]]
        self.model.put((4, 4, 5), 'glass')
        self.persist()
        request.update(self.binding)
        report = search_details(self.root, request)
        self.assertTrue(any(row['code'] == 'PROTECTED_POSITION' for row in report['issues']))

    def test_generated_window_rejects_a_solid_wall_or_an_unreadable_aperture(self):
        request, opening, _ = self.window_surround()
        self.model.put(tuple(opening[0]), 'stone_bricks')
        self.persist()
        request.update(self.binding)
        self.assertIn('WINDOW_APERTURE_OBSTRUCTED', {row['code'] for row in search_details(self.root, request)['issues']})
        request['read_boxes'] = [[[2, 1, 4], [6, 7, 5]]]
        with self.assertRaisesRegex(ValueError, 'read scope'):
            search_details(self.root, request)

    def test_window_expansion_obeys_the_same_block_budget_as_inline_variants(self):
        request, _, _ = self.window_surround()
        working = WorkingModel.open(self.root, self.source, source_sha256=self.binding['source_sha256'])
        with self.assertRaisesRegex(ValueError, 'Expanded detail domains exceed'):
            search_bound_details(working, request, inline_block_limit=10)
        request['nodes'][0]['variants'][0]['blocks'] = []
        with self.assertRaisesRegex(ValueError, 'cannot also declare blocks'):
            search_bound_details(working, request)

    def eave_outline(self):
        self.model = Volume((16, 10, 16))
        self.model.box((0, 0, 0), (15, 0, 15), 'stone')
        outline = [[3, 3], [12, 3], [12, 7], [8, 7], [8, 12], [3, 12]]
        for x1, z1, x2, z2 in ((3, 3, 11, 6), (3, 7, 7, 11)):
            self.model.box((x1, 5, z1), (x2, 6, z2), 'stone_bricks')
        self.persist()
        return dict(self.binding, nodes=[dict(id='eave', box=[[1, 5, 1], [13, 6, 13]], variants=[
            dict(id=profile, eave_run=dict(outline=outline, y=6, profile=profile))
            for profile in ('drip', 'fascia', 'bracketed')])],
            hosts={'anchor': [[3, 5, 3], [3, 6, 3]]}, contacts=[dict(part='eave', target='anchor', face='any')])

    def test_eave_run_keeps_concave_and_convex_corners_and_checks_all_wall_runs(self):
        request = self.eave_outline()
        result = search_details(self.root, request, limits={'max_changed_positions': 500})
        self.assertEqual({row['choices']['eave'] for row in result['candidates']}, {'drip', 'fascia', 'bracketed'})
        self.assertEqual(len({row['shape_sha256'] for row in result['candidates']}), 3)
        for row in result['generated_eaves']:
            self.assertEqual(row['convex_corners'], 5)
            self.assertEqual(row['concave_corners'], 1)
        detailed = next(row for row in result['candidates'] if row['choices']['eave'] == 'bracketed')
        self.assertEqual(len(detailed['eave_backing'][0]['runs']), 6)
        self.assertTrue(all(run['contact_half_faces'] > 0 for run in detailed['eave_backing'][0]['runs']))
        changes = {tuple(row['pos']): row['after'][0] for row in detailed['patches']}
        self.assertIn((9, 6, 8), changes)
        self.assertNotIn((13, 6, 11), changes)
        from nbt_building.detail_eaves import compile_eave_run
        for variant in request['nodes'][0]['variants']:
            specification = variant['eave_run']
            reversed_spec = dict(specification, outline=list(reversed(specification['outline'])))
            self.assertEqual(compile_eave_run(specification, self.model.size)['blocks'],
                             compile_eave_run(reversed_spec, self.model.size)['blocks'])

    def test_eave_run_rejects_a_deep_notch_that_would_close_and_reports_an_unbacked_run(self):
        request = self.eave_outline()
        self.model.box((11, 5, 3), (11, 6, 6), 'air')
        self.persist()
        request.update(self.binding)
        result = search_details(self.root, request, limits={'max_changed_positions': 500})
        self.assertEqual(result['status'], 'infeasible')
        self.assertTrue(any(row['code'] == 'EAVE_UNANCHORED_RUN' for row in result['issues']))
        request = self.eave_outline()
        self.model.box((11, 5, 4), (11, 6, 5), 'air')
        self.persist()
        request.update(self.binding)
        for variant in request['nodes'][0]['variants']:
            variant['eave_run']['max_unbacked_span'] = 1
        failure = search_details(self.root, request, limits={'max_changed_positions': 500})
        self.assertTrue(any(row['code'] == 'EAVE_BACKING_GAP' and row['longest_unbacked'] == 2
                            for row in failure['issues']))
        request = self.eave_outline()
        outline = [[3, 3], [12, 3], [12, 12], [9, 12], [9, 7], [6, 7], [6, 12], [3, 12]]
        for variant in request['nodes'][0]['variants']:
            variant['eave_run']['outline'] = outline
        result = search_details(self.root, request, limits={'max_changed_positions': 500})
        self.assertIn('EAVE_PINCH', {row['code'] for row in result['issues']})

    def test_generated_eave_reads_and_reports_an_existing_perpendicular_stair(self):
        request = self.eave_outline()
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][-1:]
        limits = {'max_changed_positions': 500}
        candidate, = search_details(self.root, request, limits=limits)['candidates']
        values = {tuple(row['pos']): row['after'][0] for row in candidate['patches']}
        origin, props = next((pos, effective(value)[1]) for pos, value in values.items() if '_stairs' in value)
        from nbt_collision import FACING
        dx, dz = FACING[props['facing']]
        neighbor = (origin[0]-dx, origin[1], origin[2]-dz)
        self.assertNotIn(neighbor, values)
        facing = 'east' if dz else 'north'
        self.model.put(neighbor, f'spruce_stairs[facing={facing},half=top]')
        self.persist()
        request.update(self.binding)
        report = search_details(self.root, request, limits=limits)
        self.assertTrue(any(row['code'] == 'EAVE_STAIR_NEIGHBOR_CONFLICT' for row in report['issues']))
        request['read_boxes'] = [[[2, 5, 2], [12, 6, 12]]]
        with self.assertRaisesRegex(ValueError, 'Eave backing and bracket neighbors'):
            search_details(self.root, request, limits=limits)

    def test_search_uses_exact_half_cell_contact_and_is_deterministic(self):
        request = self.request()
        report = search_details(self.root, request)
        self.assertEqual(report, search_details(self.root, request))
        self.assertEqual([row['choices']['sill'] for row in report['candidates']], ['lower', 'wide'])
        self.assertEqual(report['issues'][0]['code'], 'DISCONNECTED')
        self.assertEqual(report['issues'][0]['position'], [3, 2, 3])
        self.assertTrue(all(row['validation']['block_states'] for row in report['candidates']))
        self.assertEqual(file_hash(self.source), self.binding['source_sha256'])

    def test_material_alternatives_are_explicitly_enabled_and_preserve_shape_identity(self):
        request = self.request()
        request['nodes'][0]['variants'] = [
            self.variant('brick', [((3, 2, 3), 'stone_brick_slab')]),
            self.variant('stone', [((3, 2, 3), 'stone_slab[type=bottom]')])]
        self.assertEqual(len(search_details(self.root, request)['candidates']), 1)
        result = search_details(self.root, dict(request, allow_material_variants=True))
        self.assertEqual(len({row['candidate_sha256'] for row in result['candidates']}), 2)
        self.assertEqual(len({row['shape_sha256'] for row in result['candidates']}), 1)

    def service_request(self):
        low = [((x, 1, 4), 'spruce_planks') for x in range(3, 6)] + [
            ((x, 2, 4), 'spruce_slab[type=bottom]') for x in range(3, 6)]
        high = low[0:3] + [((x, 2, 4), 'spruce_slab[type=top]' if x == 4 else 'spruce_planks')
                           for x in range(3, 6)]
        front = dict(id='visitor', part='counter', box=[[3, 2, 4], [5, 2, 4]], face='north',
                     feet=[4.5, 1, 3.5], height=1.25, max_distance=1)
        staff = dict(front, id='staff', face='south', feet=[4.5, 1, 5.5], start=[6.5, 1, 5.5])
        return dict(**self.binding, nodes=[dict(id='counter', box=[[3, 1, 4], [5, 2, 4]], variants=[
                         self.variant('wrong_half', high), self.variant('service', low)])],
                    hosts={'floor': [[3, 0, 4], [5, 0, 4]]},
                    contacts=[dict(part='counter', target='floor', face='down')], use_stops=[front, staff])

    def test_actual_working_height_and_both_sides_are_required(self):
        for x in (3, 4):
            self.model.put((x, 2, 4), 'air')
        self.persist()
        request = self.service_request()
        result = search_details(self.root, request)
        self.assertEqual([row['choices']['counter'] for row in result['candidates']], ['service'])
        candidate, = result['candidates']
        self.assertEqual([row['id'] for row in candidate['use_stops']], ['visitor', 'staff'])
        self.assertTrue(all(row['passed'] and row['route_reachable'] for row in candidate['use_stops']))
        self.assertEqual([row['face_cell_half'] for row in candidate['use_stops']], [[9, 4, 8], [9, 4, 9]])
        failure = next(row for row in result['issues'] if row['code'] == 'USE_FACE_FAILED')
        self.assertEqual((failure['part'], failure['stop'], failure['variant'], failure['reason']),
                         ('counter', 'visitor', 'wrong_half', 'outside_working_face'))
        no_use = search_details(self.root, dict(request, use_stops=[]))
        self.assertEqual(len(no_use['candidates']), 2)
        self.assertNotEqual(candidate['candidate_sha256'], no_use['candidates'][0]['candidate_sha256'])
        working = WorkingModel.open(self.root, self.source, source_sha256=self.binding['source_sha256'])
        preferred = search_bound_details(working, request, limits={'candidates': 1},
                                         preferred={'counter': ['wrong_half']})
        self.assertEqual(preferred['candidates'], [candidate])


    def test_rear_counter_fixture_checks_real_hit_side_and_glass_occlusion(self):
        self.model = Volume((12, 7, 9))
        self.model.box((0, 0, 0), (11, 0, 8), 'stone')
        self.persist()
        counter = dict(start=[3,1,2], end=[3,1,5], visitor_face='west',
                       rear_case=dict(offset=5,bays=['archive','register','returns','catalog']))
        node = dict(id='counter', box=[[3,1,2],[8,3,5]],variants=[dict(id='rear',counter_run=counter)])
        stop = dict(id='register', part='counter',box=[[8,2,3],[8,2,3]],face='west',
                    feet=[5.5,1,3.5],start=[5.5,1,3.5],height=1.62,max_distance=3,
                    target_point=[8.1,2.73,3.5])
        request = dict(self.binding, nodes=[node], use_stops=[stop],
                       hosts={'floor': [[3,0,2],[8,0,5]]},
                       contacts=[dict(part='counter',target='floor',face='down')])
        candidate, = search_details(self.root,request)['candidates']
        operation, = candidate['use_stops']
        self.assertEqual(operation['scope'],'fixture_outline')
        self.assertEqual(operation['hit_block'],[8,2,3])
        self.assertEqual(operation['hit_face'],'west')
        self.assertAlmostEqual(operation['hit_position'][0],8.0625)
        stop['feet'] = stop['start'] = [9.5,1,3.5]
        self.assertIn('wrong_side', {row.get('reason') for row in search_details(self.root,request)['issues']})
        stop['feet'] = stop['start'] = [5.5,1,3.5]
        stop['face'] = 'east'
        self.assertIn('fixture_orientation_mismatch',
                      {row.get('reason') for row in search_details(self.root,request)['issues']})
        stop['face'] = 'west'
        self.model.put((7,2,3),'glass')
        self.persist()
        request.update(self.binding)
        issues = search_details(self.root,request)['issues']
        self.assertTrue(any(row.get('reason')=='approach_obstructed' and row.get('blocker')==[7,2,3] for row in issues))
        self.model.put((7,2,3),'air')
        self.model.put((8,3,3),'stone')
        self.persist()
        request.update(self.binding)
        issues = search_details(self.root,request)['issues']
        self.assertIn('COUNTER_REGISTER_TOP_BLOCKED',{row['code'] for row in issues})

    def test_operation_side_cannot_walk_out_of_a_read_grant_or_use_the_wrong_side(self):
        for x in (3, 4):
            self.model.put((x, 2, 4), 'air')
        self.model.box((2, 1, 3), (2, 3, 5), 'stone')
        self.persist()
        request = self.service_request()
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][1:]
        visitor = request['use_stops'][0]
        visitor['start'] = [1.5, 1, 3.5]
        request['use_stops'] = [visitor]
        request['read_boxes'] = [[[0, 0, 3], [8, 4, 5]]]
        scoped = search_details(self.root, request)
        self.assertEqual(scoped['status'], 'infeasible')
        failure = next(row for row in scoped['issues'] if row['code'] == 'USE_ROUTE_FAILED')
        self.assertEqual(failure['stop'], 'visitor')
        self.assertNotIn('path', failure)
        request.pop('read_boxes')
        self.assertEqual(search_details(self.root, request)['status'], 'candidates_ready')
        bounded = dict(visitor, route_box=[[0, 0, 3], [8, 4, 5]])
        self.assertEqual(search_details(self.root, dict(request, use_stops=[bounded]))['status'], 'infeasible')
        request['use_stops'] = [dict(visitor, face='south')]
        self.assertEqual(search_details(self.root, request)['issues'][0]['reason'], 'wrong_side')
        request['read_boxes'] = [[[0, 0, 4], [8, 4, 5]]]
        with self.assertRaisesRegex(ValueError, 'read scope'):
            search_details(self.root, request)

    def test_reachable_standing_pose_does_not_prove_a_clear_approach(self):
        for x in (3, 4):
            self.model.put((x, 2, 4), 'air')
        self.model.put((4, 2, 3), 'stone')
        self.persist()
        request = self.service_request()
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][1:]
        visitor = dict(request['use_stops'][0], feet=[4.5, 1, 2.5], max_distance=2)
        result = search_details(self.root, dict(request, use_stops=[visitor]))
        self.assertEqual(result['status'], 'infeasible')
        self.assertEqual(result['issues'][0]['reason'], 'approach_obstructed')

    def test_repeated_bays_share_a_profile_under_the_search_budget(self):
        request = self.request()
        nodes = []
        for index in range(6):
            x = index + 1
            self.model.box((x, 2, 5), (x, 3, 5), 'stone')
            nodes.append(dict(id=f'bay_{index}', box=[[x, 2, 4], [x, 3, 4]], variants=[
                self.variant('flat', [((x, 2, 4), 'stone')]),
                self.variant('raised', [((x, 2, 4), 'stone'), ((x, 3, 4), 'stone')])]))
        # The first fixture's unrelated sill blocks occupy cells in the new write boxes.
        for x in (3, 4):
            self.model.put((x, 2, 4), 'air')
        self.persist()
        ids = [row['id'] for row in nodes]
        request = dict(self.binding, nodes=nodes, hosts={'wall': [[1, 2, 5], [6, 3, 5]]},
                       contacts=[dict(part=name, target='wall', face='south') for name in ids],
                       match_variants=[ids[::-1]])
        limits = {'states': 12, 'candidates': 2}
        result = search_details(self.root, request, limits=limits)
        self.assertEqual([set(row['choices'].values()) for row in result['candidates']], [{'flat'}, {'raised'}])
        self.assertEqual(result['search']['visited'], 12)
        request['match_variants'] = [ids]
        self.assertEqual(result, search_details(self.root, request, limits=limits))
        working = WorkingModel.open(self.root, self.source, source_sha256=self.binding['source_sha256'])
        guided = search_bound_details(working, request, limits={'states': 6, 'candidates': 1},
                                      preferred={ids[-1]: ['raised']})
        self.assertEqual(set(guided['candidates'][0]['choices'].values()), {'raised'})

    def test_match_requires_unique_members_and_reports_an_empty_shared_domain(self):
        request = self.request()
        request['nodes'].append(dict(id='second', box=[[4, 2, 3], [4, 2, 3]], variants=[
            self.variant('second_only', [((4, 2, 3), 'stone_brick_slab')])]))
        request['contacts'].append(dict(part='second', target='wall', face='south'))
        request['match_variants'] = [['sill', 'second']]
        result = search_details(self.root, request)
        self.assertEqual(result['status'], 'infeasible')
        self.assertIn('NO_SHARED_VARIANT', {row['code'] for row in result['issues']})
        for groups in ([['sill']], [['sill', 'missing']], [['sill', 'sill']],
                       [['sill', 'second'], ['second', 'sill']]):
            with self.subTest(groups=groups), self.assertRaisesRegex(ValueError, 'match_variants'):
                search_details(self.root, dict(request, match_variants=groups))

    def test_diverse_shortlist_spreads_the_same_render_budget_across_real_shapes(self):
        nodes, hosts, contacts = [], {}, []
        for key, x in (('arch', 2), ('cornice', 6)):
            self.model.box((x, 2, 6), (x, 5, 6), 'stone')
            hosts[key + '_wall'] = [[x, 2, 6], [x, 5, 6]]
            contacts.append(dict(part=key, target=key + '_wall', face='south'))
            variants = [self.variant(f'height_{height}', [((x, y, 5), 'stone') for y in range(2, 2+height)])
                        for height in range(1, 5)]
            nodes.append(dict(id=key, box=[[x, 2, 5], [x, 5, 5]], variants=variants))
        self.persist()
        request = dict(self.binding, nodes=nodes, hosts=hosts, contacts=contacts)
        limits = dict(states=24, candidates=3)
        legacy = search_details(self.root, request, limits=limits)
        result = search_details(self.root, dict(request, selection='diverse'), limits=limits)
        self.assertEqual(len(legacy['candidates']), len(result['candidates']))
        self.assertEqual(len({row['choices']['arch'] for row in legacy['candidates']}), 1)
        self.assertGreater(len({row['choices']['arch'] for row in result['candidates']}), 1)
        self.assertGreater(len({row['choices']['cornice'] for row in result['candidates']}), 1)
        self.assertEqual(legacy['candidates'][0], result['candidates'][0])
        self.assertLessEqual(result['search']['visited'], limits['states'])
        self.assertGreater(result['selection']['minimum_shape_distance'], 0)
        self.assertEqual(result, search_details(self.root, dict(request, selection='diverse'), limits=limits))

    def test_diverse_selection_does_not_treat_material_changes_as_shape_changes(self):
        request = self.request()
        request['nodes'][0]['variants'] = [
            self.variant('a_brick', [((3, 2, 3), 'stone_brick_slab')]),
            self.variant('b_smooth', [((3, 2, 3), 'stone_slab')]),
            self.variant('c_wide', [((3, 2, 3), 'stone_slab'), ((4, 2, 3), 'stone_slab')])]
        request.update(selection='diverse', allow_material_variants=True)
        result = search_details(self.root, request, limits={'candidates': 2})
        self.assertEqual([row['choices']['sill'] for row in result['candidates']], ['a_brick', 'c_wide'])
        self.assertEqual(result['selection']['minimum_shape_distance'], .5)
        working = WorkingModel.open(self.root, self.source, source_sha256=self.binding['source_sha256'])
        preferred = search_bound_details(working, request, limits={'candidates': 2}, preferred={'sill': ['b_smooth']})
        self.assertEqual([row['choices']['sill'] for row in preferred['candidates']], ['b_smooth', 'c_wide'])

    def test_rejected_branch_does_not_consume_the_other_branches_budget(self):
        self.model.box((2, 2, 6), (2, 3, 6), 'stone')
        self.model.box((6, 2, 6), (6, 5, 6), 'stone')
        self.persist()
        request = dict(self.binding, selection='diverse', protected_boxes=[[[2, 2, 5], [2, 2, 5]]],
                       nodes=[dict(id='arch', box=[[2, 2, 5], [2, 3, 5]], variants=[
                           self.variant('a_blocked', [((2, 2, 5), 'stone')]),
                           self.variant('b_open', [((2, 3, 5), 'stone')])]),
                           dict(id='cornice', box=[[6, 2, 5], [6, 5, 5]], variants=[
                               self.variant(str(y), [((6, y, 5), 'stone')]) for y in range(2, 6)])],
                       hosts={'wall': [[2, 2, 6], [6, 5, 6]]},
                       contacts=[dict(part=key, target='wall', face='south') for key in ('arch', 'cornice')])
        result = search_details(self.root, request, limits={'states': 5, 'candidates': 3})
        self.assertEqual(result['status'], 'candidates_ready', result['issues'])
        self.assertTrue(result['search']['exhausted'])
        self.assertEqual({row['choices']['arch'] for row in result['candidates']}, {'b_open'})
        self.assertIn('PROTECTED_POSITION', {row['code'] for row in result['issues']})

    def composition_request(self):
        self.model.box((2, 2, 6), (6, 3, 6), 'stone')
        self.persist()
        nodes = [dict(id=key, box=[[x, 2, 5], [x, 3, 5]], variants=[
            self.variant('plain', [((x, 2, 5), 'stone_bricks')]),
            self.variant('relief', [((x, 2, 5), 'spruce_planks'), ((x, 3, 5), 'spruce_planks')])])
            for key, x in (('window_left', 2), ('window_right', 4), ('portal', 6))]
        return dict(self.binding, nodes=nodes, selection='diverse',
                    hosts={'wall': [[2, 2, 6], [6, 3, 6]]}, match_variants=[['window_left', 'window_right']],
                    contacts=[dict(part=row['id'], target='wall', face='south') for row in nodes],
                    compositions=[dict(id='facade', profiles=[
                        dict(id='quiet_win', options=dict(window_left=['plain'], portal=['relief'])),
                        dict(id='strong_win', options=dict(window_left=['relief'], portal=['plain']))])])

    def test_composition_binds_different_profile_ids_and_acceptance_evidence(self):
        request = self.composition_request()
        report = search_details(self.root, request)
        self.assertEqual(report['status'], 'candidates_ready')
        self.assertEqual({(row['choices']['window_left'], row['choices']['portal']) for row in report['candidates']},
                         {('plain', 'relief'), ('relief', 'plain')})
        self.assertEqual(report['composition']['pruned_branches'], 2)
        control = search_details(self.root, dict(request, compositions=[]))
        self.assertEqual(len(control['candidates']), 4)
        self.assertTrue({row['candidate_sha256'] for row in report['candidates']}.isdisjoint(
            row['candidate_sha256'] for row in control['candidates']))
        for row in report['candidates']:
            self.assertEqual(row['choices']['window_left'], row['choices']['window_right'])
            profile = 'quiet_win' if row['choices']['window_left'] == 'plain' else 'strong_win'
            self.assertEqual(row['composition_profiles'], {'facade': [profile]})
        working = WorkingModel.open(self.root, self.source, source_sha256=self.binding['source_sha256'])
        # Both visual hints prefer a conflicting pair. Keep a valid alternative.
        guided = search_bound_details(working, request, limits={'candidates': 1},
                                      preferred={'window_right': ['relief'], 'portal': ['relief']})
        self.assertEqual(len(guided['candidates']), 1)
        self.assertNotEqual(guided['candidates'][0]['choices']['window_right'], guided['candidates'][0]['choices']['portal'])

    def test_composition_detects_shared_and_overlapping_constraint_conflicts(self):
        request = self.composition_request()
        request['compositions'] = [dict(id='contradictory_bays', profiles=[
            dict(id='mixed', options=dict(window_left=['plain'], window_right=['relief']))])]
        report = search_details(self.root, request)
        self.assertEqual(report['status'], 'infeasible')
        self.assertEqual(report['search']['visited'], 0)
        self.assertIn('NO_COMPOSITION_PROFILE', {row['code'] for row in report['issues']})
        request = self.composition_request()
        request['compositions'].append(dict(id='palette', profiles=[
            dict(id='consistent', options=dict(window_right=['plain', 'relief'], portal=['plain']))]))
        self.assertEqual([row['choices']['portal'] for row in search_details(self.root, request)['candidates']], ['plain'])
        request['compositions'][-1]['profiles'][0]['options']['portal'] = ['typo']
        with self.assertRaisesRegex(ValueError, 'variant'):
            search_details(self.root, request)

    def test_shortlist_covers_more_declared_designs_before_separating_nearby_shapes(self):
        wood_base, wood_heavy, stone = [dict(composition_profiles={'facade': [name]}) for name in ('wood', 'wood', 'stone')]
        results, report = diverse_cohort([wood_base, wood_heavy, stone],
            [{'frame': {0}}, {'frame': {7, 8, 9}}, {'frame': {0, 1}}], [('frame',)], 2)
        self.assertIs(results[0], wood_base)
        self.assertIs(results[1], stone)
        self.assertEqual(report['profile_coverage'], {'facade': ['stone', 'wood']})

    def test_repair_clears_explicit_old_cells_and_identifies_noop(self):
        self.model.put((3, 2, 3), 'stone_brick_slab[type=top]')
        self.model.put((4, 2, 3), 'stone_brick_slab[type=top]')
        self.persist()
        request = self.request()
        request['nodes'][0]['replace'] = [[3, 2, 3], [4, 2, 3]]
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][1:2]
        result = search_details(self.root, request)
        patch = result['candidates'][0]['patches']
        self.assertEqual({tuple(row['pos']): row['after'][0] for row in patch},
                         {(3, 2, 3): 'minecraft:stone_brick_slab', (4, 2, 3): 'minecraft:air'})
        self.model.put((3, 2, 3), 'stone_brick_slab')
        self.model.put((4, 2, 3), 'air')
        self.persist()
        request.update(self.binding)
        self.assertEqual(search_details(self.root, request)['status'], 'no_change_needed')
        request['nodes'][0]['variants'].append(self.request()['nodes'][0]['variants'][2])
        diverse = search_details(self.root, dict(request, mode='repair', selection='diverse'))
        self.assertEqual(diverse['status'], 'no_change_needed')
        self.assertEqual(diverse['selection']['examined_legal_candidates'], 1)
        self.assertIsNone(diverse['selection']['minimum_shape_distance'])

    def test_exhausted_incomplete_and_infeasible_are_distinct(self):
        request = self.request()
        self.assertTrue(search_details(self.root, request, limits={'states': 1})['search']['exhausted'])
        request['nodes'][0]['variants'] = request['nodes'][0]['variants'][:1]
        self.assertEqual(search_details(self.root, request)['status'], 'infeasible')
        self.model.put((3, 2, 4), 'oak_fence')
        self.persist()
        request.update(self.binding)
        self.assertEqual(search_details(self.root, request)['status'], 'evidence_incomplete')

    def test_unanchored_group_and_occupied_host_are_rejected(self):
        request = self.request()
        request['nodes'][0]['variants'] = [self.variant('floating', [
            ((3, 2, 3), 'stone_brick_slab[type=top]'), ((4, 2, 3), 'stone_brick_slab[type=top]')])]
        self.assertEqual(search_details(self.root, request)['status'], 'infeasible')
        self.model.put((3, 2, 3), 'oak_planks')
        self.persist()
        request.update(self.binding)
        report = search_details(self.root, request)
        self.assertEqual(report['issues'][0]['code'], 'HOST_OCCUPIED')

    def test_pins_unchanged_scope_and_world_route(self):
        request = self.request()
        request['write_boxes'] = [[[4, 2, 3], [4, 2, 3]]]
        with self.assertRaisesRegex(ValueError, 'write'):
            search_details(self.root, request)


    def test_protected_positions_and_reads_are_enforced(self):
        request = self.request()
        request['protected_boxes'] = [[[3, 2, 3], [3, 2, 3]]]
        report = search_details(self.root, request)
        self.assertEqual(report['status'], 'infeasible')
        self.assertIn('PROTECTED_POSITION', {row['code'] for row in report['issues']})
        request['read_boxes'] = [[[3, 2, 4], [3, 2, 4]]]
        with self.assertRaisesRegex(ValueError, 'read scope'):
            search_details(self.root, request)

    def test_a_supported_candidate_can_still_block_a_required_route(self):
        for z in (0, 2):
            self.model.box((0, 1, z), (8, 4, z), 'stone')
        self.persist()
        request = dict(**self.binding, nodes=[
            dict(id='pier', box=[[5, 1, 1], [5, 2, 1]], variants=[
                self.variant('solid', [((5, 1, 1), 'stone'), ((5, 2, 1), 'stone')])])],
            hosts={'wall': [[5, 1, 2], [5, 2, 2]]},
            contacts=[dict(part='pier', target='wall', face='south')])
        report = search_details(self.root, request)
        self.assertEqual(report['status'], 'infeasible')
        self.assertIn('ROUTE_FAILED', {row['code'] for row in report['issues']})


if __name__ == '__main__':
    unittest.main(verbosity=2)
