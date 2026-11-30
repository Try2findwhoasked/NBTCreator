"""Turn reference-matched moves, missing blocks and shapes into scoped proposal patches."""
from copy import copy

from nbt_agent import protocol
from nbt_agent.authoring_detail_candidates import rebase_detail_candidate
from nbt_agent.authoring_supervision import MAX_PATCHES
from nbt_composition.large_assembly import _workspace_path
from nbt_composition.object_scene import inside
from nbt_composition.working_model import ModelConflict, model_hash, value_at
from nbt_composition.change_policy import ChangePolicyError
from nbt_building.excess_detail_repair import excess_positions, plan_excess_values, removal_support_issue
from nbt_building.detail_shape_repair import plan_shape_values, shape_changes_in_region
from nbt_building.missing_detail_repair import missing_positions, plan_missing_values, restored_support_issue
from nbt_model import AIR, AIR_NAMES
from nbt_project.authoring_runs import identifier
from nbt_project.batches import sha
from nbt_refine import read_master
from nbt_registry import effective
from nbt_review.authoring_supervision import _checkpoint, check_evidence, read_diagnostics
from nbt_review.blind_review import _render
from nbt_review.detail_diagnostics import MAX_SHIFT_BLOCKS
from nbt_review.local_alignment import METHOD, component_key, movement_key, translated_components


def plan_alignment_values(model,walls,reference,target_walls,components,*,readable,writable,backfill=None):
    sources,destinations,movements = set(),{},[]
    for offset,old,new in components:
        if not all(readable(p) for p in old|new):
            return {},[],dict(code='ALIGNMENT_REPAIR_OUTSIDE_READ')
        if sources&new or destinations.keys()&old:
            return {},[],dict(code='ALIGNMENT_REPAIR_OVERLAPPING_COMPONENTS')
        sources.update(new)
        for p in sorted(old):
            origin = tuple(c+d for c,d in zip(p,offset,strict=True))
            carried = value_at(model,walls,origin)
            if carried[0] in AIR_NAMES or carried!=value_at(reference,target_walls,p):
                return {},[],dict(code='ALIGNMENT_REPAIR_COMPONENT_CHANGED',position=list(origin))
            destinations[p] = carried
        movements.append(dict(translation=[-v for v in offset],blocks=len(old)))
    values = {}
    backfill = backfill or {}
    for p in sorted(sources|destinations.keys()):
        before = value_at(model,walls,p)
        after = destinations.get(p,backfill.get(p,[AIR,False]))
        if p not in sources and before[0] not in AIR_NAMES:
            return {},[],dict(code='ALIGNMENT_REPAIR_DESTINATION_OCCUPIED',position=list(p))
        if after!=value_at(reference,target_walls,p):
            return {},[],dict(code='ALIGNMENT_REPAIR_REFERENCE_CONFLICT',position=list(p))
        if after!=before:
            if not writable(p):
                return {},[],dict(code='ALIGNMENT_REPAIR_OUTSIDE_WRITE',position=list(p))
            values[p] = after
    return values,movements,None


def _bound_model(path,digest):
    if sha(path)!=digest:
        protocol.error('EVIDENCE_INVALID','局部位移使用的制作源已变化')
    model,walls = read_master(path)
    if sha(path)!=digest:
        protocol.error('EVIDENCE_INVALID','读取期间局部位移使用的制作源已变化')
    return model,walls


def _replay(working,team,checkpoint):
    patches,owners = {},{}
    for key,digest in checkpoint['proposals'].items():
        proposal = team['tasks'][key]['proposal']
        if not proposal or proposal['sha256']!=digest:
            protocol.error('SUPERVISION_PROPOSAL_CHANGED','检查点中的执行提案已变化')
        for row in proposal['patches']:
            p = tuple(row['pos'])
            patches[p],owners[p] = row,key
    current = copy(working)
    if patches:
        current.patch(list(patches.values()))
    if model_hash(current.model,current.walls)!=checkpoint['model_sha256']:
        protocol.error('EVIDENCE_INVALID','当前检查点的完整模型未能从执行提案复现')
    return current,patches,owners


def alignment_confirmations(alignments):
    """Join complete observations of the same component without pooling partial silhouettes."""
    coverage = None
    for view,alignment in alignments:
        if alignment['truncated']:
            return {},'ALIGNMENT_REPAIR_COMPONENTS_TRUNCATED'
        records = alignment['translations']
        if not records or any(row['basis']!='modeled_blocks' for row in records):
            return {},'ALIGNMENT_REPAIR_MODELED_COMPONENTS_REQUIRED'
        indexed = {movement_key(row):row['visual_confirmation'] for row in records}
        if len(indexed)!=len(records) or (coverage is not None and coverage.keys()!=indexed.keys()):
            return {},'ALIGNMENT_REPAIR_COMPONENTS_DISAGREE'
        if coverage is None:
            coverage = {key:[] for key in indexed}
        for key,status in indexed.items():
            if status=='confirmed':
                coverage[key].append(view)
    if not coverage or not all(coverage.values()):
        return {},'ALIGNMENT_REPAIR_VISIBLE_CONFIRMATION_REQUIRED'
    return coverage,None


