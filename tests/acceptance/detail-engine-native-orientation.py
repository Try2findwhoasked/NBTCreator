"""Validate complete saved halls through the actual component orientation path."""

import argparse
from collections import defaultdict
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

native = runpy.run_path(str(Path(__file__).with_name('detail-engine-vanilla-routes.py')))
lighting = runpy.run_path(str(Path(__file__).with_name('detail-engine-local-light-review.py')))
oracle, ROOT = native['oracle'], native['ROOT']
PROBE = ROOT/'tests/support/VanillaOrientationProbe.java'
from nbt_assembly import Volume
from nbt_assets.components import extract, placement, paste_plan
from nbt_building.stair_states import neighbours
from nbt_building.support_audit import scan_support
from nbt_collision import PLAYER_WIDTH, check_routes
from nbt_composition.working_model import world_position
from nbt_connections import DIRECTIONS, family
from nbt_model import state
from nbt_registry import effective
from nbt_snbt import save_snbt
from nbt_tools import transformed_state


MODES = tuple(product((None,'x','z'),range(4)))
BASIS = (None, 0)


def label(mode):
    mirror, turns = mode
    return f'{mirror or "plain"}-r{90*turns}'


def oracle_rows(rows, staging, probe=PROBE, *extra):
    query = ''.join('\t'.join(map(str,row))+'\n' for row in rows)
    answer = oracle['run_java_probe'](query,staging,probe,*extra)
    lines = [line.split('\t',1) for line in answer.splitlines() if '\t' in line]
    found = dict(lines)
    assert len(lines)==len(found), 'Repeated Java reply identifier'
    return found


def parse_state(text):
    name, properties = text.removeprefix('Block{').split('}',1)
    return state(name+properties)


def state_matrix(entries,staging):
    samples = sorted(set(entries) | {
        f'stone_brick_stairs[facing={side},half={half},shape={shape},waterlogged=true]'
        for side,half,shape in product(DIRECTIONS,('bottom','top'),
                 ('straight','inner_left','inner_right','outer_left','outer_right'))
    } | {'chiseled_bookshelf[facing=north,slot_0_occupied=true,slot_4_occupied=true]'})
    rows, keys = [], {}
    for key,value in enumerate(samples):
        for mode in MODES:
            name=f'{key}/{label(mode)}'
            rows.append((name,'state',mode[1],mode[0] or 'none',value))
            keys[name]=(value,mode)
    actual = {keys[k]:parse_state(v) for k,v in oracle_rows(rows,staging).items()}
    assert len(actual)==len(rows)
    differences = []
    for (value,mode), transformed in actual.items():
        stored = transformed_state(value,mode[1],mode[0])
        if effective(stored)!=effective(transformed):
            name, first = effective(stored)
            _, second = effective(transformed)
            assert mode[0] and name.endswith('_stairs') and first['shape']!='straight'
            assert {k:v for k,v in first.items() if k!='shape'}=={k:v for k,v in second.items() if k!='shape'}
            differences.append(dict(source=value,mode=label(mode),normalized=stored,native_before_update=transformed))
    return actual,differences


def coordinate_matrix(work, component, paths, staging):
    rows, keys = [], {}
    eyes = {tuple(p) for _,_,path in paths for p in path}
    for mode in MODES:
        for tag,points in (('block',[(0,0,0), *sorted(work.model.blocks)]),('eye',sorted(eyes))):
            for index,p in enumerate(points):
                key = f'{label(mode)}/{tag}/{index}'
                rows.append((key,tag,mode[1],mode[0] or 'none',*p,work.model.size[0],work.model.size[2]))
                keys[key]=(mode,tag,p)
    actual={}
    for key, raw in oracle_rows(rows,staging).items():
        mode,tag,p=keys[key]
        out=tuple(float(axis) if tag=='eye' else int(axis) for axis in raw.split('\t'))
        rules=dict(position=[0,0,0],quarter_turns=mode[1],mirror=mode[0])
        rounded_anchor=actual.get((mode,'block',(0,0,0)))
        if p==(0,0,0) and tag=='block':
            rounded_anchor=out
        assert rounded_anchor is not None
        rules['position']=rounded_anchor
        ours=world_position(p,component,rules,continuous=tag=='eye')
        assert all(abs(a-b)<1e-8 for a,b in zip(ours,out,strict=True)),(key,p,ours,out)
        actual[mode,tag,p]=out
    assert actual.keys()==set(keys.values())
    return actual


