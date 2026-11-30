"""Replay declared component checks against an actual assembled building."""
from nbt_agent import protocol
from nbt_assembly import Volume
from nbt_building.ceiling_frame import compile_ceiling_frame, verify_ceiling_frame
from nbt_building.ceiling_lining import compile_ceiling_lining, verify_ceiling_lining
from nbt_building.contact_seam import compile_contact_seam, verify_contact_seam
from nbt_building.courtyard_planter import compile_courtyard_planter, verify_courtyard_planter
from nbt_building.detail_books import book_wall_glazing, book_wall_read_scope, compile_book_wall, verify_book_wall
from nbt_building.detail_counters import compile_counter_run, counter_rear_reads, verify_counter_rear
from nbt_building.detail_door_hood import compile_door_hood, hood_neighbor_positions, verify_door_hood
from nbt_building.detail_eaves import compile_eave_course, verify_eave_course
from nbt_building.detail_glazing import compile_glazing_panel, verify_glazing_panel
from nbt_building.detail_lighting import compile_pendant_detail, verify_pendant_detail
from nbt_building.gable_clerestory import compile_gable_clerestory, verify_gable_clerestory
from nbt_building.operation_route import compile_operation_route, verify_operation_route
from nbt_building.detail_reading import compile_reading_bay, reading_clearance_points, verify_reading_clearance
from nbt_building.detail_use import evaluate_use_stops, use_stops
from nbt_building.detail_windows import compile_sill_seat, verify_sill_seat
from nbt_building.display_wall import compile_display_wall, verify_display_wall
from nbt_building.floor_inlay import compile_floor_inlay, verify_floor_inlay
from nbt_building.focus_visibility import compile_focus_visibility, verify_focus_visibility
from nbt_building.edge_guard import compile_edge_guard, verify_edge_guard
from nbt_building.rain_chain import compile_rain_chain, verify_rain_chain
from nbt_building.roof_continuity import compile_roof_continuity, roof_read_columns, verify_roof_continuity
from nbt_building.support_contact import compile_support_contact, verify_support_contact
from nbt_building.wall_lamp import compile_wall_lamp, verify_wall_lamp
from nbt_building.window_assembly import compile_window_assembly, verify_window_assembly
from nbt_building.work_surface import compile_work_surface, verify_work_surface
from nbt_collision import PLAYER_WIDTH, check_routes
from nbt_composition.object_scene import inside
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


COMPILERS = {
    'door_hood': compile_door_hood,
    'reading_bay': compile_reading_bay,
    'book_wall': compile_book_wall,
    'display_wall': compile_display_wall,
    'counter_run': compile_counter_run,
    'ceiling_frame': compile_ceiling_frame,
    'ceiling_lining': compile_ceiling_lining,
    'floor_inlay': compile_floor_inlay,
    'courtyard_planter': compile_courtyard_planter,
    'edge_guard': compile_edge_guard,
    'glazing_panel': compile_glazing_panel,
    'pendant_lights': compile_pendant_detail,
    'gable_clerestory': compile_gable_clerestory,
    'sill_seat': compile_sill_seat,
    'rain_chain': compile_rain_chain,
    'wall_lamp': compile_wall_lamp,
}

PROFILE_CHECKS = {
    'eave_course': (compile_eave_course,verify_eave_course),
    'window_assembly': (compile_window_assembly,verify_window_assembly),
}


def _covered(pos, boxes):
    return any(inside(pos, box) for box in boxes)


def _use_checks(raw, effect, key, read, model_box):
    if not isinstance(raw, list) or any(not isinstance(row, dict) or 'part' in row for row in raw):
        raise ValueError('构件复验的 use_stops 须为站位列表，part 由构件复验确定')
    if not raw:
        return []
    rows = [dict(row, id=identifier(row['id']), part=key, start=row.get('start', row.get('feet'))) for row in raw]
    points = [pos for pos, _ in effect['blocks']]
    bounds = [list(map(min, zip(*points))), list(map(max, zip(*points)))]
    model = Volume(tuple(axis + 1 for axis in model_box['hi']))
    grants = [(tuple(box['lo']), tuple(box['hi'])) for box in read]
    return use_stops(model, rows, [dict(id=key, box=bounds)], grants, None)


