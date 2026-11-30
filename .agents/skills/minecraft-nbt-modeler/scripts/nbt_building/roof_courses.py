"""Rank alternative courses using the risers of real half-block roof geometry."""

from collections import defaultdict, deque
from itertools import groupby, product

from nbt_building.roof_riser_priority import InteriorRisers
from nbt_building.roofs import _roof_materials, hip_slab_bevels
from nbt_building.stair_states import CARDINAL, audit_stair_updates, neighbours, stair_direction, stair_shape
from nbt_collision import collision_cells
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


def _roof_heights(model, surface):
    """Return the highest occupied half-cell in every roof quadrant."""
    heights = {}
    for (x, z), y in surface.items():
        pos = (x, y, z)
        cells, reason = collision_cells(model.get(pos))
        if not model.in_bounds(pos) or reason or len({(sx, sz) for sx, _, sz in cells}) != 4:
            raise ValueError(f'Roof surface lacks an exact full footprint at {pos}')
        for sx, sy, sz in cells:
            column = (2*x + sx, 2*z + sz)
            heights[column] = max(heights.get(column, 0), 2*y + sy + 1)
    return heights


def roof_risers(model, surface, *, long_run=12):
    """Measure straight risers at equal elevation and direction, in half blocks.

    Includes edges inside stair blocks. Counts only edges shared by roof
    quadrants, so the outside fascia does not contribute to the score.
    """
    return _riser_metrics(_roof_heights(model, surface), long_run)


def _riser_metrics(heights, long_run):
    return _summarize_runs(_riser_runs(heights)[True], long_run)


def _riser_runs(heights, interior=None):
    strips = defaultdict(list)
    for (x, z), height in heights.items():
        current = (x, z)
        for axis, line, along, adjacent in ((0, x + 1, z, (x + 1, z)),
                                             (1, z + 1, x, (x, z + 1))):
            other = heights.get(adjacent)
            if other is not None and other != height:
                inside = interior is None or (current in interior and adjacent in interior)
                strips[inside, axis, line, height, other].append(along)
    runs = defaultdict(list)
    for (inside, axis, line, height, other), coordinates in sorted(strips.items()):
        for _, group in groupby(enumerate(sorted(coordinates)), lambda row: row[1] - row[0]):
            contiguous = [value for _, value in group]
            runs[inside].append((axis, line, height, other, contiguous[0], contiguous[-1] + 1))
    return runs


def _summarize_runs(runs, long_run):
    lengths = [end - start for _, _, _, _, start, end in runs]
    return dict(max_height=max((abs(a-b) for _, _, a, b, _, _ in runs), default=0),
                longest=max(lengths, default=0),
                long_edges=sum(length for length in lengths if length >= long_run),
                squared_lengths=sum(length**2 for length in lengths),
                block_boundary_edges=sum(end-start for _, line, _, _, start, end in runs if line % 2 == 0))


def roof_interior(footprint):
    """Return the columns one block in from every edge of a rectilinear roof."""
    return {(x, z) for x, z in footprint if all((x+dx, z+dz) in footprint for dx, dz in CARDINAL.values())}


def roof_riser_zones(heights, interior):
    """Measure the inner surface and perimeter independently on the same half-grid."""
    core = {(2*x+sx, 2*z+sz) for x, z in interior for sx, sz in product((0, 1), repeat=2)}
    separated = _riser_runs(heights, core)
    result = {}
    for is_inner, zone in ((True, 'interior'), (False, 'eave')):
        runs = separated[is_inner]
        longest = max(runs, key=lambda row: row[5]-row[4], default=None)
        tallest = max(runs, key=lambda row: abs(row[3]-row[2]), default=None)
        result[zone] = dict(_summarize_runs(runs, 12), longest_run=_describe_riser(longest),
                            tallest_run=_describe_riser(tallest))
    return result


