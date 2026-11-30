"""Check a built roof's allowable risers from its actual occupied half cells."""

from nbt_building.detail_eaves import eave_footprint
from nbt_building.roof_gable import compile_gable, verify_gable
from nbt_building.roof_courses import _describe_riser, _roof_heights, _trapped_quadrants, roof_interior, roof_riser_zones
from nbt_building.roof_riser_priority import InteriorRisers
from nbt_collision import collision_cells
from nbt_model import AIR_NAMES


def compile_roof_continuity(spec, size):
    required = {'outline', 'y_range', 'max_interior_run', 'max_eave_step'}
    extra_limits = dict(max_interior_step='half blocks',max_added_interior_turns='turns',
                        max_added_short_returns='returns',max_exposed_band_run='half blocks')
    optional = {'gable','preserve_eave_profile','preserve_peak_area',*extra_limits}
    if not isinstance(spec,dict) or spec.keys()-optional!=required:
        raise ValueError('Roof continuity requires outline, y_range, max_interior_run and max_eave_step')
    levels = spec['y_range']
    if (not isinstance(levels, list) or len(levels) != 2
            or any(type(value) is not int for value in levels) or not 0 <= levels[0] <= levels[1] < size[1]):
        raise ValueError('Roof continuity y_range must contain two ordered model layers')
    levels_limits = dict(max_interior_run='half blocks',max_eave_step='half blocks',**extra_limits)
    for key,unit in levels_limits.items():
        if key not in spec:
            continue
        if type(spec[key]) is not int or spec[key] < 0:
            raise ValueError(f'Roof continuity {key} must be a nonnegative number of {unit}')
    _, _, footprint = eave_footprint(spec['outline'], size)
    if len(footprint) * (levels[1] - levels[0] + 1) > 262144:
        raise ValueError('Roof continuity range exceeds 262144 sampled voxels')
    interior = roof_interior(footprint)
    if not interior:
        raise ValueError('Roof continuity outline must enclose at least one interior column')
    effect = dict(footprint=sorted(footprint), interior=interior, levels=tuple(levels),
                  max_interior_run=spec['max_interior_run'], max_eave_step=spec['max_eave_step'])
    effect.update({key:spec[key] for key in extra_limits if key in spec})
    for name in ('preserve_eave_profile','preserve_peak_area'):
        if name in spec:
            if type(spec[name]) is not bool:
                raise ValueError(f'Roof {name} must be boolean')
            effect[name] = spec[name]
    if 'gable' in spec:
        effect['gable'] = compile_gable(spec['gable'], footprint)
    return effect


def roof_read_columns(effect):
    y0, y1 = effect['levels']
    for x, z in effect['footprint']:
        for y in range(y0, y1+1):
            yield x, y, z


def roof_surface(model, effect):
    y0, y1 = effect['levels']
    surface = {}
    for x, z in effect['footprint']:
        cap = next((y for y in range(y1, y0-1, -1) if model.get((x, y, z)) not in AIR_NAMES), None)
        if cap is None:
            raise ValueError(f'No roof cap in column {[x, z]} between layers {y0} and {y1}')
        surface[x, z] = cap
    return surface


def roof_perimeter(effect):
    return [p for p in effect['footprint'] if p not in effect['interior']]


def roof_exposed_bands(heights,interior):
    tracker = InteriorRisers(heights,interior,exposed=True)
    run = tracker.longest_run()
    if run is None:
        return dict(longest=0,run=None)
    axis,_,negative,positive,start,end = run
    face = (('west','east'),('north','south'))[axis][negative>positive]
    site = _describe_riser(run)
    site.pop('side_y')
    site.update(height_y=[min(negative,positive)/2,max(negative,positive)/2],facing=face)
    return dict(longest=end-start,run=site)


def _same_eave_profile(before,after,effect):
    levels = range(effect['levels'][0],effect['levels'][1]+1)
    perimeter = roof_perimeter(effect)
    changed,unknown = [],[]
    for x,z in perimeter:
        for y in levels:
            pos = (x,y,z)
            old,new = before.get(pos),after.get(pos)
            old_cells,old_reason = collision_cells(old)
            new_cells,new_reason = collision_cells(new)
            if old_reason or new_reason:
                unknown.append(list(pos))
            elif set(old_cells)!=set(new_cells):
                changed.append(dict(position=list(pos),before=old,after=new))
    if unknown:
        return None,dict(code='ROOF_EAVE_PROFILE_UNVERIFIED',positions=unknown[:16],affected_positions=len(unknown))
    if changed:
        return None,dict(code='ROOF_EAVE_PROFILE_CHANGED',examples=changed[:16],affected_positions=len(changed))
    return dict(columns=len(perimeter),positions=len(perimeter)*len(levels),changed_positions=0),None


