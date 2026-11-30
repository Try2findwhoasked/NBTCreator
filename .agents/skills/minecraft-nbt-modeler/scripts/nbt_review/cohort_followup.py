"""Recover measurable evidence for the exact model scope of a bound cohort criterion."""

from math import atan2, degrees

from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import atomic
from nbt_review.authoring_supervision import _check_diagnostic, _relative_binding
from nbt_review.blind_review import _json
from nbt_review.cohort_preflight import METHOD as PREFLIGHT_METHOD, forecast_joint_views, forecast_views, scene_owners
from nbt_review.cohort_recovery import INCOMPLETE, band_key, covering_views, joint_recovery, select_recovery
from nbt_review.detail_candidate_review import review_detail_candidates, score_detail_candidates
from nbt_review.detail_cohort_review import (
    APPEARANCE_METRIC, BASELINE, RELIEF_METRIC, _criterion, summarize_cohort, validate_band,
)
from nbt_review.detail_diagnostics import _destination, _scale, _valid_pixels, verified_regions
from nbt_review.detail_level import lighting_basis
from nbt_review.detail_relief import PLACEMENT_OBJECTIVE
from nbt_review.fixture_followup import _capture_pair, _encode
from nbt_review.followup_camera import _paired_captures
from nbt_review.projection_followup import MAX_FRAME_SIDE, _verify_inputs
from nbt_review.reference_views import IDENTIFIER, _hash
from nbt_review.relief_followup import _poses


METHOD = 'bound-cohort-fine-depth-followup-v1'
APPEARANCE_METHOD = 'bound-cohort-appearance-followup-v1'
JOINT_METHOD = 'bound-cohort-joint-followup-v1'
ANGLES = ((0,-16),(0,-24),(-65,-10),(65,-10))
PREFLIGHT_ANGLES = (*ANGLES,(0,0),(0,16),(0,-34),(-30,0),(30,0),(-100,-12),(100,-12),(180,0))
REFERENCE_INPUT = 'target-model'


def _one(rows,predicate,message):
    matches = [row for row in rows if isinstance(row,dict) and predicate(row)]
    if len(matches)!=1:
        raise ValueError(message)
    return matches[0]


def _model_input(name):
    return 'cohort-'+name


def _requested_axes(binding):
    if 'criteria' in binding:
        axes = binding['criteria']
        if (not isinstance(axes,list) or not 2<=len(axes)<=5
                or any(not isinstance(row,dict) or row.keys()!={'metric','band'} for row in axes)):
            raise ValueError('Joint cohort follow-up needs two to five metric and band pairs')
    else:
        axes = [dict(metric=binding.get('metric',RELIEF_METRIC),band=binding['band'])]
    for row in axes:
        validate_band(row['metric'],row['band'])
    if len({band_key(row) for row in axes})!=len(axes):
        raise ValueError('Joint cohort follow-up criteria must be distinct')
    return axes


def _scope(record,binding):
    row = _one(record['candidates'],lambda item:item.get('id')==binding['candidate'],
               'The cohort must name exactly one requested candidate')
    criteria = []
    for axis in _requested_axes(binding):
        criteria.append(_one(row['criteria'],lambda item:item.get('view')==binding['view']
                             and item.get('region')==binding['region']
                             and item.get('metric')==axis['metric'] and item.get('band')==axis['band'],
                             'The cohort must contain the requested criterion'))
    basis = row.get('comparison_scope')
    screen = record['support_screen']
    if basis=='screening_only' and binding['candidate'] in screen['excluded']:
        names = [binding['candidate']]
    elif basis=='eligible_common' and binding['candidate'] in screen['eligible']:
        names = screen['eligible']
    else:
        raise ValueError('The cohort criterion lacks its measured candidate scope')
    if (not isinstance(names,list) or not 1<=len(names)<=2 or any(
            not isinstance(name,str) or not IDENTIFIER.fullmatch(name) or name==BASELINE for name in names)
            or len(set(names))!=len(names)):
        raise ValueError('Invalid recovered cohort scope')
    return names,criteria if 'criteria' in binding else criteria[0]


