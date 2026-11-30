"""Exact voxel selections formed by adding and subtracting inclusive boxes."""

MAX_SELECTION_BOXES = 32


def includes_position(box, position):
    return all(lo <= value <= hi for lo, value, hi in zip(box['lo'], position, box['hi']))


def selection_contains(selection, position):
    return (any(includes_position(box, position) for box in selection['include'])
            and not any(includes_position(box, position) for box in selection['exclude']))


def bounded_selection(raw, bounds):
    if not isinstance(raw, dict) or set(raw) - {'include', 'exclude'}:
        raise ValueError('选区须由 include 和可选的 exclude 组成')

    def boxes(group, minimum):
        value = raw.get(group, [])
        if not isinstance(value, list) or not minimum <= len(value) <= MAX_SELECTION_BOXES:
            raise ValueError(f'选区 {group} 须包含 {minimum}～{MAX_SELECTION_BOXES} 个盒')
        result = []
        for box in value:
            if not isinstance(box, dict) or set(box) != {'lo', 'hi'}:
                raise ValueError('选区盒须有 lo 和 hi')
            lo, hi = box['lo'], box['hi']
            if (not all(isinstance(point, list) and len(point) == 3 and all(type(n) is int for n in point)
                        for point in (lo, hi)) or any(a > b for a, b in zip(lo, hi))
                    or not any(includes_position(parent, lo) and includes_position(parent, hi) for parent in bounds)):
                raise ValueError('选区盒必须位于一个授权盒内，且使用有序全局整数 XYZ')
            result.append(dict(lo=list(lo), hi=list(hi)))
        return result

    return dict(include=boxes('include', 1), exclude=boxes('exclude', 0))


def intersect_selection(selection, bounds):
    result = {}
    for part, boxes in selection.items():
        result[part] = []
        for box in boxes:
            lo = [max(a, b) for a, b in zip(box['lo'], bounds['lo'])]
            hi = [min(a, b) for a, b in zip(box['hi'], bounds['hi'])]
            if all(a <= b for a, b in zip(lo, hi)):
                result[part].append(dict(lo=lo, hi=hi))
    return result


def local_selection(selection, origin):
    return {part: [{corner: [value - offset for value, offset in zip(point, origin)]
                    for corner, point in box.items()} for box in boxes]
            for part, boxes in selection.items()}
