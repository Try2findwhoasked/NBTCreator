"""Scope and count recipe-generated candidates before the shared detail search."""
from itertools import product

from nbt_building.ceiling_frame import compile_ceiling_frame
from nbt_building.ceiling_lining import compile_ceiling_lining
from nbt_building.courtyard_planter import compile_courtyard_planter
from nbt_building.detail_books import book_wall_glazing, book_wall_read_scope, compile_book_wall
from nbt_building.detail_counters import compile_counter_run, counter_rear_reads
from nbt_building.detail_door_hood import compile_door_hood, hood_neighbor_positions
from nbt_building.detail_eaves import PinchedEave, compile_eave_run, eave_reads
from nbt_building.detail_glazing import compile_glazing_panel, glaze_proposal
from nbt_building.detail_reading import compile_reading_bay, reading_clearance_points
from nbt_building.detail_windows import compile_sill_seat, compile_window_bay, transparent_aperture
from nbt_building.display_wall import compile_display_wall, display_backing_issue
from nbt_building.floor_inlay import compile_floor_inlay
from nbt_building.edge_guard import compile_edge_guard
from nbt_building.rain_chain import compile_rain_chain
from nbt_building.wall_lamp import compile_wall_lamp

GENERATED_VARIANTS = {'window_bay', 'eave_run', 'counter_run', 'reading_bay', 'book_wall', 'door_hood',
                      'ceiling_frame', 'floor_inlay', 'courtyard_planter', 'edge_guard', 'glazing_panel', 'sill_seat',
                      'rain_chain', 'wall_lamp', 'ceiling_lining', 'display_wall'}


def _contains(bounds, pos):
    return all(a <= v <= b for a, v, b in zip(bounds[0], pos, bounds[1]))


