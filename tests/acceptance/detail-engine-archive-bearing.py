"""Verify the bearing of a real seven-slab window hood across work packages."""
import argparse
from copy import copy
from pathlib import Path
import runpy

from PIL import Image, ImageDraw, ImageFont


archive = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-transfer.py')))
Trial, WorkingModel, box, read, sha, write_json = (
    archive[key] for key in ('Trial','WorkingModel','box','read','sha','write_json'))
from nbt_composition.working_model import value_at
from detail_fixture import render_source
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_snbt import save_snbt


BACKING = dict(west=range(21,24), east=range(24,28))
KEEP = {21,24,27}
TRIM = [[x,7,4] for x in range(21,28)]
VIEW = dict(id='canopy', role='北窗上方遮雨半砖和背衬', eye=[24.5,5.7,0.7], target=[24.5,7.15,5], fov=62)
ORTHO = dict(id='canopy', role='北窗雨眉修复候选', eye=[24.5,3.64,-11], target=[24.5,7,5],
             projection='orthographic', ortho_height=8)


def activate(workspace, working):
    region_box = box((20,5,3),(28,8,7))
    trial = Trial(workspace)
    trial.parent_hash = working.source_sha256
    trial.call('create',mode='text_only',task='复验折岸档案廊北窗雨眉连续承托')
    trial.call('bind_baseline',run_revision=1,source=str(working.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='north_window',purpose='北窗雨眉接墙',box=region_box)])
    root = trial.claim('root','整栋负责人')
    trial.issue(root,dict(id='canopy',write_boxes=[region_box],read_boxes=[region_box]))
    parent = trial.claim('canopy','窗带负责人')
    packages = {}
    for key,xs in BACKING.items():
        lo,hi = [xs.start,7,5],[xs.stop-1,7,5]
        package_box = box(lo,hi)
        packages[key] = dict(id=key,write_boxes=[package_box],read_boxes=[package_box],
                             components=[dict(id=key+'_edge',intent='调整北窗雨眉背衬',position=lo)])
    trial.issue(parent,*packages.values())
    return trial,root,parent,packages


def options(working):
    patches = {}
    for key,xs in BACKING.items():
        positions = [(x,7,5) for x in xs]
        patches[key] = [dict(pos=list(p),before=value_at(working.model,working.walls,p),after=['minecraft:air',False])
                        for p in positions]
        assert all(row['before'][0]!='minecraft:air' for row in patches[key])
    return patches


def comparisons(workspace, sources):
    camera = workspace/'cameras.json'
    write_json(camera,[VIEW])
    board, actual = None, None
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',27)
    for index,(key,label,source) in enumerate(sources):
        folder = workspace/key
        archive['render'](workspace,source,folder,camera)
        meta = read(folder/'canopy.json')
        image = folder/'canopy.png'
        assert meta['source_sha256']==sha(source) and meta['image_sha256']==sha(image)
        if board is None:
            width,height = meta['width'],meta['height']
            actual = meta['camera']
            board = Image.new('RGB',(3*width+12,height+52),'#edf1f3')
            draw = ImageDraw.Draw(board)
        assert (meta['width'],meta['height'],meta['camera'])==(width,height,actual)
        x = index*(width+6)
        draw.text((x+20,8),label,fill='#27333b',font=font)
        with Image.open(image) as photograph:
            board.paste(photograph,(x,52))
    path = workspace/'compare-bearing.png'
    board.save(path)
    return dict(view=actual,comparison_sha256=sha(path))