def _describe_riser(run):
    if run is None:
        return None
    axis, line, negative, positive, start, end = run
    xz = [(line, n) if axis == 0 else (n, line) for n in (start, end)]
    return dict(axis='xz'[axis], ends_xz=[[x/2, z/2] for x, z in xz],
                side_y=[negative/2, positive/2], length_half_blocks=end-start)


def _trapped_quadrants(heights):
    """Find surface quadrants with no flat or downhill path to the eave."""
    def adjacent(p):
        return [(p[0] + dx, p[1] + dz) for dx, dz in CARDINAL.values()]

    reached = {p for p in heights if any(q not in heights for q in adjacent(p))}
    pending = deque(reached)
    while pending:
        p = pending.popleft()
        for q in adjacent(p):
            if q in heights and q not in reached and heights[q] >= heights[p]:
                reached.add(q)
                pending.append(q)
    return heights.keys() - reached


class _RoofOverlay:
    """A small proposed edit over the existing roof and its fixed neighbours."""

    def __init__(self, base, edits):
        self.base = base
        self.edits = edits

    def get(self, pos):
        return self.edits[pos] if pos in self.edits else self.base.get(pos)

    def in_bounds(self, pos):
        return self.base.in_bounds(pos)


def rank_hip_courses(model, surface, course_index, reference, profiles, *, base_y,
                     cube, slab, stairs, lining, protected=(), max_peak_drop=0):
    """Return ranked patches for monotone profiles with a fixed eave and bounded ridge.

    The zero-based course_index covers the current surface exactly. Profile
    elevations are half blocks above base_y. The current caps must be from the
    given roof palette, with exact full blocks underneath down to base_y.
    max_peak_drop explicitly allows a lower ridge in half-block increments.
    Returns each safe patch with measured risers and deviation from reference.
    """
    if not surface or surface.keys() != course_index.keys():
        raise ValueError('Roof courses must cover exactly the existing roof surface')
    reference = tuple(reference)
    lining = state(lining)
    cube, slab, (stairs, _) = _roof_materials(dict(state=cube, slab_state=slab, stair_state=stairs))
    cells, reason = collision_cells(lining)
    if reason or len(cells) != 8:
        raise ValueError('Roof lining must be a full block')
    allowed_caps = {effective(cube)[0], effective(slab)[0], stairs}
    courses = set(course_index.values())
    if (not reference or any(type(level) is not int or level < 1 for level in reference)
           or courses != set(range(len(reference)))
           or any(type(i) is not int for i in course_index.values())):
        raise ValueError('Roof courses must be contiguous and use positive half-block heights')
    if type(base_y) is not int or base_y < 0:
        raise ValueError('Roof base must be a nonnegative block layer')
    if type(max_peak_drop) is not int or not 0 <= max_peak_drop <= reference[-1] - reference[0]:
        raise ValueError('Roof peak drop must fit between the current eave and ridge')
    base_heights = _roof_heights(model, surface)
    for (x, z), y in surface.items():
        cap = (x, y, z)
        if y < base_y or not model.in_bounds(cap) or effective(model.get(cap))[0] not in allowed_caps:
            raise ValueError(f'Unknown existing roof cap at {cap}')
        low = min(base_heights[2*x+sx, 2*z+sz] for sx in (0, 1) for sz in (0, 1))
        if low - 2*base_y != reference[course_index[x, z]]:
            raise ValueError(f'Reference profile disagrees with the current roof at {cap}')
        for layer in range(base_y, y):
            lining_pos = (x, layer, z)
            cells, reason = collision_cells(model.get(lining_pos))
            if reason or len(cells) != 8:
                raise ValueError(f'Roof cap lacks full backing at {lining_pos}')
    max_riser = max(1, _riser_metrics(base_heights, 12)['max_height'])
    protected = set(protected)

    ranked = []
    for profile in dict.fromkeys(tuple(profile) for profile in profiles):
        if (len(profile) != len(reference) or any(type(level) is not int for level in profile)
                or profile[0] != reference[0]
                or not reference[-1] - max_peak_drop <= profile[-1] <= reference[-1]
                or any(b-a not in (0, 1) for a, b in zip(profile, profile[1:]))):
            raise ValueError('Roof profiles must respect allowed endpoints and rise by at most half a block per course')
        candidate = _course_patch(model, surface, course_index, profile, base_y, cube, slab, stairs, lining)
        if candidate is None:
            continue
        proposed, cap_y = candidate
        edits = {p: value for p, value in proposed.edits.items() if value != model.get(p)}
        if protected.intersection(edits) or audit_stair_updates(model, proposed, edits)[1]:
            continue
        metrics = roof_risers(proposed, cap_y)
        if metrics['max_height'] > max_riser:
            continue
        displacement = sum(abs(profile[i] - reference[i]) for i in course_index.values())
        ranked.append(dict(profile=profile, surface=cap_y, edits=edits, risers=metrics,
                           relative_course_offset=displacement))
    return sorted(ranked, key=lambda row: (
        row['risers']['max_height'], row['risers']['longest'], row['risers']['squared_lengths'],
        row['risers']['block_boundary_edges'], row['relative_course_offset'], len(row['edits']), row['profile']))