def verify_roof_continuity(before, after, effect):
    measured = {}
    for stage, model in (('baseline', before), ('candidate', after)):
        try:
            measured[stage] = _roof_heights(model, roof_surface(model, effect))
        except ValueError as error:
            return None, dict(code='ROOF_SURFACE_INVALID', stage=stage, reason=str(error))
    old_traps = _trapped_quadrants(measured['baseline'])
    new_traps = _trapped_quadrants(measured['candidate'])
    prior = roof_riser_zones(measured['baseline'], effect['interior'])
    current = roof_riser_zones(measured['candidate'], effect['interior'])
    if current['interior']['longest'] > effect['max_interior_run']:
        return None, dict(code='ROOF_INTERIOR_RISER', run=current['interior']['longest_run'],
                          limit_half_blocks=effect['max_interior_run'])
    if 'max_interior_step' in effect and current['interior']['max_height']>effect['max_interior_step']:
        return None,dict(code='ROOF_INTERIOR_STEP',run=current['interior']['tallest_run'],
                         height_half_blocks=current['interior']['max_height'],limit_half_blocks=effect['max_interior_step'])
    if current['eave']['max_height'] > effect['max_eave_step']:
        return None, dict(code='ROOF_EAVE_RISER', run=current['eave']['tallest_run'],
                          limit_half_blocks=effect['max_eave_step'])
    if introduced := new_traps - old_traps:
        x, z = min(introduced)
        return None, dict(code='ROOF_NEW_TRAP', position_xz=[(x+.5)/2, (z+.5)/2], affected_half_cells=len(introduced))
    proof = dict(before=prior, after=current, interior_columns=len(effect['interior']),
                 eave_columns=len(effect['footprint']) - len(effect['interior']),
                 trapped_half_cells_before=len(old_traps), trapped_half_cells_after=len(new_traps),
                 peak_before=max(measured['baseline'].values())/2,
                 peak_after=max(measured['candidate'].values())/2)
    if 'max_exposed_band_run' in effect:
        old,new = (roof_exposed_bands(measured[stage],effect['interior']) for stage in ('baseline','candidate'))
        bands = dict(before=old,after=new,limit_half_blocks=effect['max_exposed_band_run'])
        if new['longest']>effect['max_exposed_band_run']:
            return None,dict(code='ROOF_EXPOSED_BAND_RUN',**bands)
        proof['exposed_bands'] = bands
    if effect.get('preserve_eave_profile'):
        perimeter,issue = _same_eave_profile(before,after,effect)
        if issue:
            return None,issue
        proof['eave_profile'] = perimeter
    if effect.get('preserve_peak_area'):
        height = max(measured['baseline'].values())
        old_peak = {q for q,y in measured['baseline'].items() if y==height}
        new_peak = {q for q,y in measured['candidate'].items() if y==height}
        if old_peak!=new_peak or max(measured['candidate'].values())!=height:
            return None,dict(code='ROOF_PEAK_AREA_CHANGED',peak_before=height/2,
                peak_after=max(measured['candidate'].values())/2,lost_half_cells=len(old_peak-new_peak),
                added_half_cells=len(new_peak-old_peak))
        proof['peak_area'] = dict(y=height/2,half_cells=len(old_peak))
    checks_turns,checks_returns = 'max_added_interior_turns' in effect,'max_added_short_returns' in effect
    if checks_turns or checks_returns:
        baseline = InteriorRisers(measured['baseline'],effect['interior'])
        candidate = InteriorRisers(measured['candidate'],effect['interior'])
    if checks_turns:
        original,updated = baseline.turn_sites(),candidate.turn_sites()
        before_turns,after_turns = sum(original.values()),sum(updated.values())
        limit = effect['max_added_interior_turns']
        turns = dict(before=before_turns,after=after_turns,added=after_turns-before_turns,max_added=limit)
        if turns['added']>limit:
            examples = [dict(position_xz=[x/2,z/2],side_y=[a/2,b/2],
                             added=updated[x,z,a,b]-original.get((x,z,a,b),0))
                        for x,z,a,b in sorted(updated) if updated[x,z,a,b]>original.get((x,z,a,b),0)]
            return None,dict(code='ROOF_INTERIOR_TURNS',**turns,positions=examples[:16])
        proof['interior_turns'] = turns
    if checks_returns:
        original,updated = baseline.short_return_sites(),candidate.short_return_sites()
        count = dict(before=len(original),after=len(updated),added=len(updated)-len(original),
                     max_added=effect['max_added_short_returns'])
        if count['added']>count['max_added']:
            examples = [dict(_describe_riser(run),toward=side)
                        for run,side in sorted(updated.items()-original.items())[:16]]
            return None,dict(code='ROOF_SHORT_RETURNS',**count,positions=examples)
        proof['short_returns'] = count
    if 'gable' in effect:
        gable, issue = verify_gable(measured['baseline'], measured['candidate'], effect['gable'])
        if issue:
            return None, issue
        proof['gable'] = gable
    return proof, None
