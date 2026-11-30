"""Resolve local furniture intents against actual blocks in authorized pages."""
from collections import Counter
from itertools import product
from math import prod

from nbt_agent.structure import build
from nbt_assets.components import placement
from nbt_collision import collision_cells
from nbt_composition.object_scene import attached, halfcells, inside
from nbt_composition.scene_interfaces import FACES, obstacle_height
from nbt_composition.scene_relations import SceneCheckError
from nbt_composition.working_model import point
from nbt_extensions import compile_recipe
from nbt_geometry.box_selection import selection_contains
from nbt_model import AIR_NAMES
from nbt_project.authoring_runs import identifier


TURNS = {'south': 0, 'west': 1, 'north': 2, 'east': 3}
OPPOSITE = {'south': 'north', 'west': 'east', 'north': 'south', 'east': 'west'}
MAX_SURFACE_BLOCKS = 1024
MAX_POSES = 256
MAX_GROUP_POSES = 2048
MAX_BRANCHES = 3
MAX_OBJECT_BLOCKS = 1024


def volume_bounds(points):
    return dict(lo=[min(p[i] for p in points) for i in range(3)],
                hi=[max(p[i] for p in points) for i in range(3)])


def compile_voxels(workspace, recipe, direction):
    if 'state' in recipe:
        data = build(workspace, dict(name='单格摆件', size=[1, 1, 1], anchor=[0, 0, 0], operations=[
            dict(kind='box', label='单格摆件', classification='body', lo=[0, 0, 0], hi=[0, 0, 0],
                 state=recipe['state'])]))
    else:
        data, _ = compile_recipe(workspace, dict(tool='parametric_compile', arguments=recipe))
    # The shelf and bench compilers put the back at positive local Z.
    authored_front = 'north' if recipe.get('kind') in ('shelf', 'bench') else 'south'
    turns = (TURNS[direction] - TURNS[authored_front]) % 4
    x, y, z = data['anchor']
    sx, sy, sz = data['size']
    for _ in range(turns):
        x, z, sx, sz = sz - 1 - z, x, sz, sx
    placed = placement(data, [x, y, z], [sx, sy, sz], turns)
    voxels = {tuple(row[:3]): (op['palette'][row[3]], op['classification'] == 'wall')
              for op in placed['operations'] for row in op['voxels']
              if op['palette'][row[3]] not in AIR_NAMES}
    if not 1 <= len(voxels) <= MAX_OBJECT_BLOCKS:
        raise ValueError('每件语义摆件须实际包含 1～1024 格')
    return voxels


def probe_points(cells, normal):
    """Neighbor of each half-cell on the object's contact plane."""
    axis, sign = FACES[normal]
    edge = (min if sign > 0 else max)(p[axis] for p in cells)
    return sorted(tuple(v - sign if i == axis else v for i, v in enumerate(p))
                  for p in cells if p[axis] == edge)


def find_origins(local, target, normal, relation, gap):
    axis, sign = FACES[normal]
    lo, hi = target['lo'], target['hi']
    a, b = local['lo'], local['hi']
    # A support face may lie on any layer in the declared search volume.
    cut = a[axis] if sign > 0 else b[axis]
    planes = (range(lo[axis], hi[axis] + 1) if relation != 'at_use_side'
              else [hi[axis] if sign > 0 else lo[axis]])
    ranges = []
    for i in range(3):
        if i == axis:
            ranges.append([p + sign * (1 + gap) - cut for p in planes])
        elif relation == 'at_use_side' and i == 1:
            ranges.append([lo[i] - a[i]])
        elif relation == 'at_use_side':
            ranges.append(range(lo[i] - b[i], hi[i] - a[i] + 1))
        else:
            ranges.append(range(lo[i] - a[i], hi[i] - b[i] + 1))
    return product(*ranges)


def failed(code, pos=None, **details):
    return dict(code=code, **({'position': list(pos)} if pos is not None else {}), **details)