def expand_detail_nodes(nodes, model, read_boxes, block_limit, wall_positions):
    updated, windows, obstructions, eaves, counters, reading, books, hoods, blocked = [], [], {}, {}, {}, {}, {}, {}, {}
    frames, floors, planters, guards, glazings, seats, chains, lamps, lining = {}, {}, {}, {}, {}, {}, {}, {}, {}
    displays = {}
    block_count = 0
    for node in nodes:
        window_site, eave_site, glazing_site, seat_site, variants = None, None, None, None, []
        for variant in node['variants']:
            key = node['id'], variant['id']
            forms = variant.keys() & GENERATED_VARIANTS
            if forms and len(forms | (variant.keys() & {'blocks', 'recipe'})) != 1:
                raise ValueError('A generated detail variant cannot also declare blocks, a recipe, or another generated component')
            if 'window_bay' in variant:
                effect = compile_window_bay(variant['window_bay'])
                aperture = (effect['opening'], effect['face'])
                if window_site and aperture != window_site:
                    raise ValueError('Generated variants of one node must use the same window aperture')
                window_site = aperture
                prism = effect['view_box']
                if not all(model.in_bounds(pos) for pos in prism) or (read_boxes and not any(
                        all(_contains(grant, pos) for pos in prism) for grant in read_boxes)):
                    raise ValueError('Window aperture and sightline exceed the detail read scope')
                if prism not in obstructions:
                    obstructions[prism] = next((pos for pos in product(*(range(a,b+1) for a,b in zip(*prism)))
                                                if not transparent_aperture(model.get(pos))), None)
                obstruction = obstructions[prism]
                if obstruction is not None:
                    blocked[key] = dict(code='WINDOW_APERTURE_OBSTRUCTED', position=list(obstruction))
                variant = dict(variant, blocks=effect['blocks'])
                windows.append(dict(part=key[0], variant=key[1], profile=variant['window_bay']['profile'], face=effect['face'],
                                    opening=[list(p) for p in effect['opening']],
                                    view_box=[list(p) for p in prism], size_uv=[effect['width'], effect['height']],
                                    blocks=len(effect['blocks'])))
            if 'sill_seat' in variant:
                effect = compile_sill_seat(variant['sill_seat'])
                pair = effect['jambs'], effect['face']
                if seat_site and pair != seat_site:
                    raise ValueError('Sill-seat variants of one node must use the same jambs and face')
                seat_site = pair
                bounds = effect['read_box']
                if not all(model.in_bounds(pos) for pos in bounds) or (read_boxes and not any(
                        all(_contains(grant, pos) for pos in bounds) for grant in read_boxes)):
                    raise ValueError('Sill-seat bearing and stair neighbours exceed the detail read scope')
                seats[key] = effect
                variant = dict(variant, blocks=[[pos,value,tuple(pos) in wall_positions]
                                                for pos,value in effect['blocks']])
            if 'eave_run' in variant:
                try:
                    effect = compile_eave_run(variant['eave_run'], model.size)
                except PinchedEave as error:
                    blocked[key] = dict(code='EAVE_PINCH', detail=str(error))
                else:
                    current = effect['outline'], effect['y']
                    if eave_site and current != eave_site:
                        raise ValueError('Generated variants of one node must use the same eave outline and level')
                    eave_site = current
                    if read_boxes and any(not any(_contains(box, pos) for box in read_boxes) for pos in eave_reads(effect)):
                        raise ValueError('Eave backing and bracket neighbors exceed the detail read scope')
                    eaves[key] = effect
                    variant = dict(variant, blocks=effect['blocks'])
            if 'counter_run' in variant:
                effect = compile_counter_run(variant['counter_run'])
                variant = dict(variant, blocks=effect['blocks'])
                if any(not model.in_bounds(pos) or (
                        read_boxes and not any(_contains(box,pos) for box in read_boxes))
                        for pos in counter_rear_reads(effect)):
                    raise ValueError('Counter rear case footing and register top exceed the detail read scope')
                counters[key] = effect
            if 'reading_bay' in variant:
                effect = compile_reading_bay(variant['reading_bay'])
                variant = dict(variant, blocks=effect['blocks'])
                if any(not model.in_bounds(pos) or (
                        read_boxes and not any(_contains(box,pos) for box in read_boxes))
                        for pos in reading_clearance_points(effect)):
                    raise ValueError('Reading bay clearance and fixture top exceed the detail read scope')
                reading[key] = effect
            if 'book_wall' in variant:
                effect = book_wall_read_scope(compile_book_wall(variant['book_wall']), node['box'])
                sight = effect['sight_box']
                if not all(model.in_bounds(pos) for pos in sight) or (read_boxes and not any(
                        all(_contains(grant, pos) for pos in sight) for grant in read_boxes)):
                    raise ValueError('Book wall glazing and sightline exceed the detail read scope')
                books[key] = dict(effect, glazing=book_wall_glazing(model, effect))
                variant = dict(variant, blocks=effect['blocks'])
            if 'display_wall' in variant:
                effect = compile_display_wall(variant['display_wall'])
                bounds = effect['read_box']
                if not all(model.in_bounds(p) for p in bounds) or (read_boxes and not any(
                        all(_contains(grant,p) for p in bounds) for grant in read_boxes)):
                    raise ValueError('Display wall and backing exceed the detail read scope')
                if issue := display_backing_issue(model,model,effect):
                    blocked[key] = issue
                else:
                    displays[key] = effect
                    variant = dict(variant,blocks=effect['blocks'])
            if 'door_hood' in variant:
                effect = compile_door_hood(variant['door_hood'])
                site = effect['read_box']
                if not all(model.in_bounds(pos) for pos in site) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in site) for grant in read_boxes)):
                    raise ValueError('Door hood approach and backing exceed the detail read scope')
                if read_boxes and any(model.in_bounds(pos) and not any(_contains(grant,pos) for grant in read_boxes)
                                      for pos in hood_neighbor_positions(effect)):
                    raise ValueError('Door hood stair neighbours exceed the detail read scope')
                hoods[key] = effect
                variant = dict(variant, blocks=effect['blocks'])
            if 'ceiling_frame' in variant:
                effect = compile_ceiling_frame(variant['ceiling_frame'])
                bounds = effect['read_box']
                if not all(model.in_bounds(pos) for pos in bounds) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in bounds) for grant in read_boxes)):
                    raise ValueError('Ceiling sockets and light clearance exceed the detail read scope')
                frames[key] = effect
                variant = dict(variant, blocks=effect['blocks'])
            if 'ceiling_lining' in variant:
                effect = compile_ceiling_lining(variant['ceiling_lining'])
                bounds = effect['read_box']
                if not all(model.in_bounds(pos) for pos in bounds) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in bounds) for grant in read_boxes)):
                    raise ValueError('Ceiling lining and its roof backing exceed the detail read scope')
                lining[key] = effect
                variant = dict(variant, blocks=[[pos,value,tuple(pos) in wall_positions]
                                                for pos,value in effect['blocks']])
            if 'floor_inlay' in variant:
                effect = compile_floor_inlay(variant['floor_inlay'])
                bounds = effect['read_box']
                if not all(model.in_bounds(pos) for pos in bounds) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in bounds) for grant in read_boxes)):
                    raise ValueError('Floor inlay and substrate exceed the detail read scope')
                floors[key] = effect
                if 'stencil' in variant['floor_inlay']:
                    variant = dict(variant, blocks=[[pos,value,tuple(pos) in wall_positions]
                                                    for pos,value in effect['blocks']])
                else:
                    variant = dict(variant, blocks=effect['blocks'])
            if 'courtyard_planter' in variant:
                effect = compile_courtyard_planter(variant['courtyard_planter'])
                site = effect['read_box']
                if not all(model.in_bounds(pos) for pos in site) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in site) for grant in read_boxes)):
                    raise ValueError('Planter and footing exceed the detail read scope')
                planters[key] = effect
                variant = dict(variant, blocks=effect['blocks'])
            if 'edge_guard' in variant:
                effect = compile_edge_guard(variant['edge_guard'])
                site = effect['read_box']
                if not all(model.in_bounds(pos) for pos in site) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in site) for grant in read_boxes)):
                    raise ValueError('Edge guard and its actual neighbours exceed the detail read scope')
                guards[key] = effect
                variant = dict(variant, blocks=effect['blocks'])
            if 'rain_chain' in variant:
                effect = compile_rain_chain(variant['rain_chain'])
                site = effect['read_box']
                if not all(model.in_bounds(pos) for pos in site) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in site) for grant in read_boxes)):
                    raise ValueError('Rain-chain supports must stay within the detail read scope')
                chains[key] = effect
                variant = dict(variant, blocks=[[pos,value,tuple(pos) in wall_positions]
                                                for pos,value in effect['blocks']])
            if 'wall_lamp' in variant:
                effect = compile_wall_lamp(variant['wall_lamp'])
                site = effect['read_box']
                if not all(model.in_bounds(pos) for pos in site) or (read_boxes and not any(
                        all(_contains(grant,pos) for pos in site) for grant in read_boxes)):
                    raise ValueError('Wall lamp backing and floor exceed the detail read scope')
                lamps[key] = effect
                variant = dict(variant, blocks=effect['blocks'])
            if 'glazing_panel' in variant:
                effect = compile_glazing_panel(variant['glazing_panel'])
                site = effect.get('reveal',{}).get('wall_opening',effect['opening']), effect['face']
                if glazing_site and glazing_site != site:
                    raise ValueError('Glazing variants of one node must use the same aperture')
                glazing_site = site
                bounds = effect['read_box']
                if read_boxes and not any(all(_contains(grant, pos) for pos in bounds) for grant in read_boxes):
                    raise ValueError('Glazing edges and backing exceed the detail read scope')
                states, _, issue = glaze_proposal(model, effect)
                if issue:
                    blocked[key] = issue
                else:
                    glazings[key] = effect
                    variant = dict(variant, blocks=[[list(pos), value, pos in wall_positions and value != 'minecraft:air']
                                                     for pos, value in states.items()])
            blocks = variant.get('blocks', [])
            if isinstance(blocks, list):
                block_count += len(blocks)
            if block_limit is not None and block_count > block_limit:
                raise ValueError('Expanded detail domains exceed the package search budget')
            variants.append(variant)
        updated.append(dict(node, variants=variants))
    clear = list(obstructions) + [effect['approach'] for effect in hoods.values()]
    return updated, windows, clear, eaves, counters, reading, books, hoods, frames, floors, planters, guards, glazings, seats, chains, lamps, lining, displays, blocked
