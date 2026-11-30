
"""Bounded construction search over version-bound Minecraft detail variants."""
from collections import deque
from copy import copy
from itertools import product
from time import monotonic

from nbt_agent.protocol import ProtocolError
from nbt_collision import collision_cells, fixture_clearance_boxes
from nbt_building.ceiling_frame import verify_ceiling_frame
from nbt_building.ceiling_lining import verify_ceiling_lining
from nbt_building.contact_seam import verify_contact_seam
from nbt_building.courtyard_planter import verify_courtyard_planter
from nbt_building.detail_books import verify_book_wall
from nbt_building.detail_bearing import BearingBaseline, audit_bearing
from nbt_building.fixture_support import FixtureSupportBaseline
from nbt_building.detail_door_hood import verify_door_hood
from nbt_building.detail_counters import verify_counter_rear
from nbt_building.detail_composition import compile_compositions, narrow_compositions
from nbt_building.detail_design import checks_by_part, compile_design_checks, evaluate_design_checks
from nbt_building.detail_selection import diverse_cohort, interleave
from nbt_building.detail_tradeoffs import compile_tradeoffs, pareto_cohort
from nbt_building.detail_eaves import verify_eave_backing
from nbt_building.detail_generation import expand_detail_nodes
from nbt_building.detail_requirements import verify_detail_access
from nbt_building.operation_route import verify_operation_route
from nbt_building.detail_glazing import verify_glazing_panel
from nbt_building.detail_reading import verify_reading_clearance
from nbt_building.detail_use import evaluate_use_stops, use_stops
from nbt_building.detail_windows import verify_sill_seat
from nbt_building.display_wall import verify_display_wall
from nbt_building.floor_inlay import verify_floor_inlay
from nbt_building.focus_visibility import verify_focus_visibility
from nbt_building.edge_guard import verify_edge_guard
from nbt_building.rain_chain import verify_rain_chain
from nbt_building.wall_lamp import verify_wall_lamp
from nbt_building.stair_states import audit_stair_updates
from nbt_building.work_surface import verify_work_surface
from nbt_composition.change_policy import ChangePolicyError
from nbt_composition.large_assembly import _workspace_path, require_creative_workspace
from nbt_composition.working_model import ModelConflict, WorkingModel, digest, point, value_at
from nbt_model import AIR_NAMES, state
from nbt_connections import audit_fence_updates, audit_pane_updates
from nbt_building.wall_states import audit_wall_updates
from nbt_registry import effective

DIRECTIONS = dict(west=(-1, 0, 0), east=(1, 0, 0), down=(0, -1, 0), up=(0, 1, 0),
                  north=(0, 0, -1), south=(0, 0, 1))
AIR = ['minecraft:air', False]
DEFAULT_LIMITS = dict(states=256, candidates=8, max_changed_positions=256, timeout_ms=10000)
MAX_LIMITS = dict(states=4096, candidates=32, max_changed_positions=4096, timeout_ms=60000)
LAYOUT_EVALUATORS = dict(work_surface=verify_work_surface, operation_route=verify_operation_route,
                         focus_visibility=verify_focus_visibility, contact_seam=verify_contact_seam)


class Rejected(ValueError):
    def __init__(self, code, **evidence):
        self.issue = dict(code=code, **evidence)


def _box(values, model):
    lo, hi = map(point, values)
    if not model.in_bounds(lo) or not model.in_bounds(hi) or any(a > b for a, b in zip(lo, hi)):
        raise ValueError('Detail range exceeds the model')
    return lo, hi


def _inside(pos, bounds):
    return all(lo <= value <= hi for lo, value, hi in zip(bounds[0], pos, bounds[1]))


def _points(bounds):
    return product(*(range(a, b + 1) for a, b in zip(*bounds)))


def _half_cells(values, part):
    cells = set()
    for pos, (value, _) in values.items():
        local, reason = collision_cells(value)
        if reason:
            raise Rejected('UNKNOWN_SHAPE', part=part, position=list(pos), state=value, reason=reason)
        cells.update(tuple(2 * axis + offset for axis, offset in zip(pos, cell)) for cell in local)
    return cells


def _glazing_shape(values):
    solid = ((0, 0, 0, 1, 1, 1),)
    return {pos: (() if value in AIR_NAMES else fixture_clearance_boxes(value) or solid)
            for pos, (value, _) in values.items()}