class LocalGeometry:
    def __init__(self, workspace, package, working):
        from nbt_refine import protections

        self.workspace = workspace
        self.model = working.model
        self.read_boxes = [package['read_boxes'][i] for i in package['required_pages']]
        self.write_boxes = package['write_boxes']
        self.write_selection = package.get('write_selection')
        self.protected_boxes = package['protected_boxes'] + working.context.get('reserved_boxes', [])
        self.protected = protections(working.model, working._protection_context())
        self.added = {}

    def readable(self, pos):
        return any(inside(pos, box) for box in self.read_boxes)

    def state_at(self, pos):
        if pos in self.added:
            return self.added[pos][0]
        return self.model.get(pos)

    def check_writes(self, positions):
        for pos in sorted(positions):
            if (not any(inside(pos, box) for box in self.write_boxes)
                    or self.write_selection is not None and not selection_contains(self.write_selection, pos)):
                return failed('WRITE_OUT_OF_SCOPE', pos)
            if not self.readable(pos):
                return failed('READ_OUT_OF_SCOPE', pos)
            if pos in self.protected or any(inside(pos, box) for box in self.protected_boxes):
                return failed('PROTECTED_OR_RESERVED', pos)
            value = self.state_at(pos)
            if value not in AIR_NAMES:
                return failed('OCCUPIED', pos, state=value)
            # A tall or unknown shape beneath the write may reach into it.
            below = (pos[0], pos[1] - 1, pos[2])
            if below in positions or below[1] < 0:
                continue
            if not self.readable(below):
                return failed('READ_OUT_OF_SCOPE', below)
            value = self.state_at(below)
            _, reason = collision_cells(value)
            if reason:
                height = obstacle_height(value)
                if height is None or height > 2:
                    return failed('UNKNOWN_CLEARANCE', below, state=value, reason=reason)
        return None

    def check_contact(self, samples, origin, scope, target_positions=None):
        for sample in samples:
            world = tuple(2 * o + h for o, h in zip(origin, sample))
            pos = tuple(v // 2 for v in world)
            if not self.readable(pos):
                return failed('READ_OUT_OF_SCOPE', pos)
            if scope is not None and not inside(pos, scope):
                return failed('CONTACT_OUTSIDE_TARGET', pos)
            if target_positions is not None and pos not in target_positions:
                return failed('CONTACT_OUTSIDE_TARGET', pos)
            value = self.state_at(pos)
            cells, reason = collision_cells(value)
            if reason:
                return failed('UNKNOWN_CONTACT', pos, state=value, reason=reason)
            if tuple(v % 2 for v in world) not in cells:
                return failed('CONTACT_MISSING', pos, state=value)
        return None


def compile_contact_geometry(workspace, item, direction, normal):
    name, kind = item['id'], item['relation']['kind']
    voxels = compile_voxels(workspace, item['object'], direction)
    bounds = volume_bounds(voxels)
    try:
        cells = halfcells(voxels, name)
    except SceneCheckError as exc:
        return None, dict(component=name, code='UNKNOWN_OBJECT_SHAPE',
                          shapes=exc.fields['conflicts'])
    if not cells:
        return None, dict(component=name, code='NO_CONTACT_GEOMETRY')
    # Verify every exposed downward face at the lowest plane, and all
    # rear faces on the contact plane for a wall installation.
    floor = probe_points(cells, 'up')
    wall = probe_points(cells, normal) if kind == 'against' else []
    if not attached(cells, set(floor + wall)):
        return None, dict(component=name, code='UNSUPPORTED_OBJECT_PART')
    return (voxels, bounds, floor, wall), None


def placement_choices(geometry, item, surfaces, completed, compiled, remaining):
    name = item['id']
    relation = item['relation']
    kind, target_id = relation['kind'], relation['target']
    surface = surfaces.get(target_id)
    target = completed.get(target_id)
    if kind == 'on' and target:
        normal, target_bounds = 'up', target['bounds']
        support_positions = target['positions']
        target_bounds = dict(lo=[*target_bounds['lo']], hi=target_bounds['hi'])
        target_bounds['lo'][1] = target_bounds['hi'][1]
    elif kind == 'at_use_side' and target:
        normal, target_bounds = target['facing'], target['bounds']
        support_positions = None
    elif surface and ((kind == 'on' and surface['face'] == 'up') or
                      (kind == 'against' and surface['face'] in TURNS)):
        normal, target_bounds = surface['face'], surface
        support_positions = None
    else:
        raise ValueError(f'{name} 的目标须是关系支持的候选面或在前面成功摆放的对象：{target_id}')

    direction = (OPPOSITE[normal] if kind == 'at_use_side' else normal if kind == 'against'
                 else item.get('facing', 'south'))
    if item.get('facing', direction) != direction:
        raise ValueError(f'{name} 的朝向与摆放关系冲突')
    if 'gap' in relation and kind != 'at_use_side':
        raise ValueError('gap 只适用于 at_use_side')
    key = (name, direction, normal)
    if key not in compiled:
        compiled[key] = compile_contact_geometry(geometry.workspace, item, direction, normal)
    contact, blocker = compiled[key]
    if blocker:
        return [], blocker, 0, False
    voxels, bounds, floor, wall = contact
    near = item.get('near') or [(a + b) / 2 for a, b in zip(target_bounds['lo'], target_bounds['hi'])]
    origins = sorted(find_origins(bounds, target_bounds, normal, kind, relation.get('gap', 0)),
                     key=lambda p: (sum((p[i] + (bounds['lo'][i] + bounds['hi'][i]) / 2 - near[i]) ** 2
                                        for i in range(3)), p))
    viable, examples, rejected = [], {}, Counter()
    examined = 0
    for origin in origins[:min(MAX_POSES, remaining)]:
        examined += 1
        positions = {tuple(o + v for o, v in zip(origin, p)): value for p, value in voxels.items()}
        conflict = (geometry.check_writes(positions) or
                    geometry.check_contact(floor, origin, target_bounds if kind == 'on' else None, support_positions))
        if not conflict and wall:
            conflict = geometry.check_contact(wall, origin, target_bounds)
        if conflict:
            code = conflict['code']
            rejected[code] += 1
            examples.setdefault(code, conflict)
        else:
            viable.append((origin, positions))
            if len(viable) == MAX_BRANCHES:
                break
    limited = len(origins) > examined
    if not viable:
        blocker = dict(component=name, code='NO_COMPATIBLE_POSE', target=target_id,
                       rejected=dict(rejected), examples=list(examples.values()), search_limited=limited)
        return [], blocker, examined, limited
    choices = []
    for origin, positions in viable:
        choice = dict(id=name, origin=list(origin), bounds=volume_bounds(positions), facing=direction,
                      relation=relation, contact_half_faces=dict(base=len(floor), wall=len(wall)),
                      alternatives=[list(p) for p, _ in viable if p != origin], positions=positions)
        if rejected:
            choice['skipped'] = dict(rejected)
        choices.append(choice)
    return choices, None, examined, limited


def resolve(workspace, package, working, plan):
    """Try the ordered group with bounded, deterministic backtracking."""
    geometry = LocalGeometry(workspace, package, working)
    surfaces = {}
    for surface in plan.get('surfaces', []):
        name = identifier(surface['id'])
        lo, hi = point(surface['lo']), point(surface['hi'])
        if (name in surfaces or any(a > b for a, b in zip(lo, hi)) or
                prod(b - a + 1 for a, b in zip(lo, hi)) > MAX_SURFACE_BLOCKS):
            raise ValueError('候选面 ID 须唯一，范围须有效，最多 1024 格')
        if not any(inside(lo, bounds) and inside(hi, bounds) for bounds in geometry.read_boxes):
            raise ValueError('候选面的整个搜索盒须位于一个已核对的读取页内')
        surfaces[name] = surface


    completed, compiled = {}, {}
    remaining = MAX_GROUP_POSES
    items = plan['items']

    def search(index):
        nonlocal remaining
        if index == len(items):
            return dict(completed), dict(geometry.added), None
        item = items[index]
        choices, blocker, examined, limited = placement_choices(
            geometry, item, surfaces, completed, compiled, remaining)
        remaining -= examined
        if blocker:
            return dict(completed), dict(geometry.added), dict(blocker)
        best = None
        for choice in choices:
            name, positions = item['id'], choice['positions']
            completed[name] = choice
            geometry.added.update(positions)
            outcome = search(index + 1)
            if outcome[2] is None:
                return outcome
            limited |= outcome[2].get('search_limited', False)
            if best is None or len(outcome[0]) > len(best[0]):
                best = outcome
            for position in positions:
                del geometry.added[position]
            del completed[name]
            if remaining == 0:
                limited = True
                break
        if limited:
            best[2]['search_limited'] = True
        return best

    return search(0)