def place(work, component, mode, coords, prior, raw_states):
    mirror,turns = mode
    sx,sy,sz = work.model.size
    size = (sz,sy,sx) if turns%2 else (sx,sy,sz)
    position = coords[mode,'block',(0,0,0)]
    recipe = placement(component,position,size,quarter_turns=turns,mirror=mirror)
    assert recipe['lo']==[0,0,0]
    model = Volume(size)
    walls = set()
    for op in recipe['operations']:
        edits,_ = paste_plan(model,op,())
        for point,value in edits:
            model.put(point,value)
            if op['classification']=='wall':
                walls.add(point)
    expected = {coords[mode,'block',p]:transformed_state(value,turns,mirror) if mode!=BASIS else value
                for p,value in work.model.blocks.items()}
    assert expected==model.blocks
    assert {coords[mode,'block',p] for p in work.walls}==walls
    assert len(model.blocks)==len(work.model.blocks)
    paths = [(name,width,[coords[mode,'eye',tuple(point)] for point in path]) for name,width,path in prior]
    start = paths[0][2][0]
    grouped = defaultdict(dict)
    for name,width,path in paths:
        assert tuple(path[0])==tuple(start)
        grouped[width][name]=path[-1]
    for width, targets in grouped.items():
        assert check_routes(model,start,targets,clearance_width=width)['passed']
    audit = scan_support(model,start=start)
    assert audit['status']=='passed',audit
    raw = {coords[mode,'block',p]:raw_states[value,mode] for p,value in work.model.blocks.items()}
    return dict(model=model,walls=walls,paths=paths,raw=raw,geometry_sha256=model.fingerprint(),
                support=audit['counts'],routes=sum(len(t) for t in grouped.values()))


def geo_boxes(boxes, mode):
    mirror,turns=mode
    result=[]
    for lo_x,lo_y,lo_z,hi_x,hi_y,hi_z in boxes:
        pairs=[]
        for x,z in product((lo_x,hi_x),(lo_z,hi_z)):
            if mirror=='x':
                x=1-x
            if mirror=='z':
                z=1-z
            for _ in range(turns):
                x,z=1-z,x
            pairs.append((x,z))
        xs,zs=zip(*pairs)
        result.append((min(xs),lo_y,min(zs),max(xs),hi_y,max(zs)))
    return tuple(result)


