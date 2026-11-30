"""Measure authored facade relationships on occupied half cells."""
from collections import defaultdict, deque
from dataclasses import dataclass

from nbt_collision import FACING
from nbt_composition.working_model import point


@dataclass(frozen=True)
class Measurement:
    part: str
    metric: str
    bounds: tuple
    span_half: int


def _measurement(raw, boxes):
    allowed = {'part', 'metric', 'box', 'span_half'}
    if not isinstance(raw, dict) or not {'part', 'metric'} <= raw.keys() <= allowed:
        raise ValueError('Invalid detail design measurement')
    part, metric = raw['part'], raw['metric']
    if not isinstance(part, str) or part not in boxes or metric not in ('front', 'top', 'bottom'):
        raise ValueError('Design measurement needs a declared part and a supported metric')
    bounds = boxes[part]
    if 'box' in raw:
        if not isinstance(raw['box'], list) or len(raw['box']) != 2:
            raise ValueError('Design measurement box needs two integer corners')
        lo, hi = map(point, raw['box'])
        if any(not a <= b <= c <= d for a, b, c, d in zip(bounds[0], lo, hi, bounds[1])):
            raise ValueError('Design measurement box is outside its node')
        bounds = lo, hi
    span = raw.get('span_half', 1)
    if type(span) is not int or span < 1:
        raise ValueError('Design measurement span_half must be positive')
    return Measurement(part, metric, bounds, span)


def compile_design_checks(raw, nodes):
    if not isinstance(raw, list) or len(raw) > 32:
        raise ValueError('design_checks must contain at most 32 constraints')
    if not raw:
        return []
    boxes = {node['id']: tuple(map(point, node['box'])) for node in nodes}
    checks, names = [], set()
    allowed = {'id', 'a', 'b', 'face', 'min_half', 'max_half'}
    for row in raw:
        if not isinstance(row, dict) or not {'id', 'a', 'face'} <= row.keys() <= allowed:
            raise ValueError('Invalid design check fields')
        name, face = row['id'], row['face']
        if not isinstance(name, str) or not name.strip() or len(name) > 64 or name in names:
            raise ValueError('Design check IDs must be nonempty and unique')
        if not isinstance(face, str) or face not in FACING:
            raise ValueError('Design checks require a horizontal facade direction')
        low, high = row.get('min_half'), row.get('max_half')
        limits = [row[key] for key in ('min_half', 'max_half') if key in row]
        if not limits or any(type(value) is not int for value in limits) or (len(limits) == 2 and low > high):
            raise ValueError('Design checks need ordered integer half-cell bounds')
        a = _measurement(row['a'], boxes)
        b = _measurement(row['b'], boxes) if 'b' in row else None
        if b and ('front' in (a.metric, b.metric)) and a.metric != b.metric:
            raise ValueError('An outward coordinate must be compared to another outward coordinate')
        checks.append(dict(id=name, a=a, b=b, face=face, min_half=low, max_half=high))
        names.add(name)
    return checks


def checks_by_part(checks):
    result = defaultdict(list)
    for check in checks:
        result[check['a'].part].append(check)
        if check['b'] and check['b'].part != check['a'].part:
            result[check['b'].part].append(check)
    return result


def _continuous_profile(columns, span):
    # Maximum elevation/depth sustained across a contiguous interval of the
    # requested width. Use a rolling minimum with a monotonic queue.
    bounds, last, length, best = deque(), None, 0, None
    for column, value in sorted(columns.items()):
        if last is None or column != last + 1:
            bounds.clear()
            length = 0
        length += 1
        last = column
        if bounds and bounds[0][0] <= column - span:
            bounds.popleft()
        while bounds and bounds[-1][1] >= value:
            bounds.pop()
        bounds.append((column, value))
        if length >= span:
            level = bounds[0][1]
            best = level if best is None else max(best, level)
    return best


def measure_half_cells(selector, cells, face):
    dx, dz = FACING[face]
    axis = 0 if dx else 2
    tangent = 2 - axis
    sign = dx or dz
    lo, hi = selector.bounds
    columns = {}
    for cell in cells:
        if not all(a <= pos // 2 <= b for a, pos, b in zip(lo, cell, hi)):
            continue
        if selector.metric == 'front':
            level = cell[axis] + 1 if sign > 0 else -cell[axis]
        elif selector.metric == 'top':
            level = cell[1] + 1
        else:
            level = -cell[1]
        key = cell[tangent]
        columns[key] = max(columns.get(key, level), level)
    best = _continuous_profile(columns, selector.span_half)
    return -best if best is not None and selector.metric == 'bottom' else best


def evaluate_design_checks(checks, selected, cache):
    def measure(selector, face):
        option = selected[selector.part]
        key = selector, option['id'], face
        if key not in cache:
            cache[key] = measure_half_cells(selector, option['cells'], face)
        return cache[key]

    def describe(selector):
        return dict(part=selector.part, metric=selector.metric, span_half=selector.span_half,
                    box=[list(point) for point in selector.bounds])

    passed = []
    for check in checks:
        a, b, face = check['a'], check['b'], check['face']
        if a.part not in selected or (b and b.part not in selected):
            continue
        left = measure(a, face)
        right = measure(b, face) if b else 0
        result = dict(id=check['id'], face=face, a_half=left, b_half=right,
                      a=describe(a), b=describe(b) if b else None,
                      min_half=check['min_half'], max_half=check['max_half'])
        if left is None or right is None:
            return [], dict(code='DESIGN_MEASUREMENT_EMPTY', check=check['id'], measurement=result)
        difference = left - right
        result['difference_half'] = difference
        if ((check['min_half'] is not None and difference < check['min_half']) or
                (check['max_half'] is not None and difference > check['max_half'])):
            return [], dict(code='DESIGN_RULE_CONFLICT', check=check['id'], difference_half=difference,
                            measurement=result)
        passed.append(result)
    return passed, None
