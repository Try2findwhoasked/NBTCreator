"""Compare verified candidates on declared measurements with their original units."""

from math import isfinite


METRICS = {
    'changed_blocks': ('min', 'blocks', None),
    'roof_peak_deviation': ('min', 'blocks', 'roof_continuity'),
    'roof_interior_riser': ('min', 'blocks', 'roof_continuity'),
    'roof_block_seam_area': ('min', 'square_blocks', None),
    'roof_longest_interior_riser': ('min', 'blocks', None),
    'roof_interior_turns': ('min', 'turns', None),
    'roof_short_returns': ('min', 'returns', None),
    'roof_exposed_band_run': ('min', 'blocks', None),
    'roof_grade_error': ('min', 'squared_height_numerator', None),
    'work_surface_area': ('max', 'square_blocks', 'work_surface'),
    'work_surface_width': ('max', 'blocks', 'work_surface'),
    'work_surface_depth': ('max', 'blocks', 'work_surface'),
    'work_surface_step_area': ('max', 'square_blocks', 'work_surface'),
    'work_surface_shared_edge': ('max', 'blocks', 'work_surface'),
    'work_surface_occupied_length': ('min', 'blocks', 'work_surface'),
    'work_surface_occupied_clearance': ('max', 'blocks', 'work_surface'),
    'worktop_move_distance': ('min', 'blocks', None),
    'operation_length': ('min', 'blocks', 'operation_route'),
    'operation_clearance_margin': ('max', 'blocks', 'operation_route'),
    'operation_turns': ('min', 'turns', 'operation_route'),
    'operation_approach_run': ('max', 'blocks', 'operation_route'),
    'focus_minimum_visible': ('max', 'percent', 'focus_visibility'),
    'seam_missing_area': ('min', 'square_blocks', 'contact_seam'),
    'seam_longest_gap': ('min', 'blocks', 'contact_seam'),
    'trim_length': ('max', 'blocks', None),
    'trim_relief_volume': ('min', 'cubic_blocks', None),
    'stair_move_distance': ('min', 'blocks', None),
    'support_added_volume': ('min', 'cubic_blocks', None),
    'support_reattached_details': ('max', 'blocks', None),
    'support_farthest_contact_path': ('min', 'face_steps', None),
    'support_total_contact_paths': ('min', 'face_steps', None),
    'support_single_failure_coverage': ('max', 'blocks', None),
}


def compile_tradeoffs(request, checks, *, extra=()):
    """Allow scoped metrics only when the matching signed check is evaluated."""
    if request.get('selection') != 'pareto':
        if 'objectives' in request:
            raise ValueError('Objectives require pareto selection')
        return []
    raw = request.get('objectives')
    if not isinstance(raw,list) or not 2<=len(raw)<=6:
        raise ValueError('Pareto selection needs 2 to 6 named objectives')
    seen, objectives = set(), []
    for row in raw:
        if not isinstance(row,dict) or not isinstance(row.get('metric'),str) or row['metric'] not in METRICS:
            raise ValueError('Unknown candidate objective metric')
        metric = row['metric']
        direction,unit,kind = METRICS[metric]
        if kind:
            key = row.get('check')
            if row.keys()!={'metric','check'} or not isinstance(key,str) or checks.get(key)!=kind:
                raise ValueError(f'{metric} must reference an evaluated {kind} check')
        else:
            key = None
            if row.keys()!={'metric'} or (metric!='changed_blocks' and metric not in extra):
                raise ValueError(f'{metric} is not available in this search')
        if (metric,key) in seen:
            raise ValueError('Candidate objectives must be unique')
        seen.add((metric,key))
        objectives.append(dict(row,direction=direction,unit=unit))
    return objectives


