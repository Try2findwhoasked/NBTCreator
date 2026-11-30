"""Render and qualify budgeted material patches against a live checkpoint."""
from collections import defaultdict
from contextlib import ExitStack
from copy import copy
from fractions import Fraction
from math import ceil
from shutil import rmtree
from uuid import uuid4

from nbt_agent import protocol
from nbt_agent.authoring_followup import _current
from nbt_agent.authoring_joint_material import combine_joint_trials, qualify_joint_trials, required_material_edits
from nbt_agent.authoring_material_repair import layout_view_ids, search_material_repair
from nbt_composition.object_scene import atomic
from nbt_composition.working_model import file_hash, value_at
from nbt_project.authoring_runs import identifier, open_baseline
from nbt_project.prompts import index_lock
from nbt_review.authoring_supervision import check_evidence, read_diagnostics
from nbt_review.blind_review import _camera_matches, _render
from nbt_review.detail_cohort_review import MIN_RETAINED_SUPPORT as MATERIAL_PIXEL_RETENTION
from nbt_review.detail_diagnostics import _bytes, _capture, _destination, _valid_pixels
from nbt_review.detail_level import MIN_SAMPLES
from nbt_review.fixture_followup import _capture_pair
from nbt_review.material_layout import folded_edges, layout_errors, layout_sha256, material_names, visible_layout, visible_layout_views
from nbt_review.material_review import compare_materials, pareto_frontier
from nbt_snbt import save_snbt
from nbt_task import load_snapshot_source


ACTION = 'supervision_material_preview'
MIN_RETAINED_SUPPORT = .5
CHECKPOINT_ID = 'before'


def _profile_support(profile):
    if 'placement_errors' not in profile:
        return {}
    return {tuple(row['position']):row['samples'] for row in profile['bands'][0]['placement']['supported_positions']}


def _placement_errors(profile,support):
    if not support:
        return {}
    hotspots = profile['bands'][0]['placement']['hotspots']
    return dict.fromkeys(support,0) | {tuple(row['position']):abs(row['delta']) for row in hotspots}


def qualify_color_trials(candidates,measurement,*,primary,view=None):
    """Accept color repairs only on retained texels, with local improvements and no drift."""
    profiles = {row['id']:row for row in measurement['profiles']}
    base = profiles.get(CHECKPOINT_ID,{})
    scope = measurement.get('color_scope',{})
    before = base.get('color_error')
    scores = {tuple(row['position']):row['error'] for row in base.get('block_errors',())}
    results,qualified = [],[]
    for key,candidate in candidates.items():
        profile = profiles.get(key,{})
        after = profile.get('color_error')
        errors = {tuple(row['position']):row['error'] for row in profile.get('block_errors',())}
        edited = {tuple(row['pos']) for row in candidate['repair_patches']}
        required = required_material_edits(candidate,edited,view,primary)
        expected = required | (edited&scores.keys())
        missing = (expected-scores.keys()) | (expected-errors.keys())
        # A local regression is retained even if other blocks reduce the regional mean.
        regressions = sorted(pos for pos,value in errors.items() if pos in scores and value>scores[pos])
        unimproved = sorted(pos for pos in expected-missing if errors[pos]>=scores[pos])
        status = ('incomplete_common_evidence' if before is None or after is None or missing else
                  'regressed' if regressions else 'unimproved_edits' if required.intersection(unimproved) else
                  'improved' if after<before and not unimproved else 'no_improvement')
        results.append(dict(id=key,status=status,before_error=before,after_error=after,
            candidate_sha256=candidate['candidate_sha256'],repair_patches=candidate['repair_patches'],
            unsupported_edit_positions=[list(pos) for pos in sorted(missing)],
            regressed_positions=[list(pos) for pos in regressions[:16]],regressed_blocks=len(regressions),
            unimproved_edit_positions=[list(pos) for pos in unimproved],color_scope=scope))
        if status=='improved':
            qualified.append((after,key))
    best = min((error for error,_ in qualified),default=None)
    return results,[key for error,key in qualified if error==best]


