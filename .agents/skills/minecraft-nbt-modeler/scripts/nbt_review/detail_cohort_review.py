"""Screen rendered geometry and appearance candidates on independent nominated views."""

import json

from nbt_composition.large_assembly import require_creative_workspace
from nbt_composition.object_scene import atomic
from nbt_review.blind_review import _camera_matches, _render
from nbt_review.detail_candidate_review import (
    prepare_detail_candidates, score_detail_candidates, verify_detail_capture,
)
from nbt_review.detail_diagnostics import IDENTIFIER, _destination, hidden_changes
from nbt_review.detail_level import SCALES
from nbt_review.detail_relief import FINE_SCALES, PLACEMENT_OBJECTIVE
from nbt_review.reference_views import _hash


MIN_RETAINED_SUPPORT = .8
RELIEF_METRIC = 'relief_placement'
APPEARANCE_METRIC = 'appearance_level'
CHANNELS = {RELIEF_METRIC: ('fine_relief',FINE_SCALES), APPEARANCE_METRIC: ('detail_level',SCALES)}
BASELINE = 'baseline'


def validate_band(metric,band):
    if not isinstance(metric,str) or metric not in CHANNELS:
        raise ValueError('Unsupported detail criterion metric')
    scales = CHANNELS[metric][1]
    if (not isinstance(band,list) or any(type(value) not in (int,float) for value in band)
            or band not in [list(pair) for pair in zip(scales,scales[1:])]):
        raise ValueError('Unsupported detail criterion band')


def summarize_cohort(axes,candidate_ids):
    """A gain on one nominated axis cannot pay for a loss on another."""
    rows = []
    for name in candidate_ids:
        criteria = []
        for axis in axes:
            before,after = axis['baseline_error'],axis['errors'].get(name)
            paired,shared = axis['paired_samples'],axis['shared_samples']
            retention = shared/paired if paired else 0
            reason = axis.get('reason') or axis['unavailable'].get(name)
            if not reason:
                if not paired:
                    reason = 'baseline_unmeasured'
                elif retention<MIN_RETAINED_SUPPORT:
                    reason = 'insufficient_retained_support'
                elif before is None or after is None:
                    reason = 'unmeasured_band'
            status = ('incomplete_common_evidence' if reason else 'improved' if after<before
                      else 'regressed' if after>before else 'unchanged')
            evidence = {key:axis[key] for key in ('view','region','metric','band','paired_samples','shared_samples')}
            for key in ('paired_mask','shared_mask'):
                if key in axis:
                    evidence[key] = axis[key]
            criteria.append(dict(evidence,status=status,reason=reason,retained_support=round(retention,4),
                                 baseline_error=before,candidate_error=after))
        statuses = {criterion['status'] for criterion in criteria}
        outcome = ('regressed' if 'regressed' in statuses else 'incomplete_common_evidence'
                   if 'incomplete_common_evidence' in statuses else 'improved' if 'improved' in statuses else 'unchanged')
        rows.append(dict(id=name,status=outcome,criteria=criteria))
    qualified = {row['id']:tuple(item['candidate_error'] for item in row['criteria'])
                 for row in rows if row['status']=='improved'}
    recommended = sorted(name for name,own in qualified.items() if not any(
        other!=own and all(a<=b for a,b in zip(other,own,strict=True)) for other in qualified.values()))
    return dict(candidates=rows,recommended=recommended)


def screen_cohort_evidence(axes_by_candidate):
    """Only missing evidence warrants removing a candidate from the shared scope."""
    rows = [summarize_cohort(axes,[name])['candidates'][0] for name,axes in axes_by_candidate.items()]
    excluded = [row['id'] for row in rows if any(
        axis['status']=='incomplete_common_evidence' for axis in row['criteria'])]
    return dict(candidates=rows,eligible=[name for name in axes_by_candidate if name not in excluded],
                excluded=excluded)


def _identifier(value):
    if not isinstance(value,str) or not IDENTIFIER.fullmatch(value):
        raise ValueError('Detail cohort names must be valid reference IDs')
    return value


