
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import ENGINE
from nbt_agent.authoring_detail_search import _confirm_geometry
from nbt_assembly import Volume
from nbt_review.detail_candidate_review import _placement_frontiers, _review_actions, shared_detail_levels
from nbt_review.detail_diagnostics import Frame, shared_projected_levels
from nbt_review.detail_feedback import view_votes
from nbt_review.detail_relief import FINE_MIN_RADIUS, FINE_SCALES, node_relief, shared_relief
from nbt_review.joint_visibility import JointVisibility
from nbt_review.material_review import checked_material_geometry, shared_material_hits
from nbt_review.followup_camera import _pick, plan_camera_request
from nbt_review.regional_geometry import LEGACY_METHOD, geometry_changes, measure_region
from nbt_snbt import save_snbt
from nbt_composition.working_model import file_hash


def frame(rgb, visible=None):
    if visible is None:
        visible = np.ones(rgb.shape[:2], dtype=bool)
    return SimpleNamespace(rgb=rgb, visible=visible)


class CandidateReview(unittest.TestCase):
    def test_material_boundaries_respect_plane_and_budget_layout(self):
        from nbt_agent.authoring_material_preview import prefer_complete_boundaries
        from nbt_review.material_layout import boundary_errors, half_edges, layout_position_sets

        positions = {(x,0,z) for x in range(4) for z in range(4)}
        cells = {(p,(x,1,z)) for p in positions for x in (0,1) for z in (0,1)}
        edges = half_edges(cells,1)
        self.assertEqual(len(edges),48)
        p,q = (0,0,0),(1,0,0)
        self.assertFalse(half_edges({(p,(1,0,0)),(q,(0,1,0))},1))
        self.assertEqual(len(half_edges({(p,(1,1,0)),(q,(0,1,0))},1)),1)
        old = {p:'blue' for p in positions}
        goal = {p:'orange' for p in positions}
        uneven = {(0,0,0),(1,0,0),(2,0,0),(2,0,1)}
        observations = [dict(position=p,delta=10 if p in uneven else 1,samples=30) for p in sorted(positions)]
        choices,kind = layout_position_sets(observations,edges,goal,old,goal,4,3)
        self.assertEqual(kind,'exact')
        self.assertEqual(len(choices),3)
        baseline = boundary_errors(edges,goal,old,{p:goal[p] for p in uneven})
        best = boundary_errors(edges,goal,old,{p:goal[p] for p in choices[0]})
        self.assertEqual(best['wrong_half_edges'],8)
        self.assertLess(best['wrong_half_edges'],baseline['wrong_half_edges'])
        scored = [dict(id='uneven',status='improved',after_error=.025),
                  dict(id='clean',status='improved',after_error=.035),
                  dict(id='unseen',status='improved',after_error=.001)]
        checked = dict(uneven=dict(status='verified',after=baseline),clean=dict(status='verified',after=best),
                       unseen=dict(status='incomplete_common_evidence'))
        self.assertEqual(prefer_complete_boundaries(scored,checked,'color'),['clean'])
        self.assertEqual(scored[-1]['status'],'incomplete_common_evidence')

    def test_material_layout_shortens_the_longest_break_on_equal_total_length(self):
        from nbt_agent.authoring_material_preview import prefer_complete_boundaries
        from nbt_review.material_layout import half_edges, layout_errors, layout_position_sets

        points = [(4,y,4) for y in range(1,6)]
        positions = {*points,*[(5,y,4) for _,y,_ in points]}
        cells = {(p,(x,y,0)) for p in positions for x in (0,1) for y in (0,1)}
        edges = half_edges(cells,2)
        before = {p:'red' if p[1]%2 else 'blue' for p in positions}
        goals = before | {p:'cream' if p[1]%2 else 'cocoa' for p in points}
        faces = ('north',)
        rows = [dict(position=p,delta=1+p[1],samples=30) for p in points]
        self.assertEqual(layout_position_sets(rows,edges,goals,before,goals,1,1)[0],[frozenset({points[-1]})])
        self.assertEqual(layout_position_sets(rows,edges,goals,before,goals,1,1,faces=faces)[0],
                         [frozenset({points[2]})])

        initial = layout_errors(edges,faces,goals,before,{})
        end = layout_errors(edges,faces,goals,before,{points[-1]:goals[points[-1]]})
        middle = layout_errors(edges,faces,goals,before,{points[2]:goals[points[2]]})
        self.assertEqual(initial['runs']['examples'],[dict(kind='missing',face='north',length_half_edges=10,
                         start_half=[10,2,8],end_half=[10,12,8])])
        self.assertEqual([row['wrong_half_edges'] for row in (initial,end,middle)],[10,8,8])
        self.assertEqual([row['runs']['longest_half_edges'] for row in (initial,end,middle)],[10,8,4])
        self.assertEqual([row['end_half'] for row in middle['runs']['examples']],[[10,6,8],[10,12,8]])
        self.assertEqual(middle['runs']['histogram'],[[4,2]])

        trials = [dict(id='end',status='improved',after_error=.01),dict(id='middle',status='improved',after_error=.05)]
        verified = {key:dict(status='verified',after=row) for key,row in (('end',end),('middle',middle))}
        self.assertEqual(prefer_complete_boundaries(trials,verified,'color'),['middle'])
        # A missing sample divides a measured run even when the defect remains on both sides.
        visible = {edge for edge in edges if edge[0][0]!=points[2]}
        self.assertEqual(layout_errors(visible,faces,goals,before,{})['runs']['longest_half_edges'],4)
        locked = {(x,y,4) for x in (10,11) for y in range(1,9)}
        locked_cells = {(p,(x,y,0)) for p in locked for x in (0,1) for y in (0,1)}
        whole = edges | half_edges(locked_cells,2)
        whole_before = before | dict.fromkeys(locked,'red')
        whole_goal = goals | {p:'red' if p[0]==10 else 'cream' for p in locked}
        self.assertEqual(layout_position_sets(rows,whole,whole_goal,whole_before,goals,1,1,faces=faces)[0],
                         [frozenset({points[2]})])

    def test_material_corner_shares_one_write_and_excludes_disconnected_planes(self):
        from nbt_review.material_layout import corner_layout, layout_errors, layout_faces, layout_position_sets

        p,x,z = (4,2,4),(5,2,4),(4,2,5)
        detached = [(8,2,4),(9,2,4)]
        north = {(pos,(i,j,0)) for pos in (p,x,*detached) for i in (0,1) for j in (0,1)}
        west = {(pos,(0,j,k)) for pos in (p,z) for j in (0,1) for k in (0,1)}
        faces = layout_faces({'faces':['west','north']})
        self.assertEqual(faces,('north','west'))
        self.assertEqual(layout_faces({'face':'up'}),('up',))
        for invalid in (['east','west'],['up','up'],['up'],['up','north',{}]):
            with self.assertRaises(ValueError):
                layout_faces({'faces':invalid})
        edges,folds = corner_layout({'north':north,'west':west})
        self.assertEqual(folds,{(p,(8,4,8),1),(p,(8,5,8),1)})
        self.assertEqual({pair for pair,_ in edges},{(p,x),(p,z)})
        self.assertEqual(len(edges),4)
        self.assertEqual(corner_layout({'north':north,'west':west-{row for row in west if row[0]==p}}),(set(),set()))
        # A half-height mismatch can preserve planar edges elsewhere in the block
        # while leaving no occupied half cell with both signed surfaces visible.
        self.assertEqual(corner_layout({'north':{row for row in north if row[1][1]==0},
                                       'west':{row for row in west if row[1][1]==1}}),(set(),set()))
        upper = {(p,(i,1,k)) for i in (0,1) for k in (0,1)}
        _,upper_folds = corner_layout({'up':upper|{(x,(0,1,0))},
                                      'north':north})
        self.assertEqual(upper_folds,{(p,(8,6,8),0),(p,(9,6,8),0),(x,(10,6,8),0)})

        initial,goal = {p:'blue',x:'blue',z:'blue'},{p:'orange',x:'cream',z:'cream'}
        observations = [dict(position=pos,delta=.4 if pos==p else .9,samples=40) for pos in (p,x,z)]
        baseline = layout_errors(edges,faces,goal,initial,{})
        self.assertEqual([m['missing_half_edges'] for m in baseline['by_face'].values()],[2,2])
        for face,expected in zip(faces,(x,z),strict=True):
            side = {row for row in edges if row[1][0]==face}
            side_observations = [row for row in observations if row['position'] in (p,expected)]
            self.assertEqual(layout_position_sets(side_observations,side,goal,initial,goal,1,1)[0],
                             [frozenset({expected})])
        best,kind = layout_position_sets(observations,edges,goal,initial,goal,1,1)
        self.assertEqual((best,kind),([frozenset({p})],'exact'))
        after = layout_errors(edges,faces,goal,initial,{p:goal[p]})
        self.assertEqual([m['wrong_half_edges'] for m in after['by_face'].values()],[0,0])

    def test_reentrant_material_fold_requires_backing_and_an_open_quadrant(self):
        from nbt_review.material_layout import corner_layout, folded_edges, layout_errors, layout_position_sets

        p,q,back,opening = (4,2,5),(5,2,4),(4,2,4),(5,2,5)
        end = (6,2,4)
        faces = ('east','south')
        east = {(p,(1,h,k)) for h in (0,1) for k in (0,1)}
        south = {(pos,(k,h,1)) for pos in (q,end) for h in (0,1) for k in (0,1)}
        surfaces = dict(east=east,south=south)
        states = dict.fromkeys((p,q,back,end),'minecraft:stone')

        def frame(blocks):
            return SimpleNamespace(block_states=blocks,size=(10,6,10))

        edges,corners = corner_layout(surfaces,frames=(frame(states),frame(states)))
        expected = {((p,q),('fold',10,4,10,1)),((p,q),('fold',10,5,10,1))}
        self.assertEqual(folded_edges(edges),expected)
        self.assertFalse(corners)
        self.assertEqual(len(edges),4)
        for changed in ({back:'minecraft:air'},{back:'minecraft:glow_lichen'},
                        {back:'minecraft:oak_slab[type=bottom,waterlogged=true]'},
                        {opening:'minecraft:stone'},{q:'minecraft:air'}):
            self.assertEqual(corner_layout(surfaces,frames=(frame(states),frame(states|changed))),(set(),set()))
        half = frame(states|{back:'minecraft:stone_slab[type=bottom]'})
        self.assertEqual(folded_edges(corner_layout(surfaces,frames=(frame(states),half))[0]),
                         {((p,q),('fold',10,4,10,1))})
        # The mirrored unsigned lattice places an identical joint on the other side.
        mirrored = {(9-x,y,9-z):state for (x,y,z),state in states.items()}
        flipped = {face:{((9-x,y,9-z),(1-hx,hy,1-hz)) for (x,y,z),(hx,hy,hz) in rows}
                   for face,rows in (('west',east),('north',south))}
        self.assertEqual(folded_edges(corner_layout(flipped,frames=(frame(mirrored),frame(mirrored)))[0]),
                         {(((4,2,5),(5,2,4)),('fold',10,4+h,10,1)) for h in (0,1)})

        initial = dict.fromkeys((p,q,end),'clay')
        reference = initial|{q:'stone'}
        errors = layout_errors(edges,faces,reference,initial,{})
        self.assertEqual((errors['by_face']['south']['missing_half_edges'],errors['at_fold']['missing_half_edges']),
                         (2,2))
        rows = [dict(position=q,delta=.1,samples=40),dict(position=end,delta=.9,samples=40)]
        self.assertEqual(layout_position_sets(rows,edges,reference,initial,reference,1,1)[0],[frozenset({q})])
        self.assertEqual(layout_errors(edges,faces,reference,initial,{q:'stone'})['wrong_half_edges'],0)

    def test_split_corner_views_deduplicate_half_cells_and_qualify_the_visible_edit(self):
        from unittest.mock import patch
        from nbt_agent.authoring_joint_material import qualify_joint_trials
        from nbt_agent.authoring_material_preview import combine_view_trials, qualify_color_trials, qualify_trials
        from nbt_agent.authoring_material_repair import _view_observations, layout_view_ids
        from nbt_review.material_layout import folded_edges, visible_layout_views

        p,q,back = (4,2,5),(5,2,4),(4,2,4)
        camera_east,camera_south = 'east_camera','south_camera'
        frame = SimpleNamespace(block_states=dict.fromkeys((p,q,back),'minecraft:stone'),size=(10,6,10))
        east = {(p,(1,h,k)) for h in (0,1) for k in (0,1)}
        south = {(q,(k,h,1)) for h in (0,1) for k in (0,1)}
        local = {(camera_east,'east'):east,(camera_south,'south'):south,('repeat','south'):south}

        def samples(reference,candidate,valid,region,view,face):
            return local.get((view,face),set())

        cameras = {name:(frame,frame,None,None,name) for name in (camera_east,camera_south,'repeat')}
        with patch('nbt_review.material_layout._visible_layout_cells',side_effect=samples):
            self.assertFalse(visible_layout_views({camera_east:cameras[camera_east]},('east','south'))[0])
            edges,corners,coverage = visible_layout_views(cameras,('east','south'))
        self.assertEqual(len(folded_edges(edges)),2)
        self.assertFalse(corners)
        self.assertEqual(coverage[camera_south],{'east':0,'south':4})
        self.assertEqual(layout_view_ids(dict(faces=['south','east'],views=[camera_south]),camera_east),(camera_south,))
        with self.assertRaises(ValueError):
            layout_view_ids(dict(faces=['south','east'],views=[camera_east]),camera_east)

        observations = _view_observations({camera_east:[],camera_south:[dict(position=q,delta=.2,samples=40)],
                                           'repeat':[dict(position=q,delta=.15,samples=40)]})
        candidate = dict(candidate_sha256='change',repair_patches=[dict(pos=q)],visual_observations=observations,
                         layout=dict(views=[camera_east,camera_south]))
        candidates = dict(trial=candidate)

        def measurement(pos,before,after):
            return dict(color_scope={},profiles=[dict(id=key,color_error=value,
                block_errors=[dict(position=pos,error=value)]) for key,value in (('before',before),('trial',after))])

        east_trial = qualify_color_trials(candidates,measurement(p,0,0),primary=True,view=camera_east)[0]
        south_trial = qualify_color_trials(candidates,measurement(q,.2,0),primary=False,view=camera_south)[0]
        self.assertEqual(combine_view_trials(candidates,{camera_east:east_trial,camera_south:south_trial})[1],['trial'])
        erased = qualify_color_trials(candidates,measurement(p,.2,0),primary=False,view=camera_south)[0]
        self.assertEqual(erased[0]['status'],'incomplete_common_evidence')
        joint = measurement(q,.2,0)
        for profile in joint['profiles']:
            profile['texture'] = [dict(band=[.5,1],error=0,block_errors=[dict(position=q,error=0)])]
        self.assertEqual(qualify_joint_trials(candidates,joint,primary=False,view=camera_south)[0]['status'],'improved')
        joint['profiles'][1]['texture'][0]['block_errors'] = []
        self.assertEqual(qualify_joint_trials(candidates,joint,primary=False,view=camera_south)[0]['status'],
                         'incomplete_common_evidence')

        def placement(name,measured,local):
            block = dict(position=q,samples=40)
            band = dict(placement=dict(supported_positions=[block],hotspots=[dict(block,delta=local)]))
            return dict(id=name,placement_errors=[measured],bands=[band])

        fit = dict(profiles=[placement('before',.2,.2),placement('trial',.1,.19)])
        self.assertEqual(qualify_trials(candidates,fit,primary=False,view=camera_south)[1],['trial'])
        fit['profiles'][1] = placement('trial',.1,.2)
        self.assertEqual(qualify_trials(candidates,fit,primary=False,view=camera_south)[0][0]['status'],'unimproved_edits')

    def test_shape_finish_needs_the_same_block_observed_by_each_requested_metric(self):
        from nbt_agent.authoring_shape_finish import confirmed_finish_positions

        p,q = (3,1,6),(4,1,6)
        old = dict(id='before',block_errors=[dict(position=list(p),error=.2),dict(position=list(q),error=.2)],
            texture=[dict(block_errors=[dict(position=list(p),error=.09)])])
        new = dict(id='finish',block_errors=[dict(position=list(p),error=.18),dict(position=list(q),error=0)],
            texture=[dict(block_errors=[dict(position=list(p),error=.09)])])
        measurement = dict(profiles=[old,new])
        self.assertEqual(confirmed_finish_positions(measurement,{p,q},'joint'),{p})
        self.assertEqual(confirmed_finish_positions(measurement,{p,q},'color'),{p,q})
        self.assertEqual(confirmed_finish_positions(dict(profiles=[]),{p,q},'joint'),set())

    def test_joint_material_keeps_two_axes_and_vetoes_local_texture_loss(self):
        from nbt_agent.authoring_joint_material import combine_joint_trials, qualify_joint_trials
        from nbt_agent.authoring_material_repair import joint_position_sets

        p,q = (1,0,0),(2,0,0)
        substitutions = {pos:('minecraft:stone','minecraft:andesite') for pos in (p,q)}
        rows = [dict(position=p,samples=80,delta=.2,texture_samples=80,texture_error=.02),
                dict(position=q,samples=80,delta=.01,texture_samples=80,texture_error=.25)]
        self.assertEqual(joint_position_sets(rows,substitutions,1,2),[frozenset([p]),frozenset([q])])

        def profile(name,color,texture,c_local,t_local):
            def blocks(values):
                return [dict(position=list(pos),error=value,samples=40)
                        for pos,value in zip((p,q),values,strict=True)]
            return dict(id=name,color_error=color,block_errors=blocks(c_local),
                        texture=[dict(band=[.5,1],error=texture,block_errors=blocks(t_local))])

        names = ('color','texture','balanced','loss')
        candidates = {name:dict(candidate_sha256=name,repair_patches=[dict(pos=list(p))]) for name in names}
        base = profile('before',.2,.1,[.22,.18],[.14,.06])
        color = profile('color',.11,.09,[.04,.18],[.12,.06])
        texture = profile('texture',.15,.05,[.12,.18],[.04,.06])
        inferior = profile('balanced',.16,.07,[.14,.18],[.08,.06])
        loss = profile('loss',.09,.08,[0,.18],[.03,.13])
        measurement = dict(profiles=[base,color,texture,inferior,loss],color_scope={},texture_scopes=[])
        trials = qualify_joint_trials(candidates,measurement,primary=True)
        combined,selected = combine_joint_trials(candidates,dict(roof=trials))
        self.assertEqual(selected,['color','texture'])
        self.assertEqual(combined[-1]['status'],'regressed')
        self.assertEqual(combined[-1]['views']['roof']['metrics'][1]['regressed_positions'],[list(q)])
        hidden = qualify_joint_trials(candidates,dict(profiles=[],color_scope={},texture_scopes=[]),primary=True)
        self.assertTrue(all(row['status']=='incomplete_common_evidence' for row in hidden))

    def test_color_material_preview_requires_local_improvement_and_vetoes_regression(self):
        from nbt_agent.authoring_material_preview import combine_view_trials, qualify_color_trials

        candidates = {'trial':dict(candidate_sha256='trial',repair_patches=[dict(pos=[1,0,0])])}

        def profile(name,error,edited,neighbor):
            return dict(id=name,color_error=error,block_errors=[
                dict(position=[1,0,0],error=edited,samples=40),
                dict(position=[2,0,0],error=neighbor,samples=40)])

        before = profile('before',.15,.2,.1)
        clean = profile('trial',.05,0,.1)
        adverse = profile('trial',.06,0,.12)
        no_edit_gain = profile('trial',.11,.2,.02)

        def qualify(entry):
            return qualify_color_trials(candidates,dict(profiles=[before,entry],color_scope={}),primary=True)

        rows,chosen = qualify(clean)
        self.assertEqual(chosen,['trial'])
        blocked,chosen = qualify(adverse)
        self.assertFalse(chosen)
        self.assertEqual(blocked[0]['status'],'regressed')
        self.assertEqual(blocked[0]['regressed_positions'],[[2,0,0]])
        stalled,chosen = qualify(no_edit_gain)
        self.assertFalse(chosen)
        self.assertEqual(stalled[0]['unimproved_edit_positions'],[[1,0,0]])
        self.assertFalse(combine_view_trials(candidates,dict(main=stalled,side=rows))[1])
        hidden,_ = qualify_color_trials(candidates,dict(profiles=[],color_scope=dict(reason='insufficient_retained_support')),
                                        primary=True)
        self.assertEqual(hidden[0]['status'],'incomplete_common_evidence')

    def test_reference_preview_color_guard_catches_change_without_texture_regression(self):
        from nbt_review.color_distance import oklab
        from nbt_review.detail_diagnostics import _projected_region
        from nbt_review.repair_appearance import appearance_guard, inspect_repair_appearance

        np.testing.assert_allclose(oklab(np.array([[0,0,0],[255,255,255],[255,0,0]])),
            [[0,0,0],[1,0,0],[.62795536,.22486306,.12584630]],atol=1e-6)
        side = 128
        y,x = np.indices((side,side))
        owners = np.stack((x//16,np.zeros_like(x),y//16),axis=-1)
        valid = np.ones((side,side),dtype=bool)
        meta = dict(width=side,height=side,lighting='day',geometry_sha256='same',
                    camera=dict(eye=[4,10,4],target=[4,0,4],up=[0,0,-1],projection='orthographic',ortho_height=8),
                    detail_buffers=dict(near=.01,far=2000))
        bounds = [[0,0,0],[7,0,7]]
        region = dict(bounds=bounds,**_projected_region(bounds,meta))
        orange = np.full((side,side,3),[210,55,20],dtype=np.uint8)
        blue = np.full((side,side,3),[30,92,180],dtype=np.uint8)

        def rendered(rgb,visible=valid):
            return Frame(rgb,np.full(valid.shape,8.),None,owners,visible,(8,2,8))

        target = rendered(orange)
        config = appearance_guard(dict(bands=[[.5,1],[1,2]],max_color_regression=.02),['roof'])
        changed = inspect_repair_appearance((target,target,rendered(blue)),[meta]*3,valid,region,set(),config)
        self.assertEqual(changed['status'],'regressed')
        self.assertTrue(all(row['status']=='within_limit' for row in changed['bands']))
        self.assertEqual(changed['color']['regressed_blocks'],64)
        self.assertEqual(changed['color']['retained_support'],1)
        self.assertGreater(changed['color']['after_error'],.15)

        local = orange.copy()
        local[:16,:16] = blue[:16,:16]
        color_only = appearance_guard(dict(max_color_regression=.02),['roof'])
        skipped = inspect_repair_appearance((target,target,rendered(local)),[meta]*3,valid,region,{(0,0,0)},color_only)
        self.assertEqual(skipped['status'],'within_limit')
        self.assertEqual(skipped['bands'],[])
        self.assertEqual(skipped['color']['after_error'],0)
        hidden = inspect_repair_appearance((target,target,rendered(orange,(x>=16)|(y>=16))),
                                          [meta]*3,valid,region,set(),color_only)
        self.assertEqual(hidden['color']['reason'],'insufficient_block_retained_support')
        self.assertEqual(hidden['color']['lost_blocks'],1)
        self.assertEqual(hidden['status'],'incomplete_common_evidence')

    def test_reference_preview_appearance_guard_freezes_surface_and_per_block_evidence(self):
        from nbt_review.detail_diagnostics import _projected_region
        from nbt_review.repair_appearance import appearance_guard, inspect_repair_appearance

        side = 128
        y,x = np.indices((side,side))
        owners = np.stack((x//16,np.zeros_like(x),y//16),axis=-1)
        valid = np.ones((side,side),dtype=bool)
        meta = dict(width=side,height=side,lighting='day',geometry_sha256='same',
                    camera=dict(eye=[4,10,4],target=[4,0,4],up=[0,0,-1],
                                projection='orthographic',ortho_height=8),
                    detail_buffers=dict(near=.01,far=2000))
        bounds = [[0,0,0],[7,0,7]]
        region = dict(bounds=bounds,**_projected_region(bounds,meta))
        config = appearance_guard(dict(bands=[[.5,1],[1,2]]),['roof'])
        unchanged = np.full((side,side,3),160,dtype=np.uint8)

        def rendered(rgb,visible=valid):
            return Frame(rgb,np.full(valid.shape,8.),None,owners,visible,(8,2,8))

        original = rendered(unchanged)
        local = unchanged.copy()
        local[:16,:16] = np.where(((x[:16,:16]//3+y[:16,:16]//3)%2)[...,None],220,35)
        same = inspect_repair_appearance((original,original,rendered(local)),[meta]*3,valid,region,{(0,0,0)},config)
        self.assertEqual(same['status'],'within_limit')
        self.assertTrue(all(row['before_error']==row['after_error']==0 for row in same['bands']))
        textured = np.repeat(np.where((x//16+y//16)%2,240,20)[...,None],3,axis=-1)
        flagged = inspect_repair_appearance((original,original,rendered(textured)),[meta]*3,valid,region,set(),config)
        self.assertEqual(flagged['status'],'regressed')
        self.assertTrue(all(row['retained_support']==1 for row in flagged['bands']))
        self.assertGreater(sum(row['regressed_blocks'] for row in flagged['bands']),0)
        left = np.where((x<64)[...,None],textured,unchanged)
        shifted = inspect_repair_appearance((original,rendered(left),rendered(left[:,::-1])),
                                            [meta]*3,valid,region,set(),config)
        self.assertEqual(shifted['status'],'regressed')
        self.assertTrue(all(row['error_increase']==0 and row['regressed_blocks']>0 for row in shifted['bands']))
        fewer = inspect_repair_appearance((original,original,rendered(unchanged,x<32)),[meta]*3,valid,region,set(),config)
        self.assertEqual(fewer['status'],'incomplete_common_evidence')
        self.assertTrue(all(row['reason']=='insufficient_retained_support' for row in fewer['bands']))
        one_hidden = valid & ((x>=16)|(y>=16))
        hidden = inspect_repair_appearance((original,original,rendered(unchanged,one_hidden)),
                                           [meta]*3,valid,region,set(),config)
        self.assertEqual(hidden['status'],'incomplete_common_evidence')
        self.assertTrue(all(row['retained_support']>.8 and row['reason']=='insufficient_block_retained_support'
                            and row['lost_examples'][0]['position']==[0,0,0] for row in hidden['bands']))
        mismatched = inspect_repair_appearance((original,)*3,[meta,meta,dict(meta,lighting='night')],valid,region,set(),config)
        self.assertEqual(mismatched['reason'],'lighting_mismatch')

    def test_reference_preview_confirms_repairs_without_crediting_wrong_first_hits(self):
        from nbt_agent.authoring_reference_preview import _trial_status, repair_surface_evidence

        restored,removed,wrong,stable = (1,0,0),(2,0,0),(3,0,0),(4,0,0)
        sky = (-1,-1,-1)

        def ray(owners,depths):
            return SimpleNamespace(blocks=np.asarray([owners]),visible=np.asarray([[p!=sky for p in owners]]),
                                   depth=np.asarray([depths]))

        reference = ray([restored,sky,(7,0,0),stable],[8,0,4,3])
        before = ray([sky,removed,wrong,stable],[0,2,4,3])
        after = ray([restored,sky,(6,0,0),stable],[8,0,4,3.2])
        region = dict(crop=[0,0,4,1])
        patches = {restored,removed,wrong}
        valid = np.ones((1,4),dtype=bool)
        compared = repair_surface_evidence(reference,before,after,valid,region,patches)
        self.assertEqual(compared['confirmed_positions'],[list(restored),list(removed)])
        self.assertEqual((compared['corrected_pixels'],compared['regressed_pixels']),(2,1))
        self.assertEqual(_trial_status(patches,dict(front=compared)),('regressed',[list(wrong)]))
        valid[0,3] = False
        masked = repair_surface_evidence(reference,before,after,valid,region,patches)
        self.assertEqual(_trial_status(patches,dict(front=masked)),('incomplete_common_evidence',[list(wrong)]))
        self.assertEqual(_trial_status({restored,removed},dict(front=masked)),('verified',[]))

    def test_excess_followup_respects_candidate_side_and_skips_translated_blocks(self):
        from nbt_review.detail_diagnostics import VISIBILITY_METHOD, change_visibility, occupancy_changes
        from nbt_review.followup_camera import _followup_coverage, requested_channels, requested_sides

        channels = requested_channels(dict(channels=['missing','excess'],change='both'))
        self.assertEqual(requested_sides('missing','both'),('removed',))
        self.assertEqual(requested_sides('excess','both'),('added',))
        with self.assertRaisesRegex(ValueError,'change=added'):
            requested_channels(dict(channel='excess',change='removed'))
        old,new,extra = (2,1,2),(3,1,2),(5,1,3)
        wall = 'minecraft:stone'
        a,b = {old:wall},{new:wall,extra:'minecraft:oak_slab[type=bottom]'}
        invisible = np.zeros((8,8),dtype=bool)
        block_ids = np.zeros((8,8,3),dtype=int)
        reference = SimpleNamespace(block_states=a,visible=invisible,blocks=block_ids)
        candidate = SimpleNamespace(block_states=b,visible=invisible,blocks=block_ids)
        region = dict(id='trim',bounds=[[0,0,0],[7,3,7]],crop=[0,0,8,8])
        valid = ~invisible
        row = dict(change_visibility=change_visibility(region,reference,candidate,valid,occupancy_changes(reference,candidate)))
        report = {'visibility_method':VISIBILITY_METHOD}
        _, measured, _ = _followup_coverage(channels['excess'],region,reference,candidate,None,valid,report,row)
        self.assertEqual(measured['added'],({extra},set()))

    def test_joint_cohort_recovery_keeps_the_full_candidate_scope_and_minimizes_views(self):
        from nbt_review.cohort_recovery import INCOMPLETE, covering_views, joint_recovery

        depth = dict(metric='relief_placement',band=[.5,1])
        appearance = dict(metric='appearance_level',band=[1,2])
        old = dict(metric='appearance_level',band=[2,4])

        def evidence(axis,view,states):
            return [dict(axis,view=view,candidate=name,status=state,retained_support=.91,shared_samples=50)
                    for name,state in states.items()]

        missing = dict(a=INCOMPLETE,b=INCOMPLETE)
        passed = dict(a='improved',b='regressed')
        original = [evidence(axis,'original',states) for axis,states in
                    ((depth,missing),(appearance,missing),(old,passed))]
        first = dict(view='first',criteria=evidence(depth,'first',passed)+evidence(appearance,'first',dict(a='improved')))
        second = dict(view='second',criteria=evidence(appearance,'second',passed))
        shared = dict(view='shared',criteria=evidence(depth,'shared',passed)+evidence(appearance,'shared',passed))

        selected, bands = joint_recovery(original,[first])
        self.assertEqual(selected,['first'])
        self.assertEqual([row['status'] for row in bands],['recovered','unresolved','original_measured'])
        selected, bands = joint_recovery(original,[first,second])
        self.assertEqual(selected,['first','second'])
        self.assertEqual([row['view'] for row in bands],['first','second','original'])
        self.assertEqual(joint_recovery(original,[first,second,shared])[0],['shared'])
        self.assertEqual(bands[1]['evidence'][1]['status'],'regressed')
        self.assertEqual(covering_views([dict(a=.99,b=.99),dict(a=.81,c=.82),dict(b=.83,d=.84)],2),(1,2))

    def test_appearance_forecast_uses_convolution_support_inside_the_actual_crop(self):
        from nbt_review.cohort_preflight import _appearance_samples

        region = np.ones((64,64),dtype=bool)
        spread = np.indices(region.shape).sum(axis=0)%3==0
        patch = np.zeros_like(region)
        patch[:22,:] = True
        self.assertEqual(int(_appearance_samples(region,[1,2],4).sum()),4096)
        self.assertFalse(_appearance_samples(spread,[1,2],4).any())
        self.assertGreater(int(_appearance_samples(patch,[1,2],4).sum()),1000)

    def test_appearance_followup_uses_reference_lighting_without_mutating_sources(self):
        from nbt_review.cohort_followup import _appearance_lighting

        original = dict(target_model=dict(settings=dict(lighting='day',cuts=[])),
                        edited=dict(settings=dict(lighting='night',lighting_options=dict(emissive_scale=.5),
                                                  cuts=[],layer='all')))
        inputs,audit = _appearance_lighting(original,'target_model')
        self.assertTrue(audit['normalized'])
        self.assertEqual(inputs['edited']['settings'],dict(lighting='day',cuts=[],layer='all'))
        self.assertEqual(original['edited']['settings']['lighting'],'night')
        self.assertFalse(_appearance_lighting(inputs,'target_model')[1]['normalized'])

    def test_cohort_camera_forecast_respects_occluders_and_complete_lines(self):
        from unittest.mock import patch
        from nbt_review import cohort_preflight
        from nbt_review.cohort_preflight import forecast_views, scene_owners

        bounds = [[0,0,0],[3,0,3]]
        floor = {(x,0,z):'minecraft:stone' for x in range(4) for z in range(4)}
        covered = dict(floor)
        covered.update({(x,2,z):'minecraft:oak_slab[type=bottom]' for x in range(4) for z in range(4)})
        scenes = [scene_owners(SimpleNamespace(size=(4,3,4),block_states=blocks),(), 'all', ())
                  for blocks in (floor,floor,covered)]
        top = dict(id='covered',eye=[2,12,2],target=[2,.5,2],up=[0,0,-1],
                   projection='orthographic',ortho_height=8)
        bottom = dict(top,id='visible',eye=[2,-11,2])

        ranked = forecast_views([top,bottom],scenes,bounds,[.5,1],128,dict(near=.01,far=2000))
        clear,hidden = ranked
        self.assertEqual(clear['view'],'visible')
        self.assertTrue(clear['estimated_ready'])
        self.assertEqual(clear['retained_support'],1)
        self.assertGreater(hidden['paired_samples'],16)
        self.assertEqual(hidden['common_samples'],0)
        self.assertFalse(hidden['estimated_ready'])

        bands = [('relief_placement',[.5,1]),('appearance_level',[1,2])]
        with patch.object(cohort_preflight,'_first_surfaces',wraps=cohort_preflight._first_surfaces) as solve:
            joint = cohort_preflight.forecast_joint_views([top,bottom],scenes,bounds,bands,128,dict(near=.01,far=2000))
        self.assertEqual(solve.call_count,6)
        self.assertEqual(joint[0]['view'],'visible')
        self.assertTrue(all(row['estimated_ready'] for row in joint[0]['criteria']))

        frame = SimpleNamespace(size=(4,3,4),block_states=covered)
        cut = scene_owners(frame,[dict(axis='y',position=2,removed_side='above')], 'all', ())
        wall = scene_owners(frame,(), 'walls', set(floor))
        for filtered in (cut,wall):
            clear_top, = forecast_views([top],[*scenes[:2],filtered],bounds,[.5,1],128,dict(near=.01,far=2000))
            self.assertTrue(clear_top['estimated_ready'])
            self.assertEqual(clear_top['retained_support'],1)

        with patch.object(cohort_preflight,'MAX_PROJECTED_BOX_PIXELS',1):
            limited, = forecast_views([bottom],scenes,bounds,[.5,1],128,dict(near=.01,far=2000))
            self.assertEqual(limited['status'],'projected_pixel_budget_exceeded')
            self.assertFalse(limited['estimated_ready'])

    def test_cohort_camera_forecast_limits_each_corridor_and_keeps_local_occluders(self):
        from unittest.mock import patch
        from nbt_review import cohort_preflight
        from nbt_review.cohort_preflight import forecast_views, scene_owners

        floor = {(x,0,z):'minecraft:stone' for x in range(4) for z in range(4)}
        extension = {(x,0,z):'minecraft:stone' for x in range(30,160) for z in range(130)}
        stacked = {(x,y,z):'minecraft:stone' for x in range(4) for y in range(2,6) for z in range(4)}
        bounds = [[0,0,0],[3,0,3]]
        faces = [dict(id=name,eye=[2,y,2],target=[2,.5,2],up=[0,0,-1],projection='orthographic',ortho_height=8)
                 for name,y in (('blocked',12),('clear',-11))]
        clip = dict(near=.01,far=2000)
        empty = scene_owners(SimpleNamespace(size=(160,6,130),block_states=floor),(), 'all', ())
        large = scene_owners(SimpleNamespace(size=(160,6,130),block_states={**floor,**extension}),(), 'all', ())
        covered = scene_owners(SimpleNamespace(size=(160,6,130),block_states={**floor,**extension,**stacked}),
                               (), 'all', ())

        result = forecast_views(faces,[large,large,covered],bounds,[.5,1],128,clip)
        self.assertEqual([row['view'] for row in result],['clear','blocked'])
        self.assertEqual(result[1]['common_samples'],0)
        small, = forecast_views(faces[1:],[empty]*3,bounds,[.5,1],128,clip)
        self.assertEqual(result[0]['common_samples'],small['common_samples'])
        self.assertEqual(result[0]['scene_stats'][2]['owners'],16)
        self.assertEqual(result[1]['scene_stats'][2]['owners'],80)
        with patch.object(cohort_preflight,'MAX_SCENE_BOXES',32):
            limited = forecast_views(faces,[large,large,covered],bounds,[.5,1],128,clip)
        self.assertTrue(limited[0]['estimated_ready'])
        self.assertEqual(limited[1]['status'],'local_box_budget_exceeded')

    def test_cohort_camera_corridor_keeps_an_overhang_owned_below_the_region(self):
        from nbt_review.cohort_preflight import _corridor, scene_owners
        from nbt_review.detail_diagnostics import _projected_region

        bounds = [[0,1,2],[0,1,2]]
        blocks = {(0,0,0):'minecraft:lectern[facing=north,has_book=false,powered=false]',
                  (0,1,2):'minecraft:stone',(0,1,5):'minecraft:stone'}
        scene = scene_owners(SimpleNamespace(size=(2,3,6),block_states=blocks),(), 'all', ())
        camera = dict(eye=[.5,1.5,-6],target=[.5,1.5,2],up=[0,1,0],
                      projection='orthographic',ortho_height=8)
        view = dict(camera=camera,width=128,height=128,detail_buffers=dict(near=.01,far=2000))
        region = dict(bounds=bounds,**_projected_region(bounds,view))
        self.assertEqual(_corridor(scene,view,region).tolist(),[[0,0,0],[0,1,2]])

    def test_cohort_followup_selects_evidence_coverage_before_quality(self):
        from nbt_review.cohort_followup import select_recovery

        def outcome(view,status,coverage,samples):
            return dict(view=view,criteria=[dict(status=status,retained_support=coverage,shared_samples=samples)])

        rows = [outcome('occluded','incomplete_common_evidence',.95,900),
                outcome('pretty','improved',.83,850),outcome('clear','regressed',.94,800)]
        self.assertEqual(select_recovery(rows)['view'],'clear')
        self.assertIsNone(select_recovery(rows[:1]))
        self.assertEqual(select_recovery([outcome('a','unchanged',.9,700),
                                          outcome('b','unchanged',.9,750)])['view'],'b')

        mixed = outcome('partial','improved',1,1200)
        mixed['criteria'].extend(rows[0]['criteria'])
        complete = outcome('complete','regressed',.9,700)
        complete['criteria'].extend(rows[1]['criteria'])
        self.assertIsNone(select_recovery([mixed]))
        self.assertEqual(select_recovery([mixed,complete])['view'],'complete')

    def test_cohort_followup_binds_the_original_comparison_scope(self):
        from nbt_review.cohort_followup import _scope
        from nbt_review.detail_cohort_review import validate_band

        criterion = dict(view='reading',region='east',metric='relief_placement',band=[.5,1])
        record = dict(candidates=[
            dict(id='covered',comparison_scope='screening_only',criteria=[criterion]),
            dict(id='reference',comparison_scope='eligible_common',criteria=[criterion]),
            dict(id='plain',comparison_scope='eligible_common',criteria=[criterion])],
            support_screen=dict(excluded=['covered'],eligible=['reference','plain']))
        request = dict(view='reading',region='east',band=[.5,1])

        self.assertEqual(_scope(record,dict(request,candidate='covered')),(['covered'],criterion))
        self.assertEqual(_scope(record,dict(request,candidate='reference')),(['reference','plain'],criterion))
        appearance = dict(criterion,metric='appearance_level',band=[1,2])
        record['candidates'][1]['criteria'].append(appearance)
        picked = dict(request,candidate='reference',metric='appearance_level',band=[1,2])
        self.assertEqual(_scope(record,picked),(['reference','plain'],appearance))
        bundle = dict(request,candidate='reference',criteria=[
            {'metric':'relief_placement','band':[.5,1]},{'metric':'appearance_level','band':[1,2]}])
        del bundle['band']
        self.assertEqual(_scope(record,bundle),(['reference','plain'],[criterion,appearance]))
        with self.assertRaisesRegex(ValueError,'criteria must be distinct'):
            _scope(record,dict(bundle,criteria=[bundle['criteria'][0]]*2))
        for band in ([1,2],[2,4],[4,8]):
            validate_band('appearance_level',band)
        with self.assertRaisesRegex(ValueError,'Unsupported detail criterion band'):
            validate_band('appearance_level',[.5,1])
        with self.assertRaisesRegex(ValueError,'requested criterion'):
            _scope(record,dict(request,candidate='reference',band=[.25,.5]))
        record['support_screen']['eligible'].remove('reference')
        with self.assertRaisesRegex(ValueError,'measured candidate scope'):
            _scope(record,dict(request,candidate='reference'))

    def test_support_screen_drops_missing_evidence_without_dropping_a_measured_regression(self):
        from nbt_review.detail_cohort_review import screen_cohort_evidence, summarize_cohort

        def axis(errors,samples,view='entrance'):
            return dict(view=view,region='trim',metric='relief_placement',band=[.5,1],errors=errors,
                        baseline_error=.02,paired_samples=100,shared_samples=samples,unavailable={})

        measured = [axis({'good':.01},100),axis({'good':.01},93,'reading')]
        hidden = [axis({'covered':.009},100),axis({'covered':.008},58,'reading')]
        poor = [axis({'poor':.04},100),axis({'poor':.01},93,'reading')]
        screen = screen_cohort_evidence(dict(covered=hidden,good=measured,poor=poor))
        self.assertEqual(screen['eligible'],['good','poor'])
        self.assertEqual(screen['excluded'],['covered'])
        self.assertEqual(screen['candidates'][0]['criteria'][1]['reason'],'insufficient_retained_support')
        self.assertEqual(screen['candidates'][2]['status'],'regressed')

        # Separately adequate scopes can have an inadequate intersection.
        # Neither candidate earns a recommendation on that reduced overlap.
        screen = screen_cohort_evidence(dict(
            a=[axis({'a':.01},88),axis({'a':.01},88,'reading')],
            b=[axis({'b':.01},88),axis({'b':.01},88,'reading')]))
        self.assertEqual(screen['eligible'],['a','b'])
        self.assertFalse(screen['excluded'])
        result = summarize_cohort([axis({'a':.01,'b':.01},75),axis({'a':.01,'b':.01},75,'reading')],screen['eligible'])
        self.assertFalse(result['recommended'])
        self.assertTrue(all(r['status']=='incomplete_common_evidence' for r in result['candidates']))

    def test_multiview_qualification_preserves_each_nominated_axis(self):
        from nbt_review.detail_cohort_review import summarize_cohort

        def axis(view,errors,common=90,paired=100,unavailable=None):
            return dict(view=view,region='trim',metric='relief_placement',band=[.5,1],
                        baseline_error=.02,errors=errors,paired_samples=paired,shared_samples=common,
                        unavailable=unavailable or {})

        front = axis('entrance',dict(left=.01,right=.03,both=.015))
        side = axis('reading',dict(left=.03,right=.01,both=.018))
        result = summarize_cohort([front,side],['left','right','both'])
        self.assertEqual(result['recommended'],['both'])
        self.assertEqual([row['status'] for row in result['candidates']],
                         ['regressed','regressed','improved'])
        self.assertEqual([item['status'] for item in result['candidates'][0]['criteria']],
                         ['improved','regressed'])
        self.assertEqual(summarize_cohort([front,side],['left','right'])['recommended'],[])

        hidden = axis('reading',dict(left=.03,right=.01,both=.018),unavailable={'both':'hidden_geometry_changes'})
        partial = summarize_cohort([front,hidden],['both'])
        self.assertFalse(partial['recommended'])
        self.assertEqual(partial['candidates'][0]['status'],'incomplete_common_evidence')
        sparse = axis('reading',dict(both=.006),common=79)
        lost = summarize_cohort([front,sparse],['both'])['candidates'][0]['criteria'][1]
        self.assertEqual(lost['reason'],'insufficient_retained_support')
        self.assertEqual(lost['retained_support'],.79)

        stronger_side = axis('reading',dict(a=.015,b=.010,c=.016))
        stronger_front = axis('entrance',dict(a=.012,b=.018,c=.016))
        shortlist = summarize_cohort([stronger_front,stronger_side],['a','b','c'])
        self.assertEqual(shortlist['recommended'],['a','b'])

    def setUp(self):
        phase = np.indices((64, 80)).sum(axis=0)
        self.textured = np.repeat(np.where(phase % 12 < 6, 215, 52)[..., None], 3, axis=2).astype(np.uint8)
        self.plain = np.full_like(self.textured, 125)
        self.mask = np.ones(self.textured.shape[:2], dtype=bool)

    def test_same_cohort_uses_identical_reference_levels(self):
        scores, masks = shared_detail_levels([frame(self.textured), frame(self.textured), frame(self.plain)], self.mask, 3)
        self.assertEqual(len(masks), 3)
        self.assertEqual(scores[0]['status'], 'matched')
        self.assertEqual(scores[1]['status'], 'too_little')
        self.assertEqual([band['reference_level'] for band in scores[0]['bands']],
                         [band['reference_level'] for band in scores[1]['bands']])

    def test_cohort_appearance_keeps_the_baseline_mask_identity(self):
        reference = frame(self.textured)
        visible = self.mask.copy()
        visible[:,48:] = False
        original = []
        pair,masks = shared_detail_levels([reference,reference],visible,12,sample_counts=True,masks_out=original)
        full,_ = shared_detail_levels([reference,reference],self.mask,12,sample_counts=True)
        common,retained = shared_detail_levels([reference,reference,reference],self.mask,12,
            sample_counts=True,baseline_masks=original)
        self.assertTrue(all(a['samples']>b['samples'] for a,b in zip(full[0]['bands'],pair[0]['bands'],strict=True)))
        self.assertEqual(retained,masks)
        for entry in common:
            self.assertEqual([row['samples'] for row in entry['bands']],[row['samples'] for row in pair[0]['bands']])

    def test_projected_cohort_shares_luminance_support_at_the_finest_band(self):
        luminance = self.textured[...,0]/255
        plain = self.plain[...,0]/255
        dark = plain.copy()
        dark[:,:18] = 0
        profiles,masks = shared_projected_levels([luminance,plain,dark],self.mask,self.mask,16,
                                                basis='same_render_lighting',clipped=False)
        band,other = (row['bands'][0] for row in profiles)
        self.assertEqual(band['scale_blocks'],[.5,1])
        self.assertEqual(band['samples'],other['samples'])
        self.assertEqual(band['reference_level'],other['reference_level'])
        self.assertLess(band['samples'],band['shared_samples'])
        self.assertEqual(len(masks),4)

    def test_projected_material_placement_detects_cancellation_and_localizes_it(self):
        y,x = np.indices(self.mask.shape)
        stripe = np.where(y % 12 < 6,1.,-1.)
        target = np.where(x<40,.5+.3*stripe,.5)
        swapped = np.fliplr(target)
        same_layout = np.where(x<40,.5+.22*stripe,.5)
        owners = np.stack((x//20,y//16,np.zeros_like(x)),axis=-1)
        profiles,_ = shared_projected_levels([target,swapped,same_layout],self.mask,self.mask,16,
            basis='same_render_lighting',clipped=False,owners=owners,placement_bands=[[.5,1]])
        wrong,weaker = (row['bands'][0] for row in profiles)
        self.assertAlmostEqual(wrong['delta'],0,places=4)
        self.assertGreater(abs(weaker['delta']),abs(wrong['delta']))
        self.assertGreater(wrong['placement']['mean_absolute_delta'],weaker['placement']['mean_absolute_delta'])
        self.assertEqual(wrong['placement']['blocks'],16)
        self.assertEqual(wrong['placement']['samples'],wrong['samples'])
        for row in wrong['placement']['hotspots']:
            self.assertEqual(row['delta']<0,row['position'][0]<2)
        self.assertNotIn('placement',profiles[0]['bands'][1])

    def test_projected_material_placement_needs_readable_blocks(self):
        target = self.textured[...,0]/255
        y,x = np.indices(self.mask.shape)
        owners = np.stack((x,y,np.zeros_like(x)),axis=-1)
        profiles,_ = shared_projected_levels([target,target],self.mask,self.mask,16,
            basis='same_render_lighting',clipped=False,owners=owners,placement_bands=[[.5,1]])
        band = profiles[0]['bands'][0]
        self.assertEqual(band['status'],'measured')
        self.assertEqual(band['placement']['coverage_gap'],'insufficient_block_samples')
        self.assertIsNone(band['placement']['mean_absolute_delta'])
        profiles,_ = shared_projected_levels([target,np.zeros_like(target)],self.mask,self.mask,16,
            basis='same_render_lighting',clipped=False,owners=owners,placement_bands=[[.5,1]])
        self.assertNotIn('placement',profiles[0]['bands'][0])

    def test_material_gate_checks_whole_geometry_and_wall_outline(self):
        pos = (3,4,5)
        self.assertEqual(checked_material_geometry({pos:'minecraft:stone'},{pos:'minecraft:oak_planks'}),
                         ('shape_equivalent',None))
        self.assertEqual(checked_material_geometry({pos:'minecraft:stone'},
                         {pos:'minecraft:stone_slab[type=bottom]'}),('shape_changed',list(pos)))
        wall = 'wall[east=none,north=low,south=none,west=none,up=true,waterlogged=false]'
        old = 'minecraft:stone_brick_'+wall
        dyed = 'minecraft:mossy_stone_brick_'+wall
        self.assertEqual(checked_material_geometry({pos:old},{pos:dyed}),('shape_equivalent',None))
        self.assertEqual(checked_material_geometry({pos:old},{pos:dyed.replace('north=low','north=tall')}),
                         ('outline_changed',list(pos)))

    def test_material_ranking_masks_rays_that_hit_a_different_surface(self):
        depth = np.full((3,4),2.)
        owner = np.zeros((3,4,3),dtype=np.int32)
        visible = np.ones(depth.shape,dtype=bool)
        reference = SimpleNamespace(depth=depth,blocks=owner,visible=visible)
        shifted = depth.copy()
        shifted[0,0] += .125
        another = owner.copy()
        another[0,1,0] = 1
        candidate = SimpleNamespace(depth=shifted,blocks=another,visible=visible)
        region = dict(crop=[0,0,4,3],bounds=[[0,0,0],[1,1,1]],projected_crop=True)
        common = shared_material_hits((reference,candidate),visible,region,visible)
        self.assertEqual(np.argwhere(~common).tolist(),[[0,0],[0,1]])

    def test_rgb_detail_actions_are_separate_from_verified_modeled_shape(self):
        positions = [(2,2,2),(5,2,2),(8,2,2)]
        before = dict.fromkeys(positions,'minecraft:stone')
        after = dict(zip(positions,('minecraft:black_concrete','minecraft:stone_slab[type=bottom]','minecraft:torch')))
        changes = geometry_changes(before,after)
        keys = ('paint','cut','unknown')
        geometry = [dict(id=key,regional_geometry=measure_region(dict(bounds=[pos,pos]),changes))
                    for key,pos in zip(keys,positions,strict=True)]
        row = dict(geometry_evidence=geometry,
                   detail_level=[dict(id=key,status='too_little',bands=[]) for key in keys],
                   relief=[dict(id=key,status='less_relief',bands=[]) for key in keys])
        structural,appearance,_ = _review_actions(row,set())
        self.assertEqual([(item['region'],item['action']) for item in structural],[('cut','add_detail')])
        self.assertEqual([item['modeled_geometry'] for item in appearance],
                         ['shape_equivalent','shape_changed','unverified'])

    def test_appearance_feedback_preserves_the_bound_checkpoints_shape(self):
        with tempfile.TemporaryDirectory(prefix='review-shape-') as tmp:
            workspace = Path(tmp).resolve()
            pos = (2,2,2)
            old = Volume((5,5,5))
            old.put(pos,'stone')
            current = Volume(old.size)
            current.put(pos,'stone_slab[type=top]')
            sample = workspace/'checkpoint.snbt'
            save_snbt(sample,current,set())
            checkpoint = dict(candidate=dict(source=sample.name,source_sha256=file_hash(sample)))
            edits = dict(palette={pos:('minecraft:quartz_slab[type=top]',False)},
                         shape={pos:('minecraft:quartz_slab[type=bottom]',False)},
                         inherit={})
            options = [dict(id=key,edits=value) for key,value in edits.items()]
            request = dict(piece=dict(appearance=dict(bounds=[pos,pos],variants=set(edits))))
            decisions = {key:dict(status='prioritized') for key in edits}
            feedback = dict(mappings=[dict(part='piece',variant_decisions=decisions)])
            remaining = _confirm_geometry(workspace,checkpoint,SimpleNamespace(model=old),feedback,request,
                                          dict(piece=options),dict(piece=list(edits)))
            self.assertEqual(remaining,dict(piece=['palette']))
            self.assertEqual(decisions['shape']['geometry_effect']['status'],'shape_changed')
            self.assertEqual(decisions['inherit']['geometry_effect']['changed_examples'],[list(pos)])

    def test_geometry_measure_tracks_a_changed_overhang_in_the_cell_above(self):
        lower,upper = (2,1,2),(2,2,2)
        before = {lower:'minecraft:oak_fence[east=false,north=false,south=false,west=false,waterlogged=false]'}
        region = dict(bounds=[upper,upper])
        exposed = measure_region(region,geometry_changes(before,{}))
        self.assertEqual((exposed['state_changes'],exposed['changed_examples']),(0,[list(upper)]))
        stone = {upper:'minecraft:stone'}
        covered = measure_region(region,geometry_changes(before|stone,stone))
        self.assertEqual(covered['status'],'shape_equivalent')
        legacy = measure_region(region,geometry_changes(before,{},method=LEGACY_METHOD))
        self.assertEqual(legacy['status'],'shape_equivalent')

    def test_wall_collision_volume_tracks_arms_across_cells_and_ignores_outline_height(self):
        from nbt_review.fixture_shape_visibility import fixture_changes, fixture_volume

        p = (4,2,4)
        wall = 'minecraft:stone_brick_wall[east=none,north=low,south=none,up=false,west=none]'
        tall = wall.replace('north=low','north=tall')
        stable = fixture_changes({p:wall},{p:tall})
        self.assertEqual((stable['added'],stable['removed']),({},{}))
        changed = fixture_changes({p:wall},{p:wall.replace('east=none','east=low')})
        self.assertEqual(set(changed['added']),{p,(4,3,4)})
        regions = {(pos,box) for pos,(parts,_) in changed['added'].items() for box in parts}
        volume = fixture_volume(dict(added=(regions,set()),removed=(set(),set())),0)
        self.assertEqual(volume['added_half_cells'],45/32)

    def test_followup_camera_search_rejects_unreachable_side_of_an_occluding_wall(self):
        import tempfile

        from nbt_assembly import Volume
        from nbt_composition.working_model import WorkingModel

        with tempfile.TemporaryDirectory(prefix='followup-camera-') as temp:
            workspace = Path(temp)
            model = Volume((12,8,12))
            model.box((0,0,0),(11,0,11),'stone')
            model.box((0,1,6),(11,7,6),'stone_bricks')
            model.put((2,1,4),'stone_slab[type=bottom]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],
                                start=[5.5,1,3.5],targets={'front':[5.5,1,4.5]}))
            work.model = model
            work.open_declared()
            saved = work.save_draft(name_zh='补拍合成试件')
            binding = {key:saved[key] for key in ('source','source_sha256')}
            request = dict(binding,anchors=[[5.5,1,4.5],[5.5,1,8.5]],
                           bounds=[[5,0,8],[5,0,8]],targets=[dict(position=[5,0,8])])
            missing = plan_camera_request(workspace,request)
            self.assertEqual(missing['route']['reachable_anchors'],1)
            self.assertFalse(missing['cameras'])
            self.assertEqual(missing['unresolved'],request['targets'])
            visible = plan_camera_request(workspace,dict(request,bounds=[[5,0,4],[5,0,4]],
                                       targets=[dict(position=[5,0,4],half=[0,1,0])]))
            self.assertEqual(visible['estimated_visible'],1)
            self.assertLess(visible['selection'][0]['feet'][2],6)
            with self.assertRaisesRegex(ValueError,'lacks verified dry half-grid geometry'):
                plan_camera_request(workspace,dict(request,bounds=[[2,1,4],[2,1,4]],
                                    targets=[dict(position=[2,1,4],half=[0,1,0])]))

    def test_followup_subsets_cover_more_than_greedy_first_view(self):
        rows = [dict(mask=sum(1<<i for i in positions),name=name)
                for name,positions in [('wide',(0,1,2,3,4)),('near',(0,1,5,6)),('far',(2,3,4,7))]]
        reselection = _pick(rows,2,8)
        self.assertEqual([r['name'] for r in reselection],['near','far'])

    def test_nearby_thin_targets_can_need_independent_camera_aims(self):
        from nbt_composition.working_model import WorkingModel

        with tempfile.TemporaryDirectory(prefix='small-camera-aims-') as temp:
            workspace = Path(temp)
            model = Volume((15,8,8))
            model.box((0,0,0),(14,0,7),'stone')
            left,right = (4,2,4),(10,2,4)
            model.put(left,'spruce_trapdoor[facing=west,open=true]')
            model.put(right,'spruce_trapdoor[facing=east,open=true]')
            work = WorkingModel(workspace,model.size,dict(mode='standalone',openings=[],start=[7.5,1,4.5],
                                targets={'left':[5.5,1,4.5],'right':[9.5,1,4.5]}))
            work.model = model
            work.open_declared()
            saved = work.save_draft(name_zh='邻近薄件补拍测试')
            binding = {key:saved[key] for key in ('source','source_sha256')}
            result = plan_camera_request(workspace,dict(binding,bounds=[[4,2,4],[10,2,4]],
                anchors=[[5.5,1,4.5],[9.5,1,4.5]],max_views=2,
                targets=[dict(position=list(left),box=[13/16,0,0,1,1,1]),
                         dict(position=list(right),box=[0,0,0,3/16,1,1])]))
            self.assertEqual(len(result['cameras']),2)
            self.assertEqual(result['estimated_visible'],2)
            self.assertEqual({tuple(row['framing_bounds'][0]) for row in result['selection']},{left,right})

    def test_orthographic_fixture_rays_respect_their_own_near_clip(self):
        from nbt_review.detail_diagnostics import _camera_axes
        from nbt_review.followup_camera import Target, _trace_target

        model = Volume((12,8,12))
        pos = (8,2,7)
        model.put(pos,'spruce_trapdoor[facing=south,open=true]')
        model.put((6,2,2),'stone_bricks')
        camera = dict(eye=[4.5,2.5,2.5],target=[4.5,2.5,8.5],up=[0,1,0],
                      projection='orthographic',ortho_height=16)
        axes = _camera_axes(camera)
        target = Target(pos,box=(0,0,0,1,1,3/16),owners=frozenset({pos}))
        self.assertTrue(_trace_target(model,camera,axes,target))
        model.put((8,2,2),'stone_bricks')
        self.assertFalse(_trace_target(model,camera,axes,target))
        model.blocks.pop((8,2,2))
        model.put((8,2,5),'stone_bricks')
        self.assertFalse(_trace_target(model,camera,axes,target))

    def test_joint_visibility_uses_a_minimal_cover_and_deduplicates_exact_coordinates(self):
        candidate = dict(source_sha256='candidate',geometry_sha256='candidate-shape')
        reference = dict(source_sha256='reference',geometry_sha256='reference-shape')
        joint = JointVisibility()
        cells = [((i,2,4),(0,1,0)) for i in range(18)]
        group = dict(added=dict(total=len(cells)),removed=dict(total=0))
        for name,visible in [('wide',[0,1,2,3,4]),('left',[0,1,5,6]),
                             ('right',[2,3,4,7]),('left_duplicate',[0,1,5,6])]:
            exact = dict(added=(set(cells),{cells[i] for i in visible}),removed=(set(),set()))
            joint.add(dict(view=name,reference_input=reference,candidate_input=candidate),None,
                      dict(id='seat'),'half',group,exact)
        row, = joint.summarize()['regions']
        self.assertEqual(row['added']['visible'],8)
        self.assertEqual(row['added']['total'],18)
        self.assertEqual(row['added']['unseen_examples'],
                         [dict(position=[i,2,4],half=[0,1,0]) for i in range(8,16)])
        self.assertEqual(row['preferred_views'],[dict(view='left',added=4,removed=0),
                                                 dict(view='right',added=4,removed=0)])

    def test_joint_visibility_preserves_direction_and_does_not_mix_sources_or_surface_modes(self):
        joint = JointVisibility()
        point = (3,2,4)
        measured = dict(added=dict(total=1),removed=dict(total=1))
        def add(name,reference,surface,added,removed):
            source = dict(source_sha256=reference,geometry_sha256='same-shape')
            candidate = dict(source_sha256='candidate',geometry_sha256='candidate-shape')
            exact = {kind:({point},{point} if shown else set())
                     for kind,shown in [('added',added),('removed',removed)]}
            joint.add(dict(view=name,reference_input=source,candidate_input=candidate,geometry_surface=surface),
                      None,dict(id='seat'),'block',measured,exact)
        add('up','source','atlas',False,False)
        add('east','source','atlas',True,False)
        add('west','another-source','atlas',False,True)
        add('south','source','glazing',False,True)
        row, = joint.summarize()['regions']
        self.assertEqual(row['added']['visible'],1)
        self.assertEqual(row['removed']['visible'],0)
        self.assertEqual(row['removed']['unseen_examples'],[[3,2,4]])
        self.assertEqual(row['preferred_views'],[dict(view='east',added=1,removed=0)])

    def test_obscured_candidate_does_not_get_a_better_score_from_less_evidence(self):
        obscured = self.mask.copy()
        obscured[8:, :] = False
        scores, _ = shared_detail_levels([frame(self.textured), frame(self.textured),
                                         frame(self.plain, obscured)], self.mask, 3)
        self.assertTrue(all(row['status'] == 'inconclusive' for row in scores))
        self.assertEqual(scores[0]['common_coverage'], scores[1]['common_coverage'])

    def test_unmeasured_ranking_remains_unknown_and_keeps_technical_control(self):
        study = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'acceptance/detail-engine-study.py'))
        preferred = dict(candidate_sha256='technical-first', patches=[dict(pos=[10, 2, 3])])
        alternate = dict(candidate_sha256='hidden', patches=[])
        report = dict(front=dict(comparison_scope=dict(status='incomplete_common_evidence')))
        chosen, ranking = study['select_candidate']([preferred, alternate], report)
        self.assertEqual(chosen, preferred)
        self.assertTrue(all(row['ranking'][:2] == [None, None] for row in ranking))

    def test_dark_candidate_cannot_change_another_candidates_readable_basis(self):
        scores, _ = shared_detail_levels([frame(self.textured), frame(self.textured),
                                         frame(np.zeros_like(self.plain))], self.mask, 3)
        self.assertTrue(all(row['status'] == 'inconclusive' for row in scores))

    def test_depth_relief_is_independent_of_repainting_and_detects_lost_rebates(self):
        rows, columns = np.indices(self.mask.shape)
        plane = 8 + rows*.01 + columns*.02
        geometry = plane + np.where(columns//6 % 2, .75, 0)
        def candidate(rgb, depth, visible=self.mask):
            blocks = np.full((*self.mask.shape, 3), 2)
            return Frame(rgb, depth, None, blocks, visible, (8, 8, 8))
        region = dict(crop=[0, 0, 80, 64], bounds=[[1, 1, 1], [4, 4, 4]])
        scores, masks = shared_relief([candidate(self.plain, geometry), candidate(self.textured, geometry),
                                       candidate(self.textured, plane)], self.mask, region, 4)
        self.assertEqual(len(masks), 3)
        self.assertEqual([row['status'] for row in scores], ['matched', 'less_relief'])
        evidence = scores[1]['bands'][0]['location']
        self.assertEqual(evidence['candidate_block'], [2, 2, 2])
        self.assertLess(evidence['delta_blocks'], -.1)
        self.assertEqual(scores[0]['bands'][0]['reference_level_blocks'], scores[1]['bands'][0]['reference_level_blocks'])

    def test_relief_never_bridges_mask_holes_or_mistakes_a_planar_shift_for_relief(self):
        rows, columns = np.indices(self.mask.shape)
        plane = 8 + rows*.01 + columns*.02
        region = dict(crop=[0, 0, 80, 64], bounds=[[1, 1, 1], [4, 4, 4]])
        blocks = np.full((*self.mask.shape, 3), 2)
        baseline = Frame(self.plain, plane, None, blocks, self.mask, (8, 8, 8))
        shifted = Frame(self.plain, plane + 1.5, None, blocks, self.mask, (8, 8, 8))
        scores, _ = shared_relief([baseline, shifted], self.mask, region, 4)
        self.assertEqual(scores[0]['status'], 'matched')
        self.assertTrue(all(row['candidate_level_blocks'] == 0 for row in scores[0]['bands']))
        shifted.visible = (rows % 2 == 0) & (columns % 2 == 0)
        scores, _ = shared_relief([baseline, shifted], self.mask, region, 4)
        self.assertEqual(scores[0]['status'], 'inconclusive')
        self.assertTrue(all(row['samples'] == 0 for row in scores[0]['bands']))

    def test_fine_placement_preserves_orientation_on_identical_cohort_rays(self):
        y, x = np.indices(self.mask.shape)
        plane = 8 + y * .01 + x * .02
        ledge = (x >= 40) * .5
        blocks = np.stack((x//8, y//8, np.full_like(x, 2)), axis=-1)
        def captured(depth, rgb=self.plain, visible=self.mask):
            return Frame(rgb, depth, None, blocks, visible, (10, 8, 8))
        valid = self.mask.copy()
        valid[:, :5] = False
        visible = self.mask.copy()
        visible[:8] = False
        reference = captured(plane+ledge)
        frames = [reference, captured(plane+ledge+1.5,self.textured),
                  captured(plane-ledge,visible=visible), captured(plane + (x >= 55) * .5)]
        region = dict(crop=[0,0,80,64], bounds=[[0,0,0],[9,7,7]])
        options = dict(scales=FINE_SCALES, minimum_radius=FINE_MIN_RADIUS, footprint=self.mask)
        scores, masks = shared_relief(frames,valid,region,8,placement=True,**options)
        legacy, old_masks = shared_relief(frames,valid,region,8,**options)
        self.assertEqual(masks,old_masks)
        self.assertEqual([row['status'] for row in legacy],['matched']*3)
        for same, reverse, moved in zip(*(row['bands'] for row in scores)):
            self.assertEqual(same['samples'], reverse['samples'])
            self.assertEqual(same['samples'], moved['samples'])
            self.assertEqual(same['placement']['mean_absolute_delta_blocks'],0)
            self.assertIsNone(same['placement']['location'])
            self.assertGreater(reverse['placement']['mean_absolute_delta_blocks'],0)
            self.assertGreater(moved['placement']['mean_absolute_delta_blocks'],0)
            location = reverse['placement']['location']
            self.assertEqual(location['ray_axis'],'screen_horizontal')
            self.assertAlmostEqual(abs(location['delta_blocks']),.5)
            px, py = location['pixel']
            self.assertEqual(location['reference_block'],[px//8,py//8,2])
            self.assertTrue(40 - 3 <= px < 40 + 3)
            self.assertGreaterEqual(py,8)
            start, middle, end = location['ray_samples']
            self.assertEqual(middle['pixel'],location['pixel'])
            self.assertEqual(start['pixel'][1],end['pixel'][1])
            self.assertAlmostEqual(middle['depth_delta_blocks'] -
                (start['depth_delta_blocks'] + end['depth_delta_blocks'])/2,location['delta_blocks'])
        unresolved, _ = shared_relief(frames,valid,region,4,placement=True,**options)
        self.assertEqual(unresolved[0]['bands'][0]['coverage_gap'],'insufficient_pixel_span')
        self.assertIsNone(unresolved[0]['bands'][0]['placement']['mean_absolute_delta_blocks'])
        missing, _ = shared_relief([reference, captured(plane-ledge,visible=~self.mask)],
                                  valid,region,8,placement=True,**options)
        self.assertTrue(all(b['placement']['mean_absolute_delta_blocks'] is None for b in missing[0]['bands']))

    def test_placement_frontiers_preserve_scale_tradeoffs_and_withhold_incomplete_regions(self):
        regions = [dict(id='roof'),dict(id='detail'),dict(id='edge',projection_clipped=True),
                   dict(id='occluded')]
        def row(name, fine, coarse, hidden=False):
            return dict(id=name, geometry_evidence=[dict(id='occluded',
                        shape_visibility=dict(status='unseen' if hidden else 'visible'))],
                        fine_relief=[dict(id=region['id'], bands=[
                            dict(placement=dict(mean_absolute_delta_blocks=value))
                            for value in (fine, None if region['id']=='detail' else coarse)])
                            for region in regions])
        rows = [row('a', .01, .03), row('b', .02, .02), row('c', .03, .03, True)]
        expected = [
            dict(id='roof',status='comparable',frontier=['a','b']),
            dict(id='detail',status='incomplete_common_evidence',frontier=[],reason='insufficient_band_evidence'),
            dict(id='edge',status='incomplete_common_evidence',frontier=[],reason='projection_clipped'),
            dict(id='occluded',status='incomplete_common_evidence',frontier=[],reason='hidden_geometry_changes'),
        ]
        self.assertEqual(_placement_frontiers(regions,rows),expected)
        self.assertEqual(_placement_frontiers(regions,rows[::-1]),expected)

    def test_projected_relief_distinguishes_line_placement_from_missing_surfaces(self):
        y, x = np.indices(self.mask.shape)
        footprint = (20 <= x) & (x < 48) & (10 <= y) & (y < 38)
        blocks = np.full((*self.mask.shape, 3), 7)
        blocks[footprint] = 2
        region = dict(crop=[0, 0, 80, 64], bounds=[[1, 1, 1], [4, 4, 4]])
        raised = Frame(self.plain, 9 + (x % 7 < 3) * .75, None, blocks, self.mask, (8, 8, 8))
        level = Frame(self.plain, np.full(x.shape, 9), None, blocks, self.mask, (8, 8, 8))
        frames = [raised, level]

        legacy, old_masks = shared_relief(frames, self.mask, region, 4)
        normalized, new_masks = shared_relief(frames, self.mask, region, 4, footprint=footprint)
        old, measured = legacy[0]['bands'][2], normalized[0]['bands'][2]
        self.assertEqual(old_masks, new_masks)
        self.assertEqual(old['status'], 'inconclusive')
        self.assertEqual(measured['status'], 'less_relief')
        self.assertEqual(measured['samples'], measured['eligible_samples'])
        self.assertEqual(measured['frame_coverage'], old['coverage'])
        self.assertEqual(measured['coverage'], 1)

        occluded = self.mask.copy()
        occluded[18:31, :] = False
        occluded[:, 28:40] = False
        scores, _ = shared_relief(frames, occluded, region, 4, footprint=footprint)
        gap = scores[0]['bands'][2]
        self.assertEqual(gap['eligible_samples'], measured['eligible_samples'])
        self.assertEqual(gap['samples'], 0)
        self.assertEqual(gap['coverage_gap'], 'insufficient_shared_surface')

        too_narrow = footprint & (x < 42) & (y < 32)
        scores, _ = shared_relief(frames, self.mask, region, 4, footprint=too_narrow)
        gap = scores[0]['bands'][2]
        self.assertEqual(gap['eligible_samples'], 0)
        self.assertEqual(gap['coverage_gap'], 'insufficient_span')

    def test_multiview_votes_use_available_samples_and_block_opposite_geometry(self):
        def from_view(name, status):
            return dict(view=name, usable=True, bands=[dict(scale_blocks=[2, 4], status=status)])
        missing = from_view('side', 'inconclusive')
        lower = from_view('front', 'less_relief')
        higher = from_view('side', 'more_relief')
        status, bands = view_votes([missing, lower], [[2, 4]], 'less_relief', 'more_relief')
        self.assertEqual(status, 'prioritized')
        self.assertEqual(bands[0]['votes'], {'front': 'less_relief'})
        status, bands = view_votes([lower, higher], [[2, 4]], 'less_relief', 'more_relief')
        self.assertEqual(status, 'conflicting_views')
        self.assertEqual(bands[0]['votes'], {'front': 'less_relief', 'side': 'more_relief'})
        self.assertEqual(view_votes([missing], [[2, 4]], 'less_relief', 'more_relief')[0], 'advisory')

    def test_node_relief_uses_context_but_excludes_changed_neighbour_samples(self):
        y, x = np.indices(self.mask.shape)
        world_x, world_y = (79 - x) // 4, (63 - y) // 4
        blocks = np.stack((world_x, world_y, np.full_like(x, 4)), axis=-1)
        camera = dict(eye=[10, 8, -10], target=[10, 8, 4], up=[0, 1, 0], ortho_height=16)
        view = dict(width=80, height=64, camera=camera, detail_buffers=dict(near=.01, far=100))
        region = dict(crop=[0, 0, 80, 64], projected_crop=[0, 0, 80, 64], bounds=[[0, 0, 3], [19, 15, 6]])
        candidate = Frame(self.plain, np.full(x.shape, 14.), None, blocks, self.mask, (20, 16, 8))
        affected = (world_x == 4) | ((world_x == 5) & (world_y % 2 == 0))
        target = Frame(self.plain, candidate.depth - .75 * affected, None, blocks, self.mask, candidate.size)

        changed = node_relief(target, candidate, view, self.mask, region, [[3, 0, 4], [5, 15, 4]])
        neighbour = node_relief(target, candidate, view, self.mask, region, [[6, 0, 4], [8, 15, 4]])
        coarse = changed['bands'][2]
        self.assertEqual(coarse['status'], 'less_relief')
        self.assertGreater(coarse['span_blocks'], 3)
        self.assertGreater(coarse['samples'], 0)
        self.assertTrue(3 <= coarse['location']['candidate_block'][0] <= 5)
        adjacent = neighbour['bands'][1]
        self.assertLess(adjacent['samples'], adjacent['eligible_samples'])
        self.assertEqual(adjacent['status'], 'matched')
        self.assertEqual(adjacent['delta_blocks'], 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
