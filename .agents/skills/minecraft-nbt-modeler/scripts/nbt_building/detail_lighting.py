"""Replay independently installed pendant fixtures during authoring review."""

import math

from nbt_building.pendants import fixture_blocks, pendant_lights_plan
from nbt_model import AIR_NAMES
from nbt_registry import effective


def compile_pendant_detail(spec):
    if (not isinstance(spec, dict) or 'fixtures' not in spec
            or spec.keys() - {'fixtures', 'floor_y', 'min_clearance'}):
        raise ValueError('Invalid pendant_lights detail fields')
    fixtures = spec['fixtures']
    if not isinstance(fixtures, list) or not 1 <= len(fixtures) <= 64:
        raise ValueError('Pendant lights require 1 to 64 fixtures')
    bottom = spec.get('floor_y', 0)
    clearance = spec.get('min_clearance', 2.5)
    if (type(bottom) is not int or bottom < 0 or type(clearance) not in (int, float)
            or not math.isfinite(clearance) or clearance < 0):
        raise ValueError('Invalid pendant floor or clearance')
    mounts, columns, occupancy = [], set(), []
    for fixture in fixtures:
        mount, _, _, blocks = fixture_blocks(fixture)
        x,y,z = mount
        if (x,z) in columns or blocks[0][0][1] <= bottom:
            raise ValueError('Pendant fixtures need distinct columns above the inspected floor')
        columns.add((x,z))
        mounts.append(mount)
        occupancy.extend((list(pos), value) for pos,value in blocks)

    lo = [min(x for x,_,_ in mounts), bottom, min(z for _,_,z in mounts)]
    hi = list(map(max,zip(*mounts)))
    operation = dict(kind='pendant_lights', lo=lo, hi=hi, fixtures=fixtures,
                     write_bounds=dict(lo=lo,hi=hi), min_clearance=clearance)
    return dict(blocks=occupancy, read_box=[lo,hi], operation=operation, mounts=mounts)


def verify_pendant_detail(before, after, effect):
    for raw, expected in effect['blocks']:
        prior = before.get(tuple(raw))
        if prior not in AIR_NAMES and effective(prior) != effective(expected):
            return None, dict(code='PENDANT_DESTINATION_OCCUPIED',position=raw,state=prior)
    try:
        edits, proof = pendant_lights_plan(after, effect['operation'])
    except ValueError as error:
        return None, dict(code='PENDANT_GEOMETRY_FAILED',
                          mounts=[list(pos) for pos in effect['mounts']], reason=str(error))
    if edits:
        return None, dict(code='PENDANT_FIXTURE_NOT_INSTALLED',position=list(edits[0][0]))
    return dict(fixtures=proof['fixtures']), None