def _course_patch(model, surface, course_index, profile, base_y, cube, slab, stairs, lining):
    edits, cap_y = {}, {}
    for (x, z), prior in surface.items():
        level = profile[course_index[x, z]]
        y = base_y + (level - 1) // 2
        cap = (x, y, z)
        if not model.in_bounds(cap):
            return None
        for layer in range(prior + 1, y + 1):
            if model.get((x, layer, z)) not in AIR_NAMES:
                return None
        for layer in range(min(prior, y), max(prior, y) + 1):
            value = 'minecraft:air' if layer > y else lining
            edits[(x, layer, z)] = value
        edits[cap] = slab if level % 2 else cube
        cap_y[x, z] = y
    overlay = _RoofOverlay(model, edits)
    edits.update(hip_slab_bevels(overlay, cap_y, slab, stairs))
    return overlay, cap_y


def refine_hip_risers(model, surface, *, cube, slab, stairs, protected=(), max_writes=None,
                      max_raise=1, max_drop=1, preserve_peak_area=False, interior_priority=None,
                      prefer_fewer_turns=False, prefer_short_returns=False, prefer_exposed_bands=False):
    """Fit low and high caps together without changing the roof's backing or silhouette.

    Replacing a full cap by a bottom stair can move part of a riser back into
    that cap, just as replacing a lower slab can move it into the low cap.
    All states are resolved against the neighbouring stairs before scoring.
    The candidate may not introduce roof areas enclosed by higher quadrants.
    """
    cube, slab, (stair_name, properties) = _roof_materials(dict(state=cube, slab_state=slab, stair_state=stairs))
    heights = _roof_heights(model, surface)
    before = _riser_metrics(heights, 12)
    quarters = tuple(product((0, 1), repeat=2))
    protected = set(protected)
    levels = {(x, z): min(heights[2*x+sx, 2*z+sz] for sx, sz in quarters) for x, z in surface}
    flat, original = {}, {}
    for (x, z), y in sorted(surface.items()):
        p = x,y,z
        value = model.get(p)
        name, props = effective(value)
        old_stair = name == stair_name and props['half'] == 'bottom' and props['waterlogged'] == 'false'
        solid = effective(value) == effective(cube)
        if (p in protected or not (solid or old_stair or effective(value) == effective(slab))
                or any((x+dx, z+dz) not in surface for dx, dz in CARDINAL.values())):
            continue
        height = levels[x,z]
        step = -1 if solid else 1
        if old_stair or any(levels.get((x+dx,z+dz)) == height+step for dx,dz in product((-1,0,1),repeat=2)):
            flat[p] = (value if solid or not old_stair else slab, int(solid))
            original[p] = stair_direction(value)

    tiles = {}
    for face, shape in product(CARDINAL, ('straight','outer_left','outer_right','inner_left','inner_right')):
        value = state(dict(Name=stair_name, Properties=dict(properties, facing=face, half='bottom',
                                                           shape=shape, waterlogged='false')))
        cells = set(collision_cells(value)[0])
        tiles[face, shape] = value, tuple(int((sx,1,sz) in cells) for sx,sz in quarters)

    if not original:
        return dict(edits={}, before=before, after=before)
    assigned = _fit_transition_directions(model, heights, original, flat, tiles, quarters,
        max_writes=max_writes,max_raise=max_raise,max_drop=max_drop,preserve_peak_area=preserve_peak_area,
        priority=InteriorRisers(heights,interior_priority,exposed=prefer_exposed_bands)
            if interior_priority is not None else None,
        prefer_fewer_turns=prefer_fewer_turns,prefer_short_returns=prefer_short_returns,
        prefer_exposed_bands=prefer_exposed_bands)
    edits = {}
    for p, direction in assigned.items():
        if direction:
            around = {side: assigned[q] if q in assigned else stair_direction(model.get(q))
                      for side,q in neighbours(p).items()}
            value = tiles[direction[0], stair_shape(direction, around)][0]
        else:
            value = flat[p][0]
        if effective(model.get(p)) != effective(value):
            edits[p] = value
    proposed = _RoofOverlay(model, edits)
    final_heights = _roof_heights(proposed, surface)
    after = _riser_metrics(final_heights, 12)
    keys = ('max_height','longest','block_boundary_edges')
    profile_priority = prefer_fewer_turns or prefer_short_returns or prefer_exposed_bands
    if not profile_priority:
        keys += ('long_edges','squared_lengths')
    if (max(heights.values()) != max(final_heights.values()) or
            any(after[key] > before[key] for key in keys) or
            (after==before and not profile_priority) or
            _trapped_quadrants(final_heights) - _trapped_quadrants(heights) or
            audit_stair_updates(model, proposed, edits)[1]):
        return dict(edits={}, before=before, after=before)
    return dict(edits=edits, before=before, after=after)