def _spec(request):
    required = {'reference','baseline','candidates','views','criteria','output'}
    if not isinstance(request,dict) or request.keys()!=required:
        raise ValueError('Detail cohort requires reference, baseline, candidates, views, criteria and output')
    raw = request['candidates']
    if not isinstance(raw,list) or not 1<=len(raw)<=2:
        raise ValueError('Detail cohort needs one or two alternatives in addition to its baseline')
    candidates = {}
    for row in raw:
        if not isinstance(row,dict) or row.keys()!={'id','render'}:
            raise ValueError('Detail cohort alternatives require an ID and a render binding')
        key = _identifier(row['id'])
        if key==BASELINE or key in candidates:
            raise ValueError('Detail cohort alternatives must have distinct IDs apart from baseline')
        candidates[key] = row['render']
    raw = request['views']
    if not isinstance(raw,list) or not 2<=len(raw)<=3:
        raise ValueError('Detail cohort needs two or three nominated views')
    views = {}
    for row in raw:
        if (not isinstance(row,dict) or row.keys()-{'ignore','reference'}!={'id','regions'}
                or not isinstance(row['regions'],list)):
            raise ValueError('A nominated detail view needs an ID and registered regions')
        key = _identifier(row['id'])
        if key in views:
            raise ValueError('Nominated detail views must be distinct')
        views[key] = {name:value for name,value in row.items() if name!='id'}
    criteria = request['criteria']
    if not isinstance(criteria,list) or not 2<=len(criteria)<=12:
        raise ValueError('Detail cohort needs two to twelve nominated criteria')
    seen = set()
    for row in criteria:
        if not isinstance(row,dict) or row.keys()!={'view','region','metric','band'}:
            raise ValueError('A detail criterion needs a view, region, metric and band')
        view,region,metric = (_identifier(row[key]) for key in ('view','region','metric'))
        if (view not in views or metric not in CHANNELS or not any(
                isinstance(item,dict) and item.get('id')==region for item in views[view]['regions'])):
            raise ValueError('Detail criteria must reference a nominated view, its region and a supported metric')
        validate_band(metric,row['band'])
        identity = (view,region,metric,tuple(row['band']))
        if identity in seen:
            raise ValueError('Detail criteria must be distinct')
        seen.add(identity)
    if {row['view'] for row in criteria}!=views.keys():
        raise ValueError('Every nominated view must contribute a criterion')
    return candidates,views,criteria


def _geometry_gap(row,region):
    geometry = next(item for item in row['geometry_evidence'] if item['id']==region)
    if hidden_changes(geometry):
        return 'hidden_geometry_changes'
    if geometry['regional_geometry']['status']=='unverified':
        return 'unverified_geometry_changes'
    return None


def _criterion(report,requested):
    channel,scales = CHANNELS[requested['metric']]
    key = requested['region']
    index = scales.index(requested['band'][0])
    rows = {row['id']:row for row in report['candidates']}
    baseline = rows[BASELINE]
    region = next(region for region in report['comparison_scope']['regions'] if region['id']==key)
    pair = report['paired_baseline'][channel].get(key,{})
    original = pair['bands'][index] if pair else {}
    if channel=='fine_relief':
        masks = report['relief_placement_scope']['shared_ray_masks'][key]
    else:
        masks = report['comparison_scope']['shared_band_masks'].get(key,[])

    def band(row):
        entries = next((value['bands'] for value in row.get(channel,[]) if value['id']==key),[])
        return entries[index] if entries else {}

    def error(record):
        if channel=='fine_relief':
            return record.get('placement',{}).get('mean_absolute_delta_blocks')
        value = record.get('delta')
        return abs(value) if value is not None else None

    reason = ('projection_clipped' if region.get('projection_clipped') else
              'lighting_mismatch' if channel=='detail_level' and not masks else
              _geometry_gap(baseline,key))
    if reason is None and error(original) is None:
        reason = original.get('coverage_gap','baseline_unmeasured')
    shared = band(baseline)
    return dict(requested,baseline_error=error(shared),errors={name:error(band(row)) for name,row in rows.items()
                    if name!=BASELINE},paired_samples=original.get('samples',0),shared_samples=shared.get('samples',0),
                reason=reason,unavailable={name:gap for name,row in rows.items()
                    if name!=BASELINE and (gap:=_geometry_gap(row,key))},
                paired_mask=pair['masks'][index] if pair else None,shared_mask=masks[index] if masks else None)


