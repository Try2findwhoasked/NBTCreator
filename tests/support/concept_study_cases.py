"""Frozen source measurements and voxel tasks for the generated-facade holdout."""
from pathlib import Path
import shutil

from detail_fixture import sha, write_json
from nbt_assembly import Volume
from nbt_snbt import save_snbt


CASES = {
    'sandstone': dict(
        size=(20, 15, 8), frame=(6, 13, 0, 7), roof=(5, 14), gap=(8, 11),
        wall=(2, 18, 12, 'sandstone'), frame_state='red_terracotta',
        roof_layers=((8, 2, 'sandstone_slab[type=bottom,waterlogged=false]'),
                     (8, 0, 'red_sandstone_slab[type=top,waterlogged=false]'),
                     (9, 1, 'sandstone_slab[type=bottom,waterlogged=false]')),
        closed_frame=False, direction=1,
        pixels=(64, 90, 1326, 1053), foreground=[[64, 90], [1326, 90], [1326, 1053], [64, 1053]],
        frame_edges=[[[348, 1028], [348, 379], [1040, 379], [1040, 1028]]],
        roof_edges=[[[495, y], [895, y]] for y in (295, 317, 345)],
    ),
    'industrial': dict(
        size=(22, 15, 8), frame=(6, 15, 3, 6), roof=(1, 20), gap=(9, 12),
        wall=(2, 20, 9, 'polished_blackstone_bricks'), frame_state='cyan_terracotta',
        roof_layers=((9, 2, 'oxidized_cut_copper'), (10, 1, 'stone'), (11, 0, 'smooth_stone')),
        closed_frame=True, direction=-1,
        pixels=(69, 282, 1467, 946), foreground=[[18, 91], [1518, 91], [1518, 153], [1467, 282],
            [1467, 946], [69, 946], [69, 282], [18, 153]],
        frame_edges=[[[408, 471], [1126, 471], [1126, 706], [408, 706], [408, 471]]],
        roof_edges=[[[440, y], [1096, y]] for y in (92, 154, 216, 272)],
    ),
}


def geometry(case, *, shift, missing):
    volume = Volume(case['size'])
    lo, hi, height, material = case['wall']
    left, right, bottom, top = case['frame']
    for x in range(lo, hi):
        for y in range(height):
            opening_bottom = bottom + int(case['closed_frame'])
            if not (left + 1 <= x < right and opening_bottom <= y < top):
                volume.put((x, y, 3), material)
    for x in range(left, right + 1):
        for y in range(bottom, top + 1):
            if y == top or (case['closed_frame'] and y == bottom) or x in (left, right):
                state = ('cut_copper_slab[type=bottom,waterlogged=false]'
                         if case['closed_frame'] and y == top else case['frame_state'])
                volume.put((x + shift, y, 2), state)
    for x in range(case['roof'][0], case['roof'][1] + 1):
        if not missing or not case['gap'][0] <= x <= case['gap'][1]:
            for y, z, state in case['roof_layers']:
                volume.put((x, y, z), state)
    return volume


def prepare(case_id, source, output):
    case = CASES[case_id]
    output.mkdir(parents=True)
    image = output / 'concept.png'
    shutil.copyfile(source, image)
    size = case['size']
    view = dict(id='front', role='立面', eye=[size[0] / 2, 7.5, -35],
                target=[size[0] / 2, 7.5, 3], up=[0, 1, 0], projection='orthographic', ortho_height=18)
    image_size = (384, 288)
    camera = output / 'camera.json'
    write_json(camera, [view])
    known = geometry(case, shift=0, missing=False)
    draft = geometry(case, shift=case['direction'], missing=True)
    lo, hi, wall_top, _ = case['wall']
    source = output / 'nbt_models/standalone/case/v01/master/model.snbt'
    source.parent.mkdir(parents=True)
    # A traversable rear arcade is preserved for every repair policy.
    floor = [(x, 0, z) for x in range(lo, hi) for z in range(4, 8)]
    for volume in (known, draft):
        for coord in floor:
            volume.put(coord, 'stone')
    save_snbt(source, draft, set())
    save_snbt(output / 'answer.snbt', known, set())
    coords = source.parents[1] / 'coordinates.json'
    route = dict(mode='standalone', openings=[], openings_policy='optional', require_enclosure=False, require_routes=True,
                 start=[lo + .5, 1, 6.5], targets={'far_end': [hi - .5, 1, 6.5]},
                 protected_boxes=[dict(lo=[lo, 0, 4], hi=[hi - 1, 0, 7])])
    write_json(coords, route)
    ux0, vy0, ux1, vy1 = case['pixels']
    reference = dict(
        kind='concept', image=dict(file=image.name, sha256=sha(image)),
        anchors=[dict(world=[x, y, 3], pixel=[u, v], use='check' if i == 3 else 'fit')
                 for i, (x, y, u, v) in enumerate(((hi, wall_top, ux0, vy0), (lo, wall_top, ux1, vy0),
                                                  (hi, 0, ux0, vy1), (lo, 0, ux1, vy1)))],
        foreground=case['foreground'],
        parts=dict(frame=dict(complete=False, edges=case['frame_edges']), roof=dict(complete=False, edges=case['roof_edges'])))
    frame_left, frame_right, bottom, top = case['frame']
    top_roof = max(y for y, _, _ in case['roof_layers'])
    bottom_roof = min(y for y, _, _ in case['roof_layers'])
    regions = [
        dict(id='frame', crop=[0, max(0, 264 - 16 * (top + 2)), 384, min(288, 264 - 16 * (bottom - 1))],
             bounds=[[frame_left - 1, bottom, 2], [frame_right + 1, top, 2]]),
        dict(id='roof', crop=[0, max(0, 264 - 16 * (top_roof + 2)), 384, min(288, 264 - 16 * (bottom_roof - 1))],
             bounds=[[case['roof'][0], bottom_roof, 0], [case['roof'][1], top_roof, 2]]),
    ]
    evidence = dict(source=source.relative_to(output).as_posix(), source_sha256=sha(source),
                    reference=reference, answer_sha256=sha(output / 'answer.snbt'), regions=regions,
                    camera=camera.name, camera_sha256=sha(camera), image_size=list(image_size))
    write_json(output / 'frozen-inputs.json', evidence)
    return case, source, camera, reference, regions, image_size, evidence
