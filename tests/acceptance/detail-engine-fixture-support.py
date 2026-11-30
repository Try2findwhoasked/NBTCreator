"""Validate and repair controlled fixture cuts on two actual saved buildings."""
import argparse
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

service = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-service-case.py')))
native, archive, finish = (service[k] for k in ('native','archive','finish'))
WorkingModel, write_json = archive['WorkingModel'], archive['write_json']

from nbt_assembly import Volume
from nbt_building.fixture_support import fixture_kind, lantern_mount
from nbt_collision import FACING, FULL_CUBES, _Space
from nbt_composition.working_model import file_hash, value_at
from nbt_model import state
from nbt_registry import registry


def native_lamps(model, stage):
    request = ''.join(f'{x}\t{y}\t{z}\t{value}\n' for (x,y,z),value in sorted(model.blocks.items()))
    raw = native['oracle']['run_java_probe'](request,stage,native['PROBE'],'--lantern-survival')
    results = {}
    for line in raw.splitlines():
        if '\t' in line:
            x,y,z,value = line.split('\t')
            results[int(x),int(y),int(z)] = value == 'true'
    assert results.keys() == {p for p,value in model.blocks.items() if fixture_kind(value) == 'lantern'}
    return results


def mount_matrix(stage):
    registered = set(registry()['blocks'])
    hosts = {f'minecraft:{name}' for name in FULL_CUBES if f'minecraft:{name}' in registered}
    hosts.update(('air','water','lava','chain[axis=x]','chain[axis=y]','chain[axis=z]','lectern',
                  'lantern[hanging=true]','lantern[hanging=false]',
                  'glass_pane[east=false,north=false,south=false,west=false,waterlogged=false]'))
    hosts.update(f'spruce_slab[type={kind}]' for kind in ('top','bottom','double'))
    hosts.update(f'spruce_stairs[facing={f},half={h},shape={s}]' for f,h,s in product(
        FACING,('bottom','top'),('straight','inner_left','inner_right','outer_left','outer_right')))
    hosts.update(f'spruce_trapdoor[facing={f},half={h},open={o}]' for f,h,o in product(
        FACING,('bottom','top'),('false','true')))
    sample = Volume((120,7,120))
    verified, cases = 0, {}
    for i,(host,side) in enumerate(product(sorted(hosts),('false','true'))):
        x,z = (i%40)*3,(i//40)*3
        value = f'lantern[hanging={side}]'
        sample.put((x,3,z),value)
        sample.put((x,4 if side=='true' else 2,z),host)
        cases[x,3,z] = host,side,lantern_mount(state(value),state(host))
    for p, result in native_lamps(sample,stage).items():
        if p in cases:
            host, side, expected = cases[p]
            assert result == expected, (host,side,result,expected)
            verified += 1
    assert verified == len(cases)
    return verified



def native_witnesses(work, stage):
    from nbt_building.fixture_support import fixture_bearings
    from nbt_building.support_audit import footing, _component

    roots = footing(work.model,work.context['start'],None)
    grounded, _ = _component(work.model,roots,set())
    kinds, witnesses, _, _, _ = fixture_bearings(work.model,grounded)
    assert witnesses.keys() == kinds.keys()
    boxes = native['probe'](work.model,stage)
    face_contacts = 0
    for p,(q,basis) in witnesses.items():
        assert native['shape_relation'](work.model.get(p),boxes[p]) == 'fractional_exact'
        if basis == 'lantern_center_mount':
            continue
        axis, = (i for i in range(3) if p[i]!=q[i])
        side = int(q[axis] > p[axis])
        tangents = [i for i in range(3) if i!=axis]
        member = [box for box in boxes[p] if box[axis+3*side]==side]
        carrier = [box for box in boxes[q] if box[axis+3*(1-side)]==1-side]
        assert any(all(max(a[i],b[i]) < min(a[i+3],b[i+3]) for i in tangents)
                   for a in member for b in carrier), (p,q,basis)
        if basis == 'lectern_base':
            face_area = [(b[0],0,b[2],b[3],1,b[5]) for b in carrier]
            assert native['covered_by']([(0,0,0,1,1,1)],face_area), (p,q)
        face_contacts += 1
    return dict(shapes=len(kinds),face_contacts=face_contacts,
                lantern_mounts=len(kinds)-face_contacts)


def saved_copy(original, folder, name):
    work = WorkingModel(folder,original.model.size,original.context)
    work.model.blocks = dict(original.model.blocks)
    work.walls = set(original.walls)
    work.open_declared()
    saved = work.save_draft(name_zh=name)
    return WorkingModel.open(folder,saved['source'],source_sha256=saved['source_sha256'])


def damage_and_repair(original, stage, workspace, *, name, lamp, cut, camera=None):
    work = saved_copy(original,workspace,name)
    baseline = work.support_audit(limit=100)
    healthy = baseline['fixtures']
    assert healthy['status']=='passed' and healthy['counts']['attached']
    reference = dict(source=str(work.source),source_sha256=work.source_sha256)
    world_before = work.model.fingerprint()
    assert all(native_lamps(work.model,stage).values()) and fixture_kind(work.model.get(cut))=='chain'

    work.patch([dict(pos=list(cut),before=value_at(work.model,work.walls,cut),after=['minecraft:air',False])])
    damaged_receipt = work.save_draft()
    damaged = WorkingModel.open(workspace,damaged_receipt['source'],source_sha256=damaged_receipt['source_sha256'])
    report = damaged.support_audit(limit=100,reference=reference)
    row, = (row for row in report['fixtures']['findings'] if row['position']==list(lamp))
    assert row['reason']=='carrier_not_grounded' and row['status']=='disconnected'
    assert native_lamps(damaged.model,stage)[lamp]
    immediate = tuple(row['required_carrier'])
    nearby = Volume(damaged.model.size)
    nearby.blocks = dict(damaged.model.blocks)
    nearby.put(immediate,'air')
    assert not native_lamps(nearby,stage)[lamp]

    pick, = report['fixture_repair']['candidates']
    patch, = pick['patches']
    assert tuple(patch['pos']) == cut and list(lamp) in pick['reattached_positions']
    assert damaged.model.get(cut)=='minecraft:air'
    restored = WorkingModel.open(workspace,damaged_receipt['source'],source_sha256=damaged_receipt['source_sha256'])
    assert restored.patch(pick['patches'])['model_sha256']==pick['model_sha256']
    saved = restored.save_draft()
    final = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert final.model.fingerprint()==world_before==original.model.fingerprint()
    assert final.walls==original.walls and final.support_audit(limit=100)['fixtures']==healthy
    assert file_hash(original.source)==original.source_sha256
    images = {}
    if camera:
        feet = [camera['eye'][0],camera['eye'][1]-1.62,camera['eye'][2]]
        assert _Space(final.model).standing(feet)
        images = finish['compare'](workspace,damaged,final,[camera])
    raw_witnesses = native_witnesses(final,stage)
    return dict(source=saved['source'], source_sha256=saved['source_sha256'],
                native_witnesses=raw_witnesses,
                reference_source=reference,
                damaged_source={key:damaged_receipt[key] for key in ('source','source_sha256')},
                original_sha256=original.source_sha256, healthy=healthy,
                removed=list(cut), detached=report['fixtures']['findings'], candidate=pick,
                native_local_mount_when_chain_cut=True, native_without_local_carrier=False, views=images)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    bundle = args.server_jar.resolve()
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    camera = dict(id='chain',role='受控断链与补回同一格',eye=[23.5,3.62,9.5],
                  target=[24.5,6.6,10.5],fov=62,lighting_options=dict(emissive_scale=.5))
    with tempfile.TemporaryDirectory(prefix='fixture-native-',dir=workspace) as staging:
        stage = Path(staging)
        oracle['unpack_server'](bundle,stage)
        checked = mount_matrix(stage)
        hall, _ = native['read_model'](args.archive.resolve())
        study, _ = native['read_model'](args.reading.resolve())
        first = damage_and_repair(hall,stage,workspace/'archive',name='折岸档案廊',
                                  lamp=(24,5,10),cut=(24,7,10),camera=camera)
        second = damage_and_repair(study,stage,workspace/'reading',name='栖雨阅览馆',
                                   lamp=(12,6,12),cut=(12,8,12))
    write_json(workspace/'trial.json',dict(native_mount_cases=checked,archive=first,reading=second))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('archive','reading','server-jar','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    run(parser.parse_args())