def _shape_key(row):
    if row['glazing']:
        return dict(glazing=[[pos, boxes] for pos, boxes in sorted(row['shape'].items())])
    cells = sorted(row['shape'])
    if lectern := row.get('lectern'):
        return dict(half_cells=cells, lectern=lectern)
    if fences := row.get('fences'):
        return dict(half_cells=cells, fences=[(p,fixture_clearance_boxes(row['values'][p][0])) for p in fences])
    if fixtures := row.get('drain_fixtures'):
        return dict(half_cells=cells, drain_fixtures=[(p,fixture_clearance_boxes(row['values'][p][0])) for p in fixtures])
    if fixtures := row.get('lamp_fixtures'):
        return dict(half_cells=cells, lamp_fixtures=[(p,fixture_clearance_boxes(row['values'][p][0])) for p in fixtures])
    if fixtures := row.get('display_lights'):
        return dict(half_cells=cells, display_lights=[(p,fixture_clearance_boxes(row['values'][p][0])) for p in fixtures])
    if mounts := row.get('register_mounts'):
        return dict(half_cells=cells, register_outline=[(p, row['values'][p][0]) for p in mounts])
    return cells


def _adjacent(pos, delta):
    return tuple(axis + offset for axis, offset in zip(pos, delta))


def _pieces(cells):
    remaining = set(cells)
    while remaining:
        seed = min(remaining)
        remaining.remove(seed)
        queue = deque([seed])
        piece = {seed}
        while queue:
            cell = queue.popleft()
            for step in DIRECTIONS.values():
                neighbor = _adjacent(cell, step)
                if neighbor in remaining:
                    remaining.remove(neighbor)
                    piece.add(neighbor)
                    queue.append(neighbor)
        yield piece


