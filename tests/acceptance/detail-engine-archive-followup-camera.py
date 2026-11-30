"""Verify automatically selected viewpoints on the latest complete archive."""
import argparse
import hashlib
from pathlib import Path
import json
import runpy
import subprocess
import sys
import tempfile

import numpy as np

entry = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-entry-inlay.py')))
archive, native, write_json = (entry[k] for k in ('archive','native','write_json'))
read, sha = (archive[k] for k in ('read','sha'))

from detail_fixture import ENGINE, render_source
from nbt_collision import check_routes
from nbt_review.detail_diagnostics import _camera_axes, _capture, _scale
from nbt_review.half_shape_visibility import _visible_cells


def entrance_targets(record):
    ox,oz = record['pattern']['origin']
    seen = {tuple(p) for p in record['native']['sight']['threshold']['cells']}
    return [dict(position=[ox+x,1,oz+z]) for z,row in enumerate(record['pattern']['rows']) for x,symbol in enumerate(row)
            if symbol!='.' and (ox+x,1,oz+z) not in seen]


def window_targets(audit):
    row = audit['views']['seat']['measure']['shape_visibility']['added']
    missing = row['unseen_examples']
    assert len(missing)==row['total']-row['visible']
    return missing


def trace_plan(workspace, work, key, bounds, targets, anchors):
    req = workspace/(key+'-request.json')
    write_json(req,dict(source=str(work.source),source_sha256=work.source_sha256,bounds=bounds,
                        targets=targets,anchors=anchors,max_views=2))
    run = subprocess.run([sys.executable,'-B',str(ENGINE/'nbt_reference_views.py'),
                          '--workspace',str(workspace),'followup-cameras','--request',str(req)],
                         cwd=workspace,capture_output=True,text=True,encoding='utf8',timeout=40)
    if run.returncode:
        raise RuntimeError(run.stdout+run.stderr)
    result = json.loads(run.stdout)
    assert result['source_sha256']==work.source_sha256 and result['estimated_visible']==len(targets)
    assert len(result['cameras'])==1 and not result['measured_by_render']
    output = workspace/(key+'-camera-plan.json')
    write_json(output,result)
    return result,req,output


def expected_measurement(frame,view,targets):
    owners = {tuple(row) for row in np.unique(frame.blocks[frame.visible],axis=0).tolist()}
    half_positions = {tuple(row['position']) for row in targets if 'half' in row}
    half = set()
    if half_positions:
        half = _visible_cells(frame, np.ones_like(frame.visible), [0,0,view['width'],view['height']],
                              half_positions,view,_camera_axes(view['camera']),_scale(view))
    return [row for row in targets if (tuple(row['position']) in owners if 'half' not in row else
                                     (tuple(row['position']),tuple(row['half'])) in half)]


def record_case(workspace,work,key,targets,plan,request,plan_file):
    cam = workspace/(key+'-cameras.json')
    write_json(cam,plan['cameras'])
    folder=workspace/(key+'-render')
    capture = render_source(workspace,work.source,cam,folder,size=(plan['frame_width'],plan['frame_height']))
    view=plan['cameras'][0]['id']
    frame,meta,_ = _capture(workspace,capture,view)
    matched = expected_measurement(frame,meta,targets)
    assert matched==targets,(key,targets,matched)
    return dict(request=request.name,request_sha256=sha(request),plan=plan_file.name,plan_sha256=sha(plan_file),
                captures=capture,data=plan,measured_targets=matched,
                photo=dict(path=str(folder/(view+'.png')),sha256=sha(folder/(view+'.png'))))


def check_native(bundle,workspace,work,routes):
    oracle = native['oracle']
    assert hashlib.sha1(bundle.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    with tempfile.TemporaryDirectory(prefix='camera-paths-',dir=workspace) as temp:
        stage=Path(temp)
        oracle['unpack_server'](bundle,stage)
        collision=native['NativeBoxes'](native['probe'](work.model,stage))
        assert all(collision.replay(row['path'],.6) is None for row in routes)


def run(args):
    workspace=args.output.resolve()
    workspace.mkdir(parents=True)
    record,work=archive['clone'](args.source.resolve(),workspace)
    readings=[
        ('entry',[[12,1,8],[18,1,13]],entrance_targets(record),
         [[15.5,2,4.5],[15.5,2,8.5],[13.5,2,10.5],[17.5,2,10.5]]),
        ('east',[[30,2,8],[32,5,15]],window_targets(read(args.sight_audit.resolve())),
         [[33.5,2,7.5],[33.5,2,12.5],[33.5,2,14.5]]),
    ]
    results={}
    for key,bounds,targets,anchors in readings:
        assert len(targets)==2
        plan,request,filename=trace_plan(workspace,work,key,bounds,targets,anchors)
        results[key]=record_case(workspace,work,key,targets,plan,request,filename)
    stops={key:result['data']['selection'][0]['feet'] for key,result in results.items()}
    routes=check_routes(work.model,work.context['start'],stops)
    assert routes['passed']
    check_native(args.server_jar.resolve(),workspace,work,routes['targets'])
    write_json(workspace/'trial.json',dict(source=str(work.source),source_sha256=work.source_sha256,
                                       scopes=results,native_routes=len(routes['targets'])))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source','sight-audit','output','server-jar'):
        parser.add_argument('--'+name,type=Path,required=True)
    run(parser.parse_args())