def verify_native(deployments, matrices, staging):
    all_modes = [(name,mode,row) for name,batch in deployments.items() for mode,row in batch.items()]
    pitch = max(max(row['model'].size[0],row['model'].size[2]) for _,_,row in all_modes)+4
    ceiling = max(row['model'].size[1] for _,_,row in all_modes)
    packed = Volume((6*pitch,ceiling,((len(all_modes)+5)//6)*pitch))
    coordinates = {}
    flank_cases, flank_expected = {}, {}
    for index,(name,mode,row) in enumerate(all_modes):
        dx,dz=pitch*(index%6),pitch*(index//6)
        forward = {p:(p[0]+dx,p[1],p[2]+dz) for p in row['model'].blocks}
        coordinates[name,mode]=forward
        for p,value in row['model'].blocks.items():
            packed.put(forward[p],value)
            if value.partition('[')[0].endswith('_stairs'):
                key=f'{name}/{label(mode)}/{p}'
                raw=row['raw']
                flank_cases[key]=[oracle['serialize'](raw.get(q,'minecraft:air'))
                                  for q in (p,*neighbours(p).values())]
                flank_expected[key]=effective(value)[1]['shape']
    rows = [(*p,value) for p,value in sorted(packed.blocks.items())]
    request = ''.join('\t'.join(map(str,row))+'\n' for row in rows)
    ordinary = oracle['run_java_probe'](request,staging,native['PROBE'],'--pane-updates')
    panes = parse_spatial(ordinary,str)
    lantern_rows = oracle['run_java_probe'](request,staging,native['PROBE'],'--lantern-survival')
    lamps = parse_spatial(lantern_rows,str)
    box_buffer = native['probe'](packed,staging)
    fixture = ''.join('\t'.join((key,*row))+'\n' for key,row in flank_cases.items())
    replies = dict(line.split('\t',1) for line in oracle['run_java_probe'](
        fixture,staging,oracle['PROBE']).splitlines() if '\t' in line)
    assert replies==flank_expected,[(k,replies.get(k),v) for k,v in flank_expected.items() if replies.get(k)!=v][:12]

    report = {}
    for name,mode,row in all_modes:
        by_pos=coordinates[name,mode]
        basis=coordinates[name,BASIS]
        lookup=matrices[name]
        known = {}
        pane_count=lamp_count=0
        for original,basis_position in basis.items():
            p=lookup[mode,'block',original]
            box_list=box_buffer[by_pos[p]]
            expected=geo_boxes(box_buffer[basis_position],mode)
            assert native['covered_by'](box_list,expected) and native['covered_by'](expected,box_list),(name,mode,p)
            known[p]=box_list
            material,props=effective(row['model'].get(p))
            if family(material)=='pane':
                assert panes[by_pos[p]]==tuple(props[side] for side in DIRECTIONS)
                pane_count+=1
            if material.endswith('lantern'):
                assert lamps[by_pos[p]]==('true',)
                lamp_count+=1
        replay=native['NativeBoxes'](known)
        for target,width,path in row['paths']:
            failure=replay.replay(path,width)
            assert failure is None,(name,mode,target,failure)
        assert row['support']==deployments[name][BASIS]['support']
        report.setdefault(name,{})[label(mode)]=dict(
            size=row['model'].size,geometry_sha256=row['geometry_sha256'],cells=len(by_pos),
            support=row['support'],panes=pane_count,lanterns=lamp_count,routes=row['routes'],
            segments=sum(len(path)-1 for _,_,path in row['paths']),
            stairs=sum(value.partition('[')[0].endswith('_stairs') for value in row['model'].blocks.values()))
    return report


def parse_spatial(output, convert):
    values={}
    for line in output.splitlines():
        if '\t' in line:
            x,y,z,*numbers=line.split('\t')
            values[int(x),int(y),int(z)]=tuple(map(convert,numbers))
    return values


def screenshots(workspace,deployments):
    result={}
    for name, batch in deployments.items():
        row=batch['x',1]
        file=workspace/f'{name}.snbt'
        save_snbt(file,row['model'],row['walls'])
        sx,sy,sz=row['model'].size
        camera=dict(id='orientation',role=f'{name} ninety-degree rotation with X mirror',
                    eye=[sx+13,sy+6,sz+17],target=[sx/2,sy/3,sz/2],fov=45)
        path=lighting['capture'](workspace,file,name,[camera])['orientation'][0]
        result[name]=dict(file=path.relative_to(workspace).as_posix(),sha256=lighting['sha'](path))
    return result


def run(args):
    output=args.output.resolve()
    output.mkdir(parents=True)
    bundle=args.server_jar.resolve()
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    reading,reading_record=native['read_model'](args.reading.resolve())
    archive,archive_record=native['read_model'](args.archive.resolve())
    floor=native['read'](args.floor.resolve()/'route-audit.json')['after']
    candidates={'reading':(reading,[(row['name'],PLAYER_WIDTH,row['path']) for row in floor['targets']]),
                'archive':(archive,native['saved_paths'](archive,archive_record))}
    with tempfile.TemporaryDirectory(prefix='orientation-vanilla-',dir=output) as stage:
        stage=Path(stage)
        oracle['unpack_server'](bundle,stage)
        actual,differences=state_matrix([value for model,_ in candidates.values()
                                        for value in model.model.blocks.values()],stage)
        result, matrices={}, {}
        for name,(work,paths) in candidates.items():
            component=extract(work.source,name,[0,0,0],[n-1 for n in work.model.size],anchor=[0,0,0])['component']
            matrices[name]=coordinate_matrix(work,component,paths,stage)
            result[name]={mode:place(work,component,mode,matrices[name],paths,actual) for mode in MODES}
            assert hashlib.sha256(work.source.read_bytes()).hexdigest()==work.source_sha256
        proof=verify_native(result,matrices,stage)
    images=screenshots(output,result)
    lighting['write_json'](output/'trial.json',dict(minecraft='Java Edition 1.20.1',server_bundle_sha1=oracle['BUNDLE_SHA1'],
                      world_loaded=False, model_sha256=dict(reading=reading_record['source_sha256'],
                      archive=archive_record['source_sha256']), native_states=len(actual),
                      native_before_update_differences=differences, orientations=proof, images=images))
    print(output/'trial.json')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('reading','archive','floor','server-jar','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    run(parser.parse_args())
