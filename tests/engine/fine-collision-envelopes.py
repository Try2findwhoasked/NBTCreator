"""Verified fine blocks are conservative obstacles, never synthetic floor support."""
from itertools import product
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'.agents/skills/minecraft-nbt-modeler/scripts'))
from nbt_collision import (
    BOUNDED_OBSTACLES,TALL_OBSTACLES,_Space,bounded_obstacle,check_routes,collision_cells,
    fixture_clearance_boxes,fixture_outline_boxes,state_support,
)
from nbt_model import Model
from nbt_registry import registry


class FineEnvelopes(unittest.TestCase):
    def test_reserved_clearance_is_exact_and_never_provides_floor_support(self):
        model = Model((8,6,8))
        model.box((0,0,0),(7,0,7),'stone')
        start,target = [1.5,1,3.5],[5.5,1,3.5]
        reservation = [3.2,1,3.2,3.8,2.8,3.8]
        solo = check_routes(model,start,{'goal':target})
        occupied = check_routes(model,start,{'goal':target},clearance_boxes=[reservation])
        self.assertTrue(solo['passed'] and occupied['passed'])
        self.assertNotEqual(solo['targets'][0]['path'],occupied['targets'][0]['path'])
        self.assertEqual(occupied['reserved_clearance_boxes'],[reservation])
        self.assertEqual(check_routes(model,start,{'goal':target}),solo)
        self.assertTrue(check_routes(model,start,{'goal':[3.5,1,2.9]},clearance_boxes=[reservation])['passed'])
        air = Model((8,6,8))
        self.assertFalse(check_routes(air,[3.5,1,3.5],{'goal':[3.5,1,3.5]},
                                      clearance_boxes=[[3,0,3,4,1,4]])['start_standing'])
        with self.assertRaises(ValueError):
            check_routes(model,start,{'goal':target},clearance_boxes=[[2,1,2,1,2,3]])

    def test_off_grid_aisle_checks_continuous_clearance_and_support(self):
        from nbt_building.operation_route import compile_operation_route, verify_operation_route

        model = Model((10,8,10))
        model.box((0,0,0),(9,0,9),'stone')
        wall = 'stone_brick_wall[east=none,north=low,south=low,up=false,west=none]'
        fence = 'oak_fence[east=false,north=true,south=true,west=false]'
        for z in range(2,7):
            model.put((4,1,z),wall)
            model.put((5,1,z),fence)
        start,goal = (5+1/32,1,2.5),(5+1/32,1,6.5)
        route = check_routes(model,start,{'end':goal},clearance_width=.66)
        self.assertTrue(route['passed'])
        self.assertEqual(route['reachable_poses'],0)
        self.assertEqual(route['targets'][0]['path_method'],'continuous_flat')
        self.assertTrue(all(p[0]==start[0] for p in route['targets'][0]['path']))
        spec = dict(room=[[0,0,0],[9,7,9]],stops={'start':start,'end':goal},
                    order=['start','end'],max_length=4,clearance_width=.66)
        proof,issue = verify_operation_route(model,compile_operation_route(spec,model.size))
        self.assertIsNone(issue)
        self.assertEqual(proof['minimum_width'],.6875)
        self.assertEqual(proof['legs'][0]['path_method'],'continuous_flat')
        with self.assertRaisesRegex(ValueError,'half-grid stops'):
            compile_operation_route(dict(spec,path_selection='shortest_widest'),model.size)
        model.put((4,1,4),wall.replace('up=false','up=true'))
        self.assertFalse(check_routes(model,start,[goal],clearance_width=.66)['passed'])
        model.put((4,1,4),wall)
        for x in (4,5):
            model.put((x,0,4),'air')
        gap = check_routes(model,start,[goal],clearance_width=.66)
        self.assertTrue(gap['start_standing'] and gap['targets'][0]['standing'])
        self.assertFalse(gap['passed'])

    def test_grid_approach_can_attach_a_continuous_off_grid_level_section(self):
        model = Model((10,7,9))
        model.box((0,0,0),(9,0,8),'stone')
        model.box((0,1,2),(9,1,2),'stone_slab[type=bottom]')
        model.box((0,1,3),(9,1,8),'stone')
        for z in range(4,8):
            model.put((4,2,z),'stone_brick_wall[east=none,north=low,south=low,up=false,west=none]')
            model.put((5,2,z),'oak_fence[east=false,north=true,south=true,west=false]')
        start,goal = (5,1,1.5),(5+1/32,2,5.5)
        route = check_routes(model,start,[goal],clearance_width=.66)
        self.assertTrue(route['passed'],route['targets'])
        target, = route['targets']
        self.assertEqual(target['path_method'],'grid_then_continuous_flat')
        self.assertTrue(any(p[1]==1.5 for p in target['path']))
        self.assertEqual(target['path'][-1],list(goal))

    def test_explicit_stone_wall_restores_a_real_gap_without_allowing_a_post_in_it(self):
        model = Model((10,8,10))
        model.box((0,0,0),(9,0,9),'stone')
        for x in (3,6):
            model.box((x,1,0),(x,3,9),'stone')
        left,right = (4,1,4),(5,1,4)
        start,goal = (5,1,2.5),(5,1,6.5)
        for p in (left,right):
            model.put(p,'stone_brick_wall')
        bounded = check_routes(model,start,[goal])
        self.assertFalse(bounded['passed'])
        self.assertEqual(bounded['collision_mode'],'bounded_obstacles_exact_support')
        wall = 'stone_brick_wall[east=none,north=low,south=tall,up=false,west=none]'
        for p in (left,right):
            model.put(p,wall)
        exact = check_routes(model,start,[goal],conservative_obstacles=False)
        self.assertTrue(exact['passed'])
        self.assertTrue(exact['exact_geometry_supported'])
        self.assertFalse(check_routes(model,start,[goal],clearance_width=.65)['passed'])
        self.assertFalse(_Space(model).clear_box((4.4,2.1,4.4),(4.6,2.4,4.6)))
        self.assertFalse(_Space(model).supported((4.5,2.5,4.5)))
        model.put(left,wall.replace('up=false','up=true'))
        post = check_routes(model,start,[goal],conservative_obstacles=False)
        self.assertTrue(post['exact_geometry_supported'])
        self.assertFalse(post['passed'])

    def test_stone_wall_separates_outline_from_collision_and_retains_unverified_envelopes(self):
        wall = 'stone_brick_wall[east=none,north=low,south=none,up=false,west=none]'
        tall = wall.replace('north=low','north=tall')
        self.assertEqual(fixture_clearance_boxes(wall),fixture_clearance_boxes(tall))
        self.assertEqual(fixture_clearance_boxes(wall),(
            (5/16,0,5/16,11/16,1.5,11/16),(5/16,0,0,11/16,1.5,5/16)))
        self.assertEqual(fixture_outline_boxes(wall)[0][4],14/16)
        self.assertEqual(fixture_outline_boxes(tall)[0][4],1)
        for value in (wall.replace('up=false,',''),
                      wall.replace('west=none','west=none,waterlogged=true'),
                      wall.replace('north=low','north=none')):
            self.assertFalse(fixture_clearance_boxes(value))
            self.assertEqual(state_support(value)['route_collision'],'bounded')

    def test_fence_gate_retains_exact_closed_height_and_opens_the_static_route(self):
        model = Model((5,6,8))
        model.box((0,0,0),(4,0,7),'stone')
        for x in (1,3):
            model.box((x,1,0),(x,3,7),'stone')
        gate = (2,1,4)
        start,goal = (2.5,1,2.5),(2.5,1,6.5)
        model.put(gate,'spruce_fence_gate[facing=north,in_wall=true,open=false]')
        closed = check_routes(model,start,[goal],conservative_obstacles=False)
        self.assertTrue(closed['exact_geometry_supported'])
        self.assertFalse(closed['passed'])
        self.assertFalse(_Space(model).clear_box((2.4,2.2,4.4),(2.6,2.4,4.6)))
        self.assertFalse(_Space(model).supported((2.5,2.5,4.5)))
        model.put(gate,'spruce_fence_gate[facing=north,in_wall=true,open=true]')
        opened = check_routes(model,start,[goal],conservative_obstacles=False)
        self.assertTrue(opened['exact_geometry_supported'])
        self.assertTrue(opened['passed'])

    def test_dry_cauldron_has_a_hollow_bowl_and_no_walking_support(self):
        model = Model((5,5,5))
        model.put((2,1,2),'cauldron')
        space = _Space(model)
        self.assertTrue(space.clear_box((2.3,1.3,2.3),(2.7,1.9,2.7)))
        self.assertFalse(space.clear_box((2.3,1.2,2.3),(2.7,1.23,2.7)))
        self.assertTrue(space.clear_box((2.02,1.03,2.4),(2.1,1.17,2.6)))
        self.assertFalse(space.clear_box((2.02,1.2,2.4),(2.1,1.24,2.6)))
        self.assertFalse(space.supported((2.5,1.25,2.5)))
        self.assertEqual(state_support('cauldron')['route_collision'],'exact')
        self.assertEqual(state_support('water_cauldron[level=1]')['route_collision'],'unknown')

    def test_verified_flowers_are_passable_and_never_provide_support(self):
        for value in ('allium', 'lilac[half=lower]', 'lilac[half=upper]'):
            self.assertEqual(collision_cells(value), ((), None))
            model=Model((5,5,5));model.box((0,0,0),(4,0,4),'dirt')
            model.put((2,1,2),value)
            self.assertTrue(check_routes(model,(1.5,1,2.5),[(3.5,1,2.5)],conservative_obstacles=False)['passed'])
            empty=Model((3,4,3));empty.put((1,0,1),value)
            self.assertFalse(_Space(empty).supported((1.5,1,1.5)))

    def test_all_whitelisted_state_combinations_are_valid_and_have_no_exact_collision_claim(self):
        for short in sorted(BOUNDED_OBSTACLES|TALL_OBSTACLES):
            entry=registry()['blocks']['minecraft:'+short];keys=sorted(entry['properties'])
            for values in product(*(entry['properties'][key] for key in keys)):
                value=short+('['+','.join(k+'='+v for k,v in zip(keys,values))+']' if keys else '')
                self.assertTrue(bounded_obstacle(value),value)
                self.assertIsNotNone(collision_cells(value)[1],value)
        for value in ('anvil','oak_door','example:stone_brick_wall','chain[axis=invalid]'):
            self.assertFalse(bounded_obstacle(value),value)

    def test_walls_and_all_fence_materials_keep_the_full_one_and_half_block_obstacle(self):
        for value in sorted(TALL_OBSTACLES):
            with self.subTest(value=value):
                model=Model((5,5,5));model.put((2,1,2),value);space=_Space(model)
                self.assertFalse(space.clear_box((2.3,2.1,2.3),(2.7,2.4,2.7)))
                self.assertTrue(space.clear_box((2.3,2.6,2.3),(2.7,2.8,2.7)))
                self.assertFalse(space.supported((2.5,2.5,2.5)))

    def test_routes_can_avoid_fine_details_without_hiding_collision_scope(self):
        model=Model((12,8,10));model.box((0,0,0),(11,0,9),'stone')
        values=('stone_brick_wall','oak_fence','white_stained_glass_pane','spruce_trapdoor',
                'end_rod','chain','snow[layers=8]','white_carpet','stone_pressure_plate')
        for x,value in enumerate(values,1):model.put((x,1,1),value)
        report=check_routes(model,(1.5,1,5.5),[(10.5,1,5.5)])
        self.assertTrue(report['passed'])
        self.assertFalse(report['exact_geometry_supported'])
        self.assertTrue(report['route_geometry_supported'])
        self.assertFalse(report['support_from_proxies_allowed'])
        strict=check_routes(model,(1.5,1,5.5),[(10.5,1,5.5)],conservative_obstacles=False)
        self.assertFalse(strict['passed'])
        self.assertTrue(strict['unknown_shapes'])

    def test_every_unit_proxy_cannot_hold_a_player_over_a_missing_floor(self):
        for value in sorted(BOUNDED_OBSTACLES):
            model=Model((3,4,3));model.put((1,0,1),value)
            self.assertFalse(_Space(model).supported((1.5,1,1.5)),value)

    def test_dry_walking_distinguishes_water_from_unsupported_shapes(self):
        model=Model((8,5,6));model.box((0,0,0),(7,0,5),'stone')
        model.box((1,1,1),(6,1,1),'water[level=0]')
        model.put((1,1,2),'water[level=7]')
        start=(1.5,1,4.5)
        targets={'dry':(6.5,1,4.5),'water':(3.5,1,1.5),'above_water':(3.5,2,1.5)}
        dry=check_routes(model,start,{'dry':targets['dry']})
        self.assertTrue(dry['passed'])
        self.assertFalse(dry['unknown_shapes'])
        self.assertEqual({row['state'] for row in dry['conservative_obstacles']},
                         {'minecraft:water[level=0]','minecraft:water[level=7]'})
        excluded=check_routes(model,start,targets)
        self.assertFalse(excluded['passed'])
        self.assertFalse(excluded['targets'][1]['standing'])
        self.assertFalse(excluded['targets'][2]['standing'])
        strict=check_routes(model,start,{'dry':targets['dry']},conservative_obstacles=False)
        self.assertFalse(strict['passed'])
        self.assertTrue(strict['unknown_shapes'])

    def test_dry_lanterns_leave_their_real_clearance_and_keep_a_width_gate(self):
        model = Model((4, 6, 7))
        model.box((0, 0, 0), (3, 0, 6), 'stone')
        for wall in (0, 3):
            model.box((wall, 1, 0), (wall, 5, 6), 'stone')
        for x in (1, 2):
            model.put((x, 2, 3), 'lantern[hanging=true,waterlogged=false]')
            model.put((x, 3, 3), 'chain[axis=y]')
            model.put((x, 4, 3), 'stone')
        start, goal = (2, 1, 1.5), (2, 1, 5.5)
        passing = check_routes(model, start, [goal], conservative_obstacles=False)
        self.assertTrue(passing['passed'], passing)
        self.assertTrue(passing['exact_geometry_supported'])
        self.assertEqual(passing['collision_mode'], 'exact_shapes')
        self.assertEqual(sum(row['count'] for row in passing['exact_clearance_details']), 4)
        self.assertFalse(check_routes(model, start, [goal], clearance_width=1.2)['passed'])
        self.assertFalse(_Space(model).standing((1.5, 1, 3.5)))
        self.assertTrue(_Space(model).standing((2, 1, 3.5)))
        model.put((1, 2, 3), 'lantern[hanging=true,waterlogged=true]')
        wet = check_routes(model, start, [goal])
        self.assertFalse(wet['passed'])
        self.assertEqual(len(wet['conservative_obstacles']), 1)

    def test_explicit_fence_leaves_slender_clearance_and_blocks_above_its_cell(self):
        model = Model((7,6,7))
        pos = (3,1,3)
        fence = 'spruce_fence[north=true,east=false,south=true,west=false,waterlogged=false]'
        model.put(pos,fence)
        self.assertEqual(state_support(fence), dict(valid=True, route_collision='exact', exact_contact=False,
                                                   support_geometry=False, reason=None))
        for conservative in ('spruce_fence', fence.replace('waterlogged=false','waterlogged=true')):
            self.assertEqual(state_support(conservative)['route_collision'],'bounded')
            self.assertFalse(state_support(conservative)['support_geometry'])
        precise = _Space(model)
        self.assertTrue(precise.clear_box((3.0,1.2,3.1),(3.3,1.4,3.9)))
        self.assertFalse(precise.clear_box((3.45,2.15,3.45),(3.55,2.35,3.55)))
        self.assertFalse(precise.supported((3.5,2.5,3.5)))
        model.put(pos,'spruce_fence')
        bounded = _Space(model)
        self.assertFalse(bounded.clear_box((3.0,1.2,3.1),(3.3,1.4,3.9)))

    def test_open_trapdoor_back_and_lectern_use_fractional_clearance(self):
        model = Model((6, 5, 6))
        model.put((1, 1, 1), 'spruce_trapdoor[facing=south,open=true]')
        model.put((3, 1, 1), 'lectern[facing=west]')
        model.put((4, 1, 1), 'barrel[facing=up,open=true]')
        space = _Space(model)
        self.assertFalse(space.clear_box((1.1, 1.1, 1.1), (1.8, 1.9, 1.2)))
        self.assertTrue(space.clear_box((1.1, 1.1, 1.2), (1.8, 1.9, 1.9)))
        self.assertTrue(space.clear_box((3.05, 1.2, 1.05), (3.2, 1.8, 1.2)))
        self.assertFalse(space.clear_box((3.3, 1.2, 1.3), (3.7, 1.8, 1.7)))
        self.assertFalse(space.supported((1.5, 2, 1.5)))
        self.assertFalse(space.supported((3.5, 2, 1.5)))
        self.assertTrue(space.supported((4.5, 2, 1.5)))

    def test_fine_chain_clearance_never_provides_half_grid_floor_support(self):
        model = Model((4, 5, 4))
        model.put((1, 1, 1), 'chain[axis=y]')
        space = _Space(model)
        self.assertFalse(space.supported((1.5, 2, 1.5)))
        self.assertTrue(space.clear_box((1.6, 1, 1.4), (1.7, 1.9, 1.6)))
        self.assertFalse(space.clear_box((1.58, 1, 1.4), (1.7, 1.9, 1.6)))


if __name__=='__main__':unittest.main(verbosity=2)
