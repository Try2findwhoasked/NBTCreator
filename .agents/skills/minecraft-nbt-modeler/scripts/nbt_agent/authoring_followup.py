"""Capture missing visual evidence and attach it to the same verified checkpoint."""
import json
from itertools import product
from math import floor
from uuid import uuid4

from nbt_agent import protocol
from nbt_agent.authoring_tasks import owned
from nbt_collision import PLAYER_HEIGHT, RADIUS
from nbt_composition.object_scene import atomic, inside
from nbt_project.authoring_runs import check_references, identifier, open_baseline
from nbt_project.prompts import index_lock
from nbt_review.alignment_followup import alignment_followup
from nbt_review.authoring_supervision import (
    _checkpoint, _diagnostic_bindings, _direct_target, bind_evidence, check_evidence, read_diagnostics,
)
from nbt_review.blind_review import _render
from nbt_review.followup_camera import CHANGES, DIAGNOSTIC_CHANNELS, _feet, plan_camera_request, requested_channels, requested_sides
from nbt_review.local_alignment import movement_key
from nbt_review.relief_followup import relief_followup, validate_fine_band


ACTION = 'supervision_alignment_followup'
SHAPE_ACTION = 'supervision_shape_followup'
RELIEF_ACTION = 'supervision_relief_followup'


def _current(workspace,file,request,session,action):
    if not file.is_file():
        protocol.error('RUN_NOT_FOUND','请先创建制作运行')
    run = json.loads(file.read_bytes())
    if session is not None:
        from nbt_agent.authoring_views import scoped_request
        _,request = scoped_request(workspace,run,action,request,session)
    replayed = protocol.replay(workspace,run,action,request)
    if replayed is not None:
        return None,replayed
    if len(run.get('operation_receipts',{}))>=20000:
        protocol.error('RECEIPT_LIMIT','制作运行的操作回执已达上限')
    package = owned(run,request)
    if package['depth']!=3 or package['status']!='in_progress':
        protocol.error('SUPERVISION_ACCESS_DENIED','补拍仅适用于已领取的第三级工作包')
    check_references(workspace,run)
    open_baseline(workspace,run)
    team = package.get('supervision')
    if not team or team['fence']!=package['lease']['fence']:
        protocol.error('SUPERVISION_ACCESS_DENIED','当前三级租约没有包内会话')
    checkpoint = _checkpoint(team,request)
    evidence = checkpoint.get('evidence')
    if not evidence or evidence['sha256']!=request['evidence_sha256']:
        protocol.error('EVIDENCE_INVALID','补拍须使用当前检查点已绑定的证据')
    return (run,request,package,team,checkpoint,evidence),None


def _primary(workspace,request,evidence):
    view,region_id = identifier(request['view']),identifier(request['region'])
    limit = request.get('max_views',2 if request.get('change')=='both' else 1)
    if type(limit) is not int or not 1<=limit<=4:
        raise ValueError('补拍额度须为一至四个机位')
    bindings = _diagnostic_bindings(evidence)
    reports = list(read_diagnostics(workspace,evidence))
    chosen = next(((entry,report,target) for entry,(_,report,target,supplemental) in zip(bindings,reports,strict=True)
                   if report['view']==view and supplemental is None and _direct_target(target)),None)
    if chosen is None:
        protocol.error('EVIDENCE_INVALID','补拍需要当前主机位已绑定的独立目标 SNBT')
    slots = min(limit,4-len(bindings))
    return chosen,reports,region_id,slots


def _baseline_capture(workspace,evidence,target,view):
    pairs = [evidence['manifests']['baseline'],evidence['manifests']['candidate'],
             {key:target[key] for key in ('manifest','sha256')}]
    captures = [_render(workspace,binding) for binding in pairs]
    if any(capture.get('preview_snapshot') is not None for capture in captures):
        protocol.error('EVIDENCE_INVALID','监理补拍须使用真实局部源和目标制作源')
    baseline = captures[0]
    meta = next(row['meta'] for row in baseline['images'] if row['meta']['id']==view)
    return dict(source=baseline['source'],preview_snapshot=None,
        **{key:meta[key] for key in ('source_sha256','geometry_sha256','quality')},
        settings={key:meta['requested_view'][key] for key in ('lighting','lighting_options','cuts','layer')
                  if key in meta['requested_view']})


