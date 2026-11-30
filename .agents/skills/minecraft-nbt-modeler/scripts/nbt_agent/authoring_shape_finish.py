"""Assess an authorized finish on the geometry-only trial's restored surfaces."""

from nbt_agent.authoring_joint_material import qualify_joint_trials
from nbt_agent.authoring_material_preview import qualify_color_trials
from nbt_agent.authoring_material_repair import material_palette
from nbt_review.detail_level import PROJECTED_SCALES
from nbt_review.material_review import compare_materials


def finish_options(raw,repair,views):
    if (repair not in ('shape_repair','reference_repair') or not isinstance(raw,dict)
            or 'palette' not in raw or set(raw)-{'palette','objective','band','views'}):
        raise ValueError('同格换材须用于修形，且须提供明确的修形后材质对')
    objective = raw.get('objective','joint')
    if objective not in ('joint','color') or (objective=='color' and 'band' in raw):
        raise ValueError('同格换材支持联合目标或单独色差')
    chosen = raw.get('views',views)
    if (not isinstance(chosen,list) or not chosen or any(not isinstance(view,str) or view not in views for view in chosen)
            or len(set(chosen))!=len(chosen)):
        raise ValueError('同格换材仅使用本次登记的不同机位')
    band = raw.get('band',[.5,1])
    if (not isinstance(band,list) or any(type(v) not in (int,float) for v in band)
            or tuple(band) not in zip(PROJECTED_SCALES,PROJECTED_SCALES[1:])):
        raise ValueError('同格换材需要已知的纹理频带')
    return dict(objective=objective,views=chosen,band=band),material_palette(raw['palette'])


def confirmed_finish_positions(measurement,positions,objective):
    """Count positions with both applicable metrics and at least one actual gain."""
    profiles = {row['id']:row for row in measurement['profiles']}
    if not {'before','finish'}<=profiles.keys():
        return set()
    old,new = (profiles[key] for key in ('before','finish'))
    axes = [(old['block_errors'],new['block_errors'])]
    if objective=='joint':
        axes.extend((before['block_errors'],after['block_errors'])
                    for before,after in zip(old['texture'],new['texture'],strict=True))
    supported,improved = set(positions),set()
    for before,after in axes:
        previous = {tuple(row['position']):row['error'] for row in before}
        current = {tuple(row['position']):row['error'] for row in after}
        shared = previous.keys()&current.keys()
        supported.intersection_update(shared)
        improved.update(p for p in shared if current[p]<previous[p])
    return supported&improved


def measure_finish(workspace,destination,registered,rendered,region_id,options,candidate):
    previous = {tuple(row['position']):row['shape_only_state'] for row in candidate['finish_repairs']}
    positions = set(previous)
    edits = [dict(row,before=[previous[tuple(row['pos'])],row['after'][1]])
             for row in candidate['repair_patches'] if tuple(row['pos']) in positions]
    contender = dict(candidate,repair_patches=edits)
    objective = options['objective']
    views,confirmed = {},set()
    for view in options['views']:
        report,reference,_ = registered[view]
        region = next(row for row in report['regions'] if row['id']==region_id)
        request = dict(reference=reference,view=view,objective=objective,
            geometry_surface=report.get('geometry_surface','atlas'),
            regions=[dict(id=region_id,bounds=region['bounds'])],
            candidates=[dict(id=key,render=rendered[view][name]) for key,name in (('before','trial'),('finish','finish'))],
            output=str(destination/f'finish-{view}'))
        if objective=='joint':
            request['bands'] = [options['band']]
        if report.get('ignore') is not None:
            request['ignore'] = report['ignore']
        compared = compare_materials(workspace,request,checkpoint='before')
        measurement, = compared['measurements']
        if objective=='joint':
            row, = qualify_joint_trials({'finish':contender},measurement,primary=False)
        else:
            rows,_ = qualify_color_trials({'finish':contender},measurement,primary=False)
            row, = rows
        proven = confirmed_finish_positions(measurement,positions,objective)
        confirmed.update(proven)
        views[view] = dict(row,confirmed_positions=[list(p) for p in sorted(proven)],
            diagnostic=dict(report=compared['report'],sha256=compared['report_sha256']))
    missing = positions-confirmed
    states = {row['status'] for row in views.values()}
    status = ('regressed' if 'regressed' in states else 'incomplete_common_evidence'
              if missing or 'incomplete_common_evidence' in states else 'verified')
    return dict(status=status,objective=objective,views=views,
                unconfirmed_positions=[list(p) for p in sorted(missing)],
                positions=candidate['finish_repairs'])
