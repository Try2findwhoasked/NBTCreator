"""Fit gable roofs with local repairs and coherent whole-band alternatives."""

from functools import cache
from heapq import heappop, heappush
from itertools import count, groupby, product

from nbt_building.roof_continuity import roof_surface, verify_roof_continuity
from nbt_building.roof_courses import _RoofOverlay, _roof_heights
from nbt_building.roof_gable import (
    gable_tread_windows, interior_interval, join_edges, lane_edges, roof_xz, slope_edges, slope_is_valid, verify_gable_joins,
)
from nbt_building.roofs import _roof_materials
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


MAX_REFINEMENT_TRANSITIONS = 200_000
MAX_DISCOVERED_RUNS = 32
MAX_RUN_COMBINATIONS = 128
MAX_REFINEMENT_CANDIDATES = 16

def _column_edit(model, p, target_y, value, cube, allowed, writable):
    x,y,z = p
    if not allowed(model.get(p)):
        return None
    if target_y == y:
        return {p:value} if writable(p) else None
    target = (x,target_y,z)
    # A half-step across a block boundary joins a lower full tile and an
    # upper bottom slab. Preserve the full tile underneath in either direction.
    if target_y < y:
        return {p:'minecraft:air'} if effective(model.get(target)) == cube and writable(p) else None
    if effective(model.get(p)) == cube and model.get(target) in AIR_NAMES and writable(target):
        return {target:value}
    return None


def _band_options(model, columns, replacements, cube, allowed, writable, limits):
    for y,pair,value in replacements:
        edits, displacement = {},0
        for p,samples in columns:
            delta = tuple(target-prior for target,prior in zip((pair[0],)*2+(pair[1],)*2,samples))
            if not any(delta):
                continue
            if max(delta)>limits[0] or -min(delta)>limits[1]:
                break
            change = _column_edit(model,p,y,value,cube,allowed,writable)
            if change is None:
                break
            edits.update(change)
            displacement += sum(map(abs,delta))
        else:
            yield pair,edits,displacement


def _tile_choices(gable, materials):
    cube, slab, (stair, props) = materials
    palette = effective(cube), effective(slab)
    facings = ('east','west') if gable['ridge_axis'] == 'z' else ('south','north')
    sides = [state(dict(Name=stair, Properties=dict(props,facing=facing,half='bottom',
                   shape='straight',waterlogged='false'))) for facing in facings]

    def allowed(value):
        name,old = actual = effective(value)
        return actual in palette or (name==stair and old['half']=='bottom' and old['waterlogged']=='false')

    def replacements(first,last,left):
        for y in range(first,last+1):
            low = 2*y+1
            stair_pair = (low,low+1) if left else (low+1,low)
            yield y,(low,low),slab
            yield y,stair_pair,sides[0 if left else 1]
            yield y,(low+1,low+1),cube

    return replacements,palette[0],allowed


def _bands(model,surface,heights,gable,tile_choices,writable,limits,levels,lanes,join_bounds=None):
    across = gable['across']
    replacements,cube,allowed = tile_choices
    for index, u in enumerate(across):
        columns = []
        for v in lanes:
            x,z = roof_xz(gable,u,v)
            y = surface[x,z]
            samples = tuple(heights[roof_xz(gable,2*u+a,2*v+b)] for a,b in product((0,1),repeat=2))
            columns.append(((x,y,z), samples))
        anchor = u in gable['ridge'] or u in (across[0],across[-1])
        if anchor:
            # The solve uses a common section, while the final gate checks every real lane.
            pairs = {samples for _,samples in columns}
            if len(pairs)==1:
                a,b,c,d = next(iter(pairs))
                if a==b and c==d:
                    yield [((a,c),{},0)]
                    continue
            yield []
            continue
        layers = [p[1] for p,_ in columns]
        left = index < len(across)//2
        choices = replacements(max(levels[0],max(layers)-1),min(levels[1],min(layers)+1),left)
        if join_bounds is not None:
            choices = [form for form in choices if all(
                low<=height<=high for height,(low,high) in zip(form[1],join_bounds[u],strict=True))]
        yield list(_band_options(model,columns,choices,cube,allowed,writable,limits))


def _column(sample):
    x,z = sample
    return x//2,z//2


