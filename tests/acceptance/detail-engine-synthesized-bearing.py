"""Fit two dry support profiles in a saved model without a reference draft."""
import argparse
from copy import copy
from pathlib import Path
import runpy

from PIL import Image, ImageDraw, ImageFont


history = runpy.run_path(str(Path(__file__).with_name('detail-engine-reference-bearing.py')))
WorkingModel, read, sha, write_json, request = (history[key] for key in (
    'WorkingModel','read','sha','write_json','request'))
render = history['scan']['render']
from nbt_composition.working_model import model_hash, value_at
from nbt_snbt import save_snbt


VIEW = dict(id='canopy',role='北窗雨眉下方',eye=[21.75,5.3,-3.0],target=[24.5,7,4.5],fov=61)
LABELS = dict(slab='两处半砖补接',stepped='两处朝墙阶托')


def comparisons(workspace, baseline, chosen):
    camera = workspace/'camera.json'
    write_json(camera,[VIEW])
    renders = [('gap','缺失背衬的保存稿',baseline.source)]
    for key,candidate in chosen.items():
        model = copy(baseline)
        assert model.patch(candidate['patches'])['model_sha256']==candidate['model_sha256']
        source = workspace/f'{key}-candidate.snbt'
        save_snbt(source,model.model,model.walls)
        renders.append((key,LABELS[key],source))
    picture, views = None, {}
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',27)
    for idx,(key,label,source) in enumerate(renders):
        target = workspace/key
        render(workspace,source,target,camera)
        photo = target/'canopy.png'
        meta = read(photo.with_suffix('.json'))
        assert meta['source_sha256']==sha(source) and meta['image_sha256']==sha(photo)
        if picture is None:
            width,height = meta['width'],meta['height']
            binding = meta['camera']
            picture = Image.new('RGB',(3*width+12,height+52),'#edf1f3')
            draw = ImageDraw.Draw(picture)
        assert (meta['width'],meta['height'],meta['camera'])==(width,height,binding)
        x = idx*(width+6)
        draw.text((x+20,8),label,font=font,fill='#253039')
        with Image.open(photo) as frame:
            picture.paste(frame,(x,52))
        views[key] = dict(image_sha256=sha(photo),source_sha256=sha(source))
    compare = workspace/'compare-supports.png'
    picture.save(compare)
    return dict(views=views,camera=binding,image_sha256=sha(compare))


def run(scan_workspace, workspace, choice):
    workspace.mkdir(parents=True)
    evidence = read(scan_workspace/'trial.json')
    source_sha256 = evidence['scans']['controlled']['source_sha256']
    broken = WorkingModel.open(scan_workspace,scan_workspace/evidence['controlled_source'],source_sha256=source_sha256)
    copy_model = WorkingModel(workspace,broken.model.size,broken.context)
    copy_model.model.blocks,copy_model.walls = dict(broken.model.blocks),set(broken.walls)
    copy_model.open_declared()
    saved_base = copy_model.save_draft(name_zh='折岸档案廊')
    baseline = WorkingModel.open(workspace,saved_base['source'],source_sha256=saved_base['source_sha256'])
    assert model_hash(baseline.model,baseline.walls)==model_hash(broken.model,broken.walls)
    base = dict(source=str(baseline.source),source_sha256=baseline.source_sha256)
    audit = dict(method='support_audit',synthesize=dict(slab='dark_oak_slab',stair='dark_oak_stairs',max_gap=2))
    report, = request(workspace,workspace/'diagnose.json',dict(base,actions=[audit]))['actions']
    assert 'repair' not in report
    assert report['counts']['disconnected']==7
    assert report['synthesis']['status']=='candidates_ready'
    candidates = {}
    for entry in report['synthesis']['profiles']:
        assert [len(row['patches']) for row in entry['candidates']]==[1,2,3]
        assert [row['contact_distribution']['farthest_face_steps'] for row in entry['candidates']]==[3,2,1]
        selected = entry['candidates'][1]
        assert selected['validation']['reattached_fine_blocks']==7 and selected['validation']['whole_routes_passed']
        assert [row['pos'] for row in selected['patches']]==[[22,7,5],[26,7,5]]
        expected_faces = 2 if entry['profile']=='slab' else 4
        assert all(site['member_half_faces']==2 and site['wall_half_faces']==expected_faces
                   for site in selected['contacts'])
        candidates[entry['profile']] = selected
    images = comparisons(workspace,baseline,candidates)
    chosen = candidates[choice]
    published = request(workspace,workspace/'adopt.json',dict(base,actions=[
        dict(method='patch',changes=chosen['patches']),dict(method='support_audit')],validate=True,save_draft={}))
    assert published['actions'][-1]['counts']==dict(attached=715,disconnected=0,unverified=0)
    assert published['validation']['model_sha256']==chosen['model_sha256']
    saved = published['saved']
    assert not saved['approval_created'] and sha(baseline.source)==baseline.source_sha256
    finished = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert model_hash(finished.model,finished.walls)==chosen['model_sha256']
    placements = {tuple(row['pos']) for row in chosen['patches']}
    assert all(value_at(finished.model,finished.walls,p)==value_at(baseline.model,baseline.walls,p)
               for p in (baseline.model.blocks.keys()|finished.model.blocks.keys())-placements)
    write_json(workspace/'trial.json',dict(source=finished.source.relative_to(workspace).as_posix(),
               source_sha256=finished.source_sha256,original_damage_sha256=source_sha256,choice=choice,
               selected=chosen['candidate_sha256'],synthesis=report['synthesis'],scan=published['actions'][-1],
               image=images))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scan',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--choose',choices=tuple(LABELS),default='stepped')
    args = parser.parse_args()
    run(args.scan.resolve(),args.output.resolve(),args.choose)