def compare_detail_cohort(workspace,request):
    workspace = require_creative_workspace(workspace)
    candidates,views,criteria = _spec(request)
    destination = _destination(workspace,request)
    bindings = {BASELINE:request['baseline'],**candidates}
    reference = _render(workspace,request['reference'],include_blocks=True)
    observed,references = {},{}
    for view,scope in views.items():
        binding = scope.get('reference',request['reference'])
        capture = (reference if binding==request['reference'] else _render(workspace,binding,include_blocks=True))
        if any(capture['report'][key]!=reference['report'][key] for key in ('source_sha256','geometry_sha256')):
            raise ValueError('Nominated reference captures must come from the same model')
        meta = next((row['meta'] for row in capture['images'] if row['meta']['id']==view),None)
        if meta is None:
            raise ValueError('Nominated view is missing from the reference capture')
        if any(_camera_matches(meta['camera'],previous['camera']) and
               all(meta.get(key)==previous.get(key) for key in ('cuts','layer')) for previous in observed.values()):
            raise ValueError('Nominated views repeat the same camera and scene cut')
        observed[view] = meta
        references[view] = binding
    manifests = {}
    for key,binding in bindings.items():
        captured = _render(workspace,binding,include_blocks=True)
        manifests[key] = dict(render=binding,source_sha256=captured['report']['source_sha256'],
                              geometry_sha256=captured['report']['geometry_sha256'])

    destination.mkdir(parents=True)
    prepared = {}
    for view,scope in views.items():
        rows = [dict(id=key,render=entry['render'],source_sha256=entry['source_sha256'],
                     candidate_sha256=entry['source_sha256'],shape_sha256=entry['geometry_sha256'],
                     validation=dict(block_states=True,bounds=True),output=str(destination/view/key))
                for key,entry in manifests.items()]
        objective = PLACEMENT_OBJECTIVE if any(row['view']==view and row['metric']=='relief_placement' for row in criteria) else None
        prepared[view] = prepare_detail_candidates(workspace,dict(scope,view=view,candidates=rows,
            reference=references[view],relief_objective=objective),paired_baseline=True)

    def measure(ids):
        selected = {BASELINE,*ids}
        reviewed = {view:score_detail_candidates(capture,candidate_ids=selected)
                    for view,capture in prepared.items()}
        return [_criterion(reviewed[row['view']],row) for row in criteria]

    screening_axes = {name:measure([name]) for name in candidates}
    screen = screen_cohort_evidence(screening_axes)
    eligible = screen['eligible']
    if eligible:
        axes = screening_axes[eligible[0]] if len(eligible)==1 else measure(eligible)
        summary = summarize_cohort(axes,eligible)
    else:
        summary = dict(candidates=[],recommended=[])
    by_id = {row['id']:dict(row,comparison_scope='eligible_common') for row in summary['candidates']}
    for row in screen['candidates']:
        if row['id'] in screen['excluded']:
            by_id[row['id']] = dict(row,status='incomplete_common_evidence',comparison_scope='screening_only')
    summary['candidates'] = [by_id[name] for name in candidates]

    proofs = {view:dict(reference=references[view],records=[{key:row[key] for key in ('id','report','report_sha256')}
                                for row in capture['rows']]) for view,capture in prepared.items()}
    for capture in prepared.values():
        verify_detail_capture(capture)
    for binding in [request['reference'],*references.values(),*bindings.values()]:
        _render(workspace,binding)
    record = dict(kind='nbtcreator-detail-cohort',schema_version=1,minimum_retained_support=MIN_RETAINED_SUPPORT,
                  reference=request['reference'],bindings=manifests,views=proofs,support_screen=screen,
                  approval_created=False,**summary)
    path = destination/'cohort-report.json'
    raw = (json.dumps(record,ensure_ascii=False,indent=2)+'\n').encode('utf8')
    atomic(path,raw)
    return dict(record,report=str(path),report_sha256=_hash(raw))
