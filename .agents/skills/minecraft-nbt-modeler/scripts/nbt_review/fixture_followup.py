"""Execute a supplemental camera plan and measure newly seen fixture geometry."""

import json
from itertools import zip_longest
from pathlib import Path
import subprocess
import sys

from nbt_composition.object_scene import atomic
from nbt_composition.working_model import file_hash
from nbt_review.blind_review import _json, _render
from nbt_review.detail_diagnostics import _bytes, compare_detail
from nbt_review.followup_camera import _labeled_samples
from nbt_review.reference_views import _hash


def _encode(data):
    return (json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode('utf8')


def _capture_pair(workspace, destination, plan, inputs):
    settings = next(iter(inputs.values()))['settings']
    common = all(spec['settings']==settings for spec in inputs.values())
    bindings = {}
    renderer = Path(__file__).resolve().parents[1]/'nbt_task.py'
    for index,(name,spec) in enumerate(inputs.items()):
        camera = destination/('cameras.json' if common else f'{name}-cameras.json')
        camera_bytes = _encode([dict(view,**spec['settings']) for view in plan['cameras']])
        if not common or index==0:
            atomic(camera,camera_bytes)
        render_dir = destination/name
        preview = spec['preview_snapshot']
        source_flag,source = ('--snapshot',preview) if preview is not None else ('--source',spec['source'])
        cmd = [sys.executable,'-B',str(renderer),'render',source_flag,str(source),'--cameras',str(camera),
               '--output',str(render_dir),'--width',str(plan['frame_width']),'--height',str(plan['frame_height']),
               '--quality',spec['quality'],
               '--glazing-buffers' if plan['geometry_surface']=='glazing' else '--detail-buffers']
        try:
            result = subprocess.run(cmd,cwd=workspace,capture_output=True,text=True,encoding='utf8',
                                    errors='replace',timeout=90*(len(plan['cameras'])+1))
        except subprocess.TimeoutExpired as error:
            raise ValueError(f'成对补拍超时（{name}）') from error
        if result.returncode:
            diagnostic = (result.stderr or result.stdout).strip()[-1200:]
            raise ValueError(f'成对补拍失败（{name}）：{diagnostic}')
        path = render_dir/'render_manifest.json'
        binding = dict(manifest=path.relative_to(workspace).as_posix(),sha256=file_hash(path))
        recapture = _render(workspace,binding)
        manifest = recapture['report']
        if (recapture['source']!=spec['source']
                or any(manifest[key]!=spec[key] for key in ('source_sha256','geometry_sha256'))
                or (preview is not None and manifest['snapshot_sha256']!=spec['preview_sha256'])):
            raise ValueError('补拍的源或预览几何与原诊断不一致')
        if manifest['cameras_sha256']!=_hash(camera_bytes):
            raise ValueError('补拍相机与计划不一致')
        bindings[name] = binding
    return bindings


def _status(observed,remaining,unknown):
    if remaining:
        return 'partial' if observed else 'unresolved'
    if unknown:
        return 'partial' if observed else 'unverified'
    return 'complete' if observed else 'already_covered'


def recapture_fixtures(work, destination, plan, diagnostic, *, baseline_capture=None):
    """Publish only after the renders and their measured diagnostics are complete."""
    workspace = work.workspace
    destination.mkdir(parents=True)
    direction = diagnostic.provenance['change']
    channels = diagnostic.channels
    default = next(iter(channels))
    mixed = len(channels)>1
    units = 'samples' if mixed else channels[default].units
    missed = {(key,p) for key,points in diagnostic.missed.items() for p in points}

    def samples(points,limit=8):
        sides = [_labeled_samples(channels[key[0]].samples({p for group,p in points if group==key},limit=limit),
                                  key,mixed,direction=='both') for key in diagnostic.missed]
        return [row for pair in zip_longest(*sides) for row in pair if row is not None][:limit]

    region = {key:diagnostic.region[key] for key in ('id','bounds')}
    observed,views = set(),[]
    bindings = {}
    if plan['cameras']:
        if baseline_capture is None:
            bindings = _capture_pair(workspace,destination,plan,diagnostic.inputs)
        for camera,selection in zip(plan['cameras'],plan['selection'],strict=True):
            exact = {channel.sample_field:{} for channel in channels.values()}
            view = camera['id']
            if baseline_capture is None:
                renders = bindings
            else:
                folder = destination/'captures'/view
                folder.mkdir(parents=True)
                renders = _capture_pair(workspace,folder,dict(plan,cameras=[camera]),
                                        dict(diagnostic.inputs,baseline=baseline_capture))
            pair = {key:renders[key] for key in ('reference','candidate')}
            comparison = compare_detail(workspace,dict(**pair,view=view,regions=[region],
                geometry_surface=plan['geometry_surface'],output=str(destination/'diagnostics'/view)),
                **exact)
            measured = set()
            for key,points in diagnostic.missed.items():
                name,side = key
                changed,visible = exact[channels[name].sample_field][region['id']][side]
                if not points<=changed:
                    raise ValueError('补拍差异与原诊断的构造占用不一致')
                measured.update((key,p) for p in points & visible)
            predicted = set()
            for row in selection['estimated_targets']:
                name = row.get('channel',default)
                predicted.add(((name,row.get('change',direction)),channels[name].point(row)))
            counts = {f'new_{units}':len(measured),f'contributed_{units}':len(measured-observed)}
            views.append(dict(view=view, **counts,
                              predicted_but_unseen=samples(predicted-measured,limit=len(predicted)),
                              diagnostic=dict(report=Path(comparison['report']).relative_to(workspace).as_posix(),
                                              sha256=comparison['report_sha256'])))
            if baseline_capture is not None:
                views[-1]['renders'] = renders
            observed.update(measured)
    remaining = missed-observed
    unknown = diagnostic.provenance['unverified_positions']
    counts = {f'new_{units}':len(observed),f'remaining_{units}':len(remaining)}
    measurement = dict(status=_status(observed,remaining,unknown),
                       previously_unseen=len(missed),**counts,unverified_positions=unknown,
                       new_examples=samples(observed),remaining_examples=samples(remaining),views=views)
    if direction=='both':
        by_channel = {name:{} for name in channels}
        for key,points in diagnostic.missed.items():
            name,side = key
            unit = channels[name].units
            by_channel[name][side] = dict(previously_unseen=len(points),
                **{f'new_{unit}':sum(group==key for group,_ in observed),
                   f'remaining_{unit}':sum(group==key for group,_ in remaining)})
        if mixed:
            measurement['by_channel'] = by_channel
        else:
            measurement['by_change'] = by_channel[default]
    work._unchanged()
    for capture in diagnostic.inputs.values():
        _render(workspace,capture['binding'])
    for check in diagnostic.checks:
        _bytes(*check)
    for binding in bindings.values():
        _render(workspace,binding)
    for view in views:
        for binding in view.get('renders',{}).values():
            _render(workspace,binding)
        binding = view['diagnostic']
        _json(workspace/binding['report'],binding['sha256'])
    prior = diagnostic.provenance
    _json(workspace/prior['report'],prior['sha256'])
    report = dict(plan,schema_version=1,measured_by_render=bool(views),approval_created=False,
                  renders=bindings,measurement=measurement)
    path = destination/'followup-report.json'
    raw = _encode(report)
    atomic(path,raw)
    return dict(report,report=path.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
