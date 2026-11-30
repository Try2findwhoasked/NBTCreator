"""Find low-displacement, same-layer repairs for a continuous inner roof."""

from itertools import product

from nbt_building.roof_continuity import roof_surface, verify_roof_continuity
from nbt_building.roof_courses import _RoofOverlay, _roof_heights, roof_riser_zones
from nbt_building.roofs import _roof_materials
from nbt_building.stair_states import CARDINAL
from nbt_registry import effective


def _sections(columns):
    remaining = set(columns)
    for seed in sorted(columns):
        if seed not in remaining:
            continue
        remaining.remove(seed)
        section = [seed]
        for x, z in section:
            for dx, dz in CARDINAL.values():
                neighbour = x+dx, z+dz
                if neighbour in remaining:
                    remaining.remove(neighbour)
                    section.append(neighbour)
        yield sorted(section)


def level_roof_options(model, effect, spec, *, writable, budget, option_limit=16):
    """Propose repairs with a fixed perimeter and no layer additions or removals."""
    cube, slab, (stairs, _) = _roof_materials(dict(state=spec['cube'], slab_state=spec['slab'],
                                                 stair_state=spec['stairs']))
    base_cube, base_slab = effective(cube), effective(slab)
    if base_slab[1]['waterlogged'] != 'false':
        raise ValueError('Roof repair requires a dry bottom slab')
    if effect['max_interior_run'] != 0:
        raise ValueError('Roof leveling requires max_interior_run=0')
    budgets = spec['max_raise'], spec['max_drop']
    if any(type(v) is not int or v not in (0, 1) for v in budgets):
        raise ValueError('Roof leveling raise and drop limits must be 0 or 1 half block')
    surface = roof_surface(model, effect)
    heights = _roof_heights(model, surface)
    interior = effect['interior']
    baseline = roof_riser_zones(heights, interior)
    if baseline['interior']['longest'] == 0 and baseline['eave']['max_height'] <= effect['max_eave_step']:
        return [], [dict(code='ROOF_ALREADY_CONTINUOUS')], False
    quarters = tuple(product((0, 1), repeat=2))
    combinations = [(0, (), ())]
    issues = []
    truncated = False
    for section in _sections(interior):
        layers = {surface[p] for p in section}
        if len(layers) != 1:
            return [], [dict(code='ROOF_MULTIPLE_CAP_LAYERS', column=list(section[0]))], False
        y, = layers
        cells = {(x,y,z): [(2*x+sx,2*z+sz) for sx,sz in quarters] for x,z in section}
        options = []
        for add, material in ((1, slab), (2, cube)):
            top = 2*y+add
            edits, displacement = {}, 0
            for p, samples in cells.items():
                delta = [top-heights[q] for q in samples]
                if not any(delta):
                    continue
                existing = effective(model.get(p))
                valid_state = existing in (base_cube, base_slab) or (
                    existing[0] == stairs and existing[1]['half'] == 'bottom' and existing[1]['waterlogged'] == 'false')
                permitted = writable(p)
                if not permitted or not valid_state or max(delta) > budgets[0] or -min(delta) > budgets[1]:
                    issues.append(dict(code='ROOF_LEVEL_CONSTRAINT', position=list(p), top_y=top/2,
                                       cause=('outside_write_or_protected' if not permitted
                                              else 'material' if not valid_state else 'height_budget')))
                    break
                edits[p] = material
                displacement += sum(map(abs, delta))
            else:
                options.append((displacement, top, edits))
        combinations = [(cost+extra, tops+(top,), parts+(edits,))
                        for cost,tops,parts in combinations for extra,top,edits in options
                        if sum(map(len,parts)) + len(edits) <= budget]
        if not combinations:
            if options:
                issues.append(dict(code='ROOF_WRITE_BUDGET', max_writes=budget))
            return [], issues[-16:], truncated
        combinations.sort(key=lambda row:(sum(map(len,row[2])),row[0],row[1]))
        truncated |= len(combinations)>option_limit
        combinations = combinations[:option_limit]
    candidates = []
    for displacement, tops, parts in combinations:
        edits = {p:value for section in parts for p,value in section.items()}
        if not edits:
            continue
        proof, failure = verify_roof_continuity(model, _RoofOverlay(model, edits), effect)
        if failure:
            issues.append(failure)
            continue
        candidates.append(dict(edits=edits, section_top_y=[top/2 for top in tops],
                               displacement_half_cells=displacement))
    return candidates, issues[-16:], truncated
