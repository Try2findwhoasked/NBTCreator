"""Measure local light spill in texture renders of the saved reading hall."""
import argparse
from pathlib import Path
import runpy

import numpy as np
from PIL import Image, ImageDraw, ImageFont


archive = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-transfer.py')))
read,render,sha,write_json = (archive[key] for key in ('read','render','sha','write_json'))


LEVELS = (1,.75,.5,.35,.25,0)
REGIONS = {'reading':[335,435,785,654], 'counter':[470,431,948,640]}
MAX_CLIP = .005
MIN_LUMA_RATIO = .75


def capture(workspace, source, folder, views):
    camera = workspace/f'{folder}-views.json'
    write_json(camera,views)
    output = workspace/folder
    render(workspace,source,output,camera)
    manifest = read(output/'render_manifest.json')
    assert manifest['status']=='complete' and manifest['source_sha256']==sha(source)
    records = {}
    for view in views:
        key = view['id']
        photo = output/f'{key}.png'
        meta = read(photo.with_suffix('.json'))
        assert meta['image_sha256']==sha(photo) and meta['source_sha256']==sha(source)
        assert meta.get('lighting_options')==view.get('lighting_options')
        records[key]=(photo,meta)
    return records


def flagged(photo,crop):
    with Image.open(photo) as image:
        pixels = np.asarray(image.convert('RGB').crop(tuple(crop)))
    clipped = (pixels[:,:,0]>=254)&(pixels[:,:,1]>=254)
    luma = pixels @ np.array([.2126,.7152,.0722])
    return dict(clipped_fraction=round(float(clipped.mean()),6),mean_luma=round(float(luma.mean()),3))


def pair(workspace, file, rows):
    a,b = (record[1] for _,record in rows)
    assert all(a[key]==b[key] for key in ('camera','width','height','cuts','quality','lighting'))
    width,height = a['width'],a['height']
    sheet = Image.new('RGB',(2*width+8,height+52),'#edf1f3')
    text = ImageDraw.Draw(sheet)
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',26)
    for index,(label,(photo,_)) in enumerate(rows):
        x = index*(width+8)
        text.text((x+19,8),label,font=font,fill='#25303b')
        with Image.open(photo) as source:
            sheet.paste(source,(x,52))
    target = workspace/file
    sheet.save(target)
    return sha(target)


def imported(source_workspace, destination):
    record = read(source_workspace/'trial.json')
    source = source_workspace/record['source']
    destination.write_bytes(source.read_bytes())
    assert sha(destination)==record['source_sha256']
    return source,record['source_sha256']


def run(before_workspace, after_workspace, workspace):
    workspace.mkdir(parents=True)
    before,after = workspace/'before.snbt',workspace/'after.snbt'
    origins = [imported(before_workspace,before),imported(after_workspace,after)]
    cameras = {view['id']:view for view in read(after_workspace/'cameras.json')}
    views = []
    for key in REGIONS:
        view = cameras[key]
        views.append(dict(view,id=key+'_default'))
        views.extend(dict(view,id=f'{key}_level{i}',lighting_options=dict(emissive_scale=scale))
                     for i,scale in enumerate(LEVELS))
        views.append(dict(view,id=key+'_restored'))
    rendered = capture(workspace,after,'metering',views)
    metrics, archived_defaults = {}, {}
    for key,crop in REGIONS.items():
        default = rendered[key+'_default']
        assert default[1]['image_sha256']==rendered[key+'_level0'][1]['image_sha256']
        assert default[1]['image_sha256']==rendered[key+'_restored'][1]['image_sha256']
        archived = after_workspace/'after'/f'{key}.png'
        assert sha(archived)==default[1]['image_sha256']
        archived_defaults[key] = sha(archived)
        rows = [flagged(rendered[f'{key}_level{i}'][0],crop) for i in range(len(LEVELS))]
        assert rows[0]['clipped_fraction']>rows[-1]['clipped_fraction']
        metrics[key] = dict(crop=crop,levels=rows)
    candidates = [i for i in range(1,len(LEVELS)) if all(
        row['levels'][i]['clipped_fraction']<=MAX_CLIP and
        row['levels'][i]['mean_luma']>=MIN_LUMA_RATIO*row['levels'][0]['mean_luma'] for row in metrics.values())]
    assert candidates, metrics
    selected = candidates[0]
    scale = LEVELS[selected]
    results = {}
    for key in REGIONS:
        old = rendered[key+'_default']
        new = rendered[f'{key}_level{selected}']
        results[key] = pair(workspace,f'compare-{key}-lighting.png',[
            ('同一模型  默认灯具溢光',old),(f'同一模型  灯具溢光 {scale:g}',new)])
    floor_views = (*REGIONS,'entrance','whole_floor')
    matched = [dict(cameras[key],lighting_options=dict(emissive_scale=scale)) for key in floor_views]
    aligned_before = capture(workspace,before,'matched-before',matched)
    aligned_after = capture(workspace,after,'matched-after',matched)
    for key in floor_views:
        assert aligned_before[key][1]['lighting_options']==aligned_after[key][1]['lighting_options']
        results[key+'_floor'] = pair(workspace,f'compare-{key}-floor.png',[
            ('同光照  铺地前',aligned_before[key]),('同光照  铺地后',aligned_after[key])])
    assert all(sha(path)==expected for path,expected in origins)
    report = dict(scales=LEVELS,selected_scale=scale,measurements=metrics,
                  clipped_fraction_limit=MAX_CLIP,minimum_reference_luma_ratio=MIN_LUMA_RATIO,
                  photos=results,archived_default_image_sha256=archived_defaults,
                  model_source_sha256=dict(before=sha(before),after=sha(after)))
    write_json(workspace/'trial.json',report)
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before',type=Path,required=True)
    parser.add_argument('--after',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    run(args.before.resolve(),args.after.resolve(),args.output.resolve())