def _value(candidate, objective):
    metric = objective['metric']
    kind = METRICS[metric][2]
    if kind:
        rows = candidate.get('detail_checks',[]) + candidate.get(f'{kind}_checks',[])
        row = next((r for r in rows if r['check']==objective['check'] and r['kind']==kind),None)
        if row is None:
            raise ValueError(f'Missing verified measurement for {metric}')
        if metric=='roof_peak_deviation':
            return abs(row['peak_after']-row['peak_before'])
        if metric=='roof_interior_riser':
            return row['after']['interior']['longest']/2
        if metric in ('work_surface_step_area','work_surface_shared_edge'):
            if 'step' not in row:
                raise ValueError(f'{metric} requires a stepped work surface')
            step = row['step']
            if metric=='work_surface_shared_edge':
                return step['shared_edge']
            width,depth = step['size']
            return width*depth
        if metric in ('work_surface_occupied_length','work_surface_occupied_clearance'):
            access = [plane['occupied_access'] for plane in (row,row.get('step',{})) if 'occupied_access' in plane]
            if not access:
                raise ValueError(f'{metric} requires signed occupied access')
            if metric=='work_surface_occupied_length':
                return round(sum(plane['total_length'] for plane in access),6)
            return min(plane['minimum_width'] for plane in access)
        if metric.startswith('work_surface_'):
            width,depth = row['size']
            return {'work_surface_width':width,'work_surface_depth':depth,'work_surface_area':width*depth}[metric]
        if metric=='operation_length':
            return row['length']
        if metric=='operation_clearance_margin':
            return row['clearance_margin']
        if metric=='operation_turns':
            return row['turns']
        if metric=='operation_approach_run':
            if not row.get('approaches'):
                raise ValueError('operation_approach_run requires a signed route approach')
            return min(item['longest_visible_run'] for item in row['approaches'])
        if kind=='contact_seam':
            return row[{'seam_missing_area':'missing_area','seam_longest_gap':'longest_gap'}[metric]]
        return min(r['visible_percent'] for r in row['measurements'])
    if metric=='changed_blocks':
        return len(candidate['patches'])
    if metric=='worktop_move_distance':
        return candidate['relocation']['move_distance']
    if metric=='roof_exposed_band_run':
        return candidate['roof_refinement']['after']['exposed_band_run']
    if metric in ('roof_block_seam_area','roof_grade_error','roof_longest_interior_riser','roof_interior_turns','roof_short_returns'):
        field = {'roof_block_seam_area':'block_seam_area','roof_grade_error':'grade_error_numerator',
                 'roof_longest_interior_riser':'interior_longest_riser','roof_interior_turns':'interior_turns',
                 'roof_short_returns':'short_returns'}[metric]
        return candidate['roof_refinement']['after'][field]
    if metric in ('trim_length','trim_relief_volume'):
        key = 'length' if metric=='trim_length' else 'relief_volume'
        return candidate.get('trim',candidate)[key]
    if metric in ('support_farthest_contact_path','support_total_contact_paths'):
        name = 'farthest_face_steps' if metric=='support_farthest_contact_path' else 'total_face_steps'
        return candidate['contact_distribution'][name]
    if metric=='support_single_failure_coverage':
        return candidate['contact_distribution']['single_support_failure']['guaranteed_supported_fine_blocks']
    return candidate[{'stair_move_distance':'move_distance','support_added_volume':'added_volume',
                      'support_reattached_details':'reattached_fine_blocks'}[metric]]


def _dominates(a, b):
    return a!=b and all(x<=y for x,y in zip(a,b))


def _shortlist(frontier, costs, count):
    if count >= len(frontier):
        return frontier
    minima = [min(costs[i][axis] for i in frontier) for axis in range(len(costs[0]))]
    maxima = [max(costs[i][axis] for i in frontier) for axis in range(len(costs[0]))]
    scales = [b-a or 1 for a,b in zip(minima,maxima)]
    selected = []
    for axis in range(len(scales)):
        extreme = min(frontier,key=lambda i:costs[i][axis])
        if extreme not in selected:
            selected.append(extreme)
        if len(selected)==count:
            return selected

    def distance(a,b):
        return sum(abs(x-y)/scale for x,y,scale in zip(costs[a],costs[b],scales))

    remaining = [i for i in frontier if i not in selected]
    while len(selected)<count:
        best = max(remaining,key=lambda i:min(distance(i,j) for j in selected))
        selected.append(best)
        remaining.remove(best)
    return selected


def pareto_cohort(candidates, objectives, *, count=None, pool_complete=True):
    """Keep ties, give each discarded candidate a verified witness and report search limits."""
    values = [tuple(_value(row,objective) for objective in objectives) for row in candidates]
    if any(type(value) not in (int,float) or not isfinite(value) for row in values for value in row):
        raise ValueError('Candidate objectives require finite verified measurements')
    signs = [1 if row['direction']=='min' else -1 for row in objectives]
    costs = [tuple(sign*value for sign,value in zip(signs,row)) for row in values]
    frontier = [i for i,b in enumerate(costs) if not any(_dominates(a,b) for a in costs)]
    selected = _shortlist(frontier,costs,len(frontier) if count is None else count)
    ids = [row['candidate_sha256'] for row in candidates]
    entries = []
    for i,row in enumerate(values):
        witness = next((ids[j] for j in frontier if _dominates(costs[j],costs[i])),None)
        entries.append(dict(candidate_sha256=ids[i],values=list(row),dominated_by=witness,previewed=i in selected))
    return [candidates[i] for i in selected], dict(strategy='pareto',objectives=objectives,entries=entries,
                examined_legal_candidates=len(candidates),non_dominated_candidates=len(frontier),
                pool_complete=pool_complete,preview_complete=len(selected)==len(frontier))
