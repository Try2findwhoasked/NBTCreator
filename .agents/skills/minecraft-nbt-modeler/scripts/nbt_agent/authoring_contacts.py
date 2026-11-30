"""Declared half-cell support and seam evidence for a leaf candidate."""
from nbt_collision import collision_cells
from nbt_composition.scene_interfaces import FACES
from nbt_composition.working_model import point
from nbt_geometry.box_selection import includes_position


def bind_contacts(specs, read_boxes, identifier):
    if not isinstance(specs, list) or len(specs) > 16:
        raise ValueError('每个构件包最多登记 16 项接触检查')
    result, identifiers = [], set()
    for spec in specs:
        if not isinstance(spec, dict) or set(spec) != {'id', 'face', 'first', 'second', 'min_half_faces'}:
            raise ValueError('接触检查须声明 ID、朝向、两侧坐标及最低接触半格面数')
        name, face = identifier(spec['id']), spec['face']
        first, second = point(spec['first']), point(spec['second'])
        minimum = spec['min_half_faces']
        if name in identifiers or face not in FACES or type(minimum) is not int or not 0 <= minimum <= 4:
            raise ValueError('接触检查的 ID、朝向或最低面数无效')
        axis, step = FACES[face]
        expected = tuple(value + (step if i == axis else 0) for i, value in enumerate(first))
        if expected != second or any(not any(includes_position(box, position) for box in read_boxes)
                                     for position in (first, second)):
            raise ValueError('接触面两侧须直接相邻并各自位于必读方块页')
        identifiers.add(name)
        result.append(dict(id=name, face=face, first=list(first), second=list(second), min_half_faces=minimum))
    return result


def evaluate_contacts(package, working):
    results = []
    for check in package.get('contact_checks', []):
        axis, step = FACES[check['face']]
        planes = (1, 0) if step > 0 else (0, 1)
        states = [working.model.get(tuple(check[side])) for side in ('first', 'second')]
        faces, reasons = [], []
        for state, plane in zip(states, planes):
            cells, reason = collision_cells(state)
            if reason:
                reasons.append(reason)
                faces.append(set())
                continue
            faces.append({tuple(value for i, value in enumerate(cell) if i != axis)
                          for cell in cells if cell[axis] == plane})
        shared = len(faces[0] & faces[1]) if not reasons else None
        status = 'unknown' if reasons else 'passed' if shared >= check['min_half_faces'] else 'failed'
        result = dict(check, status=status, half_faces=shared, states=states)
        if reasons:
            result['reasons'] = reasons
        results.append(result)
    return results