def qualify_trials(candidates, measurement, *, original=None, primary=True,view=None):
    if 'color_scope' in measurement:
        return qualify_color_trials(candidates,measurement,primary=primary,view=view)
    profiles = {row['id']:row for row in measurement['profiles']}
    base = profiles.get(CHECKPOINT_ID,{})
    prior = base.get('placement_errors',[None])[0]
    support = _profile_support(base)
    region_supported = prior is not None
    prior_support = {}
    if original is not None:
        initial = next((row for row in original['profiles'] if row['id']==CHECKPOINT_ID),{})
        prior_support = _profile_support(initial)
        region_supported = (region_supported and 'placement_errors' in initial
            and base['bands'][0]['samples']>=ceil(initial['bands'][0]['samples']*MIN_RETAINED_SUPPORT))
    results, qualified = [], []
    for key,candidate in candidates.items():
        profile = profiles.get(key,{})
        after = profile.get('placement_errors',[None])[0]
        split = bool(candidate.get('layout',{}).get('views'))
        expected = [(row['position'],row['samples'] if (row.get('view')==view if split else original is None)
                    else prior_support.get(tuple(row['position']),0)) for row in candidate['visual_observations']]
        uncovered = [pos for pos,samples in expected if samples
            and support.get(tuple(pos),0)<max(MIN_SAMPLES,ceil(samples*MIN_RETAINED_SUPPORT))]
        status = ('incomplete_common_evidence' if not region_supported or after is None or uncovered else
                  'improved' if after<prior else 'no_improvement')
        result = dict(id=key,status=status,repair_patches=candidate['repair_patches'],
            candidate_sha256=candidate['candidate_sha256'],before_error=prior,after_error=after,
            unsupported_edit_positions=uncovered)
        if split and status!='incomplete_common_evidence':
            before_errors = _placement_errors(base,support)
            after_errors = _placement_errors(profile,_profile_support(profile))
            edited = {tuple(row['pos']) for row in candidate['repair_patches']}
            required = required_material_edits(candidate,edited,view,primary)
            absent = required - (before_errors.keys() & after_errors.keys())
            regressed = sorted(p for p in edited & before_errors.keys() & after_errors.keys()
                               if after_errors[p]>before_errors[p])
            unimproved = sorted(p for p in required-absent if after_errors[p]>=before_errors[p])
            status = ('incomplete_common_evidence' if absent else 'regressed' if regressed else
                      'unimproved_edits' if unimproved else status)
            result.update(status=status,unsupported_edit_positions=[list(p) for p in sorted(absent)],
                          regressed_positions=[list(p) for p in regressed],
                          unimproved_edit_positions=[list(p) for p in unimproved])
        if original is not None:
            result.update(initially_visible_edits=sum(bool(samples) for _,samples in expected),
                          initial_region_samples=initial.get('bands',[{}])[0].get('samples',0),
                          shared_region_samples=base.get('bands',[{}])[0].get('samples',0),
                          region_support_retained=region_supported)
        results.append(result)
        if status=='improved':
            qualified.append((after,key))
    best = min((error for error,_ in qualified),default=None)
    return results,[key for error,key in qualified if error==best]