def _original(workspace,record,binding,names,*,include_blocks,objective):
    view_id = binding['view']
    view_proof = record['views'][view_id]
    reference = _relative_binding(workspace,view_proof['reference'],'manifest')
    frames,rows,checks,inputs,receipts = [],[],[],{},[]
    meta,region,ignore = None,None,None
    for name in (BASELINE,*names):
        proof = _one(view_proof['records'],lambda row:row.get('id')==name,'Missing unique cohort pair report')
        path = _workspace_path(workspace,proof['report'])
        pair = _json(path,proof['report_sha256'])
        if pair.get('view')!=view_id or pair.get('geometry_surface','atlas')!='atlas':
            raise ValueError('Cohort follow-up needs the original atlas captures')
        captures,layer_checks,sources = _paired_captures(workspace,pair,include_blocks=include_blocks,recapture=True)
        (target,actual,_),(model,other,_) = captures
        candidate = _relative_binding(workspace,record['bindings'][name]['render'],'manifest')
        if any(source['preview_snapshot'] is not None for source in sources.values()):
            raise ValueError('Cohort follow-up needs saved model sources')
        full_bounds = dict(lo=[0]*3,hi=[n-1 for n in target.size])
        _check_diagnostic(workspace,dict(read_boxes=[full_bounds]),dict(baseline=reference,candidate=candidate),
                          {view_id},path,pair,None,True)
        normalized = verified_regions(pair['regions'],actual['width'],actual['height'],target.size,view=actual)
        selected = _one(normalized,lambda row:row.get('id')==binding['region'],'Missing unique cohort region')
        if 'projected_crop' not in selected:
            raise ValueError('Cohort follow-up requires a world-projected region')
        if meta is None:
            meta,region,ignore = actual,selected,pair.get('ignore')
            frames.append(target)
            inputs[REFERENCE_INPUT] = sources['reference']
        elif selected!=region or pair.get('ignore')!=ignore:
            raise ValueError('Cohort pair scope changed')
        if any(sources['candidate'][key]!=record['bindings'][name][key]
               for key in ('source_sha256','geometry_sha256')):
            raise ValueError('Cohort pair source changed')
        frames.append(model)
        inputs[_model_input(name)] = sources['candidate']
        checks.extend(layer_checks)
        receipts.append((path,proof['report_sha256']))
        rows.append(dict(id=name,basis=lighting_basis(actual,other),geometry_evidence=pair['regions']))
    mask = {'ignore':ignore} if ignore is not None else {}
    valid,_ = _valid_pixels(workspace,mask,meta['width'],meta['height'],checks)
    prepared = dict(view_id=view_id,view=meta,regions=[region],scale=_scale(meta),frames=frames,
        rows=rows,reference=reference,ignore=ignore,valid=valid,objective=objective,paired_baseline=True)
    return prepared,inputs,checks,receipts


def _evidence(report,criterion,names):
    summary = summarize_cohort([_criterion(report,criterion)],names)
    return [dict(row['criteria'][0],candidate=row['id']) for row in summary['candidates']]


def _appearance_lighting(inputs,reference_name):
    keys = {'lighting','lighting_options'}
    original = {name:{key:value for key,value in spec['settings'].items() if key in keys}
                for name,spec in inputs.items()}
    reference = original[reference_name]
    normalized = any(settings!=reference for settings in original.values())
    audit = dict(normalized=normalized,settings=reference,original=original)
    if not normalized:
        return inputs,audit
    captures = {name:dict(spec,settings={**{key:value for key,value in spec['settings'].items() if key not in keys},
                                        **reference}) for name,spec in inputs.items()}
    return captures,audit


def _appearance_angles(camera):
    x,_,z = (eye-target for eye,target in zip(camera['eye'],camera['target'],strict=True))
    yaw = degrees(atan2(z,x))
    axis = round(yaw/90)*90-yaw
    # Axial projections can use the crop more fully when an oblique view has too much empty space.
    return ((0,-20),(axis,-16),(axis,-20),(axis,-24),(axis+90,-20),(axis-90,-20),(axis+180,-20))


