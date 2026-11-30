"""Budgeted multi-slope refinement without changing anchoring roof geometry."""
from itertools import product

from nbt_building.roof_continuity import roof_exposed_bands,roof_surface,verify_roof_continuity
from nbt_building.roof_courses import (
    _RoofOverlay,_describe_riser,_riser_metrics,_riser_runs,_roof_heights,refine_hip_risers,roof_riser_zones,
)
from nbt_building.roof_riser_priority import InteriorRisers
from nbt_building.stair_states import CARDINAL
from nbt_model import AIR_NAMES,state
from nbt_registry import effective


def block_seam_area(heights):
    """Vertical face area between neighboring blocks, measured on the half-grid."""
    vertical_half_faces = 0
    for (x,z),height in heights.items():
        if x%2 and (x+1,z) in heights:
            vertical_half_faces += abs(height-heights[x+1,z])
        if z%2 and (x,z+1) in heights:
            vertical_half_faces += abs(height-heights[x,z+1])
    return vertical_half_faces/4


def _ordered_interior_runs(heights,effect):
    core = {(2*x+sx,2*z+sz) for x,z in effect['interior'] for sx,sz in product((0,1),repeat=2)}
    return sorted(_riser_runs(heights,core)[True],key=lambda run:(run[4]-run[5],run))


