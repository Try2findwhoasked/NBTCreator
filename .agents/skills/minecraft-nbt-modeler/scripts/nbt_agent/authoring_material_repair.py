"""Generate a scoped material repair from visible texture-distribution errors."""
from collections import defaultdict
from heapq import heappop, heappush

from nbt_agent import protocol
from nbt_agent.authoring_alignment_repair import _replay
from nbt_agent.authoring_detail_candidates import rebase_detail_candidate
from nbt_agent.authoring_supervision import MAX_PATCHES
from nbt_building.missing_detail_repair import _connected_components
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict, value_at
from nbt_model import AIR_NAMES, state
from nbt_project.authoring_runs import identifier
from nbt_review.authoring_supervision import _checkpoint, check_evidence, read_diagnostics
from nbt_review.detail_diagnostics import _scale
from nbt_review.detail_level import PLACEMENT_METHOD, PROJECTED_SCALES, lighting_basis
from nbt_review.material_layout import (
    CORNER_METHOD, FOLD_METHOD, METHOD as LAYOUT_METHOD, folded_edges, layout_errors, layout_faces,
    layout_position_sets, layout_sha256, material_names, visible_layout, visible_layout_views,
)
from nbt_review.material_review import COLOR_METRIC, JOINT_METRIC, _cohort_measure, checked_material_geometry
from nbt_registry import effective


def material_palette(raw):
    if (not isinstance(raw,list) or not 1<=len(raw)<=16 or any(not isinstance(pair,list) or len(pair)!=2
            or any(not isinstance(value,str) for value in pair) for pair in raw)):
        raise ValueError('换材搜索需要一至十六项显式的 [当前状态, 目标状态]')
    allowed = {tuple(state(value) for value in pair) for pair in raw}
    if len(allowed)!=len(raw):
        raise ValueError('授权换材不能重复')
    pos = (0,0,0)
    for before,after in allowed:
        geometry,_ = checked_material_geometry({pos:before},{pos:after})
        if before==after or before in AIR_NAMES or after in AIR_NAMES or geometry!='shape_equivalent':
            raise ValueError('授权换材须保留已验证的占用及薄件轮廓')
    return allowed


def layout_view_ids(layout,primary):
    if not isinstance(layout,dict):
        raise ValueError('材质边界需要一个布局对象')
    if 'views' not in layout:
        return ()
    values = layout['views']
    if 'faces' not in layout or not isinstance(values,list) or not 1<=len(values)<=2:
        raise ValueError('转角边界可补充一至两个已登记机位')
    views = tuple(identifier(value) for value in values)
    if primary in views or len(set(views))!=len(views):
        raise ValueError('转角辅助机位须各不相同且不重复主机位')
    return tuple(sorted(views))


def _material_observations(inputs,region,band,objective,substitutions):
    reference,observed,view,valid = inputs
    scored = _cohort_measure(reference,[observed],[dict(id='checkpoint',eligible=True)],valid,region,view,
                             _scale(view),[band],objective,placement_targets=substitutions)
    if objective in ('color','joint'):
        scope = scored['color_scope']
        profile = next(iter(scored['profiles']),{})
        rows = [dict(row,delta=row['error']) for row in profile.get('block_errors',[]) if row['error']>0]
        details = dict(before=dict(scope,color_error=profile.get('color_error')),shared_color_mask=scope.get('shared_mask'))
        gap = scope.get('reason')
        code = 'MATERIAL_REPAIR_VISIBLE_COLOR_REQUIRED'
        if objective=='joint':
            texture = next(iter(profile.get('texture',[])),{})
            matches = {tuple(row['position']):row for row in texture.get('block_errors',[])}
            rows = [dict(row,delta=row['error'],texture_error=kind['error'],texture_samples=kind['samples'])
                    for row in profile.get('block_errors',[]) if (kind:=matches.get(tuple(row['position'])))
                    and (row['error']>0 or kind['error']>0)]
            details['before']['texture_error'] = texture.get('error')
            details['texture_scopes'] = scored['texture_scopes']
            gap = gap or next((entry['reason'] for entry in scored['texture_scopes'] if entry['reason']),None)
            code = 'MATERIAL_REPAIR_JOINT_EVIDENCE_REQUIRED'
        return rows,details,gap,code

    profile, = scored['profiles']
    measured, = profile['bands']
    placement = measured.get('placement',{})
    details = dict(before=dict(measured,placement={k:v for k,v in placement.items() if k not in (
        'hotspots','supported_positions')}),shared_band_mask=scored['shared_band_masks'][0]['sha256'])
    gap = measured.get('coverage_gap') or placement.get('coverage_gap')
    return placement.get('hotspots',[]),details,gap,'MATERIAL_REPAIR_VISIBLE_CONTRAST_REQUIRED'