def combine_view_trials(candidates, by_view):
    """A strong angle cannot pay for regression or missing evidence elsewhere."""
    indexed = {view:{row['id']:row for row in trials} for view,trials in by_view.items()}
    results, qualified = [], []
    for key,candidate in candidates.items():
        views = {}
        for view,rows in indexed.items():
            row = rows[key]
            status = row['status']
            if status=='no_improvement':
                status = 'regressed' if row['after_error']>row['before_error'] else 'unchanged'
            views[view] = {name:row[name] for name in ('before_error','after_error','unsupported_edit_positions',
                'initially_visible_edits','region_support_retained','initial_region_samples','shared_region_samples',
                'regressed_positions','regressed_blocks','unimproved_edit_positions','color_scope')
                if name in row}|dict(status=status)
        statuses = {row['status'] for row in views.values()}
        status = ('regressed' if 'regressed' in statuses else 'incomplete_common_evidence'
                  if 'incomplete_common_evidence' in statuses else 'no_improvement' if 'unimproved_edits' in statuses else
                  'improved' if 'improved' in statuses else 'no_improvement')
        result = dict(id=key,status=status,views=views,repair_patches=candidate['repair_patches'],
                      candidate_sha256=candidate['candidate_sha256'])
        if status=='improved':
            residuals = [Fraction(str(row['after_error']))/Fraction(str(row['before_error']))
                         for row in views.values() if row['before_error']>0]
            cost = (max(residuals),sum(residuals)/len(residuals))
            qualified.append((cost,key))
            result.update(worst_relative_improvement=round(float(1-cost[0]),4),
                          mean_relative_improvement=round(float(1-cost[1]),4))
        results.append(result)
    best = min((cost for cost,_ in qualified),default=None)
    return results,[key for cost,key in qualified if cost==best]


def check_material_layout(workspace,comparison,requested,candidates,*,comparisons=None):
    """Re-measure the original visible half edges from each trial's actual buffer."""
    primary = comparison['view']
    by_view = comparisons or {primary:comparison}
    views = requested.get('views',[primary])
    if primary!=views[0] or any(name not in by_view for name in views):
        protocol.error('EVIDENCE_INVALID','换材试拍缺少转角边界机位')
    faces = requested['faces'] if 'faces' in requested else [requested['face']]
    checks,contexts = [],{}
    for name in views:
        report = by_view[name]
        surface = report['geometry_surface']
        rows = {row['id']:row for row in report['candidates']}
        target,view,layers = _capture(workspace,report['reference'],name,surface=surface,include_blocks=True)
        checks.extend(layers)
        mask = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
        valid,_ = _valid_pixels(workspace,mask,view['width'],view['height'],checks)
        region, = report['regions']
        contexts[name] = (target,valid,region,view,surface,rows)
    if 'views' in requested and len({(region['id'],tuple(map(tuple,region['bounds'])),surface,view.get('layer','all'))
                                     for _,_,region,view,surface,_ in contexts.values()})!=1:
        protocol.error('EVIDENCE_INVALID','转角试拍的世界区域、几何表面或方块图层不一致')

    def observe(key):
        inputs,sources = {},set()
        for name,(target,valid,region,view,surface,rows) in contexts.items():
            trial,meta,layers = _capture(workspace,rows[key]['render'],name,surface=surface,include_blocks=True)
            checks.extend(layers)
            inputs[name] = (target,trial,valid,region,view)
            sources.add((view['source_sha256'],meta['source_sha256']))
        model = inputs[primary][1]
        if 'views' not in requested:
            seen,folds = visible_layout(*inputs[primary],faces)
            return seen,folds,model
        if len(sources)!=1 or any(a!=requested['source_pair'][0] or
                                  (key==CHECKPOINT_ID and b!=requested['source_pair'][1]) for a,b in sources):
            protocol.error('EVIDENCE_INVALID','转角试拍的目标或检查点模型来源不一致')
        seen,folds,_ = visible_layout_views(inputs,faces)
        return seen,folds,model

    edges,corners,_ = observe(CHECKPOINT_ID)
    if layout_sha256(edges,corners)!=requested['edge_sha256']:
        protocol.error('EVIDENCE_INVALID','换材试拍的原始边界证据已变化')
    reference = material_names(edges,contexts[primary][0].block_states)
    measured = {}
    for key,candidate in candidates.items():
        observed,observed_corners,trial = observe(key)
        lost = edges-observed
        evidence = dict(lost_half_edges=len(lost))
        if len(faces)>1:
            evidence['lost_corner_half_edges'] = len(corners-observed_corners)+len(folded_edges(lost))
        if any(evidence.values()):
            measured[key] = dict(status='incomplete_common_evidence',**evidence)
            continue
        actual = layout_errors(edges,faces,reference,material_names(edges,trial.block_states),{})
        if 'runs' not in requested['before']:
            actual.pop('runs')
        status = 'verified' if actual==candidate['layout']['after'] else 'incomplete_common_evidence'
        measured[key] = dict(status=status,after=actual,**evidence)
    for check in checks:
        _bytes(*check)
    return measured