def _run_cap_pairs(model,effect,surface,run,peak,slab,cube,writable,readable):
    """Continue an across-layer transition over two adjacent low caps."""
    axis,line,negative,positive,start,end = run
    if line%2 or abs(positive-negative)!=1 or max(negative,positive)==peak:
        return
    low = min(negative,positive)
    across = (line-1)//2 if negative<positive else line//2
    pairs = sorted(range((start+1)//2,end//2-1),key=lambda n:(abs(4*(n+1)-start-end),n))
    for along in pairs:
        cols = ([(across,n) for n in (along,along+1)] if axis==0 else [(n,across) for n in (along,along+1)])
        edits = {}
        for x,z in cols:
            y = surface[x,z]
            pos = x,y+1,z
            if (2*y+2!=low or y+1>effect['levels'][1] or not readable((x,y,z)) or not readable(pos)
                    or not writable(pos) or effective(model.get((x,y,z)))!=cube or model.get(pos) not in AIR_NAMES):
                break
            edits[pos] = slab
        if len(edits)==2:
            yield edits


def _upper_tiles(model,effect,surface,runs,peak,slab,cube,writable,readable):
    emitted = set()
    for run in runs:
        if emitted and run[5]-run[4]<runs[0][5]-runs[0][4]:
            return
        for edits in _run_cap_pairs(model,effect,surface,run,peak,slab,cube,writable,readable):
            if tuple(edits) not in emitted:
                emitted.add(tuple(edits))
                yield edits
                if len(emitted)==2:
                    return


def _cap_change_score(heights,tracker,overrides,*,max_trial_jump=1):
    edges = {tuple(sorted((a,b))) for a in overrides for dx,dz in CARDINAL.values()
             if (b:=(a[0]+dx,a[1]+dz)) in heights}
    boundary = 0
    for a,b in edges:
        before = abs(heights[a]-heights[b])
        after = abs(overrides.get(a,heights[a])-overrides.get(b,heights[b]))
        if after>max(max_trial_jump,before):
            return None
        if (a[0]//2,a[1]//2)!=(b[0]//2,b[1]//2):
            boundary += after-before
    change,strips = tracker.evaluate(heights,overrides,[(a,b,0) for a,b in sorted(edges)])
    return change,strips,boundary


def _cap_heights(positions,offset):
    return {(2*x+sx,2*z+sz):2*y+offset for x,y,z in positions for sx,sz in product((0,1),repeat=2)}


def _coordinated_upper_tiles(model,effect,surface,heights,runs,slab,cube,writable,readable,budget):
    """Shortlist complete sets of cap pairs for tied longest risers."""
    if len(runs)<2:
        return [],runs
    longest = runs[0][5]-runs[0][4]
    tied = [run for run in runs if run[5]-run[4]==longest]
    if not 2<=len(tied)<=4 or len(tied)*2>budget:
        return [],tied
    peak = max(heights.values())
    tracker = InteriorRisers(heights,effect['interior'])
    longest_index = tracker.lengths.index(longest)

    def evaluate(edits):
        # Each authorized dry bottom slab raises all four quadrants by one half-cell.
        result = _cap_change_score(heights,tracker,_cap_heights(edits,1))
        if result is None:
            return None
        change,strips,boundary = result
        return change,tracker.turn_delta(strips),boundary

    choices = []
    for run in tied:
        ranked = []
        for edits in _run_cap_pairs(model,effect,surface,run,peak,slab,cube,writable,readable):
            score = evaluate(edits)
            if score is not None and score[0]<tracker.zero and score[0][longest_index]<0:
                change,turns,area = score
                # Prefer the staircase with fewer new corners when the tied length is unchanged elsewhere.
                ranked.append(((turns,change,area,tuple(sorted(edits))),edits))
        if not ranked:
            return [],tied
        choices.append([edits for _,edits in sorted(ranked,key=lambda row:row[0])[:2]])

    bundles = []
    for bundle in product(*choices):
        edits = {p:value for group in bundle for p,value in group.items()}
        if len(edits)!=len(tied)*2:
            continue
        score = evaluate(edits)
        if score is not None and not any(score[0][:longest_index]) and score[0][longest_index]==-len(tied):
            change,turns,area = score
            bundles.append(((turns,change,area,tuple(sorted(edits))),edits))
    return [edits for _,edits in sorted(bundles,key=lambda row:row[0])[:2]],tied


def _relocated_cap_pairs(model,effect,surface,heights,tracker,returns,slab,cube,writable,readable,budget):
    """Move equal-width backed caps along the cross-layer riser they interrupt."""
    peak = max(heights.values())
    longest = tracker.longest()
    longer = len(tracker.lengths)-longest
    selected = {}
    for run,toward in sorted(returns.items()):
        axis,line,a,b,start,end = run
        high = max(a,b)
        high_side = 1 if b>a else -1
        if line%2 or start%2 or end-start!=4 or abs(a-b)!=1 or high%2!=1 or high==peak or toward!=high_side:
            continue
        y = high//2
        across = line//2 if high_side==1 else (line-1)//2
        removed = {(across,y,k) if axis==0 else (k,y,across)
                   for k in range(start//2,end//2)}
        if y<=effect['levels'][0] or any(
                not writable(p) or not readable(p) or not readable((x,y-1,z)) or surface[x,z]!=y
                or effective(model.get(p))!=effective(slab) or effective(model.get((x,y-1,z)))!=cube
                for p in removed for x,y,z in (p,)):
            continue
        lower = _cap_heights(removed,0)
        restored = _cap_change_score(heights,tracker,lower,max_trial_jump=2)
        if restored is None:
            continue
        original = tracker.covering_run((axis,line+2*high_side,a,b),start,end,restored[1])
        if original is None:
            continue
        substrate = _RoofOverlay(model,dict.fromkeys(removed,'minecraft:air'))
        caps = dict(surface)|{(x,z):y-1 for x,y,z in removed}
        for moved in _run_cap_pairs(substrate,effect,caps,original,peak,slab,cube,writable,readable):
            edits = dict.fromkeys(removed-moved.keys(),'minecraft:air') | {p:v for p,v in moved.items() if p not in removed}
            if not edits or len(edits)>budget:
                continue
            # A provisional one-block step can be tapered by the subsequent stair fit.
            # Final candidates still have to preserve the original maximum step.
            result = _cap_change_score(heights,tracker,lower|_cap_heights(moved,1),max_trial_jump=2)
            if result is None:
                continue
            lengths,updates,boundary = result
            if boundary>0 or any(lengths[:longer]):
                continue
            change,turns = tracker.short_return_delta(updates),tracker.turn_delta(updates)
            if change<0 and turns<=0:
                key = tuple(sorted(edits.items()))
                selected[key] = (change,turns,lengths,boundary,len(edits),key)
    return [dict(key) for key in sorted(selected,key=selected.__getitem__)[:2]]


def hip_roof_options(model,effect,spec,*,writable,readable,budget,include_short_returns=False,include_exposed_bands=False):
    if spec.get('refine_priority')!='pareto':
        return _hip_options(model,effect,spec,writable=writable,readable=readable,budget=budget)
    combined,issues,searches = {},[],[]
    modes = ('seam_area','long_risers','contours')
    if include_short_returns:
        modes += ('short_returns',)
    if include_exposed_bands:
        modes += ('exposed_bands',)
    for mode in modes:
        variants,rejected,search = _hip_options(model,effect,dict(spec,refine_priority=mode),
            writable=writable,readable=readable,budget=budget)
        issues.extend(dict(row,strategy=mode) for row in rejected)
        searches.append(search)
        for candidate in variants:
            key = tuple(sorted(candidate['edits'].items()))
            combined.setdefault(key,candidate)
            combined[key]['roof_refinement'].setdefault('strategies',[]).append(mode)
    return list(combined.values()),issues,dict(priority='pareto',strategies=searches)


def _hip_options(model,effect,spec,*,writable,readable,budget):
    raise_limit,drop_limit = spec['max_raise'],spec['max_drop']
    if any(type(value) is not int or value not in (0,1) for value in (raise_limit,drop_limit)):
        raise ValueError('Multi-slope refinement permits up to one half block of rise or drop')
    surface = roof_surface(model,effect)
    heights = _roof_heights(model,surface)
    peak = max(heights.values())
    crest = {p for p,height in heights.items() if height==peak}
    before_area = block_seam_area(heights)
    before_interior = roof_riser_zones(heights,effect['interior'])['interior']
    before_bands = roof_exposed_bands(heights,effect['interior'])
    before_metrics = _riser_metrics(heights,12)
    prior = InteriorRisers(heights,effect['interior'])
    before_turns = prior.total_turns()
    before_returns = prior.short_return_sites()
    mode = spec.get('refine_priority','seam_area')
    long_risers,contours,returns = mode=='long_risers',mode=='contours',mode=='short_returns'
    exposed = mode=='exposed_bands'
    compared_metrics = (before_metrics.keys()-{'long_edges','squared_lengths'}
                        if contours or returns or exposed else before_metrics.keys())
    halo = [(dx,dz) for dx,dz in product(range(-2,3),repeat=2) if abs(dx)+abs(dz)<=2]
    protected = set()
    for (x,z),y in surface.items():
        pos = (x,y,z)
        ring = [(x+dx,y,z+dz) for dx,dz in halo]
        if not writable(pos) or any(model.in_bounds(p) and not readable(p) for p in ring):
            protected.add(pos)
    budgets = sorted({1,(budget+1)//2,budget})
    issues,candidates,seen = [],[],set()
    palette = {name:spec[name] for name in ('cube','slab','stairs')}
    seeds,joint,relocated,runs = [],[],[],[]
    if (long_risers or returns and drop_limit) and raise_limit and budget>=2:
        cube,slab = effective(state(palette['cube'])),state(palette['slab'])
        attrs = effective(slab)[1]
        can_move_caps = attrs.get('type')=='bottom' and attrs.get('waterlogged')=='false'
        if can_move_caps and long_risers:
            ordered = _ordered_interior_runs(heights,effect)
            seeds = list(_upper_tiles(model,effect,surface,ordered,peak,slab,cube,writable,readable))
            joint,runs = _coordinated_upper_tiles(model,effect,surface,heights,ordered,slab,cube,writable,readable,budget)
        if can_move_caps and returns:
            relocated = _relocated_cap_pairs(model,effect,surface,heights,prior,before_returns,
                slab,cube,lambda p:p not in protected and writable(p),readable,budget)

    def fit(source,caps,locked,limit,*,joint_seed=False):
        if limit==0:
            return {}
        return refine_hip_risers(source,caps,**palette,protected=locked,max_writes=limit,
            max_raise=raise_limit,max_drop=drop_limit,preserve_peak_area=True,
            interior_priority=effect['interior'] if long_risers or contours or returns or exposed else None,
            prefer_fewer_turns=contours or returns or joint_seed,prefer_short_returns=returns,
            prefer_exposed_bands=exposed)['edits']

    seed_attempts = [(seed,False) for seed in seeds+relocated] + [(seed,True) for seed in joint]
    for limit in budgets:
        attempts = [(fit(model,surface,protected,limit),{},False)]
        for seed,coordinated in seed_attempts:
            if limit<len(seed):
                continue
            overlay = _RoofOverlay(model,seed)
            caps = roof_surface(overlay,effect)
            locked = protected|{(x,caps[x,z],z) for x,_,z in seed}
            fitted = fit(overlay,caps,locked,limit-len(seed),joint_seed=coordinated)
            attempts.append((seed|fitted,seed,coordinated))
        legal = []
        for edits,seed_positions,coordinated in attempts:
            if not edits:
                continue
            if len(edits)>limit or protected&edits.keys():
                issues.append(dict(code='ROOF_HIP_WRITE_SCOPE',max_writes=limit))
                continue
            trial = _RoofOverlay(model,edits)
            refined = _roof_heights(trial,roof_surface(trial,effect))
            after_area = block_seam_area(refined)
            after_interior = roof_riser_zones(refined,effect['interior'])['interior']
            after_bands = roof_exposed_bands(refined,effect['interior'])
            after_metrics = _riser_metrics(refined,12)
            tracker = InteriorRisers(refined,effect['interior'])
            after_turns = tracker.total_turns()
            after_returns = tracker.short_return_sites()
            if after_metrics['max_height']>before_metrics['max_height']:
                issues.append(dict(code='ROOF_HIP_TREAD_LIMIT',max_writes=limit,
                    before_half_blocks=before_metrics['max_height'],after_half_blocks=after_metrics['max_height'],
                    positions=[list(p) for p in seed_positions]))
                continue
            improved = (after_area<=before_area and after_interior['longest']<before_interior['longest']
                        if long_risers else after_area<before_area)
            if contours:
                improved = (after_area<=before_area and after_interior['longest']<=before_interior['longest']
                            and after_turns<before_turns)
            if returns:
                improved = (after_area<=before_area and after_interior['longest']<=before_interior['longest']
                            and after_turns<=before_turns and len(after_returns)<len(before_returns))
            if exposed:
                improved = after_area<=before_area and after_bands['longest']<before_bands['longest']
            if (not improved or {p for p,h in refined.items() if h==peak}!=crest
                    or any(after_metrics[k]>before_metrics[k] for k in compared_metrics)):
                continue
            _,issue = verify_roof_continuity(model,trial,effect)
            if issue:
                issues.append(dict(issue,max_writes=limit))
                continue
            rank = (after_interior['longest'],after_area,len(edits))
            if contours:
                rank = (after_turns,*rank)
            if returns:
                rank = (len(after_returns),after_turns,*rank)
            if exposed:
                rank = (after_bands['longest'],*rank)
            legal.append((rank,after_area,edits,after_interior,after_metrics,seed_positions,
                          after_turns,after_returns,coordinated,after_bands))
        if not legal:
            issues.append(dict(code='ROOF_HIP_NO_IMPROVEMENT',max_writes=limit))
            continue
        selected = min(legal,key=lambda row:row[0])
        _,after_area,edits,after_interior,after_metrics,seed_positions,after_turns,after_returns,coordinated,after_bands = selected
        key = tuple(sorted(edits.items()))
        if key in seen:
            continue
        seen.add(key)
        candidates.append(dict(edits=edits,roof_refinement=dict(profile='multi_slope',
            before=dict(before_metrics,block_seam_area=before_area,interior_turns=before_turns,short_returns=len(before_returns),
                interior_longest_riser=before_interior['longest']/2,interior_longest_run=before_interior['longest_run'],
                exposed_band_run=before_bands['longest']/2,exposed_band=before_bands['run']),
            after=dict(after_metrics,block_seam_area=after_area,interior_turns=after_turns,short_returns=len(after_returns),
                interior_longest_riser=after_interior['longest']/2,interior_longest_run=after_interior['longest_run'],
                exposed_band_run=after_bands['longest']/2,exposed_band=after_bands['run']),
            raised_cap_positions=[list(p) for p,value in sorted(seed_positions.items()) if value not in AIR_NAMES],
            peak_y=peak/2,preserved_peak_half_cells=len(crest),max_writes=limit)))
        candidates[-1]['roof_refinement']['short_return_changes'] = dict(
            removed=[dict(_describe_riser(run),toward=side) for run,side in
                     sorted(before_returns.items()-after_returns.items())[:8]],
            added=[dict(_describe_riser(run),toward=side) for run,side in
                   sorted(after_returns.items()-before_returns.items())[:8]])
        if returns:
            candidates[-1]['roof_refinement']['removed_cap_positions'] = [
                list(p) for p,value in sorted(seed_positions.items()) if value in AIR_NAMES]
        if coordinated:
            candidates[-1]['roof_refinement']['coordinated_risers'] = [_describe_riser(run) for run in runs]
    return candidates,issues,dict(budgets_tested=budgets,protected_caps=len(protected),strategy='local_single_and_pair_fit',
                                  priority=mode,cross_layer_seeds=len(seeds),coordinated_cross_layer_seeds=len(joint),
                                  relocated_cap_seeds=len(relocated))