def _view_observations(view_rows):
    best = {}
    for view,rows in view_rows.items():
        for row in rows:
            pos = tuple(row['position'])
            prior = best.get(pos)
            if prior is None or (abs(row['delta'])*row['samples'],row.get('texture_error',0)) > (
                    abs(prior['delta'])*prior['samples'],prior.get('texture_error',0)):
                best[pos] = dict(row,view=view)
    return list(best.values())


def select_repair_positions(observations, substitutions, budget, *, seed=None):
    """Spend a smaller budget on face-connected edits around the strongest errors."""
    weights = {tuple(row['position']):abs(row['delta'])*row['samples'] for row in observations}
    by_pair = defaultdict(list)
    for p in weights:
        by_pair[substitutions[p]].append(p)
    groups = [set(group) for points in by_pair.values() for group in _connected_components(points)]
    groups.sort(key=lambda group: (seed not in group,-max(weights[p] for p in group),min(group)))
    selected = []
    for group in groups:
        start = seed if seed in group else min(group,key=lambda p:(-weights[p],p))
        frontier = [(-weights[start],start)]
        group.remove(start)
        while frontier and len(selected)<budget:
            _,p = heappop(frontier)
            selected.append(p)
            x,y,z = p
            for neighbor in ((x-1,y,z),(x+1,y,z),(x,y-1,z),(x,y+1,z),(x,y,z-1),(x,y,z+1)):
                if neighbor in group:
                    group.remove(neighbor)
                    heappush(frontier,(-weights[neighbor],neighbor))
        if len(selected)==budget:
            break
    return selected