def _local_repair(model,effect,surface,heights,tile_choices,writable,limits,budget):
    gable = effect['gable']
    across,along = gable['across'],gable['along']
    axis,width = int(gable['ridge_axis']=='x'),len(across)
    slope_limit,lane_limit = gable['max_slope_step'],gable.get('max_lane_step')
    replacements,cube,allowed = tile_choices
    y0,y1 = effect['levels']

    def height(p,changed):
        option = changed.get(_column(p))
        return option[0][p] if option is not None else heights[p]

    def violates(edge,changed):
        a,b = edge
        delta = height(b,changed)-height(a,changed)
        if a[axis]!=b[axis]:
            return not slope_is_valid(delta,a[axis]-2*across[0],width,slope_limit)
        return (lane_limit is not None and 2*across[1]<=a[axis]<2*across[-1]
                and 2*along[1]<=a[1-axis]<2*along[-1]-1 and abs(delta)>lane_limit)

    @cache
    def choices(column):
        u,v = column[axis],column[1-axis]
        if u in gable['ridge'] or u in (across[0],across[-1]) or v in (along[0],along[-1]):
            return ()
        y = surface[column]
        samples = [roof_xz(gable,2*u+a,2*v+b) for a,b in product((0,1),repeat=2)]
        current = [((column[0],y,column[1]),[heights[p] for p in samples])]
        forms = replacements(max(y0,y-1),min(y1,y+1),u-across[0]<width//2)
        return tuple((dict(zip(samples,(pair[0],)*2+(pair[1],)*2)),edits,cost)
                     for pair,edits,cost in _band_options(model,current,forms,cube,allowed,writable,limits) if edits)

    @cache
    def neighbours(column):
        x,z = column
        edges = set()
        for a,b in product((0,1),repeat=2):
            p = 2*x+a,2*z+b
            for dx,dz in ((-1,0),(1,0),(0,-1),(0,1)):
                q = p[0]+dx,p[1]+dz
                if q in heights:
                    edges.add((min(p,q),max(p,q)))
        return edges

    pending = {(a,b) for _,a,b in slope_edges(gable) if violates((a,b),{})}
    if lane_limit is not None:
        pending.update((a,b) for a,b in lane_edges(gable) if violates((a,b),{}))
    tread_limit = gable.get('max_flat_tread')
    treads = gable_tread_windows(gable,heights.__getitem__) if tread_limit is not None else set()
    if not pending and not treads:
        return None,False
    order = count()
    queue = [(0,0,0,next(order),{},pending,treads)]
    seen = {frozenset()}
    for _ in range(1024):
        if not queue:
            return None,False
        writes,lane_change,shift,_,changed,bad,flat = heappop(queue)
        if not bad and not flat:
            edits = {p:value for _,patch,_ in changed.values() for p,value in patch.items()}
            _,issue = verify_roof_continuity(model,_RoofOverlay(model,edits),effect)
            if issue is None:
                return dict(edits=edits,fit_mode='local',displacement_half_cells=shift,
                            lane_step_sum_delta_half_blocks=lane_change,
                            edited_columns_xz=[list(p) for p in sorted(changed)]),bool(queue)
            continue
        if writes==budget:
            continue
        # Every solution must change at least one side of this failing edge.
        # A column is assigned once. Other columns can still repair a joint.
        witness = min(bad) if bad else min(flat)
        for column in sorted({_column(p) for p in witness}-changed.keys()):
            incident = neighbours(column)
            lateral = [(a,b) for a,b in incident if a[axis]==b[axis]]
            lanes = {2*column[1-axis],2*column[1-axis]+1} if along[0]<column[1-axis]<along[-1] else set()
            unchanged_treads = {run for run in flat if run[0][1-axis] not in lanes}
            for option in choices(column):
                current = changed|{column:option}
                signature = frozenset((p,value) for _,patch,_ in current.values() for p,value in patch.items())
                if signature in seen:
                    continue
                seen.add(signature)
                next_bad = (bad-incident)|{e for e in incident if violates(e,current)}
                next_treads = unchanged_treads
                if tread_limit is not None:
                    next_treads = unchanged_treads|gable_tread_windows(gable,lambda p:height(p,current),lanes)
                if any(all(p in current or not choices(p) for p in {_column(s) for s in e})
                       for e in next_bad|next_treads):
                    continue
                delta = sum(abs(height(b,current)-height(a,current))-abs(height(b,changed)-height(a,changed))
                            for a,b in lateral)
                heappush(queue,(writes+1,lane_change+delta,shift+option[2],next(order),current,next_bad,next_treads))
    return None,bool(queue)


def _grade_line(width,left_edge,left_ridge,right_ridge,right_edge):
    span = width-1
    return ([left_edge*(span-i)+left_ridge*i for i in range(width)]
            + [right_edge*i+right_ridge*(span-i) for i in range(width)])


def _grade_targets(bands,width):
    return _grade_line(width,bands[0][0][0][0],bands[(width-1)//2][0][0][(width-1)%2],
                       bands[width//2][0][0][width%2],bands[-1][0][0][1])


def _section_heights(heights,gable,v):
    across = gable['across']
    return tuple(heights[roof_xz(gable,u,v)] for u in range(2*across[0],2*across[-1]+2))


def _profile_scores(heights,gable,desired,lanes):
    across = gable['across']
    width = len(across)
    error,seams,area,maximum = 0,0,0,0
    for v in range(2*lanes[0],2*lanes[-1]+2):
        profile = _section_heights(heights,gable,v)
        grade = desired if desired is not None else _grade_line(
            width,profile[0],profile[width-1],profile[width],profile[-1])
        error += sum((height*(width-1)-target)**2 for height,target in zip(profile,grade,strict=True))
        for a,b in zip(profile[1::2],profile[2::2]):
            jump = abs(a-b)
            seams += jump**2
            area += jump
            maximum = max(maximum,jump)
    return dict(grade_error_numerator=error,block_seam_squared_half_steps=seams,
                block_seam_area=area/4,max_block_seam_half_blocks=maximum)


def _improves_seams(before,after):
    return (after['block_seam_squared_half_steps']<before['block_seam_squared_half_steps']
            and all(after[name]<=before[name] for name in
                    ('grade_error_numerator','block_seam_area','max_block_seam_half_blocks')))


def _join_bounds(heights,gable,edges):
    bounds = {u:[(-float('inf'),float('inf'))]*2 for u in gable['across']}
    for u,offset,inside,outside in edges:
        fixed = heights[outside]
        old_gap = abs(heights[inside]-fixed)
        low,high = bounds[u][offset]
        bounds[u][offset] = max(low,fixed-old_gap),min(high,fixed+old_gap)
    return bounds


def _retain_profile(front,score,refine):
    if not refine:
        if not front or score<front[0]:
            front[:] = [score]
        return

    def dominates(a,b):
        return all(x<=y for x,y in zip(a[:3],b[:3],strict=True)) and (a[:3]!=b[:3] or a[3:]<=b[3:])

    if not any(dominates(old,score) for old in front):
        front[:] = [old for old in front if not dominates(score,old)]
        front.append(score)


def _sections(bands, width, limit, budget, *, desired=None, refinement_limits=None, max_tread=None):
    desired = _grade_targets(bands,width) if desired is None else desired
    length = width-1
    refine = refinement_limits is not None
    transitions = 0
    states = {(None,0,0):[(0,0,0,0,())]}
    ridge = {(width-1)//2,width//2}
    for index, band in enumerate(bands):
        next_states = {}
        root = 2*index
        for (previous,writes,trailing_tread),front in states.items():
            for option,(pair,edits,cost) in enumerate(band):
                a,b = pair
                total = writes+len(edits)
                if total>budget or not slope_is_valid(b-a,root,width,limit):
                    continue
                jump = a-previous if previous is not None else 0
                if previous is not None and not slope_is_valid(jump,root-1,width,limit):
                    continue
                if refine and abs(jump)>refinement_limits[2]:
                    continue
                tread = 0
                if max_tread is not None and index not in ridge:
                    first = trailing_tread+1 if previous==a else 1
                    tread = first+1 if a==b else 1
                    if max(first,tread)>max_tread:
                        continue
                deviation = (a*length-desired[root])**2+(b*length-desired[root+1])**2
                key=(b,total,tread)
                for error,seams,area,displacement,trace in front:
                    score = error+deviation,seams+jump**2,area+(abs(jump) if refine else 0),displacement+cost,trace+(option,)
                    if refine:
                        transitions += 1
                        if transitions>MAX_REFINEMENT_TRANSITIONS:
                            return [],True
                        if (score[0]>refinement_limits[0] or score[1]>refinement_limits[1]
                                or score[2]>refinement_limits[3]):
                            continue
                    _retain_profile(next_states.setdefault(key,[]),score,refine)
        states = next_states
    plans = [(error,seams,writes,shift,trace,area) for (_,writes,_),front in states.items() if writes
             for error,seams,area,shift,trace in front]
    plans.sort(key=(lambda row:(row[1],row[5],row[2],row[0],row[3],row[4])) if refine else None)
    return [row[:5] for row in plans],False


def gable_roof_options(model, effect, spec, *, writable, budget):
    materials = _roof_materials(dict(state=spec['cube'],slab_state=spec['slab'],stair_state=spec['stairs']))
    limits = spec['max_raise'], spec['max_drop']
    if any(type(v) is not int or v not in (0,1) for v in limits) or effective(materials[1])[1]['waterlogged']!='false':
        raise ValueError('Gable repair requires a dry bottom slab and limits of 0 or 1 half block')
    proof, _ = verify_roof_continuity(model,model,effect)
    refine = spec.get('refine',False)
    local_scope = 'refine_along' in spec
    if local_scope and not refine:
        raise ValueError('A roof refinement interval requires refine=true')
    gable = effect['gable']
    discover = spec.get('refine_along')=='auto'
    lanes = (interior_interval(gable,spec['refine_along']) if local_scope and not discover
             else gable['along'][1:-1])
    if refine and proof is None:
        return [],[dict(code='ROOF_REFINEMENT_NEEDS_CONTINUOUS_BASE')],False
    if proof is not None and not refine:
        return [],[dict(code='ROOF_ALREADY_CONTINUOUS')],False
    surface = roof_surface(model,effect)
    heights = _roof_heights(model,surface)
    tile_choices = _tile_choices(gable,materials)

    def fit(run,localized):
        return _fit_gable(model,effect,surface,heights,tile_choices,writable=writable,limits=limits,
                          budget=budget,lanes=run,refine=refine,local_scope=localized)

    if discover:
        return _discover_refinements(model,effect,surface,heights,lanes,writable=writable,budget=budget,fit=fit)
    return fit(lanes,local_scope)


def _fit_gable(model,effect,surface,heights,tile_choices,*,writable,limits,budget,lanes,refine,local_scope):
    gable = effect['gable']
    joins = tuple(join_edges(gable,lanes)) if local_scope else ()
    boundary = _join_bounds(heights,gable,joins) if joins else None
    bands = list(_bands(model,surface,heights,gable,tile_choices,writable,limits,effect['levels'],lanes,boundary))
    candidates,issues,ranked = [],[],[]
    cut = False
    if unavailable := [u for u,band in zip(gable['across'],bands) if not band]:
        issues.append(dict(code='ROOF_GABLE_SECTION_UNAVAILABLE',across=unavailable[:16]))
    else:
        desired = _grade_targets(bands,len(bands))
        if refine:
            before = _profile_scores(heights,gable,desired,lanes)
            sections = 2*len(lanes)
            limits_by_lane = (before['grade_error_numerator']//sections,
                              (before['block_seam_squared_half_steps']-1)//sections,
                              before['max_block_seam_half_blocks'],int(4*before['block_seam_area'])//sections)
        else:
            limits_by_lane = None
        ranked,cut = _sections(bands,len(bands),gable['max_slope_step'],budget,
                               desired=desired,refinement_limits=limits_by_lane,max_tread=gable.get('max_flat_tread'))
        if not ranked:
            code = ('ROOF_REFINEMENT_LIMIT' if cut else 'ROOF_NO_SEAM_IMPROVEMENT') if refine else 'ROOF_GABLE_NO_PROFILE'
            issues.append(dict(code=code,max_writes=budget))
    for error,seams,_,shift,trace in ranked[:MAX_REFINEMENT_CANDIDATES]:
        selected = [band[index] for band,index in zip(bands,trace)]
        edits = {p:v for _,options,_ in selected for p,v in options.items()}
        overlay = _RoofOverlay(model,edits)
        _, failure = verify_roof_continuity(model,overlay,effect)
        if failure:
            issues.append(failure)
            continue
        result = dict(edits=edits,section_half_heights=[list(pair) for pair,_,_ in selected],
                               displacement_half_cells=shift,grade_error_numerator=error,
                               block_seam_squared_half_steps=seams)
        if refine:
            after_heights = _roof_heights(overlay,roof_surface(overlay,effect))
            after = _profile_scores(after_heights,gable,desired,lanes)
            if not _improves_seams(before,after):
                issues.append(dict(code='ROOF_NO_SEAM_IMPROVEMENT',max_writes=budget))
                continue
            result['roof_refinement'] = dict(before=before,after=after)
            if joins:
                scope,issue = verify_gable_joins(heights,after_heights,gable,lanes)
                if issue:
                    issues.append(issue)
                    continue
                result['roof_refinement']['scope'] = scope
        candidates.append(result)
    if refine:
        return candidates,issues,cut or len(ranked)>MAX_REFINEMENT_CANDIDATES
    local_budget = min((len(row['edits'])-1 for row in candidates),default=budget)
    if local_budget:
        local,cut = _local_repair(model,effect,surface,heights,tile_choices,writable,limits,local_budget)
        if local:
            if not candidates:
                issues.clear()
            candidates.insert(0,local)
    return candidates,issues,cut or len(ranked)>MAX_REFINEMENT_CANDIDATES


def _discover_runs(heights,gable,surface,lanes,writable,levels):
    def signature(v):
        return _section_heights(heights,gable,2*v),_section_heights(heights,gable,2*v+1)

    runs = []
    for _,values in groupby(lanes,key=signature):
        run = list(values)
        bounds = _join_bounds(heights,gable,join_edges(gable,run))
        movable = 0
        for u in gable['across'][1:-1]:
            if u in gable['ridge'] or all(lo==hi for lo,hi in bounds[u]):
                continue
            for v in run:
                x,z = roof_xz(gable,u,v)
                y = surface[x,z]
                if writable((x,y,z)) or (y<levels[1] and writable((x,y+1,z))):
                    movable += 1
        if movable:
            runs.append((movable,run))
    runs.sort(key=lambda item:(-item[0],item[1]))
    return [run for _,run in runs]


def _run_plans(plans,options,budget):
    expanded = list(plans)
    for row in options:
        score = row['roof_refinement']
        area = score['before']['block_seam_area']-score['after']['block_seam_area']
        grade = score['before']['grade_error_numerator']-score['after']['grade_error_numerator']
        count = len(row['edits'])
        expanded.extend((writes+count,old_area+area,old_grade+grade,chosen+(row,))
                        for writes,old_area,old_grade,chosen in plans if writes+count<=budget)
    if len(expanded)<=MAX_RUN_COMBINATIONS:
        return expanded,False
    # Retain both the largest predicted reductions and the inexpensive plans
    # that may still combine with a later run within the write budget.
    indexed = enumerate(expanded)
    by_gain = sorted(indexed,key=lambda item:(-item[1][1],item[1][0],-item[1][2]))
    by_cost = sorted(by_gain,key=lambda item:(item[1][0],-item[1][1],-item[1][2]))
    retained = by_gain[:MAX_RUN_COMBINATIONS//2]
    included = {index for index,_ in retained}
    for index,plan in by_cost:
        if index not in included:
            retained.append((index,plan))
        if len(retained)==MAX_RUN_COMBINATIONS:
            break
    return [plan for _,plan in retained],True


def _discover_refinements(model,effect,surface,heights,lanes,*,writable,budget,fit):
    gable = effect['gable']
    runs = _discover_runs(heights,gable,surface,lanes,writable,effect['levels'])
    cut = len(runs)>MAX_DISCOVERED_RUNS
    plans = [(0,0,0,())]
    for run in sorted(runs[:MAX_DISCOVERED_RUNS]):
        options,_,local_cut = fit(run,True)
        plans,combination_cut = _run_plans(plans,options,budget)
        cut |= local_cut or combination_cut
    plans = sorted((plan for plan in plans if plan[0]),key=lambda row:(-row[1],row[0],-row[2]))
    before = _profile_scores(heights,gable,None,lanes)
    candidates,issues = [],[]
    for _,_,_,chosen in plans[:MAX_REFINEMENT_CANDIDATES]:
        edits = {p:value for row in chosen for p,value in row['edits'].items()}
        overlay = _RoofOverlay(model,edits)
        _,issue = verify_roof_continuity(model,overlay,effect)
        if issue:
            issues.append(issue)
            continue
        after_heights = _roof_heights(overlay,roof_surface(overlay,effect))
        after = _profile_scores(after_heights,gable,None,lanes)
        if not _improves_seams(before,after):
            issues.append(dict(code='ROOF_NO_SEAM_IMPROVEMENT',max_writes=budget))
            continue
        scopes = []
        for row in chosen:
            interval = row['roof_refinement']['scope']['along']
            scope,issue = verify_gable_joins(heights,after_heights,gable,interior_interval(gable,interval))
            if issue:
                issues.append(issue)
                break
            scopes.append(scope)
        else:
            candidates.append(dict(edits=edits,fit_mode='discovered_runs',
                displacement_half_cells=sum(row['displacement_half_cells'] for row in chosen),
                roof_refinement=dict(before=before,after=after,runs=scopes)))
    cut |= len(plans)>MAX_REFINEMENT_CANDIDATES
    if not candidates and not issues:
        issues.append(dict(code='ROOF_REFINEMENT_LIMIT' if cut else 'ROOF_NO_SEAM_IMPROVEMENT',
                           max_writes=budget,discovered_runs=len(runs)))
    return candidates,issues,cut