def _planned_views(prepared,inputs,region,criteria,limit,gap,reserved,strategy,*,joint,prefer_direction):
    view,bounds = prepared['view'],region['bounds']
    if strategy=='best_measured':
        return _poses(view,bounds,limit,gap,reserved,angles=ANGLES),{}
    scenes = [scene_owners(frame,view.get('cuts') or (),view.get('layer') or 'all',spec['wall_positions'] or ())
              for frame,spec in zip(prepared['frames'],inputs.values(),strict=True)]
    appearance = any(row['metric']==APPEARANCE_METRIC for row in criteria)
    angles = (*PREFLIGHT_ANGLES,*_appearance_angles(view['camera'])) if appearance else PREFLIGHT_ANGLES
    pool = _poses(view,bounds,len(angles)+1,gap,reserved,angles=angles)
    if joint:
        axes = [(row['metric'],row['band']) for row in criteria]
        ranked = forecast_joint_views(pool,scenes,bounds,axes,MAX_FRAME_SIDE,view['detail_buffers'])
    else:
        axis, = criteria
        ranked = forecast_views(pool,scenes,bounds,axis['band'],MAX_FRAME_SIDE,view['detail_buffers'],metric=axis['metric'])
    if prefer_direction and pool:
        first = pool[0]['id']
        ranked.sort(key=lambda row:row['view']==first and row['estimated_ready'],reverse=True)
    for row in ranked:
        row['scene_stats'] = dict(zip(inputs,row['scene_stats']))
    preflight = dict(method=PREFLIGHT_METHOD,status='estimated',views=ranked,
        source_owners={key:dict(total=len(scene.blocks),filtered=len(scene.positions))
                       for key,scene in zip(inputs,scenes,strict=True)})
    if appearance:
        preflight['sample_basis'] = 'geometric_gaussian_support_before_luminance'
    if ranked and not any(row['status']=='estimated' for row in ranked):
        preflight['status'] = 'scene_budget_exceeded'
        return _poses(view,bounds,limit,gap,reserved,angles=ANGLES),preflight
    by_id = {camera['id']:camera for camera in pool}
    if joint and ranked:
        strengths = [{band_key(entry):entry['retained_support'] for entry in row['criteria']
                      if entry['estimated_ready']} for row in ranked]
        pick = (0,) if prefer_direction and ranked[0]['view']==pool[0]['id'] and ranked[0]['estimated_ready'] else (
            covering_views(strengths,limit))
        remaining = [index for index in range(len(ranked)) if index not in pick]
        ranked = [ranked[index] for index in (*pick,*remaining)]
        preflight['views'] = ranked
    cameras = [by_id[row['view']] for row in ranked[:limit]]
    return cameras,preflight