def prefer_complete_boundaries(trials,measured,objective):
    for row in trials:
        row['layout'] = measured[row['id']]
        if row['status']=='improved' and row['layout']['status']!='verified':
            row['status'] = 'incomplete_common_evidence'
    ready = [row for row in trials if row['status']=='improved']
    if not ready:
        return []
    def boundary_cost(row):
        after = row['layout']['after']
        lengths = after.get('runs',{}).get('histogram',())
        return after['wrong_half_edges'],tuple(tuple(pair) for pair in lengths)

    lowest = min(map(boundary_cost,ready))
    tied = [row for row in ready if boundary_cost(row)==lowest]
    if objective=='joint':
        return pareto_frontier({row['id']:tuple(metric['after_error'] for view in row['views'].values()
            for metric in view['metrics']) for row in tied})

    def cost(row):
        if 'views' not in row:
            return row['after_error']
        residuals = [Fraction(str(v['after_error']))/Fraction(str(v['before_error']))
                     for v in row['views'].values() if v['before_error']>0]
        return max(residuals),sum(residuals)/len(residuals)

    best = min(cost(row) for row in tied)
    return [row['id'] for row in tied if cost(row)==best]


def _registered_views(workspace,evidence,view_ids,region_id,*,purpose='换材复核'):
    records = {report['view']:(report,target,supplemental)
               for _,report,target,supplemental in read_diagnostics(workspace,evidence)}
    selected = {}
    for view in view_ids:
        report,target,supplemental = records.get(view,(None,None,None))
        if not target or target.get('kind')=='concept' or not any(
                row['id']==region_id and 'projected_crop' in row for row in report['regions']):
            protocol.error('EVIDENCE_INVALID',f'每个{purpose}机位均须登记独立目标 SNBT 和同一自动投影区域')
        selected[view] = (report,{key:target[key] for key in ('manifest','sha256')},
                          (supplemental or evidence['manifests'])['candidate'])
    return selected


def capture_trial_views(workspace,destination,views,candidates,*,allow_layer_changes=False):
    """Apply checkpoint-relative patches to local trial sources and batch matching cameras."""
    primary = next(iter(views))
    groups, metas, captures = defaultdict(list), {}, {}
    for view,(report,_,bound) in views.items():
        capture = _render(workspace,bound)
        if capture.get('preview_snapshot') is not None:
            protocol.error('EVIDENCE_INVALID','试拍须使用实际的检查点局部 SNBT')
        meta = next(row['meta'] for row in capture['images'] if row['meta']['id']==view)
        if any(_camera_matches(meta['camera'],other['camera']) and meta['cuts']==other['cuts']
               and meta['layer']==other['layer'] for other in metas.values()):
            protocol.error('EVIDENCE_INVALID','验证机位重复使用了同一视图')
        captures[view],metas[view] = capture,meta
        groups[meta['width'],meta['height'],meta['quality'],report.get('geometry_surface','atlas')].append(view)
    original = load_snapshot_source(captures[primary]['source'])
    if any(capture['source']!=original.path or meta['source_sha256']!=original.binding['source_sha256']
           for capture,meta in zip(captures.values(),metas.values(),strict=True)):
        protocol.error('EVIDENCE_INVALID','试拍读取的检查点制作源已变化')
    inputs = {}
    for key,candidate in candidates.items():
        model = copy(original.model)
        model.blocks = dict(original.model.blocks)
        walls = set(original.walls)
        for row in candidate['repair_patches']:
            pos = tuple(row['pos'])
            value,wall = row['after']
            if (not model.in_bounds(pos) or value_at(original.model,original.walls,pos)!=row['before']
                    or (not allow_layer_changes and wall!=(pos in original.walls))):
                protocol.error('EVIDENCE_INVALID','试拍补丁与检查点局部模型不一致')
            model.put(pos,value)
            if wall:
                walls.add(pos)
            else:
                walls.discard(pos)
        source = destination/f'{key}.snbt'
        save_snbt(source,model,walls)
        inputs[key] = dict(source=source,source_sha256=file_hash(source),geometry_sha256=model.fingerprint(),
                           preview_snapshot=None,settings={})
    results = {}
    for index,((width,height,quality,surface),group) in enumerate(groups.items(),1):
        plan = dict(cameras=[metas[view]['requested_view'] for view in group],
                    frame_width=width,frame_height=height,geometry_surface=surface)
        folder = destination/f'capture-{index}' if len(groups)>1 else destination
        folder.mkdir(exist_ok=True)
        renders = _capture_pair(workspace,folder,plan,{key:dict(spec,quality=quality) for key,spec in inputs.items()})
        results.update((view,renders) for view in group)
    return results


