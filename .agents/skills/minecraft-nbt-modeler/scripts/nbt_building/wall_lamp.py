"""Fit a short, grounded wall arm and a native hanging lantern."""
from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.detail_lighting import compile_pendant_detail, verify_pendant_detail
from nbt_building.structural_members import full, grain
from nbt_collision import FACING
from nbt_composition.working_model import point
from nbt_model import AIR_NAMES
from nbt_registry import effective


def compile_wall_lamp(spec):
    required = {'backing','face','projection'}
    optional = {'drop','light','floor_y','min_clearance','beam'}
    if not isinstance(spec,dict) or not required <= spec.keys() or spec.keys()-required-optional:
        raise ValueError('Invalid wall_lamp fields')
    face, span = spec['face'],spec['projection']
    if not isinstance(face,str) or face not in FACING or type(span) is not int or not 1<=span<=3:
        raise ValueError('Wall lamp requires a horizontal face and one to three short arm blocks')
    x,y,z = backing = point(spec['backing'])
    dx,dz = FACING[face]
    beam = grain(full(spec.get('beam','stripped_dark_oak_log')), 'x' if dx else 'z')
    positions = [(x+dx*i,y,z+dz*i) for i in range(1,span+1)]
    pendant = compile_pendant_detail(dict(
        fixtures=[dict(mount=list(positions[-1]),drop=spec.get('drop',0),light=spec.get('light','lantern'))],
        floor_y=spec.get('floor_y',1),min_clearance=spec.get('min_clearance',2.5)))
    blocks = [[list(p),beam] for p in positions] + pendant['blocks']
    scope = [backing,*positions,*pendant['read_box']]
    bounds = [list(map(limit,zip(*scope))) for limit in (min,max)]
    return dict(blocks=blocks,backing=backing,beams=positions,read_box=bounds,pendant=pendant,
                fixtures=[tuple(pos) for pos,_ in pendant['blocks']])


def verify_wall_lamp(before,after,effect):
    host = effect['backing']
    if _geometry(before.get(host))!=FULL or _geometry(after.get(host))!=FULL:
        return None, dict(code='WALL_LAMP_UNBACKED',position=list(host))
    for pos,value in effect['blocks'][:len(effect['beams'])]:
        previous = before.get(tuple(pos))
        if previous not in AIR_NAMES and effective(previous)!=effective(value):
            return None, dict(code='WALL_LAMP_ARM_OCCUPIED',position=pos,state=previous)
    proof, issue = verify_pendant_detail(before,after,effect['pendant'])
    if issue:
        return None,issue
    return dict(backing=list(host),arm=[list(pos) for pos in effect['beams']],fixtures=proof['fixtures']),None