def _fit_transition_directions(model, reference, original, flat, tiles, quarters,*,
                               max_writes,max_raise,max_drop,preserve_peak_area,priority=None,
                               prefer_fewer_turns=False,prefer_short_returns=False,prefer_exposed_bands=False):
    assigned = dict(original)
    height = dict(reference)
    adjacent = {p: neighbours(p) for p in assigned}
    halo = {q for around in adjacent.values() for q in around.values() if q not in assigned}
    fixed = {p: direction for p in halo if (direction := stair_direction(model.get(p))) is not None}
    adjacent.update((p, neighbours(p)) for p in fixed)
    static = {q: stair_direction(model.get(q)) for around in adjacent.values() for q in around.values() if q not in assigned}

    def shape(p, direction):
        return stair_shape(direction, {side: assigned[q] if q in assigned else static[q]
                                       for side,q in adjacent[p].items()})

    def changed(positions):
        values = {p: tiles[assigned[p][0],shape(p,assigned[p])][0] if assigned[p] else flat[p][0]
                  for p in positions}
        return {p for p,value in values.items() if effective(value)!=effective(model.get(p))}

    written = changed(assigned) if max_writes is not None else set()
    peak = max(reference.values())
    original_shapes = {p: shape(p,direction) for p,direction in fixed.items()}
    choices = (None, *((facing,'bottom') for facing in CARDINAL))
    groups = []
    for p in sorted(assigned):
        x,y,z = p
        for dx,dz in product(range(-2,3), repeat=2):
            q = x+dx,y,z+dz
            if q < p or (q==p and max_writes is None) or abs(dx)+abs(dz)>2 or q not in assigned:
                continue
            origins = {p,q} | set(adjacent[p].values()) | set(adjacent[q].values())
            mutable = sorted(origins & assigned.keys())
            locked = sorted(origins & fixed.keys())
            columns = {r: tuple((2*r[0]+sx,2*r[2]+sz) for sx,sz in quarters) for r in mutable}
            edges = set()
            for points in columns.values():
                for a in points:
                    for ux,uz in CARDINAL.values():
                        b = a[0]+ux,a[1]+uz
                        if b in reference:
                            first,second = sorted((a,b))
                            weight = 3 if (a[0]//2,a[1]//2) != (b[0]//2,b[1]//2) else 2
                            edges.add((first,second,weight))
            groups.append(((p,) if q==p else (p,q),columns,locked,sorted(edges)))

    longest_guard = len(priority.lengths)-priority.longest() if priority is not None and prefer_short_returns else 0
    prefix = (0,)*(int(prefer_short_returns)+int(prefer_fewer_turns))
    for _ in range(6):
        improved = False
        if priority:
            weights = priority.edge_priorities(contours=prefer_fewer_turns,short_returns=prefer_short_returns)
            zero = prefix+(0,0)
            groups.sort(key=lambda group:max((weights.get((a,b),zero) for a,b,_ in group[3]),default=zero),
                        reverse=True)
        for sites,columns,locked,edges in groups:
            initial = best = tuple(assigned[p] for p in sites)
            next_heights,next_written,next_strips = None,None,None

            def rank(overrides):
                penalty = boundary = 0
                for a,b,weight in edges:
                    jump = abs(overrides.get(a,height[a])-overrides.get(b,height[b]))
                    if jump>1 and (not prefer_exposed_bands or jump>abs(height[a]-height[b])):
                        return None
                    penalty += weight*jump
                    if weight==3:
                        boundary += jump
                return ((boundary,) if max_writes is not None or priority else ())+(
                    penalty,sum(assigned[p]!=original[p] for p in sites))

            best_rank = rank({})
            if priority:
                prior_area = sum(abs(height[a]-height[b]) for a,b,weight in edges if weight==3)
                prior_edges = sum(height[a]!=height[b] for a,b,weight in edges if weight==3)
                if best_rank is not None:
                    best_rank = prefix+priority.zero+best_rank
            for candidates in product(choices,repeat=len(sites)):
                if candidates == initial:
                    continue
                assigned.update(zip(sites,candidates,strict=True))
                if any(shape(r,fixed[r]) != original_shapes[r] for r in locked):
                    continue
                trial = {}
                for r,points in columns.items():
                    direction = assigned[r]
                    cap = tiles[direction[0],shape(r,direction)][1] if direction else (flat[r][1],)*4
                    trial.update((point,2*r[1]+1+rise) for point,rise in zip(points,cap))
                score = rank(trial)
                if score is None:
                    continue
                if any(not -max_drop<=h-reference[point]<=max_raise
                       or preserve_peak_area and (h==peak)!=(reference[point]==peak)
                       for point,h in trial.items()):
                    continue
                strips = None
                if priority:
                    if score[0]>prior_area:
                        continue
                    if prefer_exposed_bands and sum(trial.get(a,height[a])!=trial.get(b,height[b])
                            for a,b,weight in edges if weight==3)>prior_edges:
                        continue
                    delta,strips = priority.evaluate(height,trial,edges)
                    if longest_guard and any(delta[:longest_guard]):
                        continue
                    score = delta+score
                    if prefer_fewer_turns:
                        score = (priority.turn_delta(strips),)+score
                    if prefer_short_returns:
                        score = (priority.short_return_delta(strips),)+score
                if best_rank is not None and score>=best_rank:
                    continue
                projected = (written-columns.keys())|changed(columns) if max_writes is not None else written
                if max_writes is not None and len(projected)>max_writes:
                    continue
                best,best_rank,next_heights,next_written,next_strips = candidates,score,trial,projected,strips
            assigned.update(zip(sites,best,strict=True))
            if next_heights is not None:
                height.update(next_heights)
                written = next_written
                if priority:
                    priority.apply(next_strips)
                improved = True
        if not improved:
            break
    return assigned
