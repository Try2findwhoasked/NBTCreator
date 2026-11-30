"""Trial-render a reference repair before the execution task submits its proposal."""

from contextlib import ExitStack
from shutil import rmtree
from uuid import uuid4

import numpy as np

from nbt_agent import protocol
from nbt_agent.authoring_alignment_repair import search_alignment_repair
from nbt_agent.authoring_followup import _current
from nbt_agent.authoring_material_preview import _registered_views, capture_trial_views
from nbt_agent.authoring_shape_finish import finish_options, measure_finish
from nbt_composition.object_scene import atomic
from nbt_project.authoring_runs import identifier, open_baseline
from nbt_project.prompts import index_lock
from nbt_review.authoring_supervision import check_evidence
from nbt_review.detail_diagnostics import _bytes, _capture, _destination, _valid_pixels, compare_detail, verified_regions
from nbt_review.detail_relief import PLACEMENT_OBJECTIVE, TOLERANCE_BLOCKS
from nbt_review.repair_appearance import appearance_guard, inspect_repair_appearance


ACTION = 'supervision_reference_preview'
REPAIRS = ('alignment_repair','missing_repair','shape_repair','reference_repair','excess_repair')


def _matches(reference,candidate,crop):
    target,model = reference.visible[crop],candidate.visible[crop]
    return (~target&~model)|(target&model
        & np.all(reference.blocks[crop]==candidate.blocks[crop],axis=-1)
        & (np.abs(reference.depth[crop]-candidate.depth[crop])<=TOLERANCE_BLOCKS))


def repair_surface_evidence(reference,before,after,valid,region,positions):
    """Count same-camera front-surface restorations, including surfaces revealed by removal."""
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    old_match,new_match = (_matches(reference,frame,crop) for frame in (before,after))
    allowed = valid[crop]
    improved = allowed & ~old_match & new_match
    regressed = allowed & old_match & ~new_match
    confirmed = set()
    for frame in (before,after):
        owners = frame.blocks[crop][improved & frame.visible[crop]]
        confirmed.update(map(tuple,np.unique(owners,axis=0)))
    return dict(confirmed_positions=[list(p) for p in sorted(confirmed&positions)],
                corrected_pixels=int(improved.sum()),regressed_pixels=int(regressed.sum()),
                before_mismatched_pixels=int((allowed&~old_match).sum()),
                after_mismatched_pixels=int((allowed&~new_match).sum()))


def _measure_view(workspace,destination,view,record,capture,region_id,positions,guard=None):
    report,reference,before = record
    surface = report.get('geometry_surface','atlas')
    inputs = [_capture(workspace,binding,view,surface=surface) for binding in (reference,before,capture)]
    (target,meta,_),(old,_,_),(new,_,_) = inputs
    checks = [check for _,_,layer in inputs for check in layer]
    scope = [row for row in report['regions'] if row['id']==region_id]
    region, = verified_regions(scope,meta['width'],meta['height'],target.size,view=meta)
    mask = {'ignore':report['ignore']} if report.get('ignore') is not None else {}
    valid,_ = _valid_pixels(workspace,mask,meta['width'],meta['height'],checks)
    measured = repair_surface_evidence(target,old,new,valid,region,positions)
    if guard is not None:
        measured['appearance'] = inspect_repair_appearance(
            (target,old,new),[perspective for _,perspective,_ in inputs],valid,region,positions,guard)
    compared = compare_detail(workspace,dict(reference=reference,candidate=capture,view=view,
        regions=[dict(id=region_id,bounds=region['bounds'])],geometry_surface=surface,
        relief_objective=PLACEMENT_OBJECTIVE,output=str(destination/f'comparison-{view}'),**mask))
    for check in checks:
        _bytes(*check)
    return dict(measured,renders=dict(reference=reference,before=before,preview=capture),
                diagnostic=dict(report=compared['report'],sha256=compared['report_sha256']))


def _trial_status(positions,views):
    seen = {tuple(p) for row in views.values() for p in row['confirmed_positions']}
    missing = positions-seen
    appearance = {item['appearance']['status'] for item in views.values() if 'appearance' in item}
    status = ('regressed' if any(row['regressed_pixels'] for row in views.values()) or 'regressed' in appearance else
              'incomplete_common_evidence' if missing or 'incomplete_common_evidence' in appearance else 'verified')
    return status,[list(p) for p in sorted(missing)]