def shape_finish_values(values,shape_positions,reference,palette):
    """Authorize material changes against the already corrected shape state."""
    def identity(state):
        name,properties = effective(state)
        return name,tuple(sorted(properties.items()))

    allowed = {(identity(before),identity(after)) for before,after in palette}
    updates,records = {},[]
    for pos in sorted(shape_positions):
        value,wall = values[pos]
        expected = reference.get(pos)
        before,after = identity(value),identity(expected)
        if before==after or (before,after) not in allowed:
            continue
        updates[pos] = [expected,wall]
        records.append(dict(position=list(pos),shape_only_state=value,finished_state=expected))
    return updates,records


def search_alignment_repair(workspace,working,package,team,request,*,finish_palette=()):
    search = request['search']
    allowed = {'missing_repair','alignment_repair','shape_repair','reference_repair','excess_repair'}
    modes = search.keys()&allowed
    mode = next(iter(modes)) if len(modes)==1 else None
    spec = search.get(mode)
    required = {'checkpoint_sha256','evidence_sha256','region','max_writes'}
    optional = {'remove_excess'} if mode=='reference_repair' else set()
    if (set(search)!={mode} or not isinstance(spec,dict)
            or spec.keys()-required-optional not in ({'view'},{'views'}) or not required<=spec.keys()
            or type(spec.get('remove_excess',False)) is not bool
            or 'feedback' in request or 'limits' in request):
        raise ValueError('Detail repair needs current evidence, registered views, a region and a repair write budget')
    fill = mode in ('missing_repair','reference_repair')
    move = mode in ('alignment_repair','reference_repair')
    reshape = mode in ('shape_repair','reference_repair')
    erase = mode=='excess_repair' or spec.get('remove_excess',False)
    raw_views = [spec['view']] if 'view' in spec else spec['views']
    if not isinstance(raw_views,list) or not 1<=len(raw_views)<=4:
        raise ValueError('Alignment repair needs one to four registered views')
    view_ids = [identifier(view) for view in raw_views]
    if len(set(view_ids))!=len(view_ids):
        raise ValueError('Alignment repair views must be unique')
    region_id = identifier(spec['region'])
    mapping = request['task_map']
    if not isinstance(mapping,dict) or set(mapping)!={region_id}:
        raise ValueError('Map the alignment region to its active execution task')
    key = identifier(mapping[region_id])
    task = team['tasks'].get(key)
    if task is None:
        raise ValueError('Alignment repair requires an active execution task')
    limit = min(MAX_PATCHES,working.limits['max_written_positions'])
    if type(spec['max_writes']) is not int or not 1<=spec['max_writes']<=limit:
        raise ValueError('Alignment repair write budget exceeds the source limit')
    checkpoint = _checkpoint(team,spec)
    evidence = checkpoint.get('evidence')
    if not evidence or evidence['sha256']!=spec['evidence_sha256']:
        protocol.error('EVIDENCE_INVALID','复位搜索需要当前检查点的诊断证据')
    observed_reference = {} if fill else None
    observed_shapes = {} if reshape else None
    observed_fixtures = {} if reshape else None
    observed_outlines = {} if reshape else None
    observed_additions = {} if erase else None
    check_evidence(workspace,package,checkpoint,evidence,verify_levels=True,visible_reference=observed_reference,
                   visible_shapes=observed_shapes,visible_fixtures=observed_fixtures,visible_outlines=observed_outlines,
                   visible_additions=observed_additions)
    available = {report['view']:(report,target) for _,report,target,_ in read_diagnostics(workspace,evidence)}
    alignments,selected = [],[]
    for view in view_ids:
        report,target = available.get(view,(None,None))
        if not report or not target or target.get('kind')=='concept':
            protocol.error('EVIDENCE_INVALID','每个复位机位都需要工作包已授权的独立目标 SNBT')
        region = next((row for row in report['regions'] if row['id']==region_id),None)
        if not region or (move and report.get('local_alignment_method')!=METHOD):
            protocol.error('EVIDENCE_INVALID','每个修复机位都需要当前模型诊断和同名区域')
        if move:
            alignments.append((view,region['local_alignment']))
        selected.append((report,target,region['bounds']))
    # The evidence gate already checked that selected targets belong to the
    # same frozen source and that each view uses identical world bounds.
    report,target,bounds = selected[0]
    revisions = {name:row['revision'] for name,row in team['tasks'].items()}
    result = dict(package_id=package['id'],package_revision=package['revision'],task_revisions=revisions,
                  checkpoint_sha256=checkpoint['sha256'],evidence_sha256=evidence['sha256'],
                  views=view_ids,region=region_id,candidates=[],issues=[],proposal_created=False,approval_created=False)
    if 'view' in spec:
        result['view'] = view_ids[0]

    def finish(status,issue=None):
        working._unchanged()
        if issue:
            result['issues'].append(issue)
        return dict(result,status=status)

    if fill:
        if any(region_id not in observed_reference[view] for view in view_ids):
            return finish('evidence_incomplete',dict(code='MISSING_REPAIR_OCCUPANCY_EVIDENCE_REQUIRED'))
    if erase and any(region_id not in observed_additions[view] for view in view_ids):
        return finish('evidence_incomplete',dict(code='EXCESS_REPAIR_OCCUPANCY_EVIDENCE_REQUIRED'))
    target_render = _render(workspace,{name:target[name] for name in ('manifest','sha256')})
    reference,target_walls = _bound_model(target_render['source'],report['reference_input']['source_sha256'])
    source = checkpoint['candidate']
    observed,observed_walls = _bound_model(_workspace_path(workspace,source['source']),source['source_sha256'])
    components = translated_components(reference.blocks,observed.blocks,bounds,MAX_SHIFT_BLOCKS)
    coverage,component_keys = {},[]
    area = dict(zip(('lo','hi'),bounds,strict=True))
    # A moved contour inside one shared voxel is a shape observation. Only
    # use a contour-only report as a possible whole-block move when the
    # modeled occupancy also changes on both sides.
    possible_move = (any(row['translations'] for _,row in alignments)
        and all(any(inside(p,area) for p in model.blocks.keys()-other.blocks.keys())
                for model,other in ((reference,observed),(observed,reference))))
    if move and (not fill or components or possible_move or any(row['truncated'] for _,row in alignments)):
        coverage,issue = alignment_confirmations(alignments)
        if issue:
            return finish('evidence_incomplete',dict(code=issue))
        component_keys = [component_key(*row) for row in components]
        if len(component_keys)!=len(coverage) or set(component_keys)!=coverage.keys():
            protocol.error('EVIDENCE_INVALID','复位所用的移位构件与诊断不一致')
    original_parts = set().union(*(old for _,old,_ in components))
    displaced_parts = set().union(*(new for _,_,new in components))
    vacated = displaced_parts-original_parts if move else set()
    missing = missing_positions(reference.blocks,observed.blocks,bounds,MAX_SHIFT_BLOCKS,
                                components=components,vacated=vacated) if fill else set()
    shapes = shape_changes_in_region(reference.blocks,observed.blocks,bounds,original_parts|displaced_parts) if reshape else {}
    excess = excess_positions(reference.blocks,observed.blocks,bounds,components) if erase else set()
    positions = missing|shapes.keys()|excess
    if move:
        positions |= original_parts|displaced_parts
    if not positions:
        return finish('no_change_needed')
    current,patches,owners = _replay(working,team,checkpoint)

    def readable(p):
        return inside(p,task['read_box']) and any(inside(p,grant) for grant in package['read_boxes'])

    def writable(p):
        return (inside(p,task['write_box']) and any(inside(p,grant) for grant in package['write_boxes'])
                and not any(inside(p,grant) for grant in package['protected_boxes']))

    if any(value_at(current.model,current.walls,p)!=value_at(observed,observed_walls,p) for p in positions):
        protocol.error('EVIDENCE_INVALID','检查点中待修的方块或墙层与局部制作源不一致')
    if any(owners.get(p,key)!=key for p in excess):
        return finish('infeasible',dict(code='EXCESS_REPAIR_OTHER_TASK'))
    values,groups,movements,excess_groups = {},[],[],[]
    if fill:
        visible = {p:[view for view in view_ids if p in observed_reference[view][region_id]] for p in missing}
        values,groups,issue = plan_missing_values(current.model,current.walls,reference,target_walls,missing,visible,
                                                 readable=readable,writable=writable,vacated=vacated)
        result['missing_components'] = groups
        if issue:
            status = 'evidence_incomplete' if issue['code']=='MISSING_REPAIR_VISIBLE_CONFIRMATION_REQUIRED' else 'infeasible'
            return finish(status,issue)
    if move:
        alignment,movements,issue = plan_alignment_values(current.model,current.walls,reference,target_walls,
            components,readable=readable,writable=writable,backfill=values)
        if issue:
            return finish('infeasible',issue)
        values.update(alignment)
    if shapes:
        types = {'outline' if 'outline' in row else 'fixture' if 'boxes' in row else 'occupancy'
                 for row in shapes.values() if not row.get('unverified')}
        samples = {}
        for kind,evidence_by_view in (('occupancy',observed_shapes),('fixture',observed_fixtures),
                                     ('outline',observed_outlines)):
            if kind in types and any(region_id not in evidence_by_view[view] for view in view_ids):
                return finish('evidence_incomplete',dict(code=f'SHAPE_REPAIR_{kind.upper()}_EVIDENCE_REQUIRED'))
            samples[kind] = {view:evidence_by_view[view][region_id] for view in view_ids
                             if region_id in evidence_by_view[view]}
        shape_values,shape_repairs,issue = plan_shape_values(current.model,current.walls,reference,shapes,
                                                            samples['occupancy'],fixture_views=samples['fixture'],
                                                            outline_views=samples['outline'],readable=readable,
                                                            writable=writable)
        result['shape_repairs'] = shape_repairs
        if issue:
            status = 'evidence_incomplete' if issue['code'] in (
                'SHAPE_REPAIR_VISIBLE_CONFIRMATION_REQUIRED','SHAPE_REPAIR_GEOMETRY_UNVERIFIED') else 'infeasible'
            return finish(status,issue)
        values.update(shape_values)
    if excess:
        visible = {p:[view for view in view_ids if p in observed_additions[view][region_id]] for p in excess}
        removals,excess_groups,issue = plan_excess_values(current.model,reference,excess,visible,
                                                       readable=readable,writable=writable)
        result['excess_components'] = excess_groups
        if issue:
            status = 'evidence_incomplete' if issue['code']=='EXCESS_REPAIR_VISIBLE_CONFIRMATION_REQUIRED' else 'infeasible'
            return finish(status,issue)
        values.update(removals)
    if len(values)>spec['max_writes']:
        return finish('budget_exhausted',dict(code=f'{mode.upper()}_WRITE_BUDGET',required_writes=len(values)))
    if excess and (issue:=removal_support_issue(current.model,values,working.context.get('start'))):
        return finish('infeasible',issue)
    if (fill or reshape) and (issue:=restored_support_issue(current.model,values,working.context.get('start'))):
        return finish('infeasible',issue)
    try:
        wall_repairs = [p for p,row in shapes.items() if 'outline' in row]
        candidate,status,issue = rebase_detail_candidate(working,package,team,checkpoint,key,current,patches,
            owners,values,budget_code=f'{mode.upper()}_PROPOSAL_BUDGET',required_walls=wall_repairs)
    except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
        code = failure.kind if isinstance(failure,ChangePolicyError) else failure.code
        summary = dict(code=code)
        if code in ('DETAIL_CHECK_FAILED','WALL_UPDATE_UNVERIFIED'):
            summary['details'] = failure.details
        return finish('infeasible',summary)
    if status!='candidates_ready':
        result.update(candidate or {})
        return finish(status,issue)
    if fill:
        candidate['missing_components'] = groups
    if reshape:
        candidate['shape_repairs'] = result.get('shape_repairs',[])
    if erase:
        candidate['excess_components'] = excess_groups
    if move:
        for movement,identity in zip(movements,component_keys,strict=True):
            movement['confirmed_views'] = coverage[identity]
        candidate['movements'] = movements
    candidate['candidate_sha256'] = protocol.fingerprint(mode,[
        package['source_binding'],package['revision'],team['fence'],revisions,spec,candidate])
    result['candidates'].append(candidate)
    if finish_palette:
        updates,finishes = shape_finish_values(values,shapes,reference,finish_palette)
        result['finish_trial'] = dict(status='no_eligible_finishes',candidate=None,positions=finishes)
        if updates:
            try:
                alternate,alternate_status,issue = rebase_detail_candidate(working,package,team,checkpoint,key,current,
                    patches,owners,values|updates,budget_code='SHAPE_FINISH_PROPOSAL_BUDGET',required_walls=wall_repairs)
            except (protocol.ProtocolError,ModelConflict,ChangePolicyError) as failure:
                alternate,alternate_status = None,'infeasible'
                issue = dict(code=failure.kind if isinstance(failure,ChangePolicyError) else failure.code)
            if alternate_status=='candidates_ready':
                finished = dict(candidate,**alternate)
                finished['finish_repairs'] = finishes
                finished['shape_repairs'] = [dict(row,material_preserved=False)
                    if tuple(row['position']) in updates else row for row in candidate['shape_repairs']]
                finished['candidate_sha256'] = protocol.fingerprint(mode+'-finish',[
                    package['source_binding'],package['revision'],team['fence'],revisions,spec,finished])
            else:
                finished = None
            result['finish_trial'] = dict(status=alternate_status,candidate=finished,positions=finishes,issue=issue)
    return finish('candidates_ready')
