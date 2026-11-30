"""Refine the archived L-shaped hall and render fixed-camera comparisons."""
import argparse
from collections import Counter
from itertools import product
from pathlib import Path
import runpy

from PIL import Image, ImageDraw, ImageFont

ARCHIVE = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-transfer.py')))
read, sha, write_json = (ARCHIVE[key] for key in ('read', 'sha', 'write_json'))
WorkingModel, render = (ARCHIVE[key] for key in ('WorkingModel', 'render'))
NAME = ARCHIVE['NAME']

from nbt_building.detail_counters import compile_counter_run
from nbt_building.detail_eaves import eave_footprint
from nbt_building.detail_reading import compile_reading_bay
from nbt_building.detail_requirements import enforce_detail_checks, verify_detail_access
from nbt_building.pendants import pendant_lights_plan
from nbt_building.roofs import hip_slab_bevels
from nbt_building.stair_states import updated_stair
from nbt_collision import _Space, check_routes, collision_cells
from nbt_model import state
from nbt_registry import effective


VIEWS = [dict(view, target=[18, 4, 15], fov=46) if view['id'] == 'overview' else view
         for view in ARCHIVE['VIEWS'] if view['id'] in ('overview', 'overview_entry')]
VIEWS.extend([
    dict(id='interior', role='全栋剖视与室内分区', eye=[54, 41, -23], target=[18, 2, 15], fov=33,
         cuts=[dict(axis='y', position=7, removed_side='above')]),
    dict(id='counter', role='从主廊看借还台与后柜', eye=[18.5, 3.62, 7.5], target=[24, 4.2, 11.5], fov=74),
    dict(id='reading', role='从通道看窗边阅览', eye=[10.5, 3.62, 18.5], target=[15.6, 4.2, 19.3], fov=67),
])
CAP = 'dark_prismarine_slab[type=bottom,waterlogged=false]'
ROOF_OUTLINE = [[6, 6], [31, 6], [31, 17], [19, 17], [19, 27], [6, 27]]


def vertical_seams(model, surface):
    """Measure height discontinuities at shared voxel edges, binned by size."""
    tops = {}
    for (x, z), y in surface.items():
        cells, reason = collision_cells(model.get((x, y, z)))
        assert not reason
        for sx, sy, sz in cells:
            key = 2*x+sx, 2*z+sz
            tops[key] = max(tops.get(key, 0), 2*y+sy+1)
    seams = Counter()
    for (x, z), level in tops.items():
        for dx, dz, edge in ((1, 0, x % 2), (0, 1, z % 2)):
            adjacent = tops.get((x+dx, z+dz), level)
            if edge:
                seams[abs(level-adjacent)] += 1
    return dict(half_block=seams[1], full_block=seams[2], larger=sum(v for k, v in seams.items() if k > 2))


def patch(work, edits):
    return work.patch([dict(pos=list(p), before=[work.model.get(p), p in work.walls],
                            after=[state(value), p in work.walls])
                       for p, value in sorted(edits.items()) if work.model.get(p) != state(value)])


def roof_face_support(model, surface):
    cells, bearings = set(), set()
    for (x, z), peak in surface.items():
        for y in range(9, peak+1):
            occupied, reason = collision_cells(model.get((x, y, z)))
            assert not reason
            if y == 9:
                bearings.update((2*x+sx, 20, 2*z+sz) for sx, sy, sz in occupied if sy == 1)
            else:
                cells.update((2*x+sx, 2*y+sy, 2*z+sz) for sx, sy, sz in occupied)
    contacts = cells & bearings
    pending, remaining = list(contacts), cells-contacts
    while pending:
        x, y, z = pending.pop()
        for p in ((x-1,y,z), (x+1,y,z), (x,y-1,z), (x,y+1,z), (x,y,z-1), (x,y,z+1)):
            if p in remaining:
                remaining.remove(p)
                pending.append(p)
    assert contacts and not remaining, f'Roof contains {len(remaining)} unsupported half-cells'
    return dict(half_cells=len(cells), bearing_faces=len(contacts), unsupported_half_cells=len(remaining))