def _capture(workspace,state):
    _,request,package,_,checkpoint,evidence = state
    check_evidence(workspace,package,checkpoint,evidence,verify_levels=True)
    (entry,primary,target),reports,region_id,slots = _primary(workspace,request,evidence)
    if slots<=0:
        return target,dict(status='evidence_full',measured_by_render=False,measurement=dict(views=[]))
    source = primary['reference_input']['source_sha256']
    known = {movement_key(move) for _,report,other,_ in reports
             if other and other.get('kind')!='concept' and report['reference_input']['source_sha256']==source
             for row in report['regions'] if row['id']==region_id
             for move in row.get('local_alignment',{}).get('translations',())
             if move['basis']=='modeled_blocks' and move['visual_confirmation']=='confirmed'}
    output = f'nbt_models/_workspaces/reference-reviews/authoring-alignment-{uuid4().hex}'
    prepared = alignment_followup(workspace,dict(
        alignment_diagnostic={key:entry[key] for key in ('report','sha256')}|{'region':region_id},
        max_views=slots,output=output),known_confirmed=known,reserved_views=evidence['views'],
        baseline_capture=_baseline_capture(workspace,evidence,target,request['view']))
    return target,prepared


def _stand_in_scope(feet,read_boxes):
    x,y,z = feet
    footprint = (range(floor(x-RADIUS),floor(x+RADIUS-1e-8)+1),
                 range(floor(y-1e-8),floor(y+PLAYER_HEIGHT-1e-8)+1),
                 range(floor(z-RADIUS),floor(z+RADIUS-1e-8)+1))
    return all(any(inside(p,bound) for bound in read_boxes) for p in product(*footprint))


def _geometry_identity(report):
    return (report.get('geometry_surface','atlas'),*(report[side][key]
            for side in ('reference_input','candidate_input') for key in ('source_sha256','geometry_sha256')))


def _capture_relief(workspace,state):
    _,request,package,_,checkpoint,evidence = state
    band = request['band']
    validate_fine_band(band)
    check_evidence(workspace,package,checkpoint,evidence,verify_levels=True)
    (entry,primary,target),reports,region_id,slots = _primary(workspace,request,evidence)
    already_measured = any(
        item['scale_blocks']==band and item['status']!='inconclusive'
        for _,report,other,_ in reports if other and other.get('kind')!='concept' and other['ref']==target['ref']
        and _geometry_identity(report)==_geometry_identity(primary)
        for row in report['regions'] if row['id']==region_id and 'projected_crop' in row and not row['projection_clipped']
        for item in row.get('fine_relief',{}).get('bands',()))
    if already_measured or slots<=0:
        status = 'already_measured' if already_measured else 'evidence_full'
        return target,dict(status=status,measured_by_render=False,measurement=dict(status=status,views=[]))
    output = f'nbt_models/_workspaces/reference-reviews/authoring-relief-{uuid4().hex[:16]}'
    prepared = relief_followup(workspace,dict(
        relief_diagnostic={key:entry[key] for key in ('report','sha256')}|dict(region=region_id,band=band),
        max_views=request.get('max_views',4),output=output),reserved_views=evidence['views'],
        baseline_capture=_baseline_capture(workspace,evidence,target,request['view']))
    return target,prepared