def _joint(relation, cells):
    part, target, face = (relation[key] for key in ('part', 'target', 'face'))
    directions = tuple(DIRECTIONS.values()) if face == 'any' else (DIRECTIONS[face],)
    total = 0
    for piece in _pieces(cells[part]):
        count = sum(_adjacent(cell, step) in cells[target] for cell in piece for step in directions)
        if count == 0:
            raise Rejected('DISCONNECTED', part=part, target=target, face=face,
                           position=[coord // 2 for coord in min(piece)], contact_half_faces=0)
        total += count
    if total < relation.get('min_faces', 1):
        coords = min(cells[part], default=(0, 0, 0))
        raise Rejected('DISCONNECTED', part=part, target=target, face=face,
                       position=[coord // 2 for coord in coords], contact_half_faces=total)
    return dict(part=part, target=target, face=face, contact_half_faces=total)


def _variant(working, variant):
    if 'recipe' in variant:
        values, _ = working._compile(variant['recipe'], variant['transform'])
        return values
    values = {}
    for row in variant['blocks']:
        pos, value = point(row[0]), state(row[1])
        wall = row[2] if len(row) == 3 else False
        generated_cavity = 'glazing_panel' in variant and not wall
        if (len(row) not in (2, 3) or type(wall) is not bool or pos in values
                or value in AIR_NAMES and not generated_cavity):
            raise ValueError('A variant needs unique block positions with valid wall flags')
        values[pos] = [value, wall]
    return values


def _domains(working, nodes, grants, preferred, blocked_generation, generated_reading, generated_counters,
             generated_guards, generated_chains, generated_lamps, generated_displays):
    baseline = working.model, working.walls
    claimed_positions = set()
    domains, issues, names = {}, [], set()
    for node in nodes:
        part = node['id']
        if not isinstance(part, str) or not part or part in names:
            raise ValueError('Detail node IDs must be nonempty and unique')
        names.add(part)
        bounds = _box(node['box'], working.model)
        if not any(all(_inside(pos, grant) for pos in bounds) for grant in grants):
            raise ValueError('Node exceeds the write scope')
        replace = {point(pos) for pos in node.get('replace', [])}
        if any(not _inside(pos, bounds) for pos in replace):
            raise ValueError('Replacement exceeds the node write scope')
        variants = node['variants']
        if not 1 <= len(variants) <= 32 or len({row['id'] for row in variants}) != len(variants):
            raise ValueError('A node needs 1 to 32 uniquely named variants')
        options = []
        priority = preferred.get(part, ())
        for variant in sorted(variants, key=lambda row: (row['id'] not in priority, row['id'])):
            try:
                if (failure := blocked_generation.get((part, variant['id']))) is not None:
                    raise Rejected(part=part, **failure)
                values = _variant(working, variant)
                if not values or any(not _inside(pos, bounds) for pos in values):
                    if 'window_bay' in variant:
                        raise Rejected('WINDOW_BAY_OUT_OF_SCOPE', part=part)
                    if 'eave_run' in variant:
                        raise Rejected('EAVE_RUN_OUT_OF_SCOPE', part=part)
                    if 'counter_run' in variant:
                        raise Rejected('COUNTER_RUN_OUT_OF_SCOPE', part=part)
                    if 'reading_bay' in variant:
                        raise Rejected('READING_BAY_OUT_OF_SCOPE', part=part)
                    if 'book_wall' in variant:
                        raise Rejected('BOOK_WALL_OUT_OF_SCOPE', part=part)
                    if 'door_hood' in variant:
                        raise Rejected('DOOR_HOOD_OUT_OF_SCOPE', part=part)
                    if 'ceiling_frame' in variant:
                        raise Rejected('CEILING_FRAME_OUT_OF_SCOPE', part=part)
                    if 'ceiling_lining' in variant:
                        raise Rejected('CEILING_LINING_OUT_OF_SCOPE', part=part)
                    if 'display_wall' in variant:
                        raise Rejected('DISPLAY_WALL_OUT_OF_SCOPE', part=part)
                    if 'floor_inlay' in variant:
                        raise Rejected('FLOOR_INLAY_OUT_OF_SCOPE', part=part)
                    if 'courtyard_planter' in variant:
                        raise Rejected('PLANTER_OUT_OF_SCOPE', part=part)
                    if 'edge_guard' in variant:
                        raise Rejected('EDGE_GUARD_OUT_OF_SCOPE', part=part)
                    if 'glazing_panel' in variant:
                        raise Rejected('GLAZING_OUT_OF_SCOPE', part=part)
                    if 'sill_seat' in variant:
                        raise Rejected('SILL_SEAT_OUT_OF_SCOPE', part=part)
                    if 'rain_chain' in variant:
                        raise Rejected('RAIN_CHAIN_OUT_OF_SCOPE', part=part)
                    if 'wall_lamp' in variant:
                        raise Rejected('WALL_LAMP_OUT_OF_SCOPE', part=part)
                    raise ValueError('Variant exceeds the node write scope or is empty')
                for pos, after in values.items():
                    before = value_at(*baseline, pos)
                    if pos not in replace and before[0] not in AIR_NAMES and before != after:
                        raise Rejected('HOST_OCCUPIED', part=part, position=list(pos))
                glazing = 'glazing_panel' in variant
                reading = generated_reading.get((part, variant['id']), {})
                lectern = reading.get('lectern')
                rear = generated_counters.get((part,variant['id']), {}).get('rear_case', {})
                mounts = [tuple(bay['fixture']) for bay in rear.get('bays', ()) if bay['role'] == 'register']
                if lectern:
                    mounts.append(tuple(lectern['position']))
                guard = generated_guards.get((part,variant['id']),{})
                drain = generated_chains.get((part,variant['id']),{}).get('fixtures',())
                lamps = generated_lamps.get((part,variant['id']),{}).get('fixtures',())
                display_lights = tuple(tuple(row['position']) for row in generated_displays.get((part,variant['id']),{}).get('lights',()))
                excluded = set(mounts) | set(guard.get('fences',())) | set(drain) | set(lamps) | set(display_lights)
                supports = {p:value for p,value in values.items() if p not in excluded} if excluded else values
                cells = set() if glazing else _half_cells(supports, part)
                shape = _glazing_shape(values) if glazing else cells
                stencil = 'stencil' in variant.get('floor_inlay',{})
                changes = values if glazing or stencil else {**dict.fromkeys(replace, AIR), **values}
                options.append(dict(id=variant['id'], values=values, cells=cells, shape=shape,
                                    edits=changes, glazing=glazing, lectern=lectern, register_mounts=mounts,
                                    fences=guard.get('fences',()), drain_fixtures=drain, lamp_fixtures=lamps,
                                    display_lights=display_lights))
            except Rejected as error:
                issues.append(dict(error.issue, variant=variant['id']))
        claimed_positions.update(pos for option in options for pos in option['edits'])
        domains[part] = options
    return domains, issues, claimed_positions


def _match_variants(domains, groups, preferred, issues):
    if not isinstance(groups, list):
        raise ValueError('match_variants must be an array of node groups')
    claimed, members, units = set(), {}, []
    for group in groups:
        if not isinstance(group, list) or not 2 <= len(group) <= len(domains) or any(
                not isinstance(name, str) or name not in domains for name in group):
            raise ValueError('match_variants requires groups of at least two declared nodes')
        names = tuple(sorted(group))
        if len(set(names)) != len(names) or claimed.intersection(names):
            raise ValueError('A node may occur only once in match_variants')
        claimed.update(names)
        units.append(names)
        shared = set.intersection(*({option['id'] for option in domains[name]} for name in names))
        if not shared:
            issues.append(dict(code='NO_SHARED_VARIANT', parts=list(names)))
        priority = {key: sum(key in preferred.get(name, ()) for name in names) for key in shared}
        for name in names:
            domains[name] = sorted((row for row in domains[name] if row['id'] in shared),
                                   key=lambda row: (-priority[row['id']], row['id']))
        members.update({name: names[0] for name in names[1:]})
    units.extend((name,) for name in domains if name not in claimed)
    units.sort(key=lambda names: (len(domains[names[0]]), names))
    return units, members


def search_details(workspace, request, *, limits=None):
    """Return independent patch candidates. Never write the source or a proposal."""
    workspace = require_creative_workspace(workspace)
    source = _workspace_path(workspace, request['source'])
    working = WorkingModel.open(workspace, source, source_sha256=request['source_sha256'])
    return search_bound_details(working, request, limits=limits)


def search_bound_details(working, request, *, limits=None, preferred=None, inline_block_limit=None,
                         check_preferred=None, allow_fixture_anchors=True, layout_checks=(), package_id=None):
    """Search a trusted host snapshot, leaving its state and publication untouched."""
    preferred = preferred or {}
    allow_material_variants = request.get('allow_material_variants', False)
    if type(allow_material_variants) is not bool:
        raise ValueError('allow_material_variants must be boolean')
    selection = request.get('selection', 'ranked')
    if selection not in ('ranked', 'diverse','pareto'):
        raise ValueError('selection must be ranked, diverse or pareto')
    objectives = compile_tradeoffs(request,{key:kind for key,kind,_,_ in layout_checks})
    limits = dict(DEFAULT_LIMITS, **(limits or {}))
    if set(limits) != set(DEFAULT_LIMITS) or any(type(value) is not int or not 1 <= value <= MAX_LIMITS[key]
                                               for key, value in limits.items()):
        raise ValueError('Invalid detail search budget')
    if not 1 <= len(request['nodes']) <= 12:
        raise ValueError('Detail search requires 1 to 12 nodes')
    glazing_nodes = {row['id'] for row in request['nodes'] if any('glazing_panel' in v for v in row['variants'])}
    if any('glazing_panel' not in variant for row in request['nodes'] if row['id'] in glazing_nodes
           for variant in row['variants']):
        raise ValueError('A glazing node must use glazing_panel for all variants')
    grants = [_box(box, working.model) for box in request.get('write_boxes', [row['box'] for row in request['nodes']])]
    readable = [_box(item, working.model) for item in request.get('read_boxes', [])]
    (expanded, generated_windows, apertures, generated_eaves, generated_counters,
     generated_reading, generated_books, generated_hoods, generated_frames, generated_floors, generated_planters, generated_guards, generated_glazing,
     generated_seats, generated_chains, generated_lamps, generated_lining, generated_displays, blocked_generation) = expand_detail_nodes(
         request['nodes'], working.model, readable, inline_block_limit, working.walls)
    domains, issues, claimed = _domains(working, expanded, grants, preferred, blocked_generation,
                                         generated_reading, generated_counters, generated_guards, generated_chains,
                                         generated_lamps, generated_displays)
    if check_preferred is not None:
        preferred = check_preferred(domains, preferred)
        for part, options in domains.items():
            priority = preferred.get(part, ())
            options.sort(key=lambda row: (row['id'] not in priority, row['id']))
    units, matching = _match_variants(domains, request.get('match_variants', []), preferred, issues)
    raw_compositions = request.get('compositions', [])
    compositions, composition_issues = compile_compositions(raw_compositions, request['nodes'], domains, matching)
    issues.extend(composition_issues)
    composition_report = dict(policy_sha256=digest(raw_compositions), pruned_branches=0) if compositions else None
    raw_design = request.get('design_checks', [])
    design_checks = compile_design_checks(raw_design, request['nodes'])
    design_by_part = checks_by_part(design_checks)
    if glazing_nodes & design_by_part.keys():
        raise ValueError('Glazing cannot be used in half-cell design measurements')
    design_report = dict(policy_sha256=digest(raw_design), pruned_branches=0) if design_checks else None
    design_cache = {}
    order = [key for names in units for key in names]
    prioritized_units = {names[0] for names in units if any(preferred.get(key) for key in names)}
    stops = use_stops(working.model, request.get('use_stops', []), request['nodes'], readable,
                      working.context.get('start'))
    protected = [_box(item, working.model) for item in request.get('protected_boxes', [])] + apertures
    hosts = request['hosts']
    if set(hosts) & domains.keys() or len(hosts) > 16 or (not hosts and not glazing_nodes):
        raise ValueError('Host IDs must be distinct from nodes')
    host_cells, unknown = {}, {}
    for name, raw in hosts.items():
        bounds = _box(raw, working.model)
        if readable and not any(all(_inside(pos, grant) for pos in bounds) for grant in readable):
            raise ValueError('Host exceeds the read scope')
        if any(_inside(pos, bounds) for pos in claimed):
            raise ValueError('A declared host must remain outside the candidate edits')
        if (volume := (bounds[1][0] - bounds[0][0] + 1) * (bounds[1][1] - bounds[0][1] + 1)
                      * (bounds[1][2] - bounds[0][2] + 1)) > 32768:
            raise ValueError(f'Detail host region is too large: {volume}')
        values = {pos: value_at(working.model, working.walls, pos) for pos in _points(bounds)
                  if not any(_inside(pos, aperture) for aperture in apertures)}
        try:
            host_cells[name] = _half_cells(values, name)
        except Rejected as error:
            unknown[name] = error.issue
    relations = request['contacts']
    if len(relations) > 48 or (not relations and not glazing_nodes) or any(
            row['part'] not in domains or row['target'] not in (domains.keys() | hosts.keys())
            or row['target'] == row['part'] or row['face'] not in DIRECTIONS.keys() | {'any'}
            or type(row.get('min_faces', 1)) is not int or row.get('min_faces', 1) < 1 for row in relations):
        raise ValueError('Invalid directed contact relation')
    if any(row['part'] in glazing_nodes or row['target'] in glazing_nodes for row in relations):
        raise ValueError('Glazing uses its own exact frame checks instead of half-cell contacts')
    anchored = set(hosts) | glazing_nodes
    for _ in domains:
        anchored.update(row['part'] for row in relations if row['target'] in anchored)
    if domains.keys() - anchored:
        raise ValueError('Every detail node needs a declared path to a host')
    involved_unknown = [unknown[name] for name in unknown if any(row['target'] == name for row in relations)]
    issues.extend(involved_unknown)

    candidates, seen, shapes = [], set(), {}
    fixture_anchors = {tuple(coord // 2 for coord in half) for cells in host_cells.values() for half in cells
                      } if allow_fixture_anchors else ()
    foundation = BearingBaseline(working.model, fixture_anchors=fixture_anchors)
    fixture_baseline = FixtureSupportBaseline(working.model,working.context.get('start'))
    rejected_step = object()
    stats = dict(visited=0, rejected=0, exhausted=False, candidate_limit_reached=False)
    deadline = monotonic() + limits['timeout_ms'] / 1000
    pool_limit = limits['candidates']
    diverse = selection == 'diverse'
    balanced = diverse or bool(objectives)
    if diverse:
        pool_limit = min(MAX_LIMITS['candidates'], 4 * pool_limit)
    elif objectives:
        pool_limit = MAX_LIMITS['candidates']

    def complete(chosen, edits, cells, live_compositions, measurements):
        joints = [_joint(row, cells) for row in relations]
        patches = [dict(pos=list(pos), before=before, after=after) for pos, after in sorted(edits.items())
                   if (before := value_at(working.model, working.walls, pos)) != after]
        blocked = next((row['pos'] for row in patches if any(_inside(row['pos'], area) for area in protected)), None)
        if blocked is not None:
            raise Rejected('PROTECTED_POSITION', position=blocked)
        if len(patches) > limits['max_changed_positions']:
            raise Rejected('WRITE_BUDGET', changed_positions=len(patches))
        trial = copy(working)
        if patches:
            trial.patch(patches)
        reading_clearance, glazing_proofs, hood_proofs, frame_proofs, floor_proofs = [], [], [], [], []
        panels, planters, guards, seats, drains, lamps, lining = [], [], [], [], [], [], []
        displays = []
        for part, option in chosen.items():
            counter = generated_counters.get((part, option['id']))
            if counter:
                _, issue = verify_counter_rear(trial.model, counter)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
            effect = generated_reading.get((part, option['id']))
            if effect:
                clearance, issue = verify_reading_clearance(trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                reading_clearance.append(dict(part=part, variant=option['id'], **clearance))
            effect = generated_books.get((part, option['id']))
            if effect:
                glazing, issue = verify_book_wall(trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                glazing_proofs.append(dict(part=part, variant=option['id'], **glazing))
            effect = generated_displays.get((part,option['id']))
            if effect:
                display, issue = verify_display_wall(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                displays.append(dict(part=part,variant=option['id'],**display))
            effect = generated_hoods.get((part, option['id']))
            if effect:
                hood, issue = verify_door_hood(trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                hood_proofs.append(dict(part=part, variant=option['id'], **hood))
            effect = generated_frames.get((part, option['id']))
            if effect:
                frame, issue = verify_ceiling_frame(trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                frame_proofs.append(dict(part=part, variant=option['id'], **frame))
            effect = generated_lining.get((part,option['id']))
            if effect:
                liner, issue = verify_ceiling_lining(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                lining.append(dict(part=part,variant=option['id'],**liner))
            effect = generated_floors.get((part, option['id']))
            if effect:
                floor, issue = verify_floor_inlay(working.model, trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                floor_proofs.append(dict(part=part, variant=option['id'], **floor))
            effect = generated_planters.get((part, option['id']))
            if effect:
                planter, issue = verify_courtyard_planter(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                planters.append(dict(part=part,variant=option['id'],**planter))
            effect = generated_guards.get((part,option['id']))
            if effect:
                checked, issue = verify_edge_guard(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                guards.append(dict(part=part,variant=option['id'],**checked))
            effect = generated_glazing.get((part, option['id']))
            if effect:
                panel, issue = verify_glazing_panel(working.model, trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                panels.append(dict(part=part, variant=option['id'], **panel))
            effect = generated_seats.get((part, option['id']))
            if effect:
                seat, issue = verify_sill_seat(working.model, trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                seats.append(dict(part=part, variant=option['id'], **seat))
            effect = generated_chains.get((part, option['id']))
            if effect:
                drain, issue = verify_rain_chain(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                drains.append(dict(part=part,variant=option['id'],**drain))
            effect = generated_lamps.get((part, option['id']))
            if effect:
                lamp, issue = verify_wall_lamp(working.model,trial.model,effect)
                if issue:
                    raise Rejected(part=part,variant=option['id'],**issue)
                lamps.append(dict(part=part,variant=option['id'],**lamp))
        validation = trial.validate()
        evidence, failure = evaluate_use_stops(trial.model, chosen, stops)
        if failure:
            raise Rejected(**failure)
        layout_proofs = {}
        for check, kind, effect, _ in layout_checks:
            verify = LAYOUT_EVALUATORS[kind]
            options = {'start':working.context.get('start')} if kind=='work_surface' else {}
            proof, failure = verify(trial.model,effect,**options)
            if failure:
                raise Rejected(check=check,**failure)
            layout_proofs.setdefault(f'{kind}_checks',[]).append(dict(package_id=package_id,check=check,kind=kind,**proof))
        if layout_proofs:
            try:
                verify_detail_access(trial.model,working.context.get('start'),
                                     [row for rows in layout_proofs.values() for row in rows])
            except ProtocolError as error:
                raise Rejected(error.code,checks=[key for key,_,_,_ in layout_checks]) from None
        eave_backing = []
        for part, option in chosen.items():
            effect = generated_eaves.get((part, option['id']))
            if effect:
                runs, issue = verify_eave_backing(trial.model, effect)
                if issue:
                    raise Rejected(part=part, variant=option['id'], **issue)
                eave_backing.append(dict(part=part, variant=option['id'], runs=runs))
        owners = {pos: part for part, option in chosen.items() for pos in option['edits']}
        changed_positions = (tuple(row['pos']) for row in patches)
        origins = {pos: owners[pos] for pos in changed_positions}
        visible = (lambda pos: any(_inside(pos, area) for area in readable)) if readable else None
        stairs, drift = audit_stair_updates(working.model, trial.model, origins, visible=visible)
        if drift:
            raise Rejected('STAIR_UPDATE_DRIFT', **drift)
        if stairs:
            validation['stair_updates'] = stairs
        panes, drift = audit_pane_updates(working.model, trial.model, origins, visible=visible)
        if drift:
            raise Rejected('PANE_UPDATE_DRIFT', **drift)
        if panes:
            validation['pane_updates'] = panes
        fences, drift = audit_fence_updates(working.model,trial.model,origins,visible=visible)
        if drift:
            raise Rejected('FENCE_UPDATE_DRIFT',**drift)
        if fences:
            validation['fence_updates'] = fences
        wall_updates,drift = audit_wall_updates(working.model,trial.model,origins,visible=visible)
        if drift:
            raise Rejected('WALL_UPDATE_DRIFT',**drift)
        if wall_updates:
            validation['wall_updates'] = wall_updates
        bearing, detached = audit_bearing(foundation, trial.model, origins, visible=visible)
        if detached:
            raise Rejected(**detached)
        if bearing:
            validation['detail_bearing'] = bearing
        fixtures, lost_support = fixture_baseline.audit(trial.model,origins,visible=visible)
        if lost_support:
            raise Rejected(**lost_support)
        if fixtures:
            validation['fixture_support'] = fixtures
        geometry = digest({key: _shape_key(chosen[key]) for key in order})
        identity_key = geometry
        if allow_material_variants:
            surfaces = [[key, [[list(pos), effective(value), wall]
                               for pos, (value, wall) in sorted(chosen[key]['values'].items())]]
                        for key in order]
            identity_key = (geometry, digest(surfaces))
        if identity_key in seen:
            return None
        seen.add(identity_key)
        choices = {key: chosen[key]['id'] for key in order}
        binding = [working.source_sha256, choices, patches, joints, validation['model_sha256']]
        use = {'use_stops': evidence} if stops else {}
        if stops:
            binding.append(use)
        composition = {}
        if live_compositions:
            composition = dict(composition_profiles={key: sorted(profiles) for key, profiles in live_compositions.items()})
            binding.extend([composition_report['policy_sha256'], composition])
        eaves = dict(eave_backing=eave_backing) if eave_backing else {}
        if eaves:
            binding.append(eaves)
        reading = dict(reading_clearance=reading_clearance) if reading_clearance else {}
        if reading:
            binding.append(reading)
        books = dict(book_wall_glazing=glazing_proofs) if glazing_proofs else {}
        if books:
            binding.append(books)
        hoods = dict(door_hood_checks=hood_proofs) if hood_proofs else {}
        if hoods:
            binding.append(hoods)
        frames = dict(ceiling_frame_checks=frame_proofs) if frame_proofs else {}
        if frames:
            binding.append(frames)
        floors = dict(floor_inlay_checks=floor_proofs) if floor_proofs else {}
        if floors:
            binding.append(floors)
        glass = dict(glazing_panel_checks=panels) if panels else {}
        garden = dict(courtyard_planter_checks=planters) if planters else {}
        rails = dict(edge_guard_checks=guards) if guards else {}
        sill = dict(sill_seat_checks=seats) if seats else {}
        rain = dict(rain_chain_checks=drains) if drains else {}
        wall_lamps = dict(wall_lamp_checks=lamps) if lamps else {}
        ceilings = dict(ceiling_lining_checks=lining) if lining else {}
        display = dict(display_wall_checks=displays) if displays else {}
        if glass:
            binding.append(glass)
        if sill:
            binding.append(sill)
        if rain:
            binding.append(rain)
        if wall_lamps:
            binding.append(wall_lamps)
        if ceilings:
            binding.append(ceilings)
        if display:
            binding.append(display)
        design = {}
        if design_checks:
            design = dict(design_checks=[measurements[row['id']] for row in design_checks])
            binding.extend([design_report['policy_sha256'], design])
        if layout_proofs:
            binding.append(layout_proofs)
        candidate = dict(candidate_sha256=digest(binding), choices=choices, patches=patches,
                         joints=joints, validation=validation, shape_sha256=geometry, **use, **composition, **eaves,
                         **reading, **books, **hoods, **frames, **floors, **glass, **garden, **rails, **sill,
                         **rain, **wall_lamps, **ceilings, **display, **design, **layout_proofs)
        if diverse:
            shapes[candidate['candidate_sha256']] = {key: row['shape'] for key, row in chosen.items()}
        return candidate

    def visit(index, chosen, edits, cells, live_compositions, measurements, offset=0):
        if index == len(order):
            candidate = complete(chosen, edits, cells, live_compositions, measurements)
            if candidate is not None:
                yield candidate
            elif balanced:
                yield rejected_step
            return
        key = order[index]
        options = list(enumerate(domains[key]))
        if key in matching:
            options = [(0, option) for _, option in options if option['id'] == chosen[matching[key]]['id']]
        elif balanced and options and key not in prioritized_units:
            # Spread early branches over deeper choice axes. The first branch
            # still walks the authored preference order from front to back.
            pivot = offset % len(options)
            options = options[pivot:] + options[:pivot]

        def extend(ordinal, option):
            if len(candidates) >= pool_limit:
                stats['candidate_limit_reached'] = True
                return
            if stats['exhausted']:
                return
            if stats['visited'] >= limits['states'] or monotonic() >= deadline:
                stats['exhausted'] = True
                return
            stats['visited'] += 1
            try:
                narrowed, conflict_id = narrow_compositions(live_compositions, key, option['id'])
                if conflict_id:
                    composition_report['pruned_branches'] += 1
                    raise Rejected('COMPOSITION_CONFLICT', composition=conflict_id, part=key)
                conflict = set(edits) & option['edits'].keys()
                if conflict:
                    raise Rejected('DETAIL_OVERLAP', part=key, position=list(min(conflict)))
                next_cells = dict(cells, **{key: option['cells']})
                for row in relations:
                    names = {row['part'], row['target']}
                    if key in names and names <= next_cells.keys():
                        _joint(row, next_cells)
                next_chosen = dict(chosen, **{key: option})
                next_measurements = measurements
                if key in design_by_part:
                    ready, failure = evaluate_design_checks(design_by_part[key], next_chosen, design_cache)
                    if failure:
                        design_report['pruned_branches'] += 1
                        raise Rejected(part=key, **failure)
                    next_measurements = measurements | {row['id']: row for row in ready}
                yield from visit(index + 1, next_chosen, edits | option['edits'], next_cells,
                                 narrowed, next_measurements, offset + ordinal)
            except (Rejected, ChangePolicyError, ModelConflict) as error:
                stats['rejected'] += 1
                issue = (error.issue if isinstance(error, Rejected) else
                         dict(code=error.code if isinstance(error, ModelConflict) else error.kind,
                              part=key, detail=str(error)))
                issues.append(dict(variant=option['id']) | issue)
                if balanced:
                    # Give sibling branches a turn even when this branch could
                    # continue rejecting combinations without yielding a model.
                    yield rejected_step
        branches = (extend(ordinal, option) for ordinal, option in options)
        if balanced:
            yield from interleave(branches)
        else:
            for branch in branches:
                yield from branch

    if not involved_unknown and not composition_issues:
        for candidate in visit(0, {}, {}, host_cells, compositions, {}):
            if candidate is rejected_step:
                continue
            candidates.append(candidate)
            if diverse and request.get('mode') == 'repair' and not preferred and not candidate['patches']:
                break
    working._unchanged()
    def rank(row):
        matches = sum(variant in preferred.get(part, ()) for part, variant in row['choices'].items())
        return -matches, len(row['patches']), tuple(row['choices'].values())

    candidates.sort(key=rank)
    report = dict(composition=composition_report) if composition_report else {}
    if design_report:
        report['design'] = design_report
    if generated_windows:
        report['generated_windows'] = generated_windows
    if generated_eaves:
        report['generated_eaves'] = [dict(part=part, variant=variant, profile=effect['profile'], y=effect['y'],
            outline=effect['outline'], convex_corners=effect['convex_corners'], concave_corners=effect['concave_corners'],
            blocks=len(effect['blocks'])) for (part, variant), effect in generated_eaves.items()]
    if generated_counters:
        report['generated_counters'] = [dict(part=part, variant=variant, **dict(effect, blocks=len(effect['blocks'])))
                                        for (part, variant), effect in generated_counters.items()]
    if generated_reading:
        report['generated_reading_bays'] = [dict(part=part, variant=variant, **dict(effect, blocks=len(effect['blocks'])))
                                            for (part, variant), effect in generated_reading.items()]
    if generated_books:
        report['generated_book_walls'] = [dict(part=part, variant=variant, face=effect['face'],
            sections=effect['sections'], post_projection=effect['post_projection'], projected_posts=effect['projected_posts'],
            blocks=len(effect['blocks']),
            glazing_box=effect['glazing_box'], glazing_cells=len(effect['glazing']))
            for (part, variant), effect in generated_books.items()]
    if generated_hoods:
        report['generated_door_hoods'] = [dict(part=part, variant=variant, face=effect['face'],
            projection=effect['projection'], opening=effect['opening'], approaches=effect['approach'],
            blocks=len(effect['blocks'])) for (part, variant), effect in generated_hoods.items()]
    if generated_frames:
        report['generated_ceiling_frames'] = [dict(part=part,variant=variant,span=effect['span'],
            read_box=effect['read_box'],blocks=len(effect['blocks'])) for (part,variant),effect in generated_frames.items()]
    no_change = bool(not objectives and candidates and not candidates[0]['patches']
                     and request.get('mode') == 'repair' and not preferred)
    if diverse:
        candidates, details = diverse_cohort(candidates, [shapes[row['candidate_sha256']] for row in candidates],
                                            units, 1 if no_change else limits['candidates'])
        report['selection'] = dict(details, legal_pool_limit=pool_limit)
    elif objectives:
        incomplete = stats['exhausted'] or stats['candidate_limit_reached'] or any(
            row['code'] in ('UNKNOWN_SHAPE','USE_ROUTE_UNVERIFIED','EAVE_HOST_UNVERIFIED','OPERATION_ROUTE_UNVERIFIED',
                            'OPERATION_APPROACH_UNVERIFIED',
                            'CONTACT_SEAM_UNVERIFIED','CONTACT_SEAM_VOID_UNVERIFIED')
            for row in issues)
        candidates,details = pareto_cohort(candidates,objectives,count=limits['candidates'],
                                           pool_complete=not incomplete)
        report['selection'] = dict(details,legal_pool_limit=pool_limit)
    if no_change:
        return dict(status='no_change_needed', source_sha256=working.source_sha256,
                    candidates=candidates[:1], issues=issues, search=stats, **report)
    unchanged = bool(candidates and not candidates[0]['patches'])
    if objectives:
        unchanged = bool(candidates and report['selection']['pool_complete'] and report['selection']['preview_complete']
                         and not any(row['patches'] for row in candidates))
    status = ('no_change_needed' if unchanged else
              'candidates_ready' if candidates else 'budget_exhausted' if stats['exhausted'] else
              'evidence_incomplete' if any(row['code'] in ('UNKNOWN_SHAPE', 'USE_ROUTE_UNVERIFIED', 'EAVE_HOST_UNVERIFIED',
                                                          'OPERATION_APPROACH_UNVERIFIED')
                                           for row in issues) else 'infeasible')
    return dict(status=status, source_sha256=working.source_sha256, candidates=candidates, issues=issues, search=stats,
                **report)
