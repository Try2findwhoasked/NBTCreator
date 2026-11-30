"""Curved roof skins retain real contact, bounds, budgets and shared entry points."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.agents/skills/minecraft-nbt-modeler/scripts'))
from nbt_assembly import Volume
from nbt_collision import collision_cells
from nbt_building.roof_courses import _trapped_quadrants, rank_hip_courses, refine_hip_risers, roof_risers
from nbt_building.roof_continuity import compile_roof_continuity, verify_roof_continuity
from nbt_building.roof_edge_finish import roof_finish_options
from nbt_building.roof_gable_repair import gable_roof_options
from nbt_building.roof_level_repair import level_roof_options
from nbt_building.roofs import hip_slab_bevels, roof_surface
from nbt_building.stair_states import updated_stair
from nbt_agent.structure import dispatch, build
from nbt_tools import modelling_plan


class RoofCurves(unittest.TestCase):
    def test_gable_tread_limit_repairs_flat_slope_runs_with_frozen_facades(self):
        from nbt_building.roof_courses import _RoofOverlay

        model = Volume((13,10,8))
        profile = (11,11,12,13,14,13,12,11,11)
        for x in range(2,11):
            for z in range(2,7):
                height = profile[x-2]
                top = (height-1)//2
                for y in range(4,top):
                    model.put((x,y,z),'spruce_planks')
                model.put((x,top,z),'spruce_slab[type=bottom]' if height%2 else 'spruce_planks')
        spec = dict(outline=[[2,2],[11,2],[11,7],[2,7]],y_range=[4,6],max_interior_run=12,
                    max_eave_step=1,preserve_eave_profile=True,preserve_peak_area=True,
                    gable=dict(ridge_axis='z',max_slope_step=1,max_lane_step=1))
        legacy = compile_roof_continuity(spec,model.size)
        proof,issue = verify_roof_continuity(model,model,legacy)
        self.assertIsNone(issue)
        self.assertEqual(proof['gable']['max_step_half_blocks'],1)
        effect = compile_roof_continuity(dict(spec,gable=dict(spec['gable'],max_flat_tread=3)),model.size)
        _,issue = verify_roof_continuity(model,model,effect)
        self.assertEqual(issue['code'],'ROOF_GABLE_FLAT_TREAD')
        self.assertEqual(issue['after']['longest_half_blocks'],4)
        self.assertEqual(issue['after']['overlong_treads'],12)
        self.assertEqual(issue['after']['examples'][0]['height_y'],5.5)
        palette = dict(cube='spruce_planks',slab='spruce_slab[type=bottom]',stairs='spruce_stairs',
                       max_raise=1,max_drop=1)
        self.assertFalse(gable_roof_options(model,effect,palette,writable=model.in_bounds,budget=5)[0])
        candidates,issues,_ = gable_roof_options(model,effect,palette,writable=model.in_bounds,budget=6)
        self.assertTrue(candidates,issues)
        edits = candidates[0]['edits']
        self.assertEqual(set(edits),{(x,5,z) for x in (3,9) for z in (3,4,5)})
        self.assertTrue(all('_stairs' in value for value in edits.values()))
        proof,issue = verify_roof_continuity(model,_RoofOverlay(model,edits),effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['gable']['flat_treads']['after']['longest_half_blocks'],3)
        # Legal neighbouring sections may use different profiles.
        remaining = (9,5,5)
        uneven = {p:value for p,value in edits.items() if p!=remaining}
        uneven[(3,5,3)] = 'minecraft:spruce_planks'
        uneven[(4,6,3)] = 'minecraft:spruce_slab[type=bottom]'
        uneven[(5,6,3)] = 'minecraft:spruce_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]'
        irregular = _RoofOverlay(model,uneven)
        _,issue = verify_roof_continuity(irregular,irregular,effect)
        self.assertEqual(issue['code'],'ROOF_GABLE_FLAT_TREAD',issue)
        self.assertEqual(issue['after']['overlong_treads'],2)
        candidates,issues,_ = gable_roof_options(irregular,effect,palette,
            writable=lambda p:p==remaining,budget=1)
        self.assertTrue(candidates,issues)
        self.assertEqual(candidates[0]['fit_mode'],'local')
        self.assertEqual(set(candidates[0]['edits']),{remaining})

    def test_incremental_riser_lengths_match_full_geometry_replay(self):
        from collections import Counter
        from nbt_building.roof_courses import _riser_runs
        from nbt_building.roof_riser_priority import InteriorRisers

        heights = {(x,z):6+int(z>=4) for x in range(14) for z in range(10)}
        interior = {(x,z) for x in range(1,6) for z in range(1,4)}
        tracked = InteriorRisers(heights,interior)
        edges = [(a,b,3) for a in heights for b in ((a[0]+1,a[1]),(a[0],a[1]+1)) if b in heights]
        self.assertGreater(tracked.edge_priorities()[((6,3),(6,4))],
                           tracked.edge_priorities()[((2,3),(2,4))])
        for changed in ({(6,3):7,(7,4):6},{(6,3):6,(5,4):6,(4,3):7},{(8,4):6,(1,3):7}):
            before = Counter(run[5]-run[4] for run in _riser_runs(heights,tracked.inside)[True])
            before_turns = tracked.total_turns()
            before_returns = len(tracked.short_return_sites())
            delta,updates = tracked.evaluate(heights,changed,edges)
            turn_delta = tracked.turn_delta(updates)
            returns_delta = tracked.short_return_delta(updates)
            heights.update(changed)
            after = Counter(run[5]-run[4] for run in _riser_runs(heights,tracked.inside)[True])
            self.assertEqual(delta,tuple(after[n]-before[n] for n in tracked.lengths))
            tracked.apply(updates)
            self.assertEqual(tracked.edge_priorities(),InteriorRisers(heights,interior).edge_priorities())
            self.assertEqual(tracked.turn_sites(),InteriorRisers(heights,interior).turn_sites())
            self.assertEqual(tracked.total_turns(),before_turns+turn_delta)
            self.assertEqual(tracked.short_return_sites(),InteriorRisers(heights,interior).short_return_sites())
            self.assertEqual(len(tracked.short_return_sites()),before_returns+returns_delta)

    def test_short_returns_distinguish_bumps_offsets_and_ambiguous_junctions(self):
        from nbt_building.roof_riser_priority import InteriorRisers

        def tracks(thresholds,overrides=None):
            heights = {(x,z):6+int(z>=start) for x,start in enumerate(thresholds) for z in range(8)}
            heights.update(overrides or {})
            return InteriorRisers(heights,{(x,z) for x in range(7) for z in range(4)})

        bump = tracks([4]*4+[3]*4+[4]*6)
        offsets = tracks([5]*4+[4]*4+[3]*6)
        long_bump = tracks([4]*4+[3]*5+[4]*5)
        self.assertEqual(bump.short_return_sites(),{(1,3,6,7,4,8):1})
        self.assertFalse(offsets.short_return_sites())
        self.assertFalse(long_bump.short_return_sites())
        different_step = tracks([4]*4+[3]*4+[4]*6,{(8,3):5})
        self.assertNotIn((1,3,6,7,4,8),different_step.short_return_sites())

        # A checkerboard junction has four incident edges, with no uniquely connected contour.
        junction = InteriorRisers({(0,0):6,(0,1):7,(1,0):7,(1,1):6},{(0,0)})
        self.assertEqual(junction.total_turns(),4)
        self.assertFalse(junction.short_return_sites())

    def test_exposed_roof_band_merges_overlapping_layers_but_keeps_facing(self):
        from nbt_building.roof_continuity import roof_exposed_bands
        from nbt_building.roof_riser_priority import InteriorRisers

        heights = {(x,0):6+x%2 for x in range(8)}|{(x,1):8 for x in range(8)}
        interior = {(x,0) for x in range(4)}
        tracker = InteriorRisers(heights,interior,exposed=True)
        self.assertEqual(InteriorRisers(heights,interior).longest(),1)
        self.assertEqual(roof_exposed_bands(heights,interior)['run'],
            dict(axis='z',ends_xz=[[0,0.5],[4,0.5]],length_half_blocks=8,height_y=[3.5,4],facing='north'))
        changed = {(4,0):8,(4,1):7}
        edges = [(a,b,3) for a in heights for b in ((a[0]+1,a[1]),(a[0],a[1]+1)) if b in heights]
        _,updates = tracker.evaluate(heights,changed,edges)
        tracker.apply(updates)
        self.assertEqual(tracker.strips,InteriorRisers(heights|changed,interior,exposed=True).strips)
        self.assertEqual(tracker.strips[(1,1,7,8)],0b11101111)
        self.assertEqual(tracker.strips[(1,1,8,7)],0b00010000)

    def test_signed_exposed_band_limit_can_be_repaired_at_constant_seam_area(self):
        from nbt_building.roof_courses import _RoofOverlay
        from nbt_building.roof_hip_repair import hip_roof_options

        model = Volume((20,12,16))
        for x in range(1,19):
            for z in range(2,14):
                model.put((x,7,z),'spruce_planks')
                if z>=7:
                    model.put((x,8,z),'spruce_planks')
                elif x%2==0:
                    model.put((x,8,z),'spruce_slab[type=bottom]')
        for x in (9,10):
            model.put((x,9,11),'spruce_slab[type=bottom]')
        spec = dict(outline=[[1,2],[19,2],[19,14],[1,14]],y_range=[7,9],max_interior_run=8,
                    max_eave_step=4,preserve_eave_profile=True,preserve_peak_area=True)
        old = compile_roof_continuity(spec,model.size)
        proof,issue = verify_roof_continuity(model,model,old)
        self.assertIsNone(issue)
        self.assertEqual(proof['after']['interior']['longest'],8)
        signed = compile_roof_continuity(dict(spec,max_exposed_band_run=10),model.size)
        _,rejected = verify_roof_continuity(model,model,signed)
        self.assertEqual((rejected['code'],rejected['after']['longest']),('ROOF_EXPOSED_BAND_RUN',32))
        opts = dict(cube='spruce_planks',slab='spruce_slab[type=bottom]',stairs='spruce_stairs',
                    max_raise=1,max_drop=1,refine_priority='exposed_bands')
        write = lambda p: 2<=p[0]<=17 and p[1:]==(8,7)
        choices,issues,_ = hip_roof_options(model,signed,opts,writable=write,readable=model.in_bounds,budget=2)
        self.assertTrue(any(issue['code']=='ROOF_EXPOSED_BAND_RUN' for issue in issues))
        best, = choices
        self.assertEqual(len(best['edits']),2)
        before,after = (best['roof_refinement'][key] for key in ('before','after'))
        self.assertEqual((before['exposed_band_run'],after['exposed_band_run']),(16,5))
        self.assertEqual((before['block_seam_area'],after['block_seam_area']),(59,59))
        replay = _RoofOverlay(model,best['edits'])
        proof,issue = verify_roof_continuity(model,replay,signed)
        self.assertIsNone(issue)
        self.assertEqual(proof['exposed_bands']['after']['longest'],10)

    def test_signed_roof_turn_budget_rejects_a_new_internal_terrace_corner(self):
        from nbt_building.roof_continuity import compile_roof_continuity,verify_roof_continuity
        from nbt_building.roof_courses import _RoofOverlay

        model = Volume((10,5,10))
        model.box((2,2,2),(7,2,7),'dark_prismarine_slab')
        outline = [[2,2],[8,2],[8,8],[2,8]]
        effect = compile_roof_continuity(dict(outline=outline,y_range=[2,3],max_interior_run=16,max_eave_step=2,
                                              max_added_interior_turns=0),model.size)
        raised = _RoofOverlay(model,{(4,2,5):'minecraft:dark_prismarine'})
        _,issue = verify_roof_continuity(model,raised,effect)
        self.assertEqual((issue['code'],issue['before'],issue['after']),('ROOF_INTERIOR_TURNS',0,4))
        self.assertEqual(len(issue['positions']),4)
        accepted,issue = verify_roof_continuity(model,raised,dict(effect,max_added_interior_turns=4))
        self.assertIsNone(issue)
        self.assertEqual(accepted['interior_turns']['added'],4)

    def test_signed_short_return_budget_verifies_geometry_independently(self):
        from nbt_building.roof_courses import _RoofOverlay

        model = Volume((10,5,10))
        model.box((2,2,2),(7,2,7),'dark_prismarine_slab')
        spec = dict(outline=[[2,2],[8,2],[8,8],[2,8]],y_range=[2,3],max_interior_run=16,
                    max_eave_step=2,max_added_short_returns=0)
        effect = compile_roof_continuity(spec,model.size)
        island = _RoofOverlay(model,{(4,2,5):'minecraft:dark_prismarine'})
        _,issue = verify_roof_continuity(model,island,effect)
        self.assertEqual((issue['code'],issue['before'],issue['after']),('ROOF_SHORT_RETURNS',0,4))
        self.assertEqual(len(issue['positions']),4)
        self.assertTrue(all(p['length_half_blocks']==2 for p in issue['positions']))
        proof,issue = verify_roof_continuity(model,island,dict(effect,max_added_short_returns=4))
        self.assertIsNone(issue)
        self.assertEqual(proof['short_returns'],dict(before=0,after=4,added=4,max_added=4))
        with self.assertRaisesRegex(ValueError,'max_added_short_returns'):
            compile_roof_continuity(dict(spec,max_added_short_returns=True),model.size)

    def test_signed_interior_step_rejects_full_rise_below_an_allowed_eave(self):
        from nbt_building.roof_courses import _RoofOverlay

        model = Volume((10,6,10))
        model.box((2,2,2),(7,2,7),'dark_prismarine_slab')
        model.put((7,3,5),'dark_prismarine_slab')
        spec = dict(outline=[[2,2],[8,2],[8,8],[2,8]],y_range=[2,4],
                    max_interior_run=16,max_eave_step=2,max_interior_step=1)
        effect = compile_roof_continuity(spec,model.size)
        proof,issue = verify_roof_continuity(model,model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['after']['eave']['max_height'],2)
        interior = _RoofOverlay(model,{(4,3,5):'minecraft:dark_prismarine_slab'})
        _,issue = verify_roof_continuity(model,interior,effect)
        self.assertEqual((issue['code'],issue['height_half_blocks'],issue['limit_half_blocks']),
                         ('ROOF_INTERIOR_STEP',2,1))

    def test_roof_finish_changes_material_and_checks_the_hidden_eave_profile(self):
        before = Volume((8,7,8))
        before.box((1,3,1),(5,3,5),'dark_prismarine')
        before.put((1,3,3),'dark_prismarine_stairs[facing=east,half=bottom]')
        before.put((1,2,3),'stone')
        check = dict(outline=[[1,1],[6,1],[6,6],[1,6]],y_range=[2,3],
                     max_interior_run=0,max_eave_step=1,preserve_eave_profile=True)
        effect = compile_roof_continuity(check,before.size)
        recipe = dict(source_materials=['dark_prismarine','dark_prismarine_stairs'],
                      palettes=[dict(id='slate',cube='deepslate_tiles',slab='deepslate_tile_slab',
                                     stairs='deepslate_tile_stairs')])
        choices,issues = roof_finish_options(before,effect,recipe,writable=lambda p:True)
        self.assertFalse(issues)
        edits = choices[0]['edits']
        self.assertEqual(len(edits),16)
        self.assertEqual(edits[(1,3,3)],
                         'minecraft:deepslate_tile_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]')
        after = Volume(before.size)
        after.blocks = dict(before.blocks)
        for pos,value in edits.items():
            after.put(pos,value)
        proof,issue = verify_roof_continuity(before,after,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['eave_profile'],dict(columns=16,positions=32,changed_positions=0))
        after.put((1,2,3),'air')
        self.assertIsNotNone(verify_roof_continuity(before,after,compile_roof_continuity(
            dict(check,preserve_eave_profile=False),before.size))[0])
        _,issue = verify_roof_continuity(before,after,effect)
        self.assertEqual((issue['code'],issue['examples'][0]['position']),('ROOF_EAVE_PROFILE_CHANGED',[1,2,3]))
        choices,issues = roof_finish_options(before,effect,recipe,writable=lambda p:p!=(1,3,3))
        self.assertFalse(choices)
        self.assertEqual(issues[0]['code'],'ROOF_FINISH_OUTSIDE_WRITE')

    def test_required_xieshan_checks_final_seams_faces_and_vertical_order(self):
        from nbt_ai_validate import validate
        from nbt_building.roofs import roof_surface
        size=[17,12,17]
        lower=dict(kind='auto_roof',label='下坡',classification='body',lo=[0,0,0],hi=[16,11,16],
                   roof='hip',rise=4,finish='blocks')
        upper=dict(lower,label='收山',roof='gable',lo=[4,2,4],hi=[12,11,12],rise=3)
        def check(ops):
            return validate(dict(mode='workbench',context=dict(task='draft',project=dict(size=size),
                                 required_designs=['xieshan_roof']),result=dict(operations=ops)))
        infill=[]
        for z in (4,12):
            for x in range(4,13):
                bottom=int(roof_surface(lower)(x,z))
                top=int(roof_surface(upper)(x,z))-2
                if top>=bottom:
                    infill.append(dict(kind='box',label='山花',classification='body',
                                       lo=[x,bottom,z],hi=[x,top,z],state='stone_bricks'))
        self.assertTrue(infill)
        self.assertGreater(check([lower,upper,*infill])['blocks'],0)
        for ops in ([lower,upper], [upper], [lower,dict(upper,lo=[4,5,4])],
                    [lower,dict(upper,lo=[0,2,0])], [lower,upper,*infill[:-1]]):
            with self.subTest(ops=ops), self.assertRaises(ValueError):
                check(ops)

    def setUp(self):
        self.model = Volume([35, 20, 31])
        self.operation = dict(kind='auto_roof', label='曲面屋顶', classification='body',
            lo=[0, 0, 0], hi=[34, 19, 30], footprint=[[3, 3], [31, 27]],
            roof='curved_hip', rise=9, eave_lift=1, corner_lift=2, max_writes=12000)

    def test_curvature_and_corner_lift_change_the_actual_surface(self):
        plain, _ = modelling_plan(self.model, dict(self.operation, eave_lift=0, corner_lift=0))
        lifted, _ = modelling_plan(self.model, self.operation)
        def top(edits, x, z):
            return max(y for (a, y, b), _ in edits if (a, b) == (x, z))
        self.assertGreater(top(lifted, 3, 3), top(plain, 3, 3))
        self.assertEqual(top(lifted, 17, 15), top(plain, 17, 15))
        self.assertGreater(top(lifted, 3, 3), top(lifted, 3, 15))
        self.assertEqual(self.model.blocks, {})

    def test_axis_report_matches_profiles_that_use_it(self):
        x, curved = modelling_plan(self.model, dict(self.operation, ridge_axis='x'))
        z, _ = modelling_plan(self.model, dict(self.operation, ridge_axis='z'))
        self.assertEqual(x, z)
        self.assertIsNone(curved['ridge_axis_applied'])
        gable = {key: value for key, value in self.operation.items() if key not in ('eave_lift', 'corner_lift')}
        x, report = modelling_plan(self.model, dict(gable, roof='gable', ridge_axis='x'))
        z, _ = modelling_plan(self.model, dict(gable, roof='gable', ridge_axis='z'))
        self.assertNotEqual(x, z)
        self.assertEqual(report['ridge_axis_applied'], 'x')

    def test_real_halfcell_skin_stays_face_connected_for_all_finishes(self):
        for finish in ('blocks', 'slabs', 'stairs'):
            edits, _ = modelling_plan(self.model, dict(self.operation, finish=finish, rise=15))
            cells = set()
            for position, value in edits:
                occupied, reason = collision_cells(value)
                self.assertIsNone(reason)
                cells.update(tuple(position[i] * 2 + cell[i] for i in range(3)) for cell in occupied)
            pending = [cells.pop()]
            while pending:
                x, y, z = pending.pop()
                for point in ((x-1,y,z),(x+1,y,z),(x,y-1,z),(x,y+1,z),(x,y,z-1),(x,y,z+1)):
                    if point in cells:
                        cells.remove(point)
                        pending.append(point)
            self.assertEqual(cells, set(), finish)

    def test_hip_bevel_respects_the_low_neighbor_at_a_valley(self):
        slab = 'dark_prismarine_slab[type=bottom]'
        model = Volume((5, 5, 5))
        # The east course rises half a block. The north and west courses are
        # half a block lower, leaving only one safe quadrant to raise.
        surface = {(2, 2): 2, (3, 2): 2, (2, 1): 1, (1, 2): 1}
        model.put((2, 2, 2), slab)
        model.put((3, 2, 2), 'dark_prismarine')
        model.put((2, 1, 1), 'dark_prismarine')
        model.put((1, 1, 2), 'dark_prismarine')
        before = dict(model.blocks)
        edits = hip_slab_bevels(model, surface, slab, 'dark_prismarine_stairs')
        self.assertEqual(model.blocks, before)
        # An isolated quarter-cap would turn into a straight stair and raise
        # an edge above a lower course. Leave the original slab in place.
        self.assertEqual(edits, {})

        # A compatible same-level stair to the south expresses the corner.
        model.put((2, 2, 3), 'spruce_stairs[facing=east]')
        surface[2, 3] = 2
        edits = hip_slab_bevels(model, surface, slab, 'dark_prismarine_stairs')
        self.assertEqual(set(edits), {(2, 2, 2)})
        cells, reason = collision_cells(edits[2, 2, 2])
        self.assertIsNone(reason)
        self.assertEqual({cell for cell in cells if cell[1]}, {(1, 1, 1)})
        self.assertTrue(set(collision_cells(model.get((2, 2, 2)))[0]).issubset(cells))
        value = lambda pos: edits.get(pos, model.get(pos))
        self.assertEqual(updated_stair(value, (2, 2, 2)), value((2, 2, 2)))
        self.assertEqual(updated_stair(value, (2, 2, 3)), value((2, 2, 3)))


    def test_roof_risers_stop_at_gaps_and_direction_changes(self):
        model = Volume((4, 5, 6))
        surface = {}
        for z in (0, 1, 2, 4):
            for x in (0, 1):
                height = 1 if x == int(z == 2) else 2
                model.put((x, 2, z), 'stone_brick_slab' if height == 1 else 'stone_bricks')
                surface[x, z] = 2
        report = roof_risers(model, surface, long_run=4)
        self.assertEqual(report['longest'], 4)
        self.assertEqual(report['long_edges'], 4)
        self.assertEqual(report['max_height'], 1)

        for z in (0, 1):
            model.put((2, 2, z), 'stone_brick_stairs[facing=east]')
        self.assertEqual(roof_risers(model, {(2, z): 2 for z in (0, 1)}, long_run=4),
                         dict(max_height=1, longest=4, long_edges=4, squared_lengths=16,
                              block_boundary_edges=0))

    def test_roof_quadrants_need_a_continuous_flat_or_downhill_path(self):
        heights = {(x, z): 2 for x in range(5) for z in range(5)}
        heights[2, 2] = heights[2, 3] = 1
        self.assertEqual(_trapped_quadrants(heights), {(2, 2), (2, 3)})
        heights[2, 4] = 1
        self.assertFalse(_trapped_quadrants(heights))


    def test_continuity_measures_a_concave_roof_and_reports_real_run_endpoints(self):
        model = Volume((7, 6, 7))
        request = dict(outline=[[0,0],[7,0],[7,3],[4,3],[4,7],[0,7]],y_range=[2,3],
                       max_interior_run=0,max_eave_step=1)
        effect = compile_roof_continuity(request, model.size)
        for x,z in effect['footprint']:
            model.put((x,2,z),'stone_bricks' if (x,z) in effect['interior'] else 'stone_brick_slab')
        proof, issue = verify_roof_continuity(model,model,effect)
        self.assertIsNone(issue)
        self.assertEqual(proof['after']['interior']['longest'],0)
        self.assertEqual(proof['after']['eave']['max_height'],1)

        candidate = Volume(model.size)
        candidate.blocks = dict(model.blocks)
        for z in range(1,6):
            candidate.put((1,2,z),'stone_brick_slab')
        _, failure = verify_roof_continuity(model,candidate,effect)
        self.assertEqual(failure['code'],'ROOF_INTERIOR_RISER')
        self.assertEqual(failure['run'],dict(axis='x',ends_xz=[[2.,1.],[2.,6.]],
                                             side_y=[2.5,3.],length_half_blocks=10))
        candidate.blocks = dict(model.blocks)
        candidate.put((0,3,3),'stone_bricks')
        _, failure = verify_roof_continuity(model,candidate,effect)
        self.assertEqual(failure['code'],'ROOF_EAVE_RISER')
        self.assertEqual(failure['run']['side_y'],[2.5,4.])

    def test_continuity_rejects_missing_caps_and_new_enclosed_dips(self):
        model = Volume((5, 6, 5))
        model.box((0,2,0),(4,2,4),'stone_bricks')
        request = dict(outline=[[0,0],[5,0],[5,5],[0,5]],y_range=[2,3],
                       max_interior_run=3,max_eave_step=1)
        effect = compile_roof_continuity(request, model.size)
        candidate = Volume(model.size)
        candidate.blocks = dict(model.blocks)
        candidate.put((2,2,2),'air')
        self.assertEqual(verify_roof_continuity(model,candidate,effect)[1]['code'],'ROOF_SURFACE_INVALID')
        candidate.put((2,2,2),'stone_brick_slab')
        self.assertEqual(verify_roof_continuity(model,candidate,effect)[1],
                         dict(code='ROOF_NEW_TRAP',position_xz=[2.25,2.25],affected_half_cells=4))

    def test_automatic_level_candidates_preserve_eave_and_respect_edit_limits(self):
        model = Volume((5, 6, 5))
        model.box((0,2,0),(4,2,4),'stone_brick_slab')
        model.box((1,2,1),(3,2,1),'stone_bricks')
        spec = dict(cube='stone_bricks',slab='stone_brick_slab',stairs='stone_brick_stairs',
                    max_raise=1,max_drop=1)
        effect = compile_roof_continuity(dict(outline=[[0,0],[5,0],[5,5],[0,5]],y_range=[2,3],
                                             max_interior_run=0,max_eave_step=1),model.size)
        original = dict(model.blocks)
        candidates, _, truncated = level_roof_options(model,effect,spec,writable=lambda p:True,budget=9)
        self.assertFalse(truncated)
        self.assertEqual([(row['section_top_y'],len(row['edits'])) for row in candidates], [([2.5],3),([3.0],6)])
        self.assertTrue(all((x,z) in effect['interior'] for row in candidates for x,_,z in row['edits']))
        lower = candidates[0]['edits']
        raise_only = dict(spec,max_drop=0)
        candidates, issues, _ = level_roof_options(model,effect,raise_only,writable=lambda p:True,budget=5)
        self.assertFalse(candidates)
        self.assertEqual(issues[-1]['code'],'ROOF_WRITE_BUDGET')
        candidates, issues, _ = level_roof_options(model,effect,raise_only,
                                                   writable=lambda p:p!=(1,2,2),budget=9)
        self.assertFalse(candidates)
        self.assertEqual(issues[-1]['cause'],'outside_write_or_protected')
        self.assertEqual(model.blocks,original)
        for p,value in lower.items():
            model.put(p,value)
        candidates, issues, _ = level_roof_options(model,effect,spec,writable=lambda p:True,budget=9)
        self.assertFalse(candidates)
        self.assertEqual(issues,[dict(code='ROOF_ALREADY_CONTINUOUS')])

    def test_gable_roof_search_fixes_reverse_stairs_without_shifting_ridge_or_eaves(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                xz = (lambda u,v:(u,v)) if axis=='z' else (lambda u,v:(v,u))
                low,high = xz(0,0),xz(7,5)
                model = Volume((high[0],6,high[1]))
                z_forward = 'east' if axis=='z' else 'south'
                z_backward = 'west' if axis=='z' else 'north'
                section = [(2,'stone_brick_slab'),(2,f'stone_brick_stairs[facing={z_forward}]'),
                           *[(3,'stone_brick_slab')]*3,(2,f'stone_brick_stairs[facing={z_backward}]'),
                           (2,'stone_brick_slab')]
                for u,(y,material) in enumerate(section):
                    for v in range(5):
                        x,z = xz(u,v)
                        model.put((x,y,z),material)
                spec = dict(outline=[list(low),[high[0],0],list(high),[0,high[1]]],
                            y_range=[2,3],max_interior_run=12,max_eave_step=1,
                            gable=dict(ridge_axis=axis,max_slope_step=1))
                effect = compile_roof_continuity(spec,model.size)
                _, issue = verify_roof_continuity(model,model,effect)
                self.assertIsNone(issue)
                x,z = xz(3,2)
                crest = (x,3,z)
                problem = Volume(model.size)
                problem.blocks = dict(model.blocks)
                problem.put(crest,'stone_bricks')
                self.assertEqual(verify_roof_continuity(model,problem,effect)[1]['zone'],'ridge')
                x,z = xz(1,2)
                damage = (x,2,z)
                model.put(damage,f'stone_brick_stairs[facing={z_backward}]')
                self.assertEqual(verify_roof_continuity(model,model,effect)[1]['code'],'ROOF_GABLE_SLOPE')
                recipe = dict(cube='stone_bricks',slab='stone_brick_slab',stairs='stone_brick_stairs',
                              max_raise=1,max_drop=1)
                fixed, issues, _ = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=1)
                self.assertTrue(fixed,issues)
                self.assertEqual(set(fixed[0]['edits']),{damage})
                blocked, _, _ = gable_roof_options(model,effect,recipe,writable=lambda p:p!=damage,budget=1)
                self.assertFalse(blocked)

    def test_gable_refinement_reduces_legal_block_seams_with_fixed_anchors(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                xz = (lambda u,v:(u,v)) if axis=='z' else (lambda u,v:(v,u))
                w,d = xz(7,5)
                model = Volume((w,7,d))
                slab,cube = 'stone_brick_slab','stone_bricks'
                for u,(y,material) in enumerate(((2,slab),(2,slab),(2,cube),(3,slab),(2,cube),(2,slab),(2,slab))):
                    for v in range(5):
                        x,z = xz(u,v)
                        model.put((x,y,z),material)
                spec = dict(outline=[[0,0],[w,0],[w,d],[0,d]],y_range=[2,3],
                            max_interior_run=12,max_eave_step=1,
                            gable=dict(ridge_axis=axis,max_slope_step=1))
                effect = compile_roof_continuity(spec,model.size)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                recipe = dict(cube=cube,slab=slab,stairs='stone_brick_stairs',max_raise=1,max_drop=1)
                _,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=6)
                self.assertEqual(issues,[dict(code='ROOF_ALREADY_CONTINUOUS')])
                recipe['refine'] = True
                options,issues,cut = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=6)
                self.assertTrue(options,issues)
                self.assertFalse(cut)
                best = options[0]
                before,after = (best['roof_refinement'][key] for key in ('before','after'))
                self.assertEqual((before['block_seam_area'],after['block_seam_area']),(6,3))
                self.assertLess(after['grade_error_numerator'],before['grade_error_numerator'])
                self.assertEqual(len(best['edits']),6)
                gate = {(*xz(u,v),2) for u in (1,5) for v in range(1,4)}
                self.assertEqual({(x,z,y) for x,y,z in best['edits']},gate)
                too_small,_,_ = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=2)
                self.assertFalse(too_small)
                px,pz = xz(1,2)
                protected = (px,2,pz)
                limited,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:p!=protected,budget=6)
                self.assertTrue(limited,issues)
                self.assertEqual(len(limited[0]['edits']),3)
                self.assertEqual(limited[0]['roof_refinement']['after']['block_seam_area'],4.5)
                self.assertNotIn(protected,limited[0]['edits'])

    def test_local_gable_refinement_preserves_legal_neighbours_and_checks_every_join(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                xz = (lambda u,v:(u,v)) if axis=='z' else (lambda u,v:(v,u))
                w,d = xz(7,9)
                slab,cube = 'stone_brick_slab','stone_bricks'
                model = Volume((w,7,d))
                for u,(y,material) in enumerate(((2,slab),(2,slab),(2,cube),(3,slab),(2,cube),(2,slab),(2,slab))):
                    for v in range(9):
                        x,z = xz(u,v)
                        model.put((x,y,z),material)
                flat_joins = Volume(model.size)
                flat_joins.blocks = dict(model.blocks)
                sides = ('east','west') if axis=='z' else ('south','north')
                for u,face in zip((1,5),sides,strict=True):
                    for v in (2,6):
                        x,z = xz(u,v)
                        model.put((x,2,z),f'stone_brick_stairs[facing={face}]')
                interval = [3,5]
                gable = dict(ridge_axis=axis,max_slope_step=1,max_lane_step=1,preserve_join_along=interval)
                request = dict(outline=[[0,0],[w,0],[w,d],[0,d]],y_range=[2,3],
                               max_interior_run=36,max_eave_step=1,gable=gable)
                effect = compile_roof_continuity(request,model.size)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                spec = dict(cube=cube,slab=slab,stairs='stone_brick_stairs',max_raise=1,max_drop=1,refine=True)
                writable = lambda p:interval[0]<=p[2 if axis=='z' else 0]<=interval[1]
                old,_,_ = gable_roof_options(model,effect,spec,writable=writable,budget=6)
                self.assertFalse(old)
                spec['refine_along'] = interval
                choices,issues,cut = gable_roof_options(model,effect,spec,writable=writable,budget=6)
                self.assertTrue(choices,issues)
                self.assertFalse(cut)
                chosen = choices[0]
                self.assertEqual(len(chosen['edits']),6)
                self.assertTrue(all(writable(p) for p in chosen['edits']))
                candidate = Volume(model.size)
                candidate.blocks = dict(model.blocks)|chosen['edits']
                proof,issue = verify_roof_continuity(model,candidate,effect)
                self.assertIsNone(issue)
                joins = proof['gable']['preserved_joins']
                self.assertEqual(joins,chosen['roof_refinement']['scope'])
                self.assertEqual(joins['joins_after']['riser_area'],0)
                self.assertGreater(joins['joins_before']['riser_area'],0)

                false_candidate = Volume(model.size)
                false_candidate.blocks = dict(flat_joins.blocks)|chosen['edits']
                _,new_issue = verify_roof_continuity(flat_joins,false_candidate,effect)
                self.assertEqual(new_issue['code'],'ROOF_REFINEMENT_JOIN_WORSENED')
                empty,_,_ = gable_roof_options(flat_joins,effect,spec,writable=writable,budget=6)
                self.assertFalse(empty)

    def test_automatic_gable_refinement_combines_two_discovered_runs_with_shared_budget(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                xz = (lambda u,v:(u,v)) if axis=='z' else (lambda u,v:(v,u))
                w,d = xz(7,11)
                slab,cube = 'stone_brick_slab','stone_bricks'
                directions = ('east','west') if axis=='z' else ('south','north')
                model = Volume((w,7,d))
                for u,(y,material) in enumerate(((2,slab),(2,slab),(2,cube),(3,slab),(2,cube),(2,slab),(2,slab))):
                    for v in range(11):
                        x,z = xz(u,v)
                        value = material
                        if u in (1,5) and v not in (2,3,6,7):
                            value = f'stone_brick_stairs[facing={directions[u==5]}]'
                        model.put((x,y,z),value)
                request = dict(outline=[[0,0],[w,0],[w,d],[0,d]],y_range=[2,3],
                               max_interior_run=40,max_eave_step=1,
                               gable=dict(ridge_axis=axis,max_slope_step=1,max_lane_step=1))
                effect = compile_roof_continuity(request,model.size)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                recipe = dict(cube=cube,slab=slab,stairs='stone_brick_stairs',max_raise=1,max_drop=1,
                              refine=True,refine_along='auto')
                choices,issues,cut = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=8)
                self.assertTrue(choices,issues)
                self.assertFalse(cut)
                first = choices[0]
                self.assertEqual(len(first['edits']),8)
                scope = first['roof_refinement']
                self.assertEqual([row['along'] for row in scope['runs']],[[2,3],[6,7]])
                self.assertTrue(all(row['joins_after']['riser_area']==0 for row in scope['runs']))
                self.assertEqual(scope['before']['block_seam_area']-scope['after']['block_seam_area'],4)
                less,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=4)
                self.assertTrue(less,issues)
                self.assertTrue(all(len(row['edits'])<=4 for row in less))
                along = 2 if axis=='z' else 0
                protected,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:p[along]<6,budget=8)
                self.assertTrue(protected,issues)
                self.assertEqual([row['along'] for row in protected[0]['roof_refinement']['runs']],[[2,3]])
                self.assertTrue(all(p[along]<6 for row in protected for p in row['edits']))

    def test_gable_search_repairs_cross_layer_bump_without_rewriting_the_band(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                def xz(u,v):
                    return (u,v) if axis=='z' else (v,u)

                w,d = xz(9,7)
                model = Volume((w,8,d))
                slab,cube = 'stone_brick_slab','stone_bricks'
                forward,back = ('east','west') if axis=='z' else ('south','north')
                section = [(2,slab),(2,f'stone_brick_stairs[facing={forward}]'),(2,cube),
                           (2,cube),(3,slab),(2,cube),(2,cube),
                           (2,f'stone_brick_stairs[facing={back}]'),(2,slab)]
                for u,(y,value) in enumerate(section):
                    for v in range(7):
                        x,z = xz(u,v)
                        model.put((x,y,z),value)
                gable = dict(ridge_axis=axis,max_slope_step=1)
                spec = dict(outline=[[0,0],[w,0],[w,d],[0,d]],y_range=[2,4],
                            max_interior_run=30,max_eave_step=2,gable=gable)
                effect = compile_roof_continuity(spec,model.size)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                caps = set()
                for v in (2,3,5):
                    x,z = xz(2,v)
                    caps.add((x,3,z))
                    model.put((x,3,z),slab)
                fault = verify_roof_continuity(model,model,effect)[1]
                self.assertEqual(fault['code'],'ROOF_GABLE_SLOPE')
                recipe = dict(cube=cube,slab=slab,stairs='stone_brick_stairs',max_raise=1,max_drop=1)
                initial = dict(model.blocks)
                variants,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:True,budget=3)
                self.assertTrue(variants,issues)
                self.assertEqual(variants[0]['edits'],dict.fromkeys(caps,'minecraft:air'))
                self.assertEqual(model.blocks,initial)
                for blocked,rule in ((None,dict(recipe,max_drop=0)),(min(caps),recipe)):
                    empty,_,_ = gable_roof_options(model,effect,rule,
                                                   writable=lambda p:p in caps and p!=blocked,budget=3)
                    self.assertFalse(empty)
                self.assertEqual(fault['problem_edges'],6)
                self.assertEqual([run['length'] for run in fault['runs']],[2.0,1.0])
                for p in caps:
                    model.put(p,'air')

                x,z = xz(3,3)
                drift = (x,3,z)
                model.put(drift,slab)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                strict = compile_roof_continuity(dict(spec,gable=dict(gable,max_lane_step=0)),model.size)
                failure = verify_roof_continuity(model,model,strict)[1]
                self.assertEqual(failure['code'],'ROOF_GABLE_LANE_STEP')
                self.assertEqual(failure['problem_edges'],4)
                self.assertEqual([run['length'] for run in failure['runs']],[1.0,1.0])
                options, issues, _ = gable_roof_options(model,strict,recipe,writable=lambda p:True,budget=1)
                self.assertTrue(options,issues)
                self.assertEqual(options[0]['edits'],{drift:'minecraft:air'})
                model.put((x,2,z),'spruce_planks')
                forbidden,_,_ = gable_roof_options(model,strict,recipe,writable=lambda p:True,budget=1)
                self.assertFalse(forbidden)

                model.put((x,2,z),cube)
                for lane in (1,2,4,5):
                    px,pz = xz(3,lane)
                    model.put((px,3,pz),slab)
                model.put(drift,'air')
                choices,issues,_ = gable_roof_options(model,strict,recipe,writable=lambda p:p==drift,budget=1)
                self.assertTrue(choices,issues)
                self.assertEqual(choices[0]['edits'],{drift:'minecraft:stone_brick_slab'})

    def test_gable_repairs_sparse_faults_without_flattening_legal_lane_variation(self):
        for axis in ('x','z'):
            with self.subTest(ridge_axis=axis):
                def xz(u,v):
                    return (u,v) if axis=='z' else (v,u)

                w,d = xz(9,8)
                model = Volume((w,8,d))
                slab,cube = 'stone_brick_slab','stone_bricks'
                forward,back = ('east','west') if axis=='z' else ('south','north')
                section = [(2,slab),(2,f'stone_brick_stairs[facing={forward}]'),(2,cube),
                           (2,cube),(3,slab),(2,cube),(2,cube),
                           (2,f'stone_brick_stairs[facing={back}]'),(2,slab)]
                for u,(y,value) in enumerate(section):
                    for v in range(8):
                        x,z = xz(u,v)
                        model.put((x,y,z),value)
                trim = set()
                for v in (1,2):
                    x,z = xz(3,v)
                    trim.add((x,3,z))
                    model.put((x,3,z),slab)
                effect = compile_roof_continuity(dict(outline=[[0,0],[w,0],[w,d],[0,d]],y_range=[2,4],
                    max_interior_run=30,max_eave_step=2,
                    gable=dict(ridge_axis=axis,max_slope_step=1,max_lane_step=1)),model.size)
                self.assertIsNone(verify_roof_continuity(model,model,effect)[1])
                defects = set()
                for v in (4,6):
                    x,z = xz(2,v)
                    defects.add((x,3,z))
                    model.put((x,3,z),slab)
                recipe = dict(cube=cube,slab=slab,stairs='stone_brick_stairs',max_raise=1,max_drop=1)
                options,issues,_ = gable_roof_options(model,effect,recipe,writable=lambda p:p not in trim,budget=2)
                self.assertTrue(options,issues)
                self.assertEqual(options[0]['edits'],dict.fromkeys(defects,'minecraft:air'))
                self.assertEqual(options[0]['fit_mode'],'local')
                blocked,_,_ = gable_roof_options(model,effect,recipe,writable=lambda p:p not in trim,budget=1)
                self.assertFalse(blocked)

    def test_full_caps_at_an_l_shaped_seam_can_bevel_down(self):
        model = Volume((9, 5, 9))
        rows = ('00000000', '00000000', '00011110', '00011110',
                '00011000', '00011000', '00000000', '00000000')
        palette = dict(cube='dark_prismarine', slab='dark_prismarine_slab', stairs='dark_prismarine_stairs')
        surface = {}
        for z, row in enumerate(rows):
            for x, value in enumerate(row):
                model.put((x, 1, z), 'spruce_planks')
                model.put((x, 2, z), palette['cube' if value == '1' else 'slab'])
                surface[x,z] = 2
        initial = dict(model.blocks)
        result = refine_hip_risers(model, surface, **palette)
        self.assertEqual(model.blocks, initial)
        self.assertEqual(result['before']['block_boundary_edges'], 32)
        self.assertEqual(result['after']['block_boundary_edges'], 0)
        get = lambda pos: result['edits'].get(pos, model.get(pos))
        self.assertEqual({initial[p] for p in result['edits']},
                         {'minecraft:dark_prismarine', 'minecraft:dark_prismarine_slab'})
        for p, value in result['edits'].items():
            x, y, z = p
            self.assertEqual(y, 2)
            self.assertTrue(0 < x < 7 and 0 < z < 7)
            self.assertEqual(value, updated_stair(get, p))
            self.assertEqual(len([cell for cell in collision_cells(value)[0] if cell[1] == 0]), 4)
        protected = set(result['edits'])
        limited = refine_hip_risers(model, surface, **palette, protected=protected)
        self.assertTrue(protected.isdisjoint(limited['edits']))

    def test_budgeted_multi_slope_refinement_preserves_eave_and_peak_cells(self):
        from nbt_building.detail_eaves import eave_footprint
        from nbt_building.roof_continuity import compile_roof_continuity, verify_roof_continuity
        from nbt_building.roof_courses import _RoofOverlay
        from nbt_building.roof_hip_repair import hip_roof_options

        model = Volume((16,7,16))
        outline = [[2,2],[14,2],[14,9],[9,9],[9,14],[2,14]]
        _,_,footprint = eave_footprint(outline,model.size)
        effect = compile_roof_continuity(dict(outline=outline,y_range=[2,5],max_interior_run=28,max_eave_step=3,
                                              preserve_eave_profile=True,preserve_peak_area=True),model.size)
        remaining = set(footprint)
        depth = 0
        while remaining:
            boundary = {p for p in remaining if any((p[0]+dx,p[1]+dz) not in remaining
                        for dx,dz in ((1,0),(-1,0),(0,1),(0,-1)))}
            y = 2+depth//2
            for x,z in boundary:
                for layer in range(1,y):
                    model.put((x,layer,z),'spruce_planks')
                model.put((x,y,z),'dark_prismarine' if depth%2 else 'dark_prismarine_slab')
            remaining -= boundary
            depth += 1
        recipe = dict(cube='dark_prismarine',slab='dark_prismarine_slab',stairs='dark_prismarine_stairs',
                      max_raise=1,max_drop=1)
        options,_,search = hip_roof_options(model,effect,recipe,writable=lambda p:True,readable=lambda p:True,budget=8)
        self.assertTrue(options)
        self.assertEqual(search['budgets_tested'],[1,4,8])
        for option in options:
            profile = option['roof_refinement']
            self.assertLessEqual(len(option['edits']),profile['max_writes'])
            self.assertLess(profile['after']['block_seam_area'],profile['before']['block_seam_area'])
            proof,issue = verify_roof_continuity(model,_RoofOverlay(model,option['edits']),effect)
            self.assertIsNone(issue)
            self.assertEqual(proof['peak_area']['half_cells'],profile['preserved_peak_half_cells'])
            self.assertEqual(proof['eave_profile']['changed_positions'],0)
        none,_,_ = hip_roof_options(model,effect,recipe,writable=lambda p:True,readable=lambda p:False,budget=8)
        self.assertEqual(none,[])

    def test_signed_roof_peak_area_rejects_widening_at_the_same_height(self):
        from nbt_building.roof_continuity import compile_roof_continuity,verify_roof_continuity
        from nbt_building.roof_courses import _RoofOverlay

        model = Volume((10,5,10))
        model.box((2,2,2),(7,2,7),'dark_prismarine_slab')
        model.put((4,2,4),'dark_prismarine')
        outline = [[2,2],[8,2],[8,8],[2,8]]
        effect = compile_roof_continuity(dict(outline=outline,y_range=[2,3],max_interior_run=16,max_eave_step=4,
                                              preserve_peak_area=True),model.size)
        _,issue = verify_roof_continuity(model,_RoofOverlay(model,{(4,2,5):'minecraft:dark_prismarine'}),effect)
        self.assertEqual(issue['code'],'ROOF_PEAK_AREA_CHANGED')
        self.assertEqual((issue['peak_before'],issue['peak_after'],issue['added_half_cells']),(3,3,4))

    def test_joint_caps_break_tied_cross_layer_risers_with_one_budget(self):
        from nbt_building.roof_continuity import compile_roof_continuity, roof_surface
        from nbt_building.roof_courses import _RoofOverlay, _roof_heights, roof_riser_zones
        from nbt_building.roof_hip_repair import _coordinated_upper_tiles, _ordered_interior_runs
        from nbt_registry import effective

        model = Volume((16,7,16))
        model.box((2,2,2),(13,2,13),'dark_prismarine')
        model.box((5,3,2),(8,3,13),'dark_prismarine_slab')
        model.put((6,3,7),'dark_prismarine')
        effect = compile_roof_continuity(dict(outline=[[2,2],[14,2],[14,14],[2,14]],y_range=[2,4],
                                              max_interior_run=20,max_eave_step=2),model.size)
        surface = roof_surface(model,effect)
        heights = _roof_heights(model,surface)
        runs = _ordered_interior_runs(heights,effect)
        allowed = lambda p: True
        args = (model,effect,surface,heights,runs,'minecraft:dark_prismarine_slab',
                effective('minecraft:dark_prismarine'))
        plans, groups = _coordinated_upper_tiles(*args,allowed,allowed,4)
        self.assertEqual(len(groups),2)
        self.assertTrue(plans)
        self.assertEqual(plans,_coordinated_upper_tiles(*args,allowed,allowed,4)[0])
        self.assertFalse(_coordinated_upper_tiles(*args,allowed,allowed,3)[0])
        self.assertFalse(_coordinated_upper_tiles(*args,lambda p:p[0]!=4,allowed,4)[0])
        self.assertFalse(_coordinated_upper_tiles(*args,allowed,lambda p:p[0]!=9,4)[0])
        original = dict(model.blocks)
        for changes in plans:
            self.assertEqual(len(changes),4)
            self.assertEqual({p[0] for p in changes},{4,9})
            left = {p:value for p,value in changes.items() if p[0]==4}
            def longest(edits):
                trial = _RoofOverlay(model,edits)
                measured = _roof_heights(trial,roof_surface(trial,effect))
                return roof_riser_zones(measured,effect['interior'])['interior']['longest']
            self.assertEqual(longest(left),20)
            self.assertLess(longest(changes),20)
        self.assertEqual(model.blocks,original)


    def test_course_ranking_preserves_lining_and_honours_protected_blocks(self):
        model = Volume((7, 6, 6))
        reference = (1, 2, 2, 3)
        alternate = (1, 1, 2, 3)
        indices, surface = {}, {}
        for x, level in enumerate(reference, 1):
            for z in (1, 2, 3):
                y = 2 + (level-1)//2
                indices[x, z], surface[x, z] = x-1, y
                if y == 3:
                    model.put((x, 2, z), 'spruce_planks')
                model.put((x, y, z), 'dark_prismarine_slab' if level % 2 else 'dark_prismarine')
        original = dict(model.blocks)
        materials = dict(base_y=2, cube='dark_prismarine', slab='dark_prismarine_slab',
                         stairs='dark_prismarine_stairs', lining='spruce_planks')
        candidates = rank_hip_courses(model, surface, indices, reference, [alternate, reference], **materials)
        self.assertEqual({row['profile'] for row in candidates}, {alternate, reference})
        for row in candidates:
            self.assertTrue(row['edits'])
            self.assertNotIn((4, 2, 2), row['edits'])
            self.assertLessEqual(row['risers']['max_height'], 1)
            get = lambda pos: row['edits'].get(pos, model.get(pos))
            for pos in row['edits']:
                self.assertEqual(updated_stair(get, pos), get(pos))
        left = rank_hip_courses(model, surface, indices, reference, [alternate, reference],
                                protected=[(2, 2, 2)], **materials)
        self.assertEqual([row['profile'] for row in left], [reference])
        self.assertEqual(model.blocks, original)
        with self.assertRaisesRegex(ValueError, 'endpoints'):
            rank_hip_courses(model, surface, indices, reference, [(1, 1, 2, 2)], **materials)
        lowered, = rank_hip_courses(model, surface, indices, reference, [(1, 1, 2, 2)],
                                    **materials, max_peak_drop=1)
        self.assertEqual(lowered['surface'][4, 2], 2)
        self.assertEqual(lowered['edits'][4, 3, 2], 'minecraft:air')
        self.assertEqual(lowered['edits'][4, 2, 2], 'minecraft:dark_prismarine')
        self.assertFalse(rank_hip_courses(model, surface, indices, reference, [lowered['profile']],
                                        **materials, max_peak_drop=1, protected=[(4, 3, 2)]))
        with self.assertRaisesRegex(ValueError, 'full block'):
            rank_hip_courses(model, surface, indices, reference, [alternate], **(materials | {'lining': 'torch'}))
        model.put((4, 2, 2), 'torch')
        with self.assertRaisesRegex(ValueError, 'full backing'):
            rank_hip_courses(model, surface, indices, reference, [alternate], **materials)

    def test_protection_occupied_destinations_bounds_and_budget_remain_atomic(self):
        edits, _ = modelling_plan(self.model, self.operation)
        point, value = edits[0]
        with self.assertRaises(ValueError):
            modelling_plan(self.model, self.operation, protected=[point])
        self.model.put(point, 'gold_block')
        with self.assertRaises(ValueError):
            modelling_plan(self.model, self.operation)
        self.assertEqual(self.model.get(point), 'minecraft:gold_block')
        self.model.put(point, 'air')
        for changes in (dict(max_writes=1), dict(rise=40), dict(curve_power=True),
                        dict(eave_lift=float('nan')), dict(roof='hip')):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                modelling_plan(self.model, dict(self.operation, **changes))
        self.assertEqual(self.model.blocks, {})

    def test_structure_agent_compiles_the_same_roof_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            spec = dict(name='曲面屋顶试件', size=list(self.model.size), anchor=[0,0,0],
                        operations=[self.operation], max_changed_blocks=12000)
            candidate = dispatch(Path(directory), 'structure_preview', dict(spec=spec))
            data = build(Path(directory), spec)
            expected = dict(modelling_plan(self.model, self.operation)[0])
            actual = {tuple(row[:3]): data['palette'][row[3]] for row in data['blocks']}
            self.assertEqual(actual, expected)
            self.assertTrue(candidate['content_sha256'])

    def test_half_step_gable_preserves_rise_symmetry_and_contacts_on_both_axes(self):
        from nbt_building.detail_search import _half_cells, _pieces
        from nbt_registry import effective
        for span, axis, rise in ((28, 'z', 6.5), (19, 'x', 4), (15, 'z', 7), (12, 'x', 5.5)):
            with self.subTest(span=span, axis=axis, rise=rise):
                cross = 0 if axis == 'z' else 2
                along = 2 - cross
                lo, hi = [2, 4, 2], [9, 19, 9]
                hi[cross] = lo[cross] + span - 1
                op = dict(kind='auto_roof', roof='gable', ridge_axis=axis, lo=lo, hi=hi, rise=rise,
                          finish='half_steps', state='dark_prismarine', slab_state='dark_prismarine_slab',
                          stair_state='dark_prismarine_stairs', verge_materials=dict(state='dark_oak_planks',
                              slab_state='dark_oak_slab', stair_state='dark_oak_stairs'))
                edits, report = modelling_plan(self.model, op)
                cells = _half_cells({pos: (value, False) for pos, value in edits}, 'roof')
                self.assertEqual(len(list(_pieces(cells))), 1)
                sections = []
                for index in (lo[along], lo[along] + 1, hi[along]):
                    tops = {}
                    for cell in cells:
                        if cell[along] // 2 == index:
                            tops[cell[cross]] = max(tops.get(cell[cross], 0), cell[1] + 1)
                    sections.append([tops[key] / 2 for key in sorted(tops)])
                heights = sections[0]
                self.assertEqual(sections, [heights] * 3)
                self.assertEqual(heights, heights[::-1])
                self.assertEqual(max(heights) - min(heights), rise)
                self.assertTrue(all(0 <= b-a <= 0.5 for a, b in zip(heights[:span], heights[1:span])))
                self.assertEqual(report['profile']['maximum_step'], 0.5)
                self.assertTrue(any('dark_oak_stairs' in v for _, v in edits))
                self.assertTrue(all((effective(value)[0].startswith('minecraft:dark_oak_')) ==
                                    (pos[along] in (lo[along], hi[along])) for pos, value in edits))
                for index in range(span):
                    x, z = lo[0], lo[2]
                    if axis == 'z':
                        x += index
                    else:
                        z += index
                    self.assertEqual(roof_surface(op)(x, z), max(heights[2*index:2*index+2]))

    def test_half_step_impossible_slope_and_unscoped_verge_are_rejected(self):
        op = dict(kind='auto_roof', roof='gable', lo=[2, 4, 2], hi=[6, 19, 11], rise=2,
                  finish='half_steps')
        edits, _ = modelling_plan(self.model, op)
        occupied = edits[0][0]
        cases = (dict(rise=2.5), dict(rise=1.2), dict(roof='hip'), dict(max_writes=1),
                 dict(verge_materials={'stair_state': 'stone'}), dict(finish='slabs', verge_materials={}),
                 dict(hi=[6, 5, 11]), dict(lining_materials={}),
                 dict(thickness=2, lining_materials={'state': 'spruce_slab'}),
                 dict(thickness=2, finish='slabs', lining_materials={}))
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                modelling_plan(self.model, dict(op, **changes))
        with self.assertRaises(ValueError):
            modelling_plan(self.model, op, protected=[occupied])
        self.model.put(occupied, 'gold_block')
        with self.assertRaises(ValueError):
            modelling_plan(self.model, op)
        self.assertEqual(self.model.get(occupied), 'minecraft:gold_block')

    def test_lined_gable_keeps_a_continuous_constant_halfcell_section(self):
        from nbt_building.detail_search import _half_cells, _pieces

        for axis, thickness, span, rise in (('z', 2, 28, 6.5), ('x', 3, 19, 4), ('z', 2, 15, 7)):
            with self.subTest(axis=axis, thickness=thickness, span=span):
                cross = 0 if axis == 'z' else 2
                lo, hi = [2, 4, 2], [7, 19, 7]
                hi[cross] = lo[cross] + span - 1
                roof = dict(kind='auto_roof', roof='gable', ridge_axis=axis, lo=lo,
                            hi=hi, finish='half_steps', rise=rise, thickness=thickness)
                exterior, _ = modelling_plan(self.model, roof)
                edits, report = modelling_plan(self.model, dict(roof, lining_materials={}))
                lining = {pos: (value, False) for pos, value in edits if value.startswith('minecraft:spruce_')}
                self.assertTrue(any('half=top' in value for value, _ in lining.values()))
                if span == 28:
                    self.assertTrue(any('type=top' in value for value, _ in lining.values()))
                lining_cells = _half_cells(lining, 'lining')
                occupied = _half_cells({pos: (value, False) for pos, value in edits}, 'roof')
                previous = _half_cells({pos: (value, False) for pos, value in exterior}, 'exterior')
                self.assertEqual(len(list(_pieces(occupied))), 1)
                skin = occupied - lining_cells
                self.assertTrue(all(any((x, y + 1, z) in skin for x, y, z in piece)
                                    for piece in _pieces(lining_cells)))

                def columns(cells):
                    result = {}
                    for x, y, z in cells:
                        result.setdefault((x, z), set()).add(y)
                    return result

                lining_columns, old_columns = columns(lining_cells), columns(previous)
                depth = 2 * thickness - 1
                for pos, levels in columns(occupied).items():
                    top, bottom = max(levels), min(levels)
                    self.assertEqual(top, max(old_columns[pos]))
                    self.assertEqual(bottom, min(lining_columns[pos]))
                    self.assertEqual(levels, set(range(bottom, top + 1)))
                    self.assertEqual(top - bottom + 1, depth)
                self.assertEqual(report['profile']['lining']['vertical_thickness'], depth / 2)
                self.assertEqual(report['profile']['lining']['eave_bottom'], lo[1])

    def test_half_step_works_through_structure_preview_and_keeps_the_requested_backing(self):
        op = dict(kind='auto_roof', label='半格坡屋顶', classification='body',
                  lo=[1, 3, 1], hi=[14, 10, 8], footprint=[[2, 2], [13, 7]], eaves=1,
                  roof='gable', ridge_axis='z', rise=3.5, finish='half_steps', thickness=2,
                  verge_materials=dict(slab_state='dark_oak_slab'))
        edits, report = modelling_plan(self.model, op)
        expected = dict(edits)
        self.assertEqual(report['profile']['eave_top'], 4.5)
        self.assertEqual(report['profile']['ridge_top'], 8.0)
        self.assertTrue(report['profile']['verge_materials_applied'])
        self.assertEqual(expected[(1, 3, 1)], 'minecraft:stone_bricks')
        changed_slab = next(pos for pos, value in edits if pos[2] == 1 and value == 'minecraft:dark_oak_slab')
        self.assertEqual(expected[changed_slab[:2] + (2,)], 'minecraft:stone_brick_slab[type=bottom,waterlogged=false]')
        self.assertEqual(expected[(1, 4, 1)], expected[(1, 4, 2)])
        self.assertFalse(report['structural_support_verified'])
        with tempfile.TemporaryDirectory() as directory:
            spec = dict(name='半格顶皮试件', size=list(self.model.size), anchor=[0, 0, 0], operations=[op])
            self.assertTrue(dispatch(Path(directory), 'structure_preview', dict(spec=spec))['content_sha256'])
            data = build(Path(directory), spec)
            actual = {tuple(row[:3]): data['palette'][row[3]] for row in data['blocks']}
            self.assertEqual(actual, expected)
            lined = dict(op, lining_materials={})
            lined_edits, _ = modelling_plan(self.model, lined)
            spec['operations'] = [lined]
            self.assertTrue(dispatch(Path(directory), 'structure_preview', dict(spec=spec))['content_sha256'])
            data = build(Path(directory), spec)
            actual = {tuple(row[:3]): data['palette'][row[3]] for row in data['blocks']}
            self.assertEqual(actual, dict(lined_edits))


if __name__ == '__main__':
    unittest.main(verbosity=2)