def finish_roof(work):
    _, _, footprint = eave_footprint(ROOF_OUTLINE, work.model.size)
    surface = {(x, z): max(y for y in range(10, work.model.size[1]) if work.model.get((x, y, z)) != 'minecraft:air')
               for x, z in footprint}
    before = vertical_seams(work.model, surface)
    courses = (1, 1, 2, 3, 4, 5, 6, 6)
    edits = {}
    for (x, z), y in surface.items():
        cells, _ = collision_cells(work.model.get((x, y, z)))
        level = 2*(y-10)+max(cell[1] for cell in cells)+1
        top = courses[level-1]
        new_y = 10+(top-1)//2
        edits.update({(x, remove, z): 'air' for remove in range(new_y+1, y+1)})
        edits[x, new_y, z] = CAP if top % 2 else 'dark_prismarine'
        surface[x, z] = new_y
    adjusted = patch(work, edits)
    edits = hip_slab_bevels(work.model, surface, CAP, 'dark_prismarine_stairs')
    shape_counts = Counter(effective(value)[1]['shape'].split('_')[0] for value in edits.values())
    assert {'straight', 'inner', 'outer'} <= shape_counts.keys()
    modified = patch(work, edits)
    assert all(updated_stair(work.model.get, pos) == value for pos, value in edits.items())
    after = vertical_seams(work.model, surface)
    assert after['half_block'] < before['half_block'] and not after['full_block'] and not after['larger'], (before, after)
    return dict(profile_patches=adjusted['changed_blocks'], bevel_patches=modified['changed_blocks'],
                courses_half_blocks=courses, ridge_drop=1, stair_shapes=shape_counts,
                seams_before=before, seams_after=after, support=roof_face_support(work.model, surface))


def floor_field(edits, x_bounds, z_bounds, centre, border, accent):
    for x, z in product(range(x_bounds[0], x_bounds[1]+1), range(z_bounds[0], z_bounds[1]+1)):
        if x in x_bounds or z in z_bounds:
            value = accent if x in x_bounds and z in z_bounds else border
        else:
            value = centre
        edits[x, 1, z] = value


def finish_interiors(work, baseline):
    layouts = {item['id']: item for item in ARCHIVE['layouts']()}
    counter = layouts['counter']
    counter['recipe']['materials'] = dict(worktop='smooth_sandstone_slab', base='stripped_spruce_wood',
                                           recess='dark_oak_stairs')
    reading = layouts['reading']
    old_bay = compile_reading_bay(reading['recipe'])
    reading['recipe'].update(seat_gap=2, materials=dict(tabletop='birch_slab', seat='dark_oak_stairs'))
    for key in ('write', 'host'):
        reading[key][0][2] = 17
    reading['read'][0][0] = 10
    for stop in reading['stops']:
        stop['feet'][2] = 19
        stop['clearance_width'] = 1.2
    reading['stops'][1]['box'] = [[15, 2, 17], [15, 2, 17]]
    desk = compile_reading_bay(reading['recipe'])
    writes = {tuple(pos): 'air' for pos, _ in old_bay['blocks']}
    for effect in (compile_counter_run(counter['recipe']), desk):
        writes.update((tuple(pos), value) for pos, value in effect['blocks'])

    floor_field(writes, (19, 28), (8, 14), 'stripped_spruce_log[axis=z]',
                'polished_andesite', 'chiseled_stone_bricks')
    floor_field(writes, (12, 17), (16, 21), 'cyan_terracotta', 'light_gray_terracotta', 'polished_andesite')

    # Staff casework faces the counter, with two taller shelves and a low central ledge.
    for z in range(9, 14):
        writes[28, 2, z] = 'chiseled_bookshelf[facing=west]'
        if z in (9, 13):
            writes[28, 3, z] = 'bookshelf'
            writes[28, 4, z] = 'dark_oak_slab[type=bottom]'
        else:
            writes[28, 3, z] = 'smooth_sandstone_slab[type=bottom]'

    # Carry the reading table palette into a low storage run under the courtyard window.
    for z in range(21, 24):
        writes[17, 2, z] = 'chiseled_bookshelf[facing=west]' if z != 22 else 'stripped_dark_oak_log[axis=y]'
        writes[17, 3, z] = 'birch_slab[type=bottom]'
    changed = patch(work, writes)

    fixtures = [dict(mount=mount, drop=drop) for mount, drop in
                (([24, 10, 10], 4), ([27, 10, 12], 4), ([14, 10, 20], 3), ([16, 10, 20], 3))]
    pendant_edits, lights = pendant_lights_plan(work.model, dict(kind='pendant_lights', fixtures=fixtures,
                 lo=[0,0,0], hi=[axis-1 for axis in work.model.size], min_clearance=2.5))
    patch(work, dict(pendant_edits))

    proof = []
    for item in layouts.values():
        spec, _ = ARCHIVE['plan'](item)
        proof.extend(enforce_detail_checks(spec, baseline.model, work.model))
    access = verify_detail_access(work.model, work.context['start'], proof)
    assert len(access['stops']) == 8 and sum(row.get('clearance_width') == 1.2 for row in access['stops']) == 2
    old_reading = ARCHIVE['layouts']()[2]['stops']
    narrow = check_routes(baseline.model, baseline.context['start'],
                         {item['id']:item['feet'] for item in old_reading}, clearance_width=1.2)
    assert not narrow['passed'] and narrow['route_geometry_supported'] and not narrow['search_limit_reached']
    return dict(geometry_changes=changed['changed_blocks'], fixtures=lights['fixtures'], checks=proof, access=access,
                original_reading_width_passed=narrow['passed'])