def cohort_followup(workspace,request):
    binding = request['cohort_diagnostic']
    limit = request.get('max_views',4)
    strategy = request.get('strategy','geometry_first')
    required = {'report','sha256','candidate','view','region'}
    joint = isinstance(binding,dict) and 'criteria' in binding
    expected = required|{'criteria' if joint else 'band'}
    if (request.keys()-{'cohort_diagnostic','max_views','strategy','output'} or type(limit) is not int or not 1<=limit<=4
            or strategy not in ('geometry_first','best_measured')
            or not isinstance(binding,dict) or binding.keys()-(set() if joint else {'metric'})!=expected
            or any(not isinstance(binding[key],str) or not IDENTIFIER.fullmatch(binding[key])
                   for key in ('candidate','view','region'))):
        raise ValueError('Cohort follow-up needs a bound report, requested candidate, view, region and band')
    axes = _requested_axes(binding)
    destination = _destination(workspace,request) if 'output' in request else None
    path = _workspace_path(workspace,binding['report'])
    root = _json(path,binding['sha256'])
    if (not isinstance(root,dict) or root.get('kind')!='nbtcreator-detail-cohort'
            or root.get('schema_version')!=1 or root.get('approval_created') is not False):
        raise ValueError('Cohort follow-up requires a bound detail cohort report')
    names,signed = _scope(root,binding)
    signed = signed if joint else [signed]
    objective = PLACEMENT_OBJECTIVE if any(row['metric']==RELIEF_METRIC for row in axes) else None
    prepared,inputs,checks,receipts = _original(workspace,root,binding,names,
        include_blocks=strategy=='geometry_first',objective=objective)
    criteria = [{key:row[key] for key in ('view','region','metric','band')} for row in signed]
    original = score_detail_candidates(prepared)
    initial = [_evidence(original,axis,names) for axis in criteria]
    before = [_one(rows,lambda row:row.get('candidate')==binding['candidate'],'Missing recomputed criterion')
              for rows in initial]
    if [{key:value for key,value in row.items() if key!='candidate'} for row in before]!=signed:
        raise ValueError('Cohort deficit does not match the recomputed original evidence')
    scope = initial if joint else [before]
    pending = [axis for axis,rows in zip(criteria,scope,strict=True) if any(row['status']==INCOMPLETE for row in rows)]
    appearance = any(row['metric']==APPEARANCE_METRIC for row in pending)

    region, = prepared['regions']
    cameras,preflight,lighting = [],{},None
    capture_inputs = inputs
    if not pending:
        status = 'already_measured'
    elif prepared['ignore'] is not None:
        status = 'pixel_mask_needs_rebinding'
    else:
        gaps = {row['reason'] for rows in scope for row in rows if row['status']==INCOMPLETE}
        gap = 'insufficient_pixel_span' if gaps & {'projection_clipped','insufficient_pixel_span'} else None
        if appearance:
            capture_inputs,lighting = _appearance_lighting(inputs,REFERENCE_INPUT)
        prefer_direction = lighting is not None and lighting['normalized']
        if prefer_direction:
            gap = 'insufficient_pixel_span'
        cameras,preflight = _planned_views(prepared,inputs,region,pending,limit,gap,set(root['views']),strategy,
                                          joint=joint,prefer_direction=prefer_direction)
        if joint or appearance:
            for camera in cameras:
                camera['role'] = '多频带复验' if joint else '卷积外观复验'
        status = 'planned' if cameras else 'no_suitable_view'
    method = JOINT_METHOD if joint else APPEARANCE_METHOD if axes[0]['metric']==APPEARANCE_METRIC else METHOD
    plan = dict(kind='nbtcreator-followup-cameras',method=method,
                status=status,geometry_surface='atlas',
                frame_width=MAX_FRAME_SIDE,frame_height=MAX_FRAME_SIDE,cameras=cameras,
                strategy=strategy,measured_by_render=False,approval_created=False,cohort_diagnostic=dict(
                    binding,report=path.relative_to(workspace).as_posix(),bounds=region['bounds'],
                    candidates=names,before=before if joint else before[0]))
    if preflight:
        plan['preflight'] = preflight
    if lighting is not None:
        plan['appearance_lighting'] = lighting

    def verify():
        _verify_inputs(workspace,binding,path,inputs,checks)
        for pair,digest in receipts:
            _json(pair,digest)

    verify()
    if destination is None:
        return plan
    destination.mkdir(parents=True)
    views = []
    for camera in cameras:
        view = camera['id']
        folder = destination/'captures'/view
        folder.mkdir(parents=True)
        captures = _capture_pair(workspace,folder,dict(plan,cameras=[camera]),capture_inputs)
        renders = dict(reference=captures[REFERENCE_INPUT],baseline=captures[_model_input(BASELINE)],
                       candidates={name:captures[_model_input(name)] for name in names})
        rows = []
        for name in (BASELINE,*names):
            key = _model_input(name)
            source = inputs[key]
            rows.append(dict(id=name,render=captures[key],source_sha256=source['source_sha256'],
                candidate_sha256=source['source_sha256'],shape_sha256=source['geometry_sha256'],
                validation=dict(block_states=True,bounds=True),output=str(destination/'diagnostics'/view/name)))
        measured = review_detail_candidates(workspace,dict(reference=renders['reference'],view=view,candidates=rows,
            regions=[dict(id=region['id'],bounds=region['bounds'])],relief_objective=objective),
            paired_baseline=True)
        evidence = [row for axis in criteria for row in _evidence(measured,dict(axis,view=view),names)]
        diagnostics = [dict(id=row['id'],report=row['report'],report_sha256=row['report_sha256'])
                       for row in measured['candidates']]
        views.append(dict(view=view,criteria=evidence,diagnostics=diagnostics,renders=renders))
        if strategy=='geometry_first':
            if joint:
                _, bands = joint_recovery(initial,views)
                if all(row['status']!='unresolved' for row in bands):
                    break
            elif select_recovery(views[-1:]) is not None:
                break
    if joint:
        selected,bands = joint_recovery(initial,views)
        outcome = ('complete' if all(row['status']!='unresolved' for row in bands)
                   else 'partial' if selected else 'unresolved')
        measurement = dict(status=outcome if views else status,selected_view=selected[0] if len(selected)==1 else None,
                           selected_views=selected,criteria=bands,views=views)
    else:
        selected = select_recovery(views)
        measurement = dict(status='complete' if selected else 'unresolved' if views else status,
                           selected_view=selected['view'] if selected else None,views=views)
    verify()
    result = dict(plan,schema_version=1,measured_by_render=bool(views),measurement=measurement)
    receipt = destination/'followup-report.json'
    raw = _encode(result)
    atomic(receipt,raw)
    return dict(result,report=receipt.relative_to(workspace).as_posix(),report_sha256=_hash(raw))
