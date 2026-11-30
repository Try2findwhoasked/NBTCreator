"""Compare and save an equal-height hip roof profile through authoring supervision."""

import argparse
from itertools import combinations
from pathlib import Path
import runpy

ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
finish, archive = ceiling['finish'], ceiling['archive']
Trial, WorkingModel, box, read, sha, write_json = (
    archive[key] for key in ('Trial', 'WorkingModel', 'box', 'read', 'sha', 'write_json'))

from detail_fixture import render_source
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.roof_courses import rank_hip_courses, roof_risers
from nbt_collision import collision_cells
from nbt_composition.working_model import value_at
from nbt_review.detail_diagnostics import compare_detail


BASE_Y = 10
MATERIALS = dict(base_y=BASE_Y, cube='dark_prismarine', slab=finish['CAP'],
                 stairs='dark_prismarine_stairs', lining='spruce_planks')
VIEWS = [
    *finish['VIEWS'][:2],
    dict(id='valley', role='两翼屋谷与连续瓦阶', eye=[31, 23, 31], target=[17.6, 11.1, 17], fov=44),
]


def top_blocks(model, footprint):
    return {(x, z): max(y for y in range(BASE_Y, model.size[1])
                        if model.get((x, y, z)) != 'minecraft:air') for x, z in footprint}


def source_courses(model, footprint):
    courses = {}
    for (x, z), y in top_blocks(model, footprint).items():
        cells, reason = collision_cells(model.get((x, y, z)))
        assert not reason
        courses[x, z] = 2*(y-BASE_Y) + max(sy for _, sy, _ in cells)
    return courses


def submit(workspace, before, changes, *, review_note=None):
    roof = box((6, BASE_Y, 6), (31, 13, 27))
    read_scope = box((5, BASE_Y-1, 5), (32, 14, 28))
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create', mode='text_only', task='调整折岸档案廊两翼屋面的瓦阶排布')
    trial.call('bind_baseline', run_revision=1, source=str(before.source), source_sha256=trial.parent_hash,
               spaces=[dict(id='roof', purpose='两翼屋面及屋谷', box=read_scope)])
    root = trial.claim('root', '档案廊整体负责人')
    trial.call('heartbeat', ttl_seconds=600, **root)
    trial.issue(root, dict(id='roof', write_boxes=[roof], read_boxes=[read_scope]))
    designer = trial.claim('roof', '屋面负责人')
    trial.call('heartbeat', ttl_seconds=600, **designer)
    leaf = dict(id='courses', write_boxes=[roof], read_boxes=[read_scope],
                components=[dict(id='hip_courses', intent='保持檐脊高程并缩短长瓦阶', position=[18, 12, 17])])
    trial.issue(designer, leaf)
    edits = [dict(pos=list(pos), before=value_at(before.model, before.walls, pos),
                  after=[value, pos in before.walls and value != 'minecraft:air'])
             for pos, value in sorted(changes.items())]
    review_options = dict(review_note=review_note) if review_note else {}
    candidate, review = ceiling['submit'](workspace, trial, leaf, edits, camera_view=VIEWS[-1], **review_options)
    candidates = trial.select(candidate)
    merge = trial.call('plan_merge', **trial.merge_params(root, candidates))
    saved = trial.call('save_draft', **trial.merge_params(root, candidates), merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    after = WorkingModel.open(workspace, saved['source'], source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256'] == merge['model_sha256']
    return saved, after, review


def convolution(workspace, before, after):
    camera = workspace/'roof-orthographic.json'
    write_json(camera, [dict(id='roof', role='从正上方复核屋面深度', eye=[18, 40, 16], target=[18, 10, 16],
                           up=[0, 0, -1], projection='orthographic', ortho_height=29)])
    captures = [render_source(workspace, work.source, camera, workspace/f'roof-depth-{label}', size=(512,384))
                for label, work in (('before', before), ('after', after))]
    result = compare_detail(workspace, dict(reference=captures[0], candidate=captures[1], view='roof',
                          output='nbt_models/_workspaces/reference-reviews/roof-courses',
                          regions=[dict(id='hip', bounds=[[6, 10, 6], [31, 13, 27]])]))
    return dict(report=result['report'], report_sha256=result['report_sha256'], regions=result['regions'])


def run(source_path, original_path, runtime_path, workspace):
    workspace.mkdir(parents=True)
    original_record = read(original_path/'trial.json')
    original = WorkingModel.open(original_path, original_path/original_record['source'],
                                 source_sha256=original_record['source_sha256'])
    source_record, before = archive['clone'](source_path, workspace)
    _, _, footprint = finish['eave_footprint'](finish['ROOF_OUTLINE'], before.model.size)
    surface = top_blocks(before.model, footprint)
    levels = source_courses(original.model, footprint)
    runtime = read(runtime_path)
    reference = tuple(runtime['roof']['courses_half_blocks'])
    last = len(reference)-1
    rise = reference[-1]-reference[0]
    profiles = [tuple(reference[0]+sum(i >= jump for jump in rises) for i in range(last+1))
                for rises in combinations(range(1, last+1), rise)]
    options = rank_hip_courses(before.model, surface, levels, reference, profiles, **MATERIALS)
    assert len(options) == len(profiles) == 21
    assert not next(row for row in options if row['profile'] == reference)['edits']
    current = roof_risers(before.model, surface)
    chosen = options[0]
    assert all(chosen['risers'][key] < current[key] for key in ('longest', 'long_edges', 'block_boundary_edges'))
    saved, after, review = submit(workspace, before, chosen['edits'])
    assert all(before.model.get(p) == after.model.get(p) for p in
               (before.model.blocks.keys() | after.model.blocks.keys()) - chosen['edits'].keys())
    result = roof_risers(after.model, chosen['surface'])
    assert result == chosen['risers'] and result['max_height'] == 1
    support = finish['roof_face_support'](after.model, chosen['surface'])
    access = verify_detail_access(after.model, after.context['start'], runtime['interiors']['checks'])
    assert len(access['stops']) == 8
    views = finish['compare'](workspace, before, after, VIEWS)
    depth = convolution(workspace, before, after)
    write_json(workspace/'trial.json', dict(source=saved['source'], source_sha256=saved['source_sha256'],
               previous_sha256=source_record['source_sha256'], original_sha256=original_record['source_sha256'],
               before_risers=current, after_risers=result, selected=chosen['profile'],
               candidates=[dict(profile=row['profile'], risers=row['risers'], edits=len(row['edits']),
                                relative_course_offset=row['relative_course_offset']) for row in options],
               roof_support=support, operating_stops=access, technical_review=review, views=views, depth=depth))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    opt = parser.parse_args()
    run(opt.source.resolve(), opt.original.resolve(), opt.runtime.resolve(), opt.output.resolve())