def compile_detail_checks(definitions, write, read, model_box):
    if not isinstance(definitions, list) or len(definitions) > 16:
        raise ValueError('每个工作包最多声明 16 条构件复验')
    compiled, seen = [], set()
    kinds = COMPILERS.keys() | PROFILE_CHECKS.keys() | {
        'roof_continuity','work_surface','operation_route','focus_visibility','contact_seam','support_contact'}
    for row in definitions:
        if (not isinstance(row, dict) or 'id' not in row or len(row.keys() & kinds) != 1
                or row.keys() - kinds - {'id', 'use_stops'}):
            raise ValueError('构件复验须包含 id 和一条受支持的配方，可声明 use_stops')
        key = identifier(row['id'])
        if key in seen:
            raise ValueError('构件复验 ID 须唯一')
        seen.add(key)
        kind = next(iter(row.keys() & kinds))
        if kind in PROFILE_CHECKS:
            if 'use_stops' in row:
                raise ValueError('Exterior profiles do not declare use_stops')
            effect = PROFILE_CHECKS[kind][0](row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not all(_covered(pos,read) for pos in effect['read_positions']):
                protocol.error('SCOPE_EXCEEDED','外部构件剖面或连接超出工作包读区',details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'support_contact':
            if 'use_stops' in row:
                raise ValueError('Support contact declares only physical contact bounds')
            effect = compile_support_contact(row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not any(all(inside(pos,box) for pos in effect['bounds']) for box in read):
                protocol.error('SCOPE_EXCEEDED','承托接面范围超出工作包读区',details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'contact_seam':
            if 'use_stops' in row:
                raise ValueError('Contact seam is measured at its declared interface')
            effect = compile_contact_seam(row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not all(_covered(pos,read) for pos in effect['read_positions']):
                protocol.error('SCOPE_EXCEEDED', '接缝任一侧超出工作包读区', details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'focus_visibility':
            if 'use_stops' in row:
                raise ValueError('Focus visibility declares its own view feet')
            effect = compile_focus_visibility(row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not any(all(inside(pos,box) for pos in effect['read_box']) for box in read):
                protocol.error('SCOPE_EXCEEDED', '视觉焦点、遮挡视线或观察脚位超出工作包读区', details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'operation_route':
            if 'use_stops' in row:
                raise ValueError('Operation route declares its own stops')
            effect = compile_operation_route(row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not any(all(inside(pos,box) for pos in effect['room']) for box in read):
                protocol.error('SCOPE_EXCEEDED', '操作动线范围超出工作包读区', details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'work_surface':
            if 'use_stops' in row:
                raise ValueError('Work surface uses its own station field')
            effect = compile_work_surface(row[kind],tuple(axis+1 for axis in model_box['hi']))
            if not any(all(inside(pos,box) for pos in effect['read_box']) for box in read):
                protocol.error('SCOPE_EXCEEDED', '操作台面及站位视线超出工作包读区', details={'check':key})
            compiled.append((key,kind,effect,[]))
            continue
        if kind == 'roof_continuity':
            if 'use_stops' in row:
                raise ValueError('Roof continuity has no use_stops')
            effect = compile_roof_continuity(row[kind], tuple(axis+1 for axis in model_box['hi']))
            if not all(_covered(pos, read) for pos in roof_read_columns(effect)):
                protocol.error('SCOPE_EXCEEDED', '屋面连续性复验超出工作包读区', details={'check': key})
            compiled.append((key, kind, effect, []))
            continue
        effect = COMPILERS[kind](row[kind])
        if not all(_covered(pos, write) for pos, _ in effect['blocks']):
            protocol.error('SCOPE_EXCEEDED', '构件复验的方块超出工作包写区', details={'check': key})
        if kind == 'counter_run':
            valid = all(_covered(pos, read) for pos in counter_rear_reads(effect))
        elif kind == 'reading_bay':
            valid = all(_covered(pos, read) for pos in reading_clearance_points(effect))
        else:
            if kind == 'book_wall':
                used = [box for box in write if any(inside(pos, box) for pos, _ in effect['blocks'])]
                bounds = [[min(box['lo'][axis] for box in used) for axis in range(3)],
                          [max(box['hi'][axis] for box in used) for axis in range(3)]]
                effect = book_wall_read_scope(effect, bounds)
            area = effect['sight_box'] if kind == 'book_wall' else effect['read_box']
            valid = any(all(inside(pos, box) for pos in area) for box in read)
            if kind == 'door_hood':
                valid = valid and all(_covered(pos, read) for pos in hood_neighbor_positions(effect) if inside(pos, model_box))
        if not valid:
            protocol.error('SCOPE_EXCEEDED', '构件复验的承托、净空或视线超出工作包读区',
                           details={'check': key})
        compiled.append((key, kind, effect, _use_checks(row.get('use_stops', []), effect, key, read, model_box)))
    return compiled


def enforce_detail_checks(package, before, after, *, start=None):
    definitions = package.get('detail_checks')
    if not definitions:
        return []
    bound = dict(lo=[0, 0, 0], hi=[axis - 1 for axis in before.size])
    proofs = []
    for key, kind, effect, stops in compile_detail_checks(definitions, package['write_boxes'], package['read_boxes'], bound):
        for pos, expected in effect.get('blocks', ()):
            actual = after.get(tuple(pos))
            if effective(actual) != effective(expected):
                protocol.error('DETAIL_CHECK_FAILED', '实际方块与登记构件不一致',
                               details=dict(package_id=package['id'], check=key, kind=kind,
                                            code='DETAIL_STATE_MISMATCH', position=pos, expected=expected, actual=actual))
        if kind == 'door_hood':
            proof, issue = verify_door_hood(after, effect)
        elif kind == 'counter_run':
            proof, issue = verify_counter_rear(after, effect)
        elif kind == 'reading_bay':
            proof, issue = verify_reading_clearance(after, effect)
        elif kind == 'book_wall':
            proof, issue = verify_book_wall(after, dict(effect, glazing=book_wall_glazing(before, effect)))
        elif kind == 'display_wall':
            proof, issue = verify_display_wall(before,after,effect)
        elif kind == 'ceiling_frame':
            proof, issue = verify_ceiling_frame(after, effect)
        elif kind == 'ceiling_lining':
            proof, issue = verify_ceiling_lining(before,after,effect)
        elif kind == 'floor_inlay':
            proof, issue = verify_floor_inlay(before, after, effect)
        elif kind == 'courtyard_planter':
            proof, issue = verify_courtyard_planter(before,after,effect)
        elif kind == 'edge_guard':
            proof, issue = verify_edge_guard(before,after,effect)
        elif kind == 'glazing_panel':
            proof, issue = verify_glazing_panel(before, after, effect)
        elif kind == 'pendant_lights':
            proof, issue = verify_pendant_detail(before, after, effect)
        elif kind == 'gable_clerestory':
            proof, issue = verify_gable_clerestory(before, after, effect)
        elif kind == 'sill_seat':
            proof, issue = verify_sill_seat(before, after, effect)
        elif kind == 'rain_chain':
            proof, issue = verify_rain_chain(before, after, effect)
        elif kind == 'wall_lamp':
            proof, issue = verify_wall_lamp(before, after, effect)
        elif kind == 'roof_continuity':
            proof, issue = verify_roof_continuity(before, after, effect)
        elif kind == 'work_surface':
            proof, issue = verify_work_surface(after,effect,start=start)
        elif kind == 'operation_route':
            proof, issue = verify_operation_route(after,effect)
        elif kind == 'focus_visibility':
            proof, issue = verify_focus_visibility(after,effect)
        elif kind == 'contact_seam':
            proof, issue = verify_contact_seam(after,effect)
        elif kind in PROFILE_CHECKS:
            proof, issue = PROFILE_CHECKS[kind][1](after,effect)
        elif kind == 'support_contact':
            proof, issue = verify_support_contact(before,after,effect,start)
        else:
            proof, issue = {}, None
        if issue:
            protocol.error('DETAIL_CHECK_FAILED', '实际模型未通过登记的构件复验',
                           details=dict(package_id=package['id'], check=key, kind=kind, **issue))
        if stops:
            values = {tuple(pos): (after.get(tuple(pos)), False) for pos, _ in effect['blocks']}
            records, failure = evaluate_use_stops(after, {key: dict(id=key, values=values)}, stops)
            if failure:
                protocol.error('DETAIL_CHECK_FAILED', '实际模型未通过构件操作面或局部接近路线复验',
                               details=dict(package_id=package['id'], check=key, kind=kind, **failure))
            proof['use_stops'] = [
                dict(id=row['id'], face=row['face'], feet=list(row['feet']),
                     distance=row['distance'], **{
                         name: row[name] for name in ('face_cell_half','scope','hit_block','hit_face',
                                                       'hit_position','target_point') if name in row},
                     **({'clearance_width': row['clearance_width']} if 'clearance_width' in row else {}))
                for row in records]
        proofs.append(dict(package_id=package['id'], check=key, kind=kind, **proof))
    return proofs


def verify_detail_access(model, start, proofs, *, before=None, changes=None, host_targets=None):
    """Reach all required operation stances from the frozen building's entrance."""
    stops = [(proof['package_id'], proof['check'], stop)
             for proof in proofs for stop in proof.get('use_stops', ())]
    if not stops:
        return None
    if start is None:
        protocol.error('DETAIL_ACCESS_START_REQUIRED', '整栋操作位复验需要制作源声明入口起点')
    named = [(f'{package_id}/{key}/{stop["id"]}', tuple(stop['feet']), stop.get('clearance_width', PLAYER_WIDTH))
             for package_id, key, stop in stops]
    groups = {}
    for name, feet, width in named:
        groups.setdefault(width, {}).setdefault(feet, name)
    by_width = {width: {name: feet for feet, name in unique.items()} for width, unique in groups.items()}
    for width, targets in by_width.items():
        report = check_routes(model, start, targets, clearance_width=width)
        if report['passed']:
            continue
        by_feet = {tuple(row['feet']): row for row in report['targets']}
        failed = [dict(by_feet[feet], name=name) for name, feet, required in named
                  if required == width and not by_feet[feet]['reachable']]
        details = dict(start=report['start'], inaccessible=failed[:32],
                       search_limit_reached=report['search_limit_reached'],
                       geometry_supported=report['route_geometry_supported'], reason=report.get('failure'))
        if width != PLAYER_WIDTH:
            details['clearance_width'] = width
        if before is not None and changes and failed and report['route_geometry_supported'] and not report['search_limit_reached']:
            from nbt_composition.route_diagnosis import diagnose_access
            diagnostic_routes = {required: dict(points) for required, points in by_width.items()}
            host_points = host_targets.items() if isinstance(host_targets, dict) else enumerate(host_targets or ())
            host = {f'building/{name}': feet for name, feet in host_points}
            if host:
                diagnostic_routes.setdefault(PLAYER_WIDTH, {}).update(host)
            active = diagnostic_routes.pop(width)
            details['diagnosis'] = diagnose_access(before, model, start, active,
                                                   {tuple(row['feet']) for row in failed}, changes,
                                                   clearance_width=width, other_routes=diagnostic_routes)
        protocol.error('DETAIL_ACCESS_FAILED', '整栋模型无法从入口到达声明的操作位', details=details)
    return dict(start=report['start'], geometry_sha256=report['geometry_sha256'],
                stops=[dict(id=name, feet=list(feet), reachable=True,
                            **({'clearance_width': width} if width != PLAYER_WIDTH else {}))
                       for name, feet, width in named])
