"""Regression tests for mount faces, clearance and public pendant placement."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '.agents/skills/minecraft-nbt-modeler/scripts'))
from nbt_agent.structure import build, dispatch
from nbt_assembly import Volume
from nbt_building.ceiling_frame import compile_ceiling_frame, verify_ceiling_frame
from nbt_building.pendants import CHAIN, LIGHTS
from nbt_selection_edit import compile_operations
from nbt_tools import modelling_plan


class PendantLights(unittest.TestCase):
    def test_frame_uses_two_actual_wall_faces_in_either_direction(self):
        for start,end in (([3,8,5],[7,8,5]),([5,8,7],[5,8,3])):
            volume = Volume((12,12,12))
            effect = compile_ceiling_frame(dict(start=start,end=end,corbel='spruce_stairs',
                                                floor_y=1,lights=[dict(offset=2,drop=1)]))
            for pos,value in effect['blocks']:
                volume.put(tuple(pos),value)
            for _,socket,_ in effect['joints']:
                volume.put(tuple(socket),'stone')
            self.assertEqual(verify_ceiling_frame(volume,effect)[1]['code'],'CEILING_LIGHT_MISSING')
            mount = effect['fixtures'][0]['mount']
            x,y,z = mount
            volume.put((x,y-1,z),CHAIN)
            volume.put((x,y-2,z),LIGHTS['lantern'])
            volume.put((x,1,z),'stone')
            proofs,error = verify_ceiling_frame(volume,effect)
            self.assertIsNone(error)
            self.assertEqual([row['half_faces'] for row in proofs['bearings']],[4,4,4,4])
            self.assertEqual(proofs['lights'][0]['clearance'],4)
            missing = effect['joints'][-1][1]
            volume.put(tuple(missing),'air')
            _,error = verify_ceiling_frame(volume,effect)
            self.assertEqual(error,dict(code='CEILING_SOCKET_UNBACKED',member=effect['joints'][-1][0],
                                        socket=missing,half_faces=0))

    def test_half_height_rib_rejects_the_wrong_half_at_its_socket(self):
        frame = compile_ceiling_frame(dict(start=[4,8,7],end=[4,8,8],beam='spruce_slab[type=top]'))
        model = Volume((12,12,12))
        for pos,value in frame['blocks']:
            model.put(tuple(pos),value)
        for _,socket,_ in frame['joints']:
            model.put(tuple(socket),'spruce_slab[type=top]')
        proof,error = verify_ceiling_frame(model,frame)
        self.assertIsNone(error)
        self.assertEqual([row['half_faces'] for row in proof['bearings']],[2,2])
        model.put(tuple(frame['joints'][0][1]),'spruce_slab[type=bottom]')
        self.assertEqual(verify_ceiling_frame(model,frame)[1]['code'],'CEILING_SOCKET_UNBACKED')

    def setUp(self):
        self.model = Volume((12, 12, 12))
        self.model.box((0, 1, 0), (11, 1, 11), 'spruce_planks')
        self.model.put((3, 9, 4), 'stripped_dark_oak_log[axis=x]')
        self.model.put((6, 9, 4), 'spruce_slab[type=bottom]')
        self.operation = dict(kind='pendant_lights', label='梁下灯', classification='body',
                              lo=[3, 5, 4], hi=[6, 8, 4], fixtures=[
            dict(mount=[3, 9, 4], drop=2), dict(mount=[6, 9, 4], drop=0, light='soul_lantern')])

    def test_two_complete_fixtures_and_idempotent_replay(self):
        edits, report = modelling_plan(self.model, self.operation)
        self.assertEqual(dict(edits), {(3,6,4): LIGHTS['lantern'], (3,7,4): CHAIN,
                                      (3,8,4): CHAIN, (6,8,4): LIGHTS['soul_lantern']})
        self.assertEqual([row['clearance'] for row in report['fixtures']], [4, 6])
        for pos, value in edits:
            self.model.put(pos, value)
        self.assertEqual(modelling_plan(self.model, self.operation)[0], [])


    def test_detail_pendant_replays_mount_and_protects_an_occupied_source(self):
        from nbt_agent.protocol import ProtocolError
        from nbt_building.detail_lighting import compile_pendant_detail
        from nbt_building.detail_requirements import enforce_detail_checks

        spec = dict(fixtures=[dict(mount=[3, 9, 4], drop=2)], floor_y=1)
        effect = compile_pendant_detail(spec)
        leaf = dict(id='fixture', write_boxes=[dict(lo=[3,6,4],hi=[3,8,4])],
                    read_boxes=[dict(zip(('lo','hi'),effect['read_box']))],
                    detail_checks=[dict(id='lamp',pendant_lights=spec)])
        after = Volume(self.model.size)
        after.blocks = dict(self.model.blocks)
        for p,value in effect['blocks']:
            after.put(p,value)
        after.put((3,7,4), 'chain[axis=y]')
        proof, = enforce_detail_checks(leaf, self.model, after)
        self.assertEqual(proof['fixtures'][0]['clearance'],4)
        after.put((3,9,4), 'spruce_slab[type=top]')
        with self.assertRaises(ProtocolError) as caught:
            enforce_detail_checks(leaf, self.model, after)
        self.assertEqual(caught.exception.details['code'],'PENDANT_GEOMETRY_FAILED')
        self.assertEqual(caught.exception.details['mounts'],[[3,9,4]])
        self.model.put((3,7,4), 'stone')
        with self.assertRaises(ProtocolError) as caught:
            enforce_detail_checks(leaf, self.model, after)
        self.assertEqual(caught.exception.details['code'],'PENDANT_DESTINATION_OCCUPIED')
        self.assertEqual(caught.exception.details['position'],[3,7,4])

    def test_upper_slab_and_horizontal_chain_are_rejected(self):
        for bad in ('spruce_slab[type=top]', 'air', 'chain[axis=x]'):
            self.model.put((6, 9, 4), bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'complete lower face'):
                modelling_plan(self.model, self.operation)
        self.model.put((6, 9, 4), 'spruce_slab[type=bottom]')
        self.model.put((3, 8, 4), 'chain[axis=z]')
        with self.assertRaisesRegex(ValueError, 'destination occupied'):
            modelling_plan(self.model, self.operation)

    def test_clearance_scope_budget_and_protection_are_atomic(self):
        start = dict(self.model.blocks)
        for changes, expected in ((dict(lo=[3,7,4]),'exceeds selection'), (dict(max_writes=3),'write budget'),
                                  (dict(min_clearance=4.5),'only 4 blocks')):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, expected):
                modelling_plan(self.model, dict(self.operation, **changes))
            self.assertEqual(self.model.blocks, start)
        with self.assertRaisesRegex(ValueError, 'protected'):
            modelling_plan(self.model, self.operation, protected=[(3,7,4)])
        self.model.put((3,3,4),'spruce_slab[type=top]')
        with self.assertRaisesRegex(ValueError, 'only 2 blocks'):
            modelling_plan(self.model, self.operation)

    def test_public_structure_renderer_receives_hanging_state(self):
        base = [dict(kind='box', label='承托件', classification='body', lo=list(pos), hi=list(pos), state=value)
                for pos,value in self.model.blocks.items() if pos[1] == 9]
        spec = dict(name='梁下灯试件', size=list(self.model.size), anchor=[0,0,0],
                    operations=[*base,self.operation])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertTrue(dispatch(root,'structure_preview',dict(spec=spec))['content_sha256'])
            data = build(root,spec)
        states = {tuple(row[:3]): data['palette'][row[3]] for row in data['blocks']}
        self.assertEqual(states[(3,6,4)], LIGHTS['lantern'])
        self.assertEqual(states[(6,8,4)], LIGHTS['soul_lantern'])

    def test_selection_translates_mount_and_checks_only_the_selected_context(self):
        local = dict(kind='pendant_lights', lo=[0,4,2], hi=[0,7,2], fixtures=[dict(mount=[0,8,2],drop=2)])
        operation, = compile_operations([local],[3,1,2],[8,9,7],self.model.size,True)
        self.assertEqual(operation['fixtures'][0]['mount'],[3,9,4])
        edits, report = modelling_plan(self.model,operation)
        self.assertEqual(dict(edits)[3,6,4],LIGHTS['lantern'])
        self.assertEqual(report['fixtures'][0]['clearance'],4)
        short = dict(local,lo=[0,0,2],hi=[0,3,2],fixtures=[dict(mount=[0,4,2],drop=2)])
        operation, = compile_operations([short],[3,5,2],[8,9,7],self.model.size,True)
        with self.assertRaisesRegex(ValueError,'does not include enough space'):
            modelling_plan(self.model,operation)


if __name__ == '__main__':
    unittest.main(verbosity=2)