def _preview_trials(workspace,destination,evidence,search,candidates,*,validation_views=()):
    primary = search['view']
    views = _registered_views(workspace,evidence,(primary,*validation_views),search['region'])
    captured = capture_trial_views(workspace,destination,views,candidates)
    positions = {tuple(row['pos']) for candidate in candidates.values() for row in candidate['repair_patches']}
    results = {}
    for view,(report,reference,bound) in views.items():
        region = next(row for row in report['regions'] if row['id']==search['region'])
        objective = search.get('objective','placement')
        comparison = dict(reference=reference,view=view,objective=objective,
            regions=[{key:region[key] for key in ('id','bounds')}],geometry_surface=report.get('geometry_surface','atlas'))
        if objective!='color':
            comparison['bands'] = [search['band']]
        if report.get('ignore') is not None:
            comparison['ignore'] = report['ignore']
        before = dict(id=CHECKPOINT_ID,render=bound)
        original_result = (compare_materials(workspace,dict(comparison,candidates=[before]),
            checkpoint=CHECKPOINT_ID,placement_targets=positions) if view!=primary and objective=='placement' else None)
        name = f'comparison-{view}' if validation_views else 'comparison'
        compared = compare_materials(workspace,dict(comparison,output=str(destination/name),candidates=[
            before,*[dict(id=key,render=render) for key,render in captured[view].items()]]),
            checkpoint=CHECKPOINT_ID,placement_targets=positions)
        results[view] = (compared,original_result['measurements'][0] if original_result else None)
    return {view:results[view] for view in views} if validation_views else results[primary][0]


