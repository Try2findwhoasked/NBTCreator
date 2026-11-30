"""Verify a text-generated facade against independently authored voxel variants."""
import argparse
from pathlib import Path
import shutil
import sys

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from detail_fixture import EAVE, SIZE, VIEW, WINDOW, render_source, sha, write_json
from nbt_assembly import Volume
from nbt_review.detail_diagnostics import compare_detail
from nbt_snbt import save_snbt


def facade(kind):
    volume = Volume(SIZE)
    for x in range(2, 16):
        for y in range(12):
            if not (7 <= x <= 10 and 4 <= y <= 7):
                material = 'chiseled_stone_bricks' if kind == 'texture' and (x + y) % 3 == 0 else 'stone_bricks'
                volume.put((x, y, 3), material)
    offset = int(kind == 'shifted')
    for x in range(6 + offset, 12 + offset):
        volume.put((x, 3, 2), 'oak_slab[type=top,waterlogged=false]')
        for y in range(4, 9):
            if y == 8 or x in (6 + offset, 11 + offset):
                volume.put((x, y, 2), 'stripped_oak_log[axis=x]')
    for x in range(1, 17):
        if kind == 'missing' and 7 <= x <= 10:
            continue
        volume.put((x, 12, 2), 'spruce_slab[type=bottom,waterlogged=false]')
        volume.put((x, 12, 0), 'spruce_slab[type=top,waterlogged=false]')
        volume.put((x, 13, 1), 'spruce_slab[type=bottom,waterlogged=false]')
    return volume


def reference(file):
    with Image.open(file) as image:
        if image.size != (1354, 1161):
            raise ValueError('此验收样本采用独立生成后量取的 1354 × 1161 像素锚点')
    return dict(kind='concept', image=dict(file=file.name, sha256=sha(file)),
                anchors=[
                    dict(world=[16, 12, 3], pixel=[80, 191], use='fit'),
                    dict(world=[2, 12, 3], pixel=[1274, 191], use='fit'),
                    dict(world=[16, 0, 3], pixel=[79, 1086], use='fit'),
                    dict(world=[2, 0, 3], pixel=[1274, 1086], use='check'),
                ],
                foreground=[[43, 75], [1310, 75], [1310, 111], [1274, 190], [1274, 1086],
                            [79, 1086], [79, 190], [43, 111]],
                parts=dict(window=dict(complete=False, edges=[
                    [[457, 402], [894, 402], [894, 826], [457, 826], [457, 402]]]),
                    eave=dict(complete=False, edges=[
                        [[350, y], [1004, y]] for y in (76, 114, 153, 189)])))


def run(source, output):
    output.mkdir(parents=True)
    picture = output / 'concept.png'
    shutil.copyfile(source, picture)
    spec = reference(picture)
    write_json(output / 'reference-annotations.json', spec)
    cameras = {}
    for name in ('day', 'night'):
        cameras[name] = output / f'{name}.json'
        write_json(cameras[name], [dict(VIEW, lighting=name)])
    statuses = {}
    for case in ('matched', 'shifted', 'missing', 'night', 'texture'):
        source_name = 'matched' if case == 'night' else case
        master = output / f'{source_name}.snbt'
        if not master.exists():
            save_snbt(master, facade(case), set())
        manifest = render_source(output, master, cameras['night' if case == 'night' else 'day'], output / 'renders' / case)
        request = dict(reference=spec, candidate=manifest, view='front', regions=[WINDOW, EAVE],
                       output=f'nbt_models/_workspaces/reference-reviews/concept-{case}')
        write_json(output / f'{case}-request.json', request)
        result = compare_detail(output, request)
        statuses[case] = {row['id']: row for row in result['regions']}
    write_json(output / 'results.json', statuses)

    paired = {'matched', 'appearance_only'}
    if not all(row['status'] in paired for case in ('matched', 'night', 'texture') for row in statuses[case].values()):
        raise AssertionError('相同几何的正常、夜间和纹理候选应保留结构匹配')
    if statuses['shifted']['window']['status'] != 'shifted' or statuses['shifted']['eave']['status'] not in paired:
        raise AssertionError('错位样本应定位窗套，檐口应保持匹配')
    shift = statuses['shifted']['window']['shift']['world_blocks']
    if abs(shift[0] - 1) > .5 or abs(shift[1]) > .5:
        raise AssertionError('窗套估计偏移应落在已声明配准容差内')
    if statuses['missing']['eave']['status'] != 'missing' or statuses['missing']['window']['status'] not in paired:
        raise AssertionError('缺失样本应定位檐口，窗套应保持匹配')
    return statuses


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    for case, parts in run(args.image.resolve(), args.output.resolve()).items():
        print(case, {id: row['status'] for id, row in parts.items()})