def finish_window_corner(work):
    # The two original courtyard window surrounds meet at this support.
    p = (20, 2, 18)
    before, after = work.model.get(p), updated_stair(work.model.get, p)
    assert effective(after)[1]['shape'] == 'inner_right'
    assert set(collision_cells(before)[0]) <= set(collision_cells(after)[0])
    patch(work, {p: after})
    assert all(updated_stair(work.model.get, p) == value
               for p, value in work.model.blocks.items() if '_stairs' in value)
    return dict(position=p, before=before, after=after)


def compare(workspace, baseline, refined, views):
    cameras = workspace/'cameras.json'
    write_json(cameras, views)
    camera_spots = [view for view in views if view['id'] in ('counter', 'reading')]
    for work in (baseline, refined):
        space = _Space(work.model)
        assert all(space.standing((v['eye'][0], v['eye'][1]-1.62, v['eye'][2])) for v in camera_spots)
    manifests = []
    for stage, work in (('before', baseline), ('after', refined)):
        folder = workspace/stage
        render(workspace, work.source, folder, cameras)
        manifest = read(folder/'render_manifest.json')
        assert manifest['status'] == 'complete' and manifest['source_sha256'] == sha(work.source)
        manifests.append((folder, manifest))
    first, second = (manifest for _, manifest in manifests)
    assert all(first[key] == second[key] for key in ('width', 'height', 'quality', 'pixel_ratio', 'cameras_sha256'))
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 29)
    width, height = first['width'], first['height']
    comparisons = {}
    for view in views:
        key = view['id']
        sheet = Image.new('RGB', (2*width+8, height+51), '#edf1f3')
        draw = ImageDraw.Draw(sheet)
        sources = []
        for index, (folder, manifest) in enumerate(manifests):
            row = next(row for row in manifest['images'] if row['image'] == key+'.png')
            assert sha(folder/row['metadata']) == row['metadata_sha256']
            assert sha(folder/row['image']) == row['sha256']
            metadata = read(folder/row['metadata'])
            sources.append(dict(image=row['sha256'], camera=metadata['camera'], cuts=metadata['cuts']))
            x = index*(width+8)
            draw.text((x+21, 6), ('改前', '改后')[index]+'  '+view['role'], font=font, fill='#253038')
            with Image.open(folder/row['image']) as image:
                sheet.paste(image, (x, 51))
        assert sources[0]['camera'] == sources[1]['camera'] and sources[0]['cuts'] == sources[1]['cuts']
        path = workspace/f'compare-{key}.png'
        sheet.save(path)
        comparisons[key] = dict(sources=sources, image_sha256=sha(path))
    return comparisons


def run(source, workspace, roof_only):
    workspace.mkdir(parents=True)
    old = read(source/'trial.json')
    baseline = WorkingModel.open(source, source/old['source'], source_sha256=old['source_sha256'])
    copy = WorkingModel(workspace, baseline.model.size, baseline.context)
    copy.model.blocks = dict(baseline.model.blocks)
    copy.walls = set(baseline.walls)
    copy.open_declared()
    assert copy.validate()['model_sha256'] == baseline.validate()['model_sha256']
    roof = finish_roof(copy)
    result = dict(before=baseline.source_sha256, roof=roof)
    if not roof_only:
        result['window_corner'] = finish_window_corner(copy)
        result['interiors'] = finish_interiors(copy, baseline)
        assert all(updated_stair(copy.model.get, p) == value
                   for p, value in copy.model.blocks.items() if '_stairs' in value)
    views = VIEWS[:2] if roof_only else VIEWS
    saved = copy.save_draft(name_zh=NAME)
    refined = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    validation = refined.validate()
    assert validation['whole_model']['routes']['passed']
    assert validation['model_sha256'] == copy.validate()['model_sha256']
    result.update(source=saved['source'], source_sha256=saved['source_sha256'],
                  views=compare(workspace, baseline, refined, views), runtime_verified=False)
    write_json(workspace/'trial.json', result)
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--roof-only', action='store_true')
    args = parser.parse_args()
    run(args.source.resolve(), args.output.resolve(), args.roof_only)