def dispatch_material_preview(workspace,folder,file,request,*,session):
    limit = request.get('max_trials',3)
    if type(limit) is not int or not 1<=limit<=3:
        raise ValueError('换材试拍需要一至三个候选')
    raw_views = request.get('validation_views',[])
    if not isinstance(raw_views,list) or len(raw_views)>2:
        raise ValueError('换材复核可指定最多两个额外机位')
    validation_views = tuple(identifier(view) for view in raw_views)
    if request['view'] in validation_views or len(set(validation_views))!=len(validation_views):
        raise ValueError('换材复核机位须各不相同')
    with index_lock(workspace,folder,timeout=15):
        current,replayed = _current(workspace,file,request,session,ACTION)
        if replayed is not None:
            return replayed
        run,scoped,package,team,checkpoint,evidence = current
        working = open_baseline(workspace,run)
        spec = {key:scoped[key] for key in ('checkpoint_sha256','evidence_sha256','view','region','palette','max_writes')}
        for key in ('band','objective','layout'):
            if key in scoped:
                spec[key] = scoped[key]
    layout_views = layout_view_ids(spec.get('layout',{}),spec['view'])
    validation_views = tuple(dict.fromkeys((*validation_views,*layout_views)))
    if len(validation_views)>2:
        raise ValueError('转角和换材复核合计可指定最多两个辅助机位')
    if validation_views:
        _registered_views(workspace,evidence,(spec['view'],*validation_views),spec['region'])
    generated = search_material_repair(workspace,working,package,team,
        dict(task_map=scoped['task_map'],search=dict(material_repair=spec)),candidate_limit=limit)
    candidates = {f'trial_{index}':row for index,row in enumerate(generated['candidates'],1)}
    objective = spec.get('objective','placement')
    retention = MIN_RETAINED_SUPPORT if objective=='placement' else MATERIAL_PIXEL_RETENTION
    result = dict(generated,candidates=[],selection=dict(trials=[],recommended=[],minimum_retained_support=retention))
    if validation_views:
        result['validation_views'] = list(validation_views)
        result['comparisons'] = {}
    with ExitStack() as cleanup:
        if candidates:
            destination = _destination(workspace,dict(output=
                f'nbt_models/_workspaces/reference-reviews/authoring-material-{uuid4().hex}'))
            destination.mkdir(parents=True)
            cleanup.callback(rmtree,destination)
            if validation_views:
                measured = _preview_trials(workspace,destination,evidence,generated,candidates,
                                           validation_views=validation_views)
                if objective=='joint':
                    per_view = {view:qualify_joint_trials(candidates,capture['measurements'][0],primary=view==spec['view'],view=view)
                                for view,(capture,_) in measured.items()}
                    trials,recommended = combine_joint_trials(candidates,per_view)
                else:
                    per_view = {view:qualify_trials(candidates,comparison['measurements'][0],original=original,
                                                   primary=view==spec['view'],view=view)[0]
                                for view,(comparison,original) in measured.items()}
                    trials,recommended = combine_view_trials(candidates,per_view)
                result['comparisons'] = {view:dict(report=comparison['report'],sha256=comparison['report_sha256'])
                                         for view,(comparison,_) in measured.items()}
                result['comparison'] = result['comparisons'][spec['view']]
                primary_comparison = measured[spec['view']][0]
            else:
                comparison = _preview_trials(workspace,destination,evidence,generated,candidates)
                if objective=='joint':
                    scoped_trial = qualify_joint_trials(candidates,comparison['measurements'][0],primary=True)
                    trials,recommended = combine_joint_trials(candidates,{spec['view']:scoped_trial})
                else:
                    trials,recommended = qualify_trials(candidates,comparison['measurements'][0])
                result['comparison'] = dict(report=comparison['report'],sha256=comparison['report_sha256'])
                primary_comparison = comparison
            if 'layout' in generated:
                comparisons = {name:row[0] for name,row in measured.items()} if validation_views else None
                layout = check_material_layout(workspace,primary_comparison,generated['layout'],candidates,
                                               comparisons=comparisons)
                recommended = prefer_complete_boundaries(trials,layout,objective)
            status = ('candidates_ready' if recommended else 'evidence_incomplete'
                      if all(row['status']=='incomplete_common_evidence' for row in trials) else 'no_improvement')
            result.update(status=status,candidates=[candidates[key] for key in recommended],
                          selection=dict(trials=trials,recommended=recommended,
                                         minimum_retained_support=retention))
        with index_lock(workspace,folder,timeout=15):
            current,replayed = _current(workspace,file,request,session,ACTION)
            if replayed is not None:
                return replayed
            run,scoped,package,team,checkpoint,evidence = current
            if generated['task_revisions']!={key:task['revision'] for key,task in team['tasks'].items()}:
                protocol.error('SUPERVISION_PROPOSAL_CHANGED','试拍期间执行提案已变化')
            check_evidence(workspace,package,checkpoint,evidence)
            protocol.receipt(workspace,run,ACTION,scoped,result)
            atomic(file,protocol.canonical(run))
        cleanup.pop_all()
    return result