def review_repairs(workspace, working, patches, repair):
    plans = repair['candidates']
    assert repair['status'] == 'candidates_ready' and len(plans) == 3
    assert [len(row['restores']) for row in plans] == [1,2,3]
    assert [row['contact_distribution']['farthest_face_steps'] for row in plans] == [3,2,1]
    camera = workspace/'repair-camera.json'
    write_json(camera,[ORTHO])
    score_size = (224,168)
    reference = render_source(workspace,working.source,camera,workspace/'repair-baseline',size=score_size)
    rows, sources = [], []
    for index, plan in enumerate(plans,1):
        key = f'repair-{index}'
        keep = {tuple(row['position']) for row in plan['restores']}
        trial = copy(working)
        delta = trial.patch(row for group in patches.values() for row in group if tuple(row['pos']) not in keep)
        assert delta['model_sha256'] == plan['model_sha256']
        source = workspace/'repair-previews'/key/'model.snbt'
        source.parent.mkdir(parents=True)
        save_snbt(source,trial.model,trial.walls)
        output = workspace/key
        render = render_source(workspace,source,camera,output,size=score_size)
        rows.append(dict(id=key,candidate_sha256=plan['candidate_sha256'],shape_sha256=trial.model.fingerprint(),
                         validation=plan['validation'],source_sha256=sha(source),render=render,
                         output=archive['FACADE']['STUDY']['review_path']('canopy',key)))
        preview = workspace/f'{key}-preview'
        archive['render'](workspace,source,preview,camera)
        image = preview/'canopy.png'
        meta = read(preview/'canopy.json')
        assert meta['image_sha256'] == sha(image) and meta['source_sha256'] == sha(source)
        sources.append((image,meta))
    review = review_detail_candidates(workspace,dict(reference=reference,candidates=rows,view='canopy',
                       regions=[dict(id='rain_hood',bounds=[[21,6,4],[27,8,6]])]))
    write_json(workspace/'repair-visual-review.json',review)
    assert review['comparison_scope']['status'] == 'comparable'
    differences = {}
    for row in review['candidates']:
        score, = row['detail_level']
        differences[row['candidate_sha256']] = max(abs(band['delta']) for band in score['bands'])
    chosen = min(plans,key=lambda row: (differences[row['candidate_sha256']],
                                         row['contact_distribution']['farthest_face_steps']))
    width,height = sources[0][1]['width'],sources[0][1]['height']
    board = Image.new('RGB',(3*width+12,height+53),'#edf1f3')
    draw = ImageDraw.Draw(board)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',25)
    for index,((photo,meta),plan) in enumerate(zip(sources,plans,strict=True)):
        assert (meta['width'],meta['height'],meta['camera']) == (width,height,sources[0][1]['camera'])
        x = index*(width+6)
        maximum = plan['contact_distribution']['farthest_face_steps']
        choice = '  试验稿' if plan == chosen else ''
        draw.text((x+20,9),f'恢复 {index+1} 处背衬  最远 {maximum} 步到接点{choice}',fill='#27333b',font=font)
        with Image.open(photo) as image:
            board.paste(image,(x,53))
    path = workspace/'compare-repairs.png'
    board.save(path)
    return (dict(comparison_sha256=sha(path),review='repair-visual-review.json',
                 selection_basis='closest_worst_convolution_band_to_original',
                 worst_band_deltas=differences), chosen)


def run(source, workspace, compare_repairs=False):
    workspace.mkdir(parents=True)
    old, working = archive['clone'](source,workspace)
    trial,root,parent,packages = activate(workspace,working)
    patches = options(working)
    first = [trial.submit(trial.claim(key),packages[key],patches[key]) for key in packages]
    failure = trial.call('plan_merge',error='DETAIL_UNANCHORED',**trial.merge_params(root,trial.select(*first)))
    finding, = failure['details']['findings']
    assert finding['fine_positions']==TRIM and finding['component_blocks']==7
    assert {tuple(p['position']) for p in finding['detached_faces']} == {
        tuple(row['pos']) for group in patches.values() for row in group}

    review, chosen = None, None
    keep = {(x,7,5) for x in KEEP}
    if compare_repairs:
        alternatives = failure['details']['repair']
        review, chosen = review_repairs(workspace,working,patches,alternatives)
        keep = {tuple(row['position']) for row in chosen['restores']}

    next_round = dict(parent,parent_id=parent['package_id'])
    del next_round['package_id']
    candidates = []
    for key in packages:
        trial.call('reissue',**next_round,run_revision=trial.call('inspect')['revision'],target_id=key,
                   target_revision=1,package=packages[key])
        edited = [row for row in patches[key] if tuple(row['pos']) not in keep]
        candidates.append(trial.submit(trial.claim(key,revision=2),packages[key],edited))
    selected = trial.select(*candidates)
    merge = trial.call('plan_merge',**trial.merge_params(root,selected))
    if chosen:
        assert merge['model_sha256'] == chosen['model_sha256']
    saved = trial.call('save_draft',**trial.merge_params(root,selected),merge_sha256=merge['merge_sha256'],
                       technical_trial='pending_visual_review')
    finish = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert finish.validate()['whole_model']['routes']['passed']
    assert all(finish.model.get(tuple(p))==working.model.get(tuple(p)) for p in TRIM)
    proof = merge['validation']['detail_bearing']
    assert proof['checked_existing_fine_at_edits']>=4

    invalid = WorkingModel(workspace,working.model.size,working.context)
    invalid.model.blocks = dict(working.model.blocks)
    invalid.walls = set(working.walls)
    invalid.open_declared()
    invalid.patch([row for group in patches.values() for row in group])
    rejected = invalid.save_draft(name_zh='北窗雨眉断开演示')
    views = comparisons(workspace,[('baseline','原窗带',working.source),
                         ('detached','合模拦下  七块半砖悬空',Path(rejected['source'])),
                         ('anchored',f'调整后  保留 {len(keep)} 处承托',finish.source)])
    write_json(workspace/'trial.json',dict(previous_source_sha256=old['source_sha256'],
               source_sha256=saved['source_sha256'],source=saved['source'],
               kept_bearings=sorted(keep),failure=failure,proof=proof,views=views,
               repair_review=review,chosen_repair=chosen['candidate_sha256'] if chosen else None))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--compare-repairs',action='store_true')
    args=parser.parse_args()
    run(args.source.resolve(),args.output.resolve(),args.compare_repairs)
