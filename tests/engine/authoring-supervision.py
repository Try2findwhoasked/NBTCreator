"""Verify package-local replicas, task dependencies and scoped identities."""
from pathlib import Path
import json
import subprocess
import sys
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import ENGINE, Inn, ROOT, box
from nbt_agent.machine import dispatch
from nbt_building.detail_reading import compile_reading_bay
from nbt_project.batches import sha
from nbt_refine import read_master
from nbt_review.detail_diagnostics import compare_detail


class Supervision(Inn):
    def test_wall_neighbor_is_provisional_until_the_abutment_is_submitted(self):
        self.baseline()
        root = self.claim('root','lead')
        area = box((6,0,2),(10,3,4))
        self.issue(root,dict(id='masonry',write_boxes=[area],read_boxes=[area]))
        parent = self.claim('masonry','region')
        wall,host = [7,1,3],[8,1,3]
        tasks = [dict(id=key,components=[key],write_box=box(pos,pos),read_box=box(pos,pos))
                 for key,pos in (('wall',wall),('host',host))]
        self.issue(parent,dict(id='abutment',write_boxes=[box(wall,wall),box(host,host)],read_boxes=[area],
                    components=[dict(id=key,intent='Fit stonework',position=pos)
                                for key,pos in (('wall',wall),('host',host))]))
        lease = self.claim('abutment')
        opened = self.call('supervision_open',**lease,tasks=tasks)
        actors = {row['participant']:row for row in opened['invitations']}
        a = dict(pos=wall,before=['minecraft:air',False],after=[
            'minecraft:stone_brick_wall[east=low,north=none,south=none,up=true,west=none]',False])
        b = dict(pos=host,before=['minecraft:air',False],after=['minecraft:stone',False])
        first = self.scoped('supervision_propose',actors['wall'],task_revision=0,depends_on={},patches=[a])
        partial = self.call('supervision_checkpoint',**lease,proposals=dict(wall=first['sha256']))
        provisional = partial['validation']['wall_updates']
        self.assertEqual(provisional['status'],'pending_components')
        self.assertEqual(provisional['provisional_drift']['findings'][0]['resolved'],{'east':'none'})
        second = self.scoped('supervision_propose',actors['host'],task_revision=0,depends_on={},patches=[b])
        complete = self.call('supervision_checkpoint',**lease,
                             proposals=dict(wall=first['sha256'],host=second['sha256']))
        self.assertEqual(complete['validation']['wall_updates']['checked_walls'],1)

    def test_fence_arms_are_provisional_until_both_tasks_are_replayed(self):
        self.baseline()
        root = self.claim('root','lead')
        area = box((6,0,2),(10,3,4))
        self.issue(root,dict(id='rails',write_boxes=[area],read_boxes=[area]))
        parent = self.claim('rails','region')
        main,other = [7,1,3],[8,1,3]
        tasks = [dict(id=key,components=[key],write_box=box(pos,pos),read_box=box((pos[0],0,pos[2]),pos))
                 for key,pos in (('wood',main),('joint',other))]
        package = dict(id='links',write_boxes=[row['write_box'] for row in tasks],read_boxes=[area],
                       components=[dict(id=row['id'],intent='Join fence',position=row['write_box']['lo'])
                                   for row in tasks])
        self.issue(parent,package)
        lease = self.claim('links')
        actors = {row['participant']:row for row in self.call('supervision_open',**lease,tasks=tasks)['invitations']}
        air = ['minecraft:air',False]
        a = dict(pos=main,before=air,after=['minecraft:spruce_fence[east=true,north=false,south=false,west=false]',False])
        b = dict(pos=other,before=air,after=['minecraft:nether_brick_fence[east=false,north=false,south=false,west=true]',False])
        first = self.scoped('supervision_propose',actors['wood'],task_revision=0,depends_on={},patches=[a])
        partial = self.call('supervision_checkpoint',**lease,proposals=dict(wood=first['sha256']))
        provisional = partial['validation']['fence_updates']
        self.assertEqual(provisional['status'],'pending_components')
        self.assertEqual(provisional['provisional_drift']['findings'][0]['direction'],'east')
        second = self.scoped('supervision_propose',actors['joint'],task_revision=0,depends_on={},patches=[b])
        rejected = self.call('supervision_checkpoint',**lease,error='FENCE_UPDATE_DRIFT',
                             proposals=dict(wood=first['sha256'],joint=second['sha256']))
        self.assertEqual(len(rejected['details']['findings']),2)
        b['after'][0] = b['after'][0].replace('nether_brick','oak')
        corrected = self.scoped('supervision_propose',actors['joint'],task_revision=1,depends_on={},patches=[b])
        complete = self.call('supervision_checkpoint',**lease,proposals=dict(wood=first['sha256'],joint=corrected['sha256']))
        self.assertEqual(complete['validation']['fence_updates']['checked_sides'],8)

    def test_partial_stair_corner_waits_for_the_second_task(self):
        self.baseline()
        root = self.claim('root','lead')
        area = box((6,4,5),(9,6,7))
        self.issue(root,dict(id='roof',write_boxes=[area]))
        parent = self.claim('roof','region')
        main, front = [7,5,6], [8,5,6]
        tasks = [dict(id=key,components=[key],write_box=box(pos,pos),read_box=box(pos,pos))
                 for key,pos in (('cap',main),('join',front))]
        package = dict(id='corner',write_boxes=[row['write_box'] for row in tasks],read_boxes=[area],
                       components=[dict(id=row['id'],intent='Fit roof tile',position=row['write_box']['lo'])
                                   for row in tasks])
        self.issue(parent,package)
        lease = self.claim('corner')
        opened = self.call('supervision_open',**lease,tasks=tasks)
        actors = {row['participant']:row for row in opened['invitations']}
        cap = dict(pos=main,before=['minecraft:air',False],
                   after=['minecraft:stone_brick_stairs[facing=east,shape=outer_left]',False])
        join = dict(pos=front,before=['minecraft:air',False],after=['minecraft:spruce_stairs[facing=east]',False])
        first = self.scoped('supervision_propose',actors['cap'],task_revision=0,depends_on={},patches=[cap])
        partial = self.call('supervision_checkpoint',**lease,proposals=dict(cap=first['sha256']))
        self.assertEqual(partial['validation']['stair_updates']['status'],'pending_components')
        second = self.scoped('supervision_propose',actors['join'],task_revision=0,depends_on={},patches=[join])
        rejected = self.call('supervision_checkpoint',**lease,error='STAIR_UPDATE_DRIFT',
                             proposals=dict(cap=first['sha256'],join=second['sha256']))
        self.assertEqual(rejected['details']['findings'][0]['owner'],'cap')
        join['after'][0] = 'minecraft:spruce_stairs[facing=north]'
        revised = self.scoped('supervision_propose',actors['join'],task_revision=1,depends_on={},patches=[join])
        fixed = self.call('supervision_checkpoint',**lease,proposals=dict(cap=first['sha256'],join=revised['sha256']))
        self.assertEqual(fixed['validation']['stair_updates']['checked_stairs'],2)


    def test_incomplete_fixture_cut_is_provisional_and_rechecks_after_alternate_support(self):
        from nbt_project.batches import sha
        from nbt_refine import save_master

        self.model.put((4,5,4),'minecraft:air')
        self.model.box((7,1,6),(7,3,6),'stone')
        self.model.box((8,3,6),(9,3,6),'stone')
        lamp, cut = [8,2,6], [7,2,6]
        self.model.put(lamp,'lantern[hanging=true]')
        save_master(self.source,self.model,{(3,5,3)})
        self.parent_hash = sha(self.source)
        self.baseline()
        root = self.claim('root','lead')
        scope = box((7,1,6),(10,3,6))
        self.issue(root,dict(id='roof',write_boxes=[scope],read_boxes=[scope]))
        region = self.claim('roof','region')
        tasks = [
            dict(id='cut',components=['cut'],write_box=box(cut,cut),read_box=box(cut,cut)),
            dict(id='brace',components=['brace'],write_box=box((9,1,6),(9,2,6)),read_box=box((9,1,6),(9,2,6))),
        ]
        spec = dict(id='beam',write_boxes=[row['write_box'] for row in tasks],read_boxes=[scope],
                    components=[dict(id=row['id'],intent='Reroute the canopy support',position=row['write_box']['lo'])
                                for row in tasks])
        self.issue(region,spec)
        lease = self.claim('beam')
        opened = self.call('supervision_open',**lease,tasks=tasks)
        actors = {row['participant']:row for row in opened['invitations']}
        first = self.scoped('supervision_propose',actors['cut'],task_revision=0,depends_on={},patches=[
            dict(pos=cut,before=['minecraft:stone',False],after=['minecraft:air',False])])
        partial = self.call('supervision_checkpoint',**lease,proposals={'cut':first['sha256']})
        probe = partial['validation']['fixture_support']
        self.assertEqual(probe['status'],'pending_components')
        self.assertEqual(probe['provisional_failure']['findings'][0]['position'],lamp)
        short = self.scoped('supervision_propose',actors['brace'],task_revision=0,depends_on={},patches=[
            dict(pos=[9,2,6],before=['minecraft:air',False],after=['minecraft:stone',False])])
        denied = self.call('supervision_checkpoint',**lease,error='FIXTURE_SUPPORT_LOST',
                           proposals={'cut':first['sha256'],'brace':short['sha256']})
        self.assertEqual(denied['details']['findings'][0]['position'],lamp)
        full = self.scoped('supervision_propose',actors['brace'],task_revision=1,depends_on={},patches=[
            dict(pos=[9,y,6],before=['minecraft:air',False],after=['minecraft:stone',False]) for y in (1,2)])
        accepted = self.call('supervision_checkpoint',**lease,proposals={'cut':first['sha256'],'brace':full['sha256']})
        self.assertEqual(accepted['validation']['fixture_support']['checked_fixtures'],1)

    def test_complete_checkpoint_replays_required_clearance(self):
        self.baseline()
        root = self.claim('root','lead')
        self.issue(root,dict(id='reading_area',write_boxes=[box((5,4,2),(11,8,9))]))
        region = self.claim('reading_area','region')
        recipe = dict(start=[7,5,4],end=[9,5,4],seat_side='south')
        table, seat = box((7,5,4),(9,6,4)), box((7,5,5),(9,6,6))
        components = [dict(id='table',intent='Reading surface',position=[7,5,4]),
                      dict(id='seat',intent='Bench approach',position=[7,5,6])]
        self.issue(region,dict(id='bay',write_boxes=[table,seat],components=components,
                              detail_checks=[dict(id='reading_station',reading_bay=recipe)]))
        lease = self.claim('bay')
        tasks = [dict(id=key, components=[key],write_box=area,read_box=area)
                 for key,area in (('table',table),('seat',seat))]
        opened = self.call('supervision_open',**lease,tasks=tasks)
        actors = {row['participant']:row for row in opened['invitations']}
        patches = [dict(pos=pos,before=['minecraft:air',False],after=[value,False])
                   for pos,value in compile_reading_bay(recipe)['blocks']]
        desk = [patch for patch in patches if patch['pos'][2] == 4]
        bench = [patch for patch in patches if patch['pos'][2] == 6]
        first = self.scoped('supervision_propose',actors['table'],task_revision=0,depends_on={},patches=desk)
        pending = self.call('supervision_checkpoint',**lease,proposals=dict(table=first['sha256']))
        self.assertEqual(pending['validation']['detail_checks'],'pending_components')
        obstacle = dict(pos=[8,5,5],before=['minecraft:air',False],after=['minecraft:spruce_slab',False])
        obstructed = self.scoped('supervision_propose',actors['seat'],task_revision=0,depends_on={},
                                 patches=[*bench,obstacle])
        rejected = self.call('supervision_checkpoint',**lease,error='DETAIL_CHECK_FAILED',
                             proposals=dict(table=first['sha256'],seat=obstructed['sha256']))
        self.assertEqual(rejected['details']['code'],'READING_CLEARANCE_BLOCKED')
        fixed = self.scoped('supervision_propose',actors['seat'],task_revision=1,depends_on={},patches=bench)
        final = self.call('supervision_checkpoint',**lease,proposals=dict(table=first['sha256'],seat=fixed['sha256']))
        proof, = final['validation']['detail_checks']
        self.assertEqual((proof['footwell_cells'],proof['passage_cells']),(1,6))

    def start(self):
        root, region, leaf, _ = self.delegate(protected=[box((2, 6, 3), (2, 6, 3))])
        lease = self.claim(leaf['id'])
        tasks = [
            dict(id='desk_group', components=['desk', 'shelf'],
                 write_box=box((2, 5, 2), (3, 6, 4)), read_box=box((2, 5, 2), (3, 6, 4))),
            dict(id='lights_group', components=['chair', 'lantern'], depends_on=['desk_group'],
                 write_box=box((4, 5, 2), (5, 6, 4)), read_box=box((3, 5, 2), (5, 6, 4))),
        ]
        opened = self.call('supervision_open', **lease, tasks=tasks)
        actors = {entry['participant']: entry for entry in opened['invitations']}
        return root, region, leaf, lease, actors

    def scoped(self, name, session, error=None, **params):
        return self.scoped_request(self.request(name, **params), session, error=error)

    def scoped_request(self, request, session, error=None):
        reply = dispatch(self.workspace, request, session=session)
        if error:
            self.assertFalse(reply['ok'], reply)
            self.assertEqual(reply['error']['code'], error, reply)
            return reply['error']
        self.assertTrue(reply['ok'], reply)
        return reply['data']

    def test_local_preview_scopes_and_dependency_versions(self):
        _, region, leaf, lease, actors = self.start()
        desk = actors['desk_group']
        lights = actors['lights_group']
        supervisor = actors['supervisor']
        self.assertNotIn('lease_token', desk)
        frozen = self.call('supervision_checkpoint', **lease, proposals={})
        self.assertEqual(frozen['changed_positions'], 0)
        self.assertEqual(frozen['baseline'], frozen['candidate'])
        self.assertEqual(self.scoped('supervision_context', desk)['read_box']['hi'], [3, 6, 4])
        self.scoped('supervision_context', lights, error='SUPERVISION_DEPENDENCY')
        self.scoped('supervision_context', supervisor, error='SUPERVISION_ACCESS_DENIED')
        self.scoped('brief', desk, error='INVALID_REQUEST')
        edits = self.edits(leaf)
        self.scoped('supervision_propose', desk, error='WRITE_OUT_OF_SCOPE', task_revision=0,
                    depends_on={}, patches=[edits[1]])
        self.scoped('supervision_propose', desk, error='PROTECTED_POSITION', task_revision=0, depends_on={},
                    patches=[dict(pos=[2, 6, 3], before=['minecraft:air', False],
                                  after=['minecraft:stone', False])])
        request = self.request('supervision_propose', task_revision=0, depends_on={}, patches=[edits[0], edits[3]])
        desk_proposal = self.scoped_request(request, desk)
        self.assertEqual(desk_proposal, self.scoped_request(request, desk))
        self.scoped('supervision_propose', desk, error='REVISION_CONFLICT', task_revision=0,
                    depends_on={}, patches=[edits[0]])
        context = self.scoped('supervision_context', lights)
        self.assertEqual(context['depends_on'], {'desk_group': desk_proposal['sha256']})
        self.assertEqual(context['dependency_updates'], [edits[0]])
        lights_proposal = self.scoped('supervision_propose', lights, task_revision=0, depends_on=context['depends_on'],
                                      patches=[edits[1], edits[2]])
        proposed = {'desk_group': desk_proposal['sha256'], 'lights_group': lights_proposal['sha256']}
        preview = self.call('supervision_checkpoint', **lease, proposals=proposed)
        for key in ('baseline', 'candidate'):
            model, _ = read_master(self.workspace / preview[key]['source'])
            self.assertNotIn((0, 5, 0), model.blocks)
        self.assertEqual(model.blocks[(3, 5, 3)], 'minecraft:spruce_planks')
        self.assertTrue(preview['validation']['block_states'])
        self.assertEqual(self.scoped('supervision_status', supervisor)['checkpoint'], preview)
        self.assertNotIn('baseline', self.scoped('supervision_status', desk)['checkpoint'])
        visible = json.dumps(self.call('inspect', view='full'))
        self.assertNotIn('actor_digests', visible)
        self.assertNotIn(desk['participant_token'], visible)
        revised = self.scoped('supervision_propose', desk, task_revision=1, depends_on={}, patches=[
                               dict(edits[0], after=['minecraft:stone', False]), edits[3]])
        self.assertIsNone(self.scoped('supervision_status', supervisor)['checkpoint'])
        self.call('supervision_checkpoint', error='SUPERVISION_PROPOSAL_CHANGED',
                  **lease, proposals=dict(proposed, desk_group=revised['sha256']))
        children = self.call('brief', **region, section='feedback')['children']
        self.assertEqual(next(row for row in children if row['id'] == leaf['id'])['supervision']['status'], 'open')

    def test_explicit_unchanged_proposal_participates_in_dependency_versions(self):
        _,_,leaf,lease,actors = self.start()
        desk,lights = actors['desk_group'],actors['lights_group']
        patch = self.edits(leaf)[1]
        self.scoped('supervision_propose',desk,error='WRITE_BUDGET',task_revision=0,depends_on={},patches=[])
        self.scoped('supervision_propose',desk,error='INVALID_REQUEST',task_revision=0,depends_on={},
                    patches=[],unchanged=1)
        first = self.scoped('supervision_propose',desk,task_revision=0,depends_on={},patches=[],unchanged=True)
        self.assertEqual(first['changed_positions'],0)
        bound = self.scoped('supervision_context',lights)
        self.assertEqual(bound['depends_on'],{'desk_group':first['sha256']})
        self.assertFalse(bound['dependency_updates'])
        next_task = self.scoped('supervision_propose',lights,task_revision=0,
                                depends_on=bound['depends_on'],patches=[patch])
        preview = self.call('supervision_checkpoint',**lease,
                            proposals={'desk_group':first['sha256'],'lights_group':next_task['sha256']})
        self.assertEqual(preview['changed_positions'],1)

    def test_detail_search_is_lease_scoped_without_consuming_proposal_revisions(self):
        _, _, _, lease, actors = self.start()
        checkpoint = self.call('supervision_checkpoint', **lease, proposals={})
        task_map = {'trim': 'desk_group'}
        node = dict(id='trim', box=[[3, 5, 2], [3, 5, 2]],
                    variants=[dict(id='slab', blocks=[[[3, 5, 2], 'spruce_slab[type=bottom]']])])
        search = dict(nodes=[node], hosts={'floor': [[3, 4, 2], [3, 4, 2]]},
                      contacts=[dict(part='trim', target='floor', face='down')])
        result = self.call('supervision_detail_search', **lease, search=search, task_map=task_map)
        self.assertEqual(result['status'], 'candidates_ready')
        self.assertEqual(set(result['candidates'][0]['task_patches']), {'desk_group'})
        self.assertEqual(result['task_revisions']['desk_group'], 0)
        self.assertFalse(result['proposal_created'])
        unstable = dict(id='isolated_corner',blocks=[[[3,5,2],'spruce_stairs[facing=east,shape=outer_left]']])
        guarded = self.call('supervision_detail_search', **lease,
                            search=dict(search,nodes=[dict(node,variants=[unstable,*node['variants']])]),
                            task_map=task_map)
        self.assertEqual([row['choices'] for row in guarded['candidates']], [dict(trim='slab')])
        self.assertTrue(any(row['code']=='STAIR_UPDATE_DRIFT' for row in guarded['issues']))
        self.assertEqual(self.call('supervision_status', **lease)['checkpoint'], checkpoint)
        self.scoped('supervision_detail_search', actors['desk_group'], search=search,
                    task_map=task_map, lease_token='untrusted', fence=lease['fence'],
                    error='SUPERVISION_ACCESS_DENIED')
        self.call('supervision_detail_search', **lease, search=search, task_map={'trim': 'lights_group'},
                  error='SCOPE_EXCEEDED')
        self.call('supervision_detail_search', **lease,
                  search=dict(search, hosts={'floor': [[0, 4, 0], [0, 4, 0]]}),
                  task_map=task_map, error='VALIDATION_ERROR')
        self.call('supervision_detail_search', **lease, search=search, task_map=task_map,
                  feedback=dict(checkpoint_sha256=checkpoint['sha256'], evidence_sha256='0' * 64, nodes={}),
                  error='EVIDENCE_INVALID')
        stop = dict(id='attic_use', part='trim', box=node['box'], face='west', feet=[2.5, 5, 2.5],
                    start=[2.5, 5, 3.5], height=.25, max_distance=1)
        trial = self.call('supervision_detail_search', **lease, search=dict(search, use_stops=[stop]), task_map=task_map)
        self.assertEqual(trial['status'], 'candidates_ready', trial['issues'])
        self.assertTrue(trial['candidates'][0]['use_stops'][0]['route_reachable'])
        self.assertEqual(self.call('supervision_status', **lease)['checkpoint'], checkpoint)
        stop['route_box'] = [[0, 0, 0], [7, 9, 7]]
        self.call('supervision_detail_search', **lease, search=dict(search, use_stops=[stop]), task_map=task_map,
                  error='VALIDATION_ERROR')

    def test_reissue_revokes_old_participant_and_schema_is_least_privilege(self):
        _, region, leaf, lease, actors = self.start()
        reviewer = actors['supervisor']
        worker = actors['desk_group']
        session = self.workspace / 'participant-session.json'
        session.write_text(json.dumps(worker), encoding='utf8')
        cli = ['node', str(ROOT / 'scripts/cli.mjs'), '--workspace', str(self.workspace),
               'machine', '--package-session', str(session), '--schema']
        result = subprocess.run(cli, capture_output=True, encoding='utf8', check=True, timeout=30)
        self.assertEqual(set(json.loads(result.stdout)['methods']),
                         {'authoring.supervision_status', 'authoring.supervision_context', 'authoring.supervision_propose'})
        self.scoped('supervision_status', dict(reviewer, participant_token=worker['participant_token']),
                    error='SUPERVISION_ACCESS_DENIED')
        self.scoped('submit', worker, error='SUPERVISION_ACCESS_DENIED',
                    lease_token=lease['lease_token'], fence=lease['fence'],
                    read_sha256='ignored', patches=[], components=[])
        parent = dict(region, parent_id=region['package_id'])
        del parent['package_id']
        self.call('reissue', **parent, run_revision=self.call('inspect')['revision'], target_id=leaf['id'],
                  target_revision=1, package=leaf)
        self.scoped('supervision_status', worker, error='SUPERVISION_ACCESS_DENIED')

    def test_checkpoint_checks_routes_on_full_source_before_local_projection(self):
        file = self.source.parents[1] / 'coordinates.json'
        coordinates = json.loads(file.read_text(encoding='utf8'))
        coordinates['require_routes'] = True
        coordinates['route_legs'][0]['targets'] = {'landing': [5.5, 5, 4.5]}
        file.write_text(json.dumps(coordinates), encoding='utf8')
        _, _, leaf, lease, actors = self.start()
        edits = self.edits(leaf)
        desk = self.scoped('supervision_propose', actors['desk_group'], task_revision=0, depends_on={},
                           patches=[edits[0], edits[3]])
        column = [dict(pos=[5, y, 4], before=['minecraft:air', False], after=['minecraft:stone', False])
                  for y in (5, 6)]
        lights = self.scoped('supervision_propose', actors['lights_group'], task_revision=0,
                             depends_on={'desk_group': desk['sha256']}, patches=column)
        rejected = self.call('supervision_checkpoint', **lease, proposals={'desk_group': desk['sha256'],
                             'lights_group': lights['sha256']}, error='ROUTE_LEG_FAILED')
        self.assertEqual(rejected['details']['conflicts'][0]['report']['targets'][0]['name'], 'landing')
        self.assertIsNone(self.scoped('supervision_status', actors['supervisor'])['checkpoint'])

    def render(self, checkpoint, name):
        camera = self.workspace / 'front.json'
        camera.write_text(json.dumps([dict(id='front', role='Attic comparison',
                              eye=[4, 5, -20], target=[4, 5, 3], up=[0, 1, 0],
                              projection='orthographic', ortho_height=16)]), encoding='utf8')
        manifests = {}
        for key in ('baseline', 'candidate'):
            output = self.workspace / name / key
            completed = subprocess.run([sys.executable, '-B', str(ENGINE / 'nbt_task.py'), 'render',
                                         '--source', checkpoint[key]['source'], '--cameras', str(camera),
                                         '--width', '256', '--height', '256', '--output', str(output),
                                         '--detail-buffers'], cwd=self.workspace, capture_output=True,
                                        text=True, encoding='utf8', timeout=90)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            manifest = output / 'render_manifest.json'
            manifests[key] = dict(manifest=manifest.relative_to(self.workspace).as_posix(), sha256=sha(manifest))
        return manifests

    def test_supplemental_pair_preserves_required_views_and_current_review(self):
        from detail_fixture import render_source, write_json
        from nbt_review.followup_camera import plan_camera_request

        self.baseline()
        root = self.claim('root','lead')
        bounds = [[2,4,2],[6,6,4]]
        read = box(*bounds)
        pos = [3,5,3]
        write = box(pos,pos)
        self.issue(root,dict(id='attic',read_boxes=[read],write_boxes=[write]))
        region = self.claim('attic','region')
        self.issue(region,dict(id='desk',read_boxes=[read],write_boxes=[write],expected_views=['front','side'],
            components=[dict(id='finish',intent='Dress the supported desk surface',position=pos)]))
        lease = self.claim('desk')
        team = self.call('supervision_open',**lease,tasks=[
            dict(id='finish',components=['finish'],read_box=read,write_box=write)])
        actors = {row['participant']:row for row in team['invitations']}
        patch = dict(pos=pos,before=['minecraft:oak_planks',True],
                     after=['minecraft:spruce_slab[type=bottom]',False])
        proposal = self.scoped('supervision_propose',actors['finish'],task_revision=0,depends_on={},patches=[patch])
        checkpoint = self.call('supervision_checkpoint',**lease,proposals={'finish':proposal['sha256']})
        camera = self.workspace/'required-cameras.json'
        front = dict(id='front',eye=[2.2,5.5,-8],target=[2.2,5.5,3],projection='orthographic',ortho_height=5)
        side = dict(id='side',eye=[11,6,3],target=[4.5,6,3],projection='orthographic',ortho_height=5)
        write_json(camera,[front,side])
        primary = {role:render_source(self.workspace,self.workspace/checkpoint[role]['source'],camera,
                    self.workspace/'required-renders'/role,size=(96,96)) for role in ('baseline','candidate')}
        original = compare_detail(self.workspace,dict(reference=primary['baseline'],candidate=primary['candidate'],
            view='front',regions=[dict(id='desk',bounds=bounds)],
            output='nbt_models/_workspaces/reference-reviews/first'))
        self.assertTrue(original['regions'][0]['projection_clipped'])
        first = dict(report=original['report'],sha256=original['report_sha256'])
        extra = plan_camera_request(self.workspace,dict(projection_diagnostic=dict(first,region='desk'),
            output='nbt_models/_workspaces/reference-reviews/followup'))
        self.assertFalse(extra['measurement']['projection_clipped'])
        pair = dict(baseline=extra['renders']['reference'],candidate=extra['renders']['candidate'])
        next_view, = [row['id'] for row in extra['cameras']]
        second = dict(extra['measurement']['diagnostic'],manifests=pair)
        params = dict(lease,checkpoint_sha256=checkpoint['sha256'],manifests=primary)
        missing = self.call('supervision_evidence',**dict(params,manifests=pair),error='EVIDENCE_INVALID')
        self.assertIn('工作包声明的机位',missing['message'])
        conflict = self.call('supervision_evidence',**params,diagnostics=[dict(first,manifests=pair)],
                             error='EVIDENCE_INVALID')
        self.assertIn('主渲染清单之外',conflict['message'])
        missing = self.call('supervision_evidence',**params,diagnostics=[dict(second,manifests=primary)],
                            error='EVIDENCE_INVALID')
        self.assertIn('补拍渲染清单',missing['message'])
        swapped = dict(second,manifests=dict(baseline=pair['candidate'],candidate=pair['baseline']))
        stale = self.call('supervision_evidence',**params,diagnostics=[first,swapped],error='EVIDENCE_INVALID')
        self.assertIn('当前检查点',stale['message'])
        duplicate = self.call('supervision_evidence',**params,diagnostics=[first,second,second],
                              error='EVIDENCE_INVALID')
        self.assertIn('重复登记',duplicate['message'])
        evidence = self.call('supervision_evidence',**params,diagnostics=[first,second])
        self.assertEqual(evidence['views'],['front','side',next_view])
        joint = next(row for row in evidence['joint_visibility']['regions'] if row['channel']=='half')
        self.assertEqual(joint['removed']['total'],4)
        self.assertEqual([row['view'] for row in joint['views']],['front',next_view])
        status = self.scoped('supervision_status',actors['supervisor'])
        original_view, followup_view = status['detail']['views']
        self.assertNotIn('supplemental',original_view)
        self.assertTrue(followup_view['supplemental'])
        self.assertEqual(followup_view['view'],next_view)
        review = self.scoped('supervision_review',actors['supervisor'],checkpoint_sha256=checkpoint['sha256'],
            evidence_sha256=evidence['sha256'],status='accepted',note='Verified original and supplemental views.',
            findings=[])

        context = self.call('context',**lease)
        submit = dict(lease,read_sha256=context['read_sha256'],patches=[patch],
            components=[dict(id='finish',status='complete')],page_receipts=[context['page_receipt']],
            supervision_review_sha256=review['sha256'])
        image = (self.workspace/pair['candidate']['manifest']).with_name(next_view+'.png')
        intact = image.read_bytes()
        try:
            image.write_bytes(intact+b'changed')
            stale = self.scoped('supervision_status',actors['supervisor'])
            self.assertEqual(stale['evidence_status'],'changed')
            self.assertFalse(stale['review']['current'])
            self.call('submit',**submit,error='EVIDENCE_INVALID')
        finally:
            image.write_bytes(intact)
        published = self.call('submit',**submit)
        self.assertEqual(published['supervision']['evidence_sha256'],evidence['sha256'])
        merged = self.call('plan_merge',**self.merge_params(root,self.select(published)))
        model, _ = read_master(self.workspace/merged['source'])
        self.assertEqual(model.get(tuple(pos)),'minecraft:spruce_slab[type=bottom]')

    def test_supplemental_target_inherits_the_already_bound_model(self):
        from detail_fixture import render_source, write_json
        from nbt_assembly import Volume
        from nbt_snbt import save_snbt

        area = [[2,4,2],[6,6,4]]
        target_source = self.workspace/'authorized-target.snbt'
        target = Volume(self.model.size)
        target.box((2,4,2),(6,4,4),'spruce_planks')
        target.put((3,5,3),'oak_planks')
        save_snbt(target_source,target,set())
        cameras = {}
        for view,eye in (('front',[4,5,-10]),('side',[14,5,3])):
            cameras[view] = self.workspace/f'{view}-camera.json'
            write_json(cameras[view],[dict(id=view,eye=eye,target=[4,5,3],projection='orthographic',ortho_height=6)])

        def render(source,view,folder):
            return render_source(self.workspace,source,cameras[view],self.workspace/folder,size=(96,96))

        front = render(target_source,'front','authorized')
        image = (self.workspace/front['manifest']).with_name('front.png')
        self.pack = dict(images=[dict(id='target',path=image.relative_to(self.workspace).as_posix(),sha256=sha(image),
            kind='orthographic',role='Desk source',source=dict(kind='synthetic_renderer'))])
        self.baseline()
        root = self.claim('root')
        read = box(*area)
        p = [3,5,3]
        write = box(p,p)
        self.issue(root,dict(id='upstairs',read_boxes=[read],write_boxes=[write],reference_refs=['target']))
        parent = self.claim('upstairs')
        self.issue(parent,dict(id='desk',read_boxes=[read],write_boxes=[write],expected_views=['front'],
                             reference_refs=['target'],components=[dict(id='trim',position=p,intent='Desk trim')]))
        lease = self.claim('desk')
        opened = self.call('supervision_open',**lease,tasks=[dict(id='trim',components=['trim'],read_box=read,
                                                                         write_box=write)])
        actors = {r['participant']:r for r in opened['invitations']}
        patch = dict(pos=p,before=['minecraft:oak_planks',True],after=['minecraft:spruce_planks',True])
        proposed = self.scoped('supervision_propose',actors['trim'],task_revision=0,depends_on={},patches=[patch])
        checkpoint = self.call('supervision_checkpoint',**lease,proposals=dict(trim=proposed['sha256']))
        frames = {view:{role:render(self.workspace/checkpoint[role]['source'],view,f'{view}-{role}')
                       for role in ('baseline','candidate')} for view in cameras}

        def diagnose(view,reference,name,derived=False):
            compared = compare_detail(self.workspace,dict(reference=reference,candidate=frames[view]['candidate'],
                view=view,regions=[dict(id='desk',bounds=area)],output=f'nbt_models/_workspaces/reference-reviews/{name}'))
            row = dict(report=compared['report'],sha256=compared['report_sha256'],target=dict(reference,ref='target'))
            if derived:
                row['target']['from_view'] = 'front'
                row['manifests'] = frames[view]
            return row

        main = diagnose('front',front,'primary-target')
        extra = diagnose('side',render(target_source,'side','supplement-target'),'supplement-target',derived=True)
        args = dict(lease,checkpoint_sha256=checkpoint['sha256'],manifests=frames['front'])
        denied = self.call('supervision_evidence',**args,diagnostics=[main,extra],error='EVIDENCE_INVALID')
        self.assertIn('请先为当前检查点绑定',denied['message'])
        self.call('supervision_evidence',**args,diagnostics=[main])
        substituted = self.workspace/'unbound-target.snbt'
        # Even a byte-identical copy is a different source identity.
        substituted.write_bytes(target_source.read_bytes())
        wrong = diagnose('side',render(substituted,'side','other-target'),'other-target',derived=True)
        denied = self.call('supervision_evidence',**args,diagnostics=[main,wrong],error='EVIDENCE_INVALID')
        self.assertIn('同一目标制作源',denied['message'])
        cloned_front = render(substituted,'front','same-image-target')
        self.assertEqual(sha((self.workspace/cloned_front['manifest']).with_name('front.png')),sha(image))
        substituted_main = diagnose('front',cloned_front,'substituted-primary')
        denied = self.call('supervision_evidence',**args,diagnostics=[substituted_main,wrong],error='EVIDENCE_INVALID')
        self.assertIn('当前检查点已绑定',denied['message'])
        evidence = self.call('supervision_evidence',**args,diagnostics=[extra,main])
        self.assertEqual(evidence['views'],['front','side'])
        status = self.scoped('supervision_status',actors['supervisor'])
        self.assertEqual(status['evidence_status'],'verified')
        supplemental = next(row for row in status['detail']['views'] if row['view']=='side')
        self.assertEqual(supplemental['target_from_view'],'front')
        self.assertEqual(len(status['references']),1)

        from unittest.mock import patch as intercept

        followup = dict(lease,checkpoint_sha256=checkpoint['sha256'],evidence_sha256=evidence['sha256'],
                        view='front',region='desk',max_views=1)
        self.scoped('supervision_alignment_followup',actors['supervisor'],**followup,error='SUPERVISION_ACCESS_DENIED')
        self.call('supervision_alignment_followup',**dict(followup,evidence_sha256='0'*64),error='EVIDENCE_INVALID')
        request = self.request('supervision_alignment_followup',**followup)
        first = self.send(request)
        self.assertTrue(first['ok'],first)
        self.assertEqual(first['data']['status'],'unchanged')
        self.assertEqual(first['data']['evidence_sha256'],evidence['sha256'])
        self.assertEqual(self.send(request),first)

        shape = dict(followup,channel='wall_outline',change='removed')
        self.scoped('supervision_shape_followup',actors['supervisor'],**shape,error='SUPERVISION_ACCESS_DENIED')
        self.call('supervision_shape_followup',**dict(shape,evidence_sha256='0'*64),error='EVIDENCE_INVALID')
        self.call('supervision_shape_followup',**dict(shape,anchors=[[0.5,1,0.5]]),
                  error='SUPERVISION_CAMERA_OUTSIDE_READ')
        request = self.request('supervision_shape_followup',**shape)
        first = self.send(request)
        self.assertTrue(first['ok'],first)
        result = first['data']
        self.assertEqual((result['status'],result['evidence_sha256']),('unchanged',evidence['sha256']))
        self.assertFalse(result['followup']['measured_by_render'])
        self.assertEqual(self.send(request),first)

        def concurrent_proposal(*_):
            self.scoped('supervision_propose',actors['trim'],task_revision=1,depends_on={},patches=[
                dict(patch,after=['minecraft:dark_oak_planks',True])])
            return {},dict(measurement=dict(views=[]))

        with intercept('nbt_agent.authoring_followup._capture',side_effect=concurrent_proposal) as capture:
            self.call('supervision_alignment_followup',**followup,error='SUPERVISION_CHECKPOINT_CHANGED')
        capture.assert_called_once()

    def test_review_evidence_edits_and_exact_formal_submission(self):
        root, _, leaf, lease, actors = self.start()
        desk, lights, reviewer = (actors[name] for name in ('desk_group', 'lights_group', 'supervisor'))
        edits = self.edits(leaf)
        receipt = self.call('context', **lease)
        submit = dict(lease, read_sha256=receipt['read_sha256'],
                      components=[dict(id=row['id'], status='complete') for row in leaf['components']],
                      page_receipts=[receipt['page_receipt'], self.call('context', **lease, page=1)['page_receipt']])
        self.call('submit', **submit, patches=edits, error='SUPERVISION_REVIEW_REQUIRED')

        def checkpoint(name, revision, desk_patches):
            proposed = self.scoped('supervision_propose', desk, task_revision=revision, patches=desk_patches, depends_on={})
            context = self.scoped('supervision_context', lights)
            lighting = self.scoped('supervision_propose', lights, task_revision=context['revision'],
                                   patches=[edits[1], edits[2]], depends_on=context['depends_on'])
            preview = self.call('supervision_checkpoint', **lease, proposals={
                'desk_group': proposed['sha256'], 'lights_group': lighting['sha256']})
            manifests = self.render(preview, name)
            return preview, manifests

        before, renders = checkpoint('first', 0, [edits[0], edits[3]])
        ignore = self.workspace / 'occlusion.png'
        Image.new('L', (256, 256), 0).save(ignore)
        request = dict(
            reference=renders['baseline'], candidate=renders['candidate'], view='front',
            regions=[dict(id='desk', bounds=[[2, 4, 2], [5, 6, 4]])],
            relief_objective='reference_placement',
            ignore=dict(file=ignore.name, sha256=sha(ignore)),
            output='nbt_models/_workspaces/reference-reviews/desk-first')
        diagnostic = compare_detail(self.workspace, request)
        manual = compare_detail(self.workspace, dict(request,
            regions=[dict(request['regions'][0], crop=diagnostic['regions'][0]['crop'])],
            output='nbt_models/_workspaces/reference-reviews/desk-manual'))
        prior_report = Path(diagnostic['report']).with_name('previous-projector-method.json')
        payload = json.loads(Path(diagnostic['report']).read_text(encoding='utf8'))
        payload['relief_method'].pop('projected_coverage_basis')
        payload['regions'][0]['relief'] = manual['regions'][0]['relief']
        prior_report.write_text(json.dumps(payload), encoding='utf8')
        self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                  diagnostic=dict(report=str(prior_report), sha256=sha(prior_report)))
        evidence = self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                             diagnostic=dict(report=diagnostic['report'], sha256=diagnostic['report_sha256']))
        supervisor_detail = self.scoped('supervision_status', reviewer)['detail']
        self.assertEqual(supervisor_detail['view'], 'front')
        self.assertEqual(supervisor_detail['reference_kind'], 'baseline')
        self.assertEqual(supervisor_detail['regions'][0]['projected_crop'], diagnostic['regions'][0]['projected_crop'])
        coverage = supervisor_detail['regions'][0]['change_visibility']
        measured = diagnostic['regions'][0]['change_visibility']
        self.assertEqual(coverage['status'], measured['status'])
        self.assertEqual(coverage['added'], {key: measured['added'][key] for key in ('visible', 'total')})
        self.assertEqual([band['scale_blocks'] for band in supervisor_detail['regions'][0]['bands']],
                         [[1, 2], [2, 4], [4, 8]])
        self.assertEqual([band['scale_blocks'] for band in supervisor_detail['regions'][0]['relief']['bands']],
                         [[1, 2], [2, 4], [4, 8]])
        self.assertIn('eligible_samples', supervisor_detail['regions'][0]['relief']['bands'][0])
        self.assertEqual(supervisor_detail['regions'][0]['fine_relief']['bands'][0]['placement'],
                         diagnostic['regions'][0]['fine_relief']['bands'][0]['placement'])
        self.assertNotIn('detail', self.scoped('supervision_status', desk))
        original_mask = ignore.read_bytes()
        try:
            Image.new('L', (256, 256), 255).save(ignore)
            stale = self.scoped('supervision_status', reviewer)
            self.assertEqual(stale['evidence_status'], 'changed')
            self.assertNotIn('detail', stale)
            self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=diagnostic['report'], sha256=diagnostic['report_sha256']),
                      error='EVIDENCE_INVALID')
            search = dict(nodes=[dict(id='trim', box=[[3, 5, 2], [3, 5, 2]], variants=[
                          dict(id='slab', blocks=[[[3, 5, 2], 'stone_slab[type=bottom]']])])],
                          hosts={'floor': [[3, 4, 2], [3, 4, 2]]},
                          contacts=[dict(part='trim', target='floor', face='down')])
            self.call('supervision_detail_search', **lease, search=search, task_map=dict(trim='desk_group'),
                      feedback=dict(checkpoint_sha256=before['sha256'], evidence_sha256=evidence['sha256'],
                                    nodes=dict(trim=dict(region='desk', variants={}))), error='EVIDENCE_INVALID')
        finally:
            ignore.write_bytes(original_mask)
        report_path = Path(diagnostic['report'])
        original_report = report_path.read_bytes()
        try:
            forged = json.loads(original_report)
            forged['regions'][0]['fine_relief']['bands'][0]['placement']['mean_absolute_delta_blocks'] = 99
            report_path.write_text(json.dumps(forged),encoding='utf8')
            rejected = self.call('supervision_evidence',**lease,manifests=renders,checkpoint_sha256=before['sha256'],
                diagnostic=dict(report=str(report_path),sha256=sha(report_path)),error='EVIDENCE_INVALID')
            self.assertIn('近尺度起伏',str(rejected))
        finally:
            report_path.write_bytes(original_report)
        try:
            forged = json.loads(original_report)
            forged['regions'][0]['regional_geometry']['changed_positions'] += 1
            report_path.write_text(json.dumps(forged),encoding='utf8')
            self.call('supervision_evidence',**lease,manifests=renders,checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=str(report_path),sha256=sha(report_path)),error='EVIDENCE_INVALID')
        finally:
            report_path.write_bytes(original_report)
        try:
            forged = json.loads(original_report)
            forged['regions'][0]['projected_crop'][0] += 1
            report_path.write_text(json.dumps(forged), encoding='utf8')
            self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=str(report_path), sha256=sha(report_path)), error='EVIDENCE_INVALID')
        finally:
            report_path.write_bytes(original_report)
        try:
            forged = json.loads(original_report)
            forged['regions'][0]['relief']['bands'][0]['eligible_samples'] += 1
            report_path.write_text(json.dumps(forged), encoding='utf8')
            self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=str(report_path), sha256=sha(report_path)), error='EVIDENCE_INVALID')
        finally:
            report_path.write_bytes(original_report)
        try:
            forged = json.loads(original_report)
            forged['candidate_input']['geometry_sha256'] = '0' * 64
            report_path.write_text(json.dumps(forged), encoding='utf8')
            self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=str(report_path), sha256=sha(report_path)), error='EVIDENCE_INVALID')
        finally:
            report_path.write_bytes(original_report)
        try:
            forged = json.loads(original_report)
            forged['regions'][0]['relief']['bands'][0]['delta_blocks'] = -9
            report_path.write_text(json.dumps(forged), encoding='utf8')
            self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=before['sha256'],
                      diagnostic=dict(report=str(report_path), sha256=sha(report_path)), error='EVIDENCE_INVALID')
        finally:
            report_path.write_bytes(original_report)
        try:
            report_path.write_bytes(original_report + b' ')
            inspected = self.call('inspect', view='full')
            panel = next(row['supervision'] for row in inspected['packages'] if row['id'] == leaf['id'])
            self.assertEqual(panel['evidence_status'], 'changed')
            self.assertNotIn('detail', panel)
        finally:
            report_path.write_bytes(original_report)
        original_reference = self.image.read_bytes()
        try:
            self.image.write_bytes(original_reference + b' ')
            inspected = self.call('inspect', view='full')
            panel = next(row['supervision'] for row in inspected['packages'] if row['id'] == leaf['id'])
            self.assertTrue(inspected['reference_issues'])
            self.assertEqual(panel['evidence_status'], 'changed')
            self.assertNotIn('detail', panel)
        finally:
            self.image.write_bytes(original_reference)
        issue = dict(id='desk-surface', task_id='desk_group', pos=[3, 5, 3], state='open', severity='required',
                     note='The central desk block uses spruce.', recheck='Check the centre in the original front view.')
        observation = dict(checkpoint_sha256=before['sha256'], evidence_sha256=evidence['sha256'])
        interface = dict(id='floor-contact', interface_id='shared_floor', pos=[3, 4, 3], state='escalated',
                         severity='advisory', note='Check the contact across the shared floor.',
                         recheck='Review the interface from below.')
        first = self.scoped('supervision_review', reviewer, **observation, status='needs_changes',
                            note='Desk and chair can be seen under the same camera.', findings=[issue, interface])
        self.assertEqual(self.scoped('supervision_status', desk)['issues'][0]['owner'], 'desk_group')
        self.assertEqual(self.scoped('supervision_status', lights)['issues'], [])
        self.assertEqual(first['findings'][1]['owner'], 'upper')
        self.scoped('supervision_review', reviewer, **observation, status='accepted', note='Skip the desk.',
                    findings=[], error='SUPERVISION_ISSUES_OPEN')
        edited = dict(edits[0], after=['minecraft:stone', False])
        after, rerendered = checkpoint('second', 1, [edited, edits[3]])
        self.assertFalse(self.scoped('supervision_status', desk)['issues'][0]['current'])
        self.scoped('supervision_review', reviewer, **observation, status='needs_changes', note='Old reply.', findings=[],
                    error='SUPERVISION_CHECKPOINT_CHANGED')
        self.call('supervision_evidence', **lease, manifests=renders, checkpoint_sha256=after['sha256'],
                  error='EVIDENCE_INVALID')
        new_evidence = self.call('supervision_evidence', **lease, manifests=rerendered, checkpoint_sha256=after['sha256'])
        review = self.scoped('supervision_review', reviewer, checkpoint_sha256=after['sha256'],
                             evidence_sha256=new_evidence['sha256'], status='accepted',
                             note='Desk surface is now stone in the unchanged front view.',
                             findings=[dict(issue, state='resolved', note='Stone is visible at the desk position.')])
        self.assertFalse(review['approval_created'])
        self.assertEqual(review['findings'][0]['revision'], 2)
        after_png = (self.workspace / rerendered['candidate']['manifest']).with_name('front.png')
        original = after_png.read_bytes()
        after_png.write_bytes(original + b'changed')
        try:
            status = self.scoped('supervision_status', reviewer)
            self.assertEqual(status['evidence_status'], 'changed')
            self.assertFalse(status['review']['current'])
        finally:
            after_png.write_bytes(original)
        self.call('submit', **submit, patches=edits, supervision_review_sha256=first['sha256'],
                  error='SUPERVISION_REVIEW_REQUIRED')
        self.call('submit', **submit, patches=edits, supervision_review_sha256=review['sha256'],
                  error='SUPERVISION_PROPOSAL_CHANGED')
        published = self.call('submit', **submit, patches=[edited, *edits[1:]], supervision_review_sha256=review['sha256'])
        self.assertEqual(published['supervision']['checkpoint_sha256'], after['sha256'])
        merged = self.call('plan_merge', **self.merge_params(root, self.select(published)))
        merged_model, _ = read_master(self.workspace / merged['source'])
        self.assertEqual(merged_model.blocks[(3, 5, 3)], 'minecraft:stone')
        self.assertEqual(merged_model.blocks[(0, 5, 0)], 'minecraft:oak_planks')
        self.scoped('supervision_status', reviewer, error='SUPERVISION_ACCESS_DENIED')
        draft = self.call('save_draft', **self.merge_params(root, self.select(published)),
                          merge_sha256=merged['merge_sha256'], technical_trial='pending_visual_review')
        self.assertFalse(draft['approval_created'])
        panel = next(row['supervision'] for row in self.call('inspect', view='full')['packages']
                     if row['id'] == leaf['id'])
        self.assertEqual(panel['status'], 'submitted')
        self.assertTrue(panel['review']['current'])


if __name__ == '__main__':
    unittest.main()
