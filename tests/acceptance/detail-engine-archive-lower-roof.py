"""Refine archive roof and furniture, then validate and compare the saved building."""
import argparse
import hashlib
from itertools import combinations, product
from pathlib import Path
import runpy
import tempfile

roof = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-roof-courses.py')))
native = runpy.run_path(str(Path(__file__).with_name('detail-engine-vanilla-routes.py')))
ceiling, finish, archive = roof['ceiling'], roof['finish'], roof['archive']
Trial, WorkingModel, read, write_json, box = (
    archive[key] for key in ('Trial', 'WorkingModel', 'read', 'write_json', 'box'))

from nbt_building.detail_counters import compile_counter_run
from nbt_building.detail_reading import compile_reading_bay
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.stair_states import neighbours, updated_stair
from nbt_collision import collision_cells, fixture_clearance_boxes
from nbt_composition.working_model import ModelConflict, value_at
from nbt_connections import DIRECTIONS, FULL_FACES, pane_attachment
from nbt_model import state
from nbt_registry import effective, registry


def roof_selection(before, original, profile):
    _, _, footprint = finish['eave_footprint'](finish['ROOF_OUTLINE'], before.model.size)
    surface = roof['top_blocks'](before.model, footprint)
    indices = roof['source_courses'](original.model, footprint)
    options = {}
    for drop in (0, 1, 2):
        rises = profile[-1] - profile[0] - drop
        candidates = [tuple(profile[0]+sum(i >= jump for jump in steps) for i in range(len(profile)))
                      for steps in combinations(range(1, len(profile)), rises)]
        ranked = roof['rank_hip_courses'](before.model, surface, indices, profile, candidates,
                                          **roof['MATERIALS'], max_peak_drop=drop)
        assert ranked and len(ranked) == len(candidates)
        options[drop] = ranked
    return options, roof['roof_risers'](before.model, surface)


def furnishings():
    layouts = {row['id']: row for row in archive['layouts']()}
    counter = layouts['counter']
    counter['recipe']['materials'] = dict(worktop='polished_andesite_slab', base='stripped_oak_wood',
                                          recess='dark_oak_stairs')
    counter['write'] = [[19,1,8],[28,4,14]]
    counter['read'] = [[17,0,6],[30,6,16]]
    reading = layouts['reading']
    reading['recipe'].update(seat_gap=2, materials=dict(tabletop='oak_slab', seat='spruce_stairs'))
    reading['write'] = [[12,1,16],[17,3,23]]
    reading['read'] = [[10,0,15],[18,6,24]]
    for stop in reading['stops']:
        stop['feet'][2] = 19
        stop['clearance_width'] = 1.2
    reading['stops'][1]['box'] = [[15, 2, 17], [15, 2, 17]]

    counter_edits = {tuple(p): v for p, v in compile_counter_run(counter['recipe'])['blocks']}
    # The public stone worktop sits in front of a warmer sorting ledge.
    for z in range(9, 14):
        end = z in (9, 13)
        counter_edits[28,2,z] = 'stripped_spruce_log[axis=y]' if end else 'barrel[facing=west]'
        counter_edits[28,3,z] = 'bookshelf' if end else 'spruce_slab[type=bottom]'
    counter_edits[28,3,11] = 'lectern[facing=west]'
    for x, z in product(range(20, 28), range(9, 14)):
        counter_edits[x,1,z] = 'spruce_planks' if x >= 25 else 'stripped_spruce_log[axis=z]'

    reading_edits = {tuple(p): v for p, v in compile_reading_bay(reading['recipe'])['blocks']}
    backs = [(x,3,17) for x in (14,15,16)]
    for p in backs:
        reading_edits[p] = 'spruce_trapdoor[facing=south,half=bottom,open=true,waterlogged=false]'
    reading_edits[17,2,22] = 'barrel[facing=west]'
    for x, z in product(range(13, 17), range(17, 21)):
        reading_edits[x,1,z] = 'green_terracotta'
    return ((counter, counter_edits), (reading, reading_edits)), backs