def _capture_shape(workspace,state):
    from nbt_agent.authoring_alignment_repair import _replay

    run,request,package,team,checkpoint,evidence = state
    direction = request['change']
    if direction not in (*CHANGES,'both'):
        raise ValueError('补拍需要已知形状通道和加减方向')
    channels = requested_channels(request)
    mixed = len(channels)>1
    visible = {name:{} for name in channels}
    check_evidence(workspace,package,checkpoint,evidence,verify_levels=True,
                   **{entry.evidence_field:visible[name] for name,entry in channels.items()})
    (entry,primary,target),reports,region_id,slots = _primary(workspace,request,evidence)
    if any(region_id not in by_view[primary['view']] for by_view in visible.values()):
        protocol.error('EVIDENCE_INVALID','主机位缺少所选形状通道的诊断区域')
    if slots<=0:
        return target,dict(status='evidence_full',measured_by_render=False,measurement=dict(views=[]))
    # Only identical signed geometry is reusable across cameras.
    def region_samples(channel,view,side):
        samples = visible[channel][view].get(region_id)
        if samples is None:
            return ()
        return samples if channels[channel].fixed_side else samples.get(side,())

    matching_views = [report['view'] for _,report,other,_ in reports
                      if other and other.get('kind')!='concept' and _geometry_identity(report)==_geometry_identity(primary)]
    known = {name:{side:set().union(*(region_samples(name,view,side) for view in matching_views))
                   for side in requested_sides(name,direction)} for name in channels}
    original = open_baseline(workspace,run)
    working,_,_ = _replay(original,team,checkpoint)

    def allow_stand(foot):
        return _stand_in_scope(foot,package['read_boxes'])

    if 'anchors' in request:
        anchors = _feet(request['anchors'])
        if any(not allow_stand(point) for point in anchors):
            protocol.error('SUPERVISION_CAMERA_OUTSIDE_READ','补拍路线锚点须位于工作包授权读区')
    else:
        routes = working.context.get('targets',{})
        points = routes.values() if isinstance(routes,dict) else routes
        unique = dict.fromkeys(tuple(p) for p in (working.context['start'],*points))
        anchors = [list(p) for p in unique if allow_stand(p)][:16]
        if not anchors:
            return target,dict(status='no_authorized_route_anchors',measured_by_render=False,measurement=dict(views=[]))
    if direction=='removed':
        source = _render(workspace,{key:target[key] for key in ('manifest','sha256')})['source']
    else:
        source = checkpoint['candidate']['source']
    record = primary['reference_input' if direction=='removed' else 'candidate_input']
    destination = f'nbt_models/_workspaces/reference-reviews/authoring-shape-{uuid4().hex[:16]}'
    binding = dict(region=region_id,change=direction,**{key:entry[key] for key in ('report','sha256')})
    if mixed:
        binding['channels'] = list(channels)
    else:
        name, = channels
        binding['channel'] = name
        known = known[name] if direction=='both' else known[name][direction]
    prepared = plan_camera_request(workspace,dict(source=str(source),source_sha256=record['source_sha256'],
        fixture_diagnostic=binding,
        anchors=anchors,max_views=slots,output=destination),routing=working,
        allow_stand=allow_stand,
        baseline_capture=_baseline_capture(workspace,evidence,target,request['view']),
        known_visible=known,reserved_views=evidence['views'])
    working._unchanged()
    return target,prepared


def _bind(workspace,state,target,followup,confirmation):
    run,request,package,team,checkpoint,evidence = state
    added = []
    for view in followup['measurement']['views']:
        if not view[confirmation]:
            continue
        captures = view['renders']
        added.append(dict(**view['diagnostic'],target=dict(**captures['reference'],ref=target['ref'],
            from_view=request['view']),manifests={key:captures[key] for key in ('baseline','candidate')}))
    result = dict(status='bound' if added else 'unchanged',checkpoint_sha256=checkpoint['sha256'],
                  evidence_sha256=evidence['sha256'],followup=followup,views_added=[],approval_created=False)
    if not added:
        return result
    existing = []
    for original in _diagnostic_bindings(evidence):
        entry = {key:original[key] for key in ('report','sha256','manifests') if key in original}
        if value := original.get('target'):
            entry['target'] = {key:value[key] for key in ('ref','manifest','sha256','from_view') if key in value}
        existing.append(entry)
    bound = bind_evidence(workspace,run,package,team,dict(checkpoint_sha256=checkpoint['sha256'],
        manifests=evidence['manifests'],diagnostics=existing+added))
    result['views_added'] = [view['view'] for view in followup['measurement']['views'] if view[confirmation]]
    result['evidence_sha256'] = bound['sha256']
    return result


def dispatch_followup(workspace,folder,file,request,action,*,session):
    capture = {ACTION:_capture,SHAPE_ACTION:_capture_shape,RELIEF_ACTION:_capture_relief}[action]
    with index_lock(workspace,folder,timeout=15):
        state,replayed = _current(workspace,file,request,session,action)
        if replayed is not None:
            return replayed
    target,followup = capture(workspace,state)
    # Rendering consumes immutable inputs outside the run lock. A proposal,
    # lease or evidence change always wins over the rendered result.
    with index_lock(workspace,folder,timeout=15):
        state,replayed = _current(workspace,file,request,session,action)
        if replayed is not None:
            return replayed
        confirmation = 'confirmed_components'
        if action==SHAPE_ACTION:
            units = 'samples' if 'channels' in request else DIAGNOSTIC_CHANNELS[request['channel']].units
            confirmation = f'contributed_{units}'
        elif action==RELIEF_ACTION:
            confirmation = 'contributed_fine_band'
        result = _bind(workspace,state,target,followup,confirmation)
        run,scoped,*_ = state
        protocol.receipt(workspace,run,action,scoped,result)
        atomic(file,protocol.canonical(run))
        return result