def dispatch_reference_preview(workspace,folder,file,request,*,session):
    repair = request['repair']
    if repair not in REPAIRS or ('remove_excess' in request and repair!='reference_repair'):
        raise ValueError('试拍须使用已知的参考修复类型')
    raw_views = request['views']
    if not isinstance(raw_views,list) or not 1<=len(raw_views)<=4:
        raise ValueError('参考修复试拍需要一至四个已登记机位')
    views = [identifier(view) for view in raw_views]
    if len(set(views))!=len(views):
        raise ValueError('参考修复试拍机位须各不相同')
    guard = appearance_guard(request['appearance_guard'],views) if 'appearance_guard' in request else None
    finish,finish_palette = finish_options(request['finish'],repair,views) if 'finish' in request else (None,())
    with index_lock(workspace,folder,timeout=15):
        current,replayed = _current(workspace,file,request,session,ACTION)
        if replayed is not None:
            return replayed
        run,scoped,package,team,checkpoint,evidence = current
        working = open_baseline(workspace,run)
        spec = {key:scoped[key] for key in ('checkpoint_sha256','evidence_sha256','region','max_writes','views','remove_excess')
                if key in scoped}
    registered = _registered_views(workspace,evidence,views,scoped['region'],purpose='参考修复试拍')
    generated = search_alignment_repair(workspace,working,package,team,
        dict(task_map=scoped['task_map'],search={repair:spec}),finish_palette=finish_palette)
    planned_finish = generated.pop('finish_trial',None)
    result = dict(generated,candidates=[],preview=None)
    with ExitStack() as cleanup:
        if generated['candidates']:
            candidate, = generated['candidates']
            positions = {tuple(row['pos']) for row in candidate['repair_patches']}
            destination = _destination(workspace,dict(output=
                f'nbt_models/_workspaces/reference-reviews/authoring-reference-{uuid4().hex}'))
            destination.mkdir(parents=True)
            cleanup.callback(rmtree,destination)
            shortlist = {'trial':candidate}
            if planned_finish and planned_finish['candidate']:
                shortlist['finish'] = planned_finish['candidate']
            rendered = capture_trial_views(workspace,destination,registered,shortlist,allow_layer_changes=True)

            def diagnose(name,folder):
                return {view:_measure_view(workspace,folder,view,record,rendered[view][name],scoped['region'],positions,
                                          guard if guard and view in guard['views'] else None)
                        for view,record in registered.items()}
            compared = diagnose('trial',destination)
            status,unseen = _trial_status(positions,compared)
            outcome = {'verified':'candidates_ready','incomplete_common_evidence':'evidence_incomplete',
                       'regressed':'no_improvement'}[status]
            result.update(status=outcome,candidates=[candidate] if status=='verified' else [],
                          preview=dict(status=status,views=compared,unconfirmed_positions=unseen))
            if guard is not None:
                result['preview']['appearance_guard'] = guard
            if finish is not None:
                report = {key:value for key,value in (planned_finish or {}).items() if key!='candidate'}
                report.setdefault('status','no_eligible_finishes')
                chosen = False
                if 'finish' in shortlist:
                    shape_status,_ = _trial_status(positions,{view:{key:value for key,value in row.items()
                        if key!='appearance'} for view,row in compared.items()})
                    if shape_status=='verified':
                        report = measure_finish(workspace,destination,registered,rendered,scoped['region'],finish,
                                                shortlist['finish'])
                        if report['status']=='verified':
                            alternate = diagnose('finish',destination/'finished')
                            final_status,_ = _trial_status(positions,alternate)
                            report['geometry_and_surroundings'] = final_status
                            if final_status=='verified':
                                result.update(status='candidates_ready',candidates=[shortlist['finish']])
                                result['preview'].update(status=final_status,views=alternate,unconfirmed_positions=[])
                                report['shape_only_views'] = compared
                                chosen = True
                    else:
                        report['status'] = 'shape_trial_unverified'
                result['preview']['finish'] = dict(report,selected=chosen)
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
