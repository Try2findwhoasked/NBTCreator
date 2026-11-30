"""Place lanterns under exact mount faces with continuous vertical chains."""
import math

from nbt_collision import collision_cells
from nbt_geometry.placement import finish_plan
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


CHAIN = state('chain[axis=y,waterlogged=false]')
LIGHTS = {
    name: state(f'{name}[hanging=true,waterlogged=false]')
    for name in ('lantern', 'soul_lantern')
}
DOWN_FACE = {(x, 0, z) for x in (0, 1) for z in (0, 1)}


def _clearance(model, x, z, lamp_y, bottom):
    for level in range(lamp_y - 1, bottom - 1, -1):
        occupied, reason = collision_cells(model.get((x, level, z)))
        if occupied or reason:
            top = level + (1 if reason else (max(cell[1] for cell in occupied) + 1) / 2)
            return lamp_y - top, top
    return None, None


def fixture_blocks(fixture):
    """Return one declared fixture's mount and exact chain/lantern states."""
    from nbt_tools import xyz

    if not isinstance(fixture, dict) or 'mount' not in fixture or fixture.keys() - {'mount', 'drop', 'light'}:
        raise ValueError('Invalid pendant fixture fields')
    mount = xyz(fixture['mount'], True)
    drop = fixture.get('drop', 1)
    light = fixture.get('light', 'lantern')
    if type(drop) is not int or not 0 <= drop <= 6 or not isinstance(light, str) or light not in LIGHTS:
        raise ValueError('Pendant fixtures require 0 to 6 chains and a supported lantern')
    x, y, z = mount
    lamp_y = y-drop-1
    blocks = [((x, lamp_y, z), LIGHTS[light])]
    blocks.extend(((x, level, z), CHAIN) for level in range(lamp_y+1, y))
    return mount, drop, light, blocks


def pendant_lights_plan(model, operation, protected=()):
    from nbt_tools import xyz

    lo, hi = xyz(operation['lo'], True), xyz(operation['hi'], True)
    scope = operation.get('write_bounds')
    bottom = scope['lo'][1] if scope else 0
    fixtures = operation['fixtures']
    if not isinstance(fixtures, list) or not 1 <= len(fixtures) <= 64:
        raise ValueError('Pendant lights require 1 to 64 fixtures')
    minimum = operation.get('min_clearance', 2.5)
    if type(minimum) not in (int, float) or not math.isfinite(minimum) or minimum < 0:
        raise ValueError('Pendant light clearance must be finite and nonnegative')
    edits, columns, evidence = {}, set(), []
    for fixture in fixtures:
        mount, drop, light, blocks = fixture_blocks(fixture)
        x, y, z = mount
        if not model.in_bounds(mount) or (x, z) in columns:
            raise ValueError('Pendant light mounts must be in bounds and use distinct columns')
        if scope and not all(a <= coordinate <= b for a, coordinate, b in zip(scope['lo'], mount, scope['hi'])):
            raise ValueError('Pendant mount exceeds the selection read scope')
        columns.add((x, z))
        host = model.get(mount)
        occupied, reason = collision_cells(host)
        if reason or not DOWN_FACE <= set(occupied):
            raise ValueError(f'Pendant mount lacks a complete lower face at {mount}')
        lamp = blocks[0][0]
        lamp_y = lamp[1]
        for p, value in blocks:
            if not all(a <= coordinate <= b for a, coordinate, b in zip(lo, p, hi)):
                raise ValueError(f'Pendant fixture exceeds selection at {p}')
            current = model.get(p)
            if current in AIR_NAMES:
                edits[p] = value
            elif effective(current) == effective(value):
                edits[p] = current
            else:
                raise ValueError(f'Pendant fixture destination occupied at {p}')
        clearance, obstruction_top = _clearance(model, x, z, lamp_y, bottom)
        if scope and clearance is None and lamp_y - bottom < minimum:
            raise ValueError('Selection does not include enough space to verify pendant clearance')
        if clearance is not None and clearance < minimum:
            raise ValueError(f'Pendant fixture has only {clearance:g} blocks of clearance at {lamp}')
        evidence.append(dict(mount=list(mount), mount_state=host, chains=drop, lantern=list(lamp),
                             light=light, clearance=clearance, obstruction_top=obstruction_top))
    return finish_plan(model, operation, edits, protected, fixtures=evidence, eligible=len(edits),
                       min_clearance=minimum, runtime_verified=False)