def repair_position_sets(observations, substitutions, budget, limit):
    """Keep the original choice, then prefer distinct connected alternatives."""
    first = select_repair_positions(observations,substitutions,budget)
    portfolio = [frozenset(first)]
    if limit==1 or len(first)==len(observations):
        return portfolio
    weights = {tuple(row['position']):abs(row['delta'])*row['samples'] for row in observations}
    positions = sorted(weights)
    strongest = sorted(positions,key=lambda p:(-weights[p],p))[:8]
    seeds = list(dict.fromkeys([*strongest,positions[0],positions[len(positions)//2],positions[-1]]))
    options = {frozenset(select_repair_positions(observations,substitutions,budget,seed=p)) for p in seeds}
    options.discard(portfolio[0])
    while options and len(portfolio)<limit:
        choice = min(options,key=lambda patch:(max(len(patch&prior) for prior in portfolio),
                     -sum(weights[p] for p in sorted(patch)),sorted(patch)))
        options.remove(choice)
        portfolio.append(choice)
    return portfolio


def joint_position_sets(observations,substitutions,budget,limit):
    color = repair_position_sets(observations,substitutions,budget,limit)
    texture = repair_position_sets([dict(row,delta=row['texture_error'],samples=row['texture_samples'])
                                   for row in observations],substitutions,budget,limit)
    merged = [choice for pair in zip(color,texture) for choice in pair]
    return list(dict.fromkeys([*merged,*color,*texture]))[:limit]


def search_material_repair(workspace,working,package,team,request,*,candidate_limit=1):
    mode = 'material_repair'
    spec = request['search'][mode]
    required = {'checkpoint_sha256','evidence_sha256','region','view','palette','max_writes'}
    if (set(request['search'])!={mode} or not isinstance(spec,dict)
            or not required<=spec.keys()<=required|{'band','objective','layout'}
            or 'feedback' in request or 'limits' in request):
        raise ValueError('换材搜索需要当前检查点、已登记证据、机位、区域、授权材质与写位额度')
    objective = spec.get('objective','placement')
    faces = layout_faces(spec['layout']) if 'layout' in spec else ()
    if objective not in ('placement','color','joint') or (objective=='color' and 'band' in spec):
        raise ValueError('换材搜索可使用卷积位置、色差或联合目标。单独色差无须频带')
    band = spec.get('band',[.5,1])
    if (not isinstance(band,list) or any(type(value) not in (int,float) for value in band)
            or band not in [list(pair) for pair in zip(PROJECTED_SCALES,PROJECTED_SCALES[1:])]):
        raise ValueError('换材搜索需要可量测的投影频带')
    limit = min(MAX_PATCHES,working.limits['max_written_positions'])
    budget = spec['max_writes']
    if type(budget) is not int or not 1<=budget<=limit:
        raise ValueError('换材预算超过工作模型写入上限')
    palette = material_palette(spec['palette'])
    region_id,view_id = identifier(spec['region']),identifier(spec['view'])
    extras = layout_view_ids(spec.get('layout',{}),view_id)
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={region_id}:
        raise ValueError('将换材区域映射到一个当前执行任务')
    key = identifier(mapping[region_id])
    task = team['tasks'].get(key)
    if task is None:
        raise ValueError('换材搜索需要当前执行任务')
    checkpoint = _checkpoint(team,spec)
    evidence = checkpoint.get('evidence')
    if not evidence or evidence['sha256']!=spec['evidence_sha256']:
        protocol.error('EVIDENCE_INVALID','换材搜索需要当前检查点的实图证据')
    inputs = {}
    check_evidence(workspace,package,checkpoint,evidence,verify_levels=True,projected_inputs=inputs)
    diagnostics = {row['view']:(row,target) for _,row,target,_ in read_diagnostics(workspace,evidence)}
    reports,regions = {},{}
    for name in (view_id,*extras):
        report,target = diagnostics.get(name,(None,None))
        region = next((row for row in (report or {}).get('regions',()) if row['id']==region_id),None)
        if not (target and target.get('kind')!='concept' and name in inputs and region and 'projected_crop' in region):
            protocol.error('EVIDENCE_INVALID','换材需要当前机位、独立目标 SNBT 和自动投影区域')
        reports[name],regions[name] = report,region
    region = regions[view_id]
    revisions = {name:row['revision'] for name,row in team['tasks'].items()}
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  checkpoint_sha256=checkpoint['sha256'],evidence_sha256=evidence['sha256'],view=view_id,
                  region=region_id,band=band,method=PLACEMENT_METHOD,candidates=[],issues=[],
                  proposal_created=False,approval_created=False)
    if objective=='color':
        result.pop('band')
        result.update(objective=objective,method=COLOR_METRIC)
    elif objective=='joint':
        result.update(objective=objective,method=JOINT_METRIC)

    def finish(status,issue=None):
        working._unchanged()
        if issue:
            result['issues'].append(issue)
        return dict(result,status=status)

    for name,report in reports.items():
        if lighting_basis(report['reference_input'],report['candidate_input'])!='same_render_lighting':
            return finish('evidence_incomplete',dict(code='MATERIAL_REPAIR_LIGHTING_MISMATCH',
                          **({'view':name} if extras else {})))
        if any(frame.block_states is None for frame in inputs[name][:2]):
            return finish('evidence_incomplete',dict(code='MATERIAL_REPAIR_MODELED_SOURCE_REQUIRED'))
    if extras and len({(report.get('geometry_surface','atlas'),inputs[name][2].get('layer','all'))
                       for name,report in reports.items()})!=1:
        protocol.error('EVIDENCE_INVALID','转角拼接的几何表面和方块图层须一致')
    reference,observed,view,valid = inputs[view_id]
    area = dict(zip(('lo','hi'),region['bounds'],strict=True))
    substitutions = {}
    blocked = 0
    for pos,before in observed.block_states.items():
        if not inside(pos,area) or not inside(pos,task['read_box']):
            continue
        after = reference.block_states.get(pos)
        if (before,after) not in palette:
            continue
        if (not inside(pos,task['write_box']) or not any(inside(pos,grant) for grant in package['write_boxes'])
                or any(inside(pos,grant) for grant in package['protected_boxes'])):
            blocked += 1
            continue
        substitutions[pos] = (before,after)
    result.update(authorized_positions=len(substitutions),blocked_positions=blocked)
    if not substitutions:
        return finish('infeasible' if blocked else 'no_change_needed',
                      dict(code='MATERIAL_REPAIR_OUTSIDE_WRITE') if blocked else None)
    rows,details,gap,code = _material_observations(inputs[view_id],region,band,objective,substitutions)
    result.update(details)
    if extras:
        by_view = {view_id:rows}
        for name in extras:
            by_view[name] = _material_observations(inputs[name],regions[name],band,objective,substitutions)[0]
        rows = _view_observations(by_view)
    result['confirmed_positions'] = len(rows)
    if not rows:
        return finish('evidence_incomplete',dict(code=code,reason=gap or 'no_confirmed_residual'))
    current,patches,owners = _replay(working,team,checkpoint)
    if faces:
        if extras:
            cohort = {}
            for name in reports:
                ref,old,meta,mask = inputs[name]
                cohort[name] = (ref,old,mask,regions[name],meta)
            edges,corners,coverage = visible_layout_views(cohort,faces)
        else:
            edges,corners = visible_layout(reference,observed,valid,region,view,faces)
        goal = material_names(edges,reference.block_states)
        initial = material_names(edges,observed.block_states)
        visible_rows = [row for row in rows if tuple(row['position']) in initial]
        proposed = {p:effective(substitutions[p][1])[0] for p in substitutions if p in initial}
        choices,search_kind = layout_position_sets(visible_rows,edges,goal,initial,proposed,budget,candidate_limit,
                                                   faces=faces)
        result['layout'] = dict(method=LAYOUT_METHOD,search=search_kind,known_half_edges=len(edges),
            edge_sha256=layout_sha256(edges,corners),before=layout_errors(edges,faces,goal,initial,{}),
            excluded_positions=len(rows)-len(visible_rows))
        if extras:
            primary_report = reports[view_id]
            result['layout'].update(views=list(reports),surface_half_cells=coverage,
                source_pair=[primary_report[key]['source_sha256'] for key in ('reference_input','candidate_input')])
        if len(faces)==1:
            result['layout']['face'] = faces[0]
        else:
            folds = folded_edges(edges)
            corner_positions = {pos for pos,_,_ in corners}|{pos for pair,_ in folds for pos in pair}
            result['layout'].update(method=FOLD_METHOD if folds else CORNER_METHOD,faces=list(faces),
                known_corner_half_edges=len(corners)+len(folds),corner_positions=[list(p) for p in sorted(corner_positions)])
            if folds:
                result['layout']['known_fold_material_half_edges'] = len(folds)
            if not corner_positions:
                return finish('evidence_incomplete',dict(code='MATERIAL_LAYOUT_CORNER_EVIDENCE_REQUIRED'))
        if not choices:
            return finish('evidence_incomplete',dict(code='MATERIAL_LAYOUT_BOUNDARY_EVIDENCE_REQUIRED'))
    else:
        choose = joint_position_sets if objective=='joint' else repair_position_sets
        choices = choose(rows,substitutions,budget,candidate_limit)
    result['unconfirmed_positions'] = len(substitutions)-len(rows)
    result['budget_deferred_positions'] = len(rows)-len(choices[0])-(result['layout']['excluded_positions'] if faces else 0)
    for positions in choices:
        values = {}
        for pos in sorted(positions):
            before,after = substitutions[pos]
            actual,wall = value_at(current.model,current.walls,pos)
            if actual!=before or owners.get(pos,key)!=key:
                protocol.error('EVIDENCE_INVALID','实图中的换材位置与当前执行提案不一致')
            values[pos] = [after,wall]
        try:
            candidate,status,issue = rebase_detail_candidate(working,package,team,checkpoint,key,current,patches,
                owners,values,budget_code='MATERIAL_REPAIR_PROPOSAL_BUDGET')
        except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
            status,issue,candidate = 'infeasible',dict(code=failure.kind if isinstance(failure,ChangePolicyError)
                                                       else failure.code),None
        if status!='candidates_ready':
            if issue:
                result['issues'].append(issue)
            elif candidate and len(choices)==1:
                result.update(candidate)
            continue
        candidate['visual_observations'] = [row for row in rows if tuple(row['position']) in values]
        if faces:
            candidate['layout'] = dict(result['layout'],
                after=layout_errors(edges,faces,goal,initial,{p:proposed[p] for p in values}))
        candidate['candidate_sha256'] = protocol.fingerprint(mode,[
            package['source_binding'],package['revision'],team['fence'],revisions,spec,candidate])
        result['candidates'].append(candidate)
    check_evidence(workspace,package,checkpoint,evidence)
    return finish('candidates_ready' if result['candidates'] else status)
