"""Audit saved houses through the public model action and mark a controlled fault."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess

from PIL import Image, ImageDraw, ImageFont


archive = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-transfer.py')))
WorkingModel, read, render, sha, write_json = (archive[key] for key in (
    'WorkingModel','read','render','sha','write_json'))
from nbt_composition.working_model import value_at
from nbt_review.detail_diagnostics import _projected_region
from detail_fixture import render_source


ROOT = Path(__file__).resolve().parents[2]
CUTS = ((22,7,5),(26,7,5))
CANOPY = [[x,7,4] for x in range(21,28)]
VIEW = dict(id='canopy',role='折岸档案廊北窗雨眉',eye=[24.5,5.4,-9],target=[24.5,7,5],
            projection='orthographic',ortho_height=8)


def audit(workspace, source, source_sha256, request_path):
    write_json(request_path,dict(source=str(source),source_sha256=source_sha256,
                                 actions=[dict(method='support_audit')]))
    process = subprocess.run(['node',str(ROOT/'scripts/cli.mjs'),'--workspace',str(workspace),
                              'model','--request',str(request_path)],cwd=ROOT,encoding='utf8',
                              capture_output=True,timeout=45)
    if process.returncode:
        raise RuntimeError(process.stdout+process.stderr)
    result = json.loads(process.stdout)
    assert result['ok'] and sha(source)==source_sha256
    proof, = result['result']['actions']
    assert proof['source_sha256']==source_sha256
    return proof


def load(workspace):
    record = read(workspace/'trial.json')
    source = workspace/record['source']
    return WorkingModel.open(workspace,source,source_sha256=record['source_sha256'])


def visual(output, original, fault_source, finding):
    camera = output/'camera.json'
    write_json(camera,[VIEW])
    baseline = output/'original-source.snbt'
    baseline.write_bytes(original.source.read_bytes())
    assert sha(baseline)==original.source_sha256
    sheet, camera_used = None, None
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',27)
    for index,(key,label,source) in enumerate((
        ('original','保存版  雨眉接面连续',baseline),
        ('cut','受控断开  定位七块悬空半砖',fault_source),
    )):
        folder = output/key
        render(output,source,folder,camera)
        photo = folder/'canopy.png'
        meta = read(photo.with_suffix('.json'))
        assert sha(photo)==meta['image_sha256'] and sha(source)==meta['source_sha256']
        if sheet is None:
            width,height = meta['width'],meta['height']
            camera_used = meta['camera']
            sheet = Image.new('RGB',(2*width+8,height+52),'#edf1f3')
            draw = ImageDraw.Draw(sheet)
        assert (meta['width'],meta['height'],meta['camera'])==(width,height,camera_used)
        x = index*(width+8)
        draw.text((x+16,8),label,font=font,fill='#233039')
        with Image.open(photo) as image:
            sheet.paste(image,(x,52))
        if key=='cut':
            low_res = output/'cut-projection'
            render_source(output,source,camera,low_res,size=(width//4,height//4))
            projection = read(low_res/'canopy.json')
            assert projection['camera']==camera_used and projection['source_sha256']==meta['source_sha256']
            left,top,right,bottom = (value*4 for value in _projected_region(finding['bounds'],projection)['crop'])
            draw.rectangle((x+left,52+top,x+right,52+bottom),outline='#ffba60',width=5)
    path = output/'compare-location.png'
    sheet.save(path)
    return dict(camera=camera_used,image_sha256=sha(path))


def run(reading, archive_workspace, output):
    output.mkdir(parents=True)
    hall, court = load(reading), load(archive_workspace)
    reports = {key:audit(work.workspace,work.source,work.source_sha256,output/f'{key}-request.json')
               for key,work in (('reading',hall),('archive',court))}
    for key,total in (('reading',1399),('archive',713)):
        row = reports[key]
        assert row['status']=='passed' and row['counts']==dict(attached=total,disconnected=0,unverified=0)

    broken = WorkingModel(output,court.model.size,court.context)
    broken.model.blocks,broken.walls = dict(court.model.blocks),set(court.walls)
    broken.open_declared()
    edits = [dict(pos=list(p),before=value_at(broken.model,broken.walls,p),after=['minecraft:air',False]) for p in CUTS]
    assert all(row['before'][0]!='minecraft:air' for row in edits)
    broken.patch(edits)
    saved = broken.save_draft(name_zh='北窗悬空扫描试件')
    source = Path(saved['source'])
    reports['controlled'] = audit(output,source,saved['source_sha256'],output/'controlled-request.json')
    failure = reports['controlled']
    assert failure['status']=='review_required' and failure['counts']==dict(attached=706,disconnected=7,unverified=0)
    finding, = failure['findings']
    assert [row['pos'] for row in finding['positions']]==CANOPY and finding['component_blocks']==7
    result = dict(scans=reports,controlled_source=source.relative_to(output).as_posix(),removed_backing=edits,
                  view=visual(output,court,source,finding))
    write_json(output/'trial.json',result)
    print(output/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reading',type=Path,required=True)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    run(args.reading.resolve(),args.archive.resolve(),args.output.resolve())