def publish(workspace, before, roof_edits, views):
    by_view = {row['id']: row for row in views}
    roof_area = box((6,9,6), (31,13,27))
    roof_read = box((5,8,5), (32,14,28))
    roof_spec = dict(id='courses', write_boxes=[roof_area], read_boxes=[roof_read],
                     components=[dict(id='profile', intent='檐口保持原高，减小累计升高和连续台阶', position=[18,12,17])])
    indoor, backs = furnishings()
    work = [(roof_spec, roof_edits, by_view['valley'], '核对原檐高、低屋脊、屋谷连续性和实际预览。')]
    for item, changes in indoor:
        spec, _ = archive['plan'](item)
        work.append((spec, changes, by_view[item['id']], '核对家具构造、站位、通道和实际预览。'))

    whole = box((0,0,0), tuple(n-1 for n in before.model.size))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create', mode='text_only', task='折岸档案廊低屋面、借还台和窗边阅览席精修')
    trial.call('bind_baseline', run_revision=1, source=str(before.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='archive', purpose='屋顶和室内细化', box=whole)])
    root = trial.claim('root', '档案廊整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='details', write_boxes=[whole], read_boxes=[whole]))
    designer = trial.claim('details', '建模负责人')
    trial.call('heartbeat', ttl_seconds=600, **designer)
    trial.issue(designer, *(spec for spec, _, _, _ in work))
    receipts, reviews = [], {}
    for spec, changes, view, note in work:
        patches = [dict(pos=list(p), before=value_at(before.model, before.walls, p),
                        after=[state(v), p in before.walls and state(v) != 'minecraft:air'])
                   for p, v in sorted(changes.items()) if before.model.get(p) != state(v)]
        receipt, review = ceiling['submit'](workspace, trial, spec, patches, camera_view=view, review_note=note)
        receipts.append(receipt)
        reviews[spec['id']] = dict(review, edits=len(patches))
    candidates = trial.select(*receipts)
    merge = trial.call('plan_merge', **trial.merge_params(root, candidates))
    saved = trial.call('save_draft', **trial.merge_params(root, candidates), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    model = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert merge['model_sha256'] == model.validate()['model_sha256']
    return model, merge['validation'], reviews, backs


def exact_fixtures(stage):
    probe = native['oracle']['run_java_probe']
    registered = registry()['blocks']
    hatches = sorted(name for name in registered if name.endswith('_trapdoor'))
    states = [f'{name}[facing={side},half={half},open={opened},waterlogged=false]'
              for name, side, half, opened in product(hatches, DIRECTIONS, ('top','bottom'), ('false','true'))]
    states += [f'lectern[facing={side}]' for side in DIRECTIONS]
    states += [f'barrel[facing={side},open={opened}]' for side, opened in
               product((*DIRECTIONS, 'up', 'down'), ('false','true'))]
    request = ''.join(f'{x*2}\t0\t0\t{v}\n' for x,v in enumerate(states))
    checked = 0
    for line in probe(request, stage, native['PROBE']).splitlines():
        if '\t' not in line:
            continue
        x, _, _, *raw = line.split('\t')
        index = int(x)//2
        values = tuple(map(float, raw))
        expected = tuple(sorted(values[i:i+6] for i in range(0,len(values),6)))
        value = states[index]
        if value.startswith('barrel['):
            occupied, reason = collision_cells(value)
            assert not reason and len(occupied) == 8 and expected == ((0,0,0,1,1,1),), (value, expected)
        else:
            assert tuple(sorted(fixture_clearance_boxes(value))) == expected, (value, expected)
        checked += 1
    assert checked == len(states)
    return checked


def pane_checks(stage, model):
    from nbt_collision import WOODS

    dry = 'glass_pane[north=false,east=false,south=false,west=false,waterlogged=false]'
    names = set(FULL_FACES) | {'air','cave_air','void_air','water','lava','chain','lantern',
                               'soul_lantern','glass_pane','iron_bars','light_gray_stained_glass_pane'}
    names.update(name for name in registry()['blocks']
                 if name.removeprefix('minecraft:').removeprefix('stripped_').rsplit('_',1)[0] in WOODS
                 and name.endswith(('_log','_wood','_stem','_hyphae')))
    names.update(f'spruce_slab[type={half}]' for half in ('bottom','top','double'))
    names.update(f'spruce_stairs[facing={side},half={half},shape={kind}]'
                 for side, half, kind in product(DIRECTIONS,('top','bottom'),
                       ('straight','inner_left','inner_right','outer_left','outer_right')))
    expected, rows = {}, []
    for i, (name, side) in enumerate(product(sorted(names), DIRECTIONS)):
        p = (4*(i%32), 3, 4*(i//32))
        q = tuple(a+b for a,b in zip(p,DIRECTIONS[side]))
        rows.extend(((p,dry),(q,name)))
        expected[p] = side, name, pane_attachment(state(name), side)
    raw = ''.join(f'{p[0]}\t{p[1]}\t{p[2]}\t{v}\n' for p,v in rows)
    answers = native['oracle']['run_java_probe'](raw, stage, native['PROBE'], '--pane-updates')
    checked = 0
    for line in answers.splitlines():
        if '\t' not in line:
            continue
        x,y,z,*flags = line.split('\t')
        p = (int(x),int(y),int(z))
        if p in expected:
            side, name, revised = expected[p]
            assert revised is not None and (dict(zip(DIRECTIONS, flags))[side] == 'true') == revised, (name, side, flags)
            checked += 1
    assert checked == len(expected)

    seam = (19,4,19)
    insert = dict(tool='structure', arguments=dict(name='窗侧石砖试件', size=[1,1,1], anchor=[0,0,0],
                    operations=[dict(kind='box', label='石砖', classification='body',
                                     lo=[0,0,0], hi=[0,0,0], state='stone_bricks')]))
    fingerprint = model.model.fingerprint()
    try:
        model.install('seam_probe', insert, seam)
    except ModelConflict as error:
        assert error.code == 'PANE_UPDATE_DRIFT'
        finding, = error.conflicts
        assert finding['position'] == [18,4,19] and finding['direction'] == 'east'
    else:
        raise AssertionError('Unexpectedly allowed an off-plane pane arm')
    assert model.model.fingerprint() == fingerprint

    center = (18,4,19)
    local = {center: model.model.get(center)}
    for delta in DIRECTIONS.values():
        p = tuple(a+b for a,b in zip(center,delta))
        local[p] = model.model.get(p)
    updated_local = local | {seam: 'minecraft:stone_bricks'}
    request = ''.join(f'{x+offset}\t{y}\t{z}\t{value}\n'
                      for offset, fixture in ((0,local), (20,updated_local))
                      for (x,y,z), value in fixture.items())
    response = native['oracle']['run_java_probe'](request, stage, native['PROBE'], '--pane-updates')
    for offset, east in ((0,'false'),(20,'true')):
        coordinates = f'{center[0]+offset}\t{center[1]}\t{center[2]}\t'
        row, = (line for line in response.splitlines() if line.startswith(coordinates))
        assert dict(zip(DIRECTIONS, row.split('\t')[3:]))['east'] == east
    return dict(native_side_cases=checked, actual_window_east=[False,True], rejected_insert=finding)


def check_game(bundle, workspace, after, operating, backs, lining):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest() == oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='archive-game-', dir=workspace) as temporary:
        stage = Path(temporary)
        oracle['unpack_server'](bundle, stage)
        fixture_count = exact_fixtures(stage)
        panes = pane_checks(stage, after)
        boxes = native['probe'](after.model, stage)
        stops = native['saved_paths'](after, dict(operating_stops=operating))
        space = native['NativeBoxes'](boxes)
        for name, width, path in stops:
            assert space.replay(path,width) is None, (name, space.replay(path,width))
        for x,y,z in backs:
            # The trapdoor's bottom face sits directly on the tall half of the seat.
            backing, = boxes[x,y,z]
            assert backing[1] == 0 and any(
                seat[4] == 1 and native['overlap_volume'](
                    (backing[0],0,backing[2],backing[3],1,backing[5]),
                    (seat[0],0,seat[2],seat[3],1,seat[5])) > 0
                for seat in boxes[x,y-1,z])
        for x,y,z in lining:
            assert boxes[x,y,z] == ((0, .5, 0, 1, 1, 1),)
            underside = [b for b in boxes[x,y+1,z] if b[1] == 0]
            assert native['covered_by'](((0,0,0,1,.5,1),), underside), (x,y,z)
        stairs = {}
        for p, v in after.model.blocks.items():
            if effective(v)[0].endswith('_stairs'):
                saved = effective(v)[1]['shape']
                assert effective(updated_stair(after.model.get,p))[1]['shape'] == saved
                stairs[p] = saved
        query = ''.join('\t'.join((str(i), oracle['serialize'](after.model.get(p)),
                     *(oracle['serialize'](after.model.get(q)) for q in neighbours(p).values())))+'\n'
                     for i,p in enumerate(stairs))
        raw = oracle['run_java_probe'](query, stage, oracle['PROBE'])
        expected = dict(line.split('\t',1) for line in raw.splitlines() if '\t' in line)
        assert expected == {str(i): shape for i,shape in enumerate(stairs.values())}
    return dict(fixture_variants=fixture_count, panes=panes, backed_seats=len(backs), stairs=len(stairs),
                lining_contacts=len(lining), routes=len(stops), segments=sum(len(path)-1 for _,_,path in stops))


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    course_record = read(args.courses/'trial.json')
    original, _ = native['read_model'](args.original.resolve())
    source_record, before = archive['clone'](args.source.resolve(), workspace)
    options, baseline = roof_selection(before, original, tuple(course_record['selected']))
    preferred = options[args.peak_drop][0]
    assert preferred['risers']['long_edges'] < baseline['long_edges']
    assert preferred['risers']['block_boundary_edges'] < baseline['block_boundary_edges']

    views = read(args.cameras)
    # Keep the newly shallow roof from exposing its masonry to the timber interior.
    # One dropped half-layer covers the former visible wood where the ceiling bay is free.
    lining = {(x,9,z): 'minecraft:spruce_slab[type=top,waterlogged=false]'
              for x,z in preferred['surface']
              if before.model.get((x,10,z)) == 'minecraft:spruce_planks'
              and before.model.get((x,9,z)) == 'minecraft:air'}
    assert lining
    after, merged, reviews, backs = publish(workspace, before, preferred['edits'] | lining, views)
    saved_risers = roof['roof_risers'](after.model, preferred['surface'])
    assert saved_risers == preferred['risers']
    roof_contact = finish['roof_face_support'](after.model, preferred['surface'])
    frozen_checks = read(args.runtime/'trial.json')['interiors']['checks']
    checks = [row for row in frozen_checks if row['package_id'] not in ('counter','reading')]
    checks += merged['detail_checks']
    operating = verify_detail_access(after.model, after.context['start'], checks)
    assert len(operating['stops']) == 8
    support = after.support_audit()
    assert support['counts']['attached'] and not (
        support['counts']['disconnected'] or support['counts']['unverified']), support['counts']
    write_json(workspace/'support-audit.json', support)
    game = check_game(args.server_jar.resolve(), workspace, after, operating, backs, lining)
    report = roof['convolution'](workspace,before,after)
    images = finish['compare'](workspace,before,after,views)
    write_json(workspace/'trial.json', dict(source=after.source.relative_to(workspace).as_posix(),
            source_sha256=after.source_sha256, previous_sha256=source_record['source_sha256'],
            previous_risers=baseline, selected=dict(profile=preferred['profile'], peak_drop=args.peak_drop,
                                                     risers=saved_risers, support=roof_contact),
            candidates={drop:[dict(profile=row['profile'], risers=row['risers'], edits=len(row['edits']))
                              for row in group] for drop,group in options.items()},
            operating_stops=operating, support_counts=support['counts'],
            vanilla=game, supervision=reviews, convolution=report, views=images))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for path in ('source','original','courses','runtime','cameras','server-jar','output'):
        parser.add_argument('--'+path, type=Path, required=True)
    parser.add_argument('--peak-drop', type=int, choices=(1,2), default=2)
    run(parser.parse_args())
