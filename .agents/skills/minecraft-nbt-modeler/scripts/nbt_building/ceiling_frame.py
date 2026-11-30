"""Compile two-ended interior ceiling members and replay their installed joints."""
from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.pendants import pendant_lights_plan
from nbt_building.structural_members import grain
from nbt_composition.working_model import point
from nbt_model import state
from nbt_registry import effective


def compile_ceiling_frame(spec):
    required = {'start', 'end'}
    optional = {'beam', 'corbel', 'lights', 'floor_y'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | optional:
        raise ValueError('Invalid ceiling frame fields')
    start, end = point(spec['start']), point(spec['end'])
    x, y, z = start
    dx, dy, dz = (b-a for a, b in zip(start, end))
    span = abs(dx)+abs(dz)+1
    if dy or dx*dz or not 2 <= span <= 40:
        raise ValueError('Ceiling frame endpoints must span 2 to 40 cells on one horizontal axis')
    sx, sz = dx//(span-1), dz//(span-1)
    beam = grain(state(spec.get('beam','stripped_dark_oak_log')), 'x' if dx else 'z')
    shape = _geometry(beam)
    if shape != FULL and (not shape or not effective(beam)[0].endswith('_slab')):
        raise ValueError('Ceiling frame beam must be an exact full block or slab')
    blocks = [([x+i*sx,y,z+i*sz],beam) for i in range(span)]
    outward = 'west' if sx > 0 else 'east' if sx < 0 else 'north' if sz > 0 else 'south'
    reverse = {'west':'east', 'east':'west', 'north':'south', 'south':'north'}
    face_ids = {'west':2, 'east':3, 'north':4, 'south':5}
    joints = []
    def support(p, face):
        a,b = (sx,sz) if face == reverse[outward] else (-sx,-sz)
        joints.append((p,[p[0]+a,p[1],p[2]+b],face_ids[face]))

    for end_point, face in ((start,outward),(end,reverse[outward])):
        support(list(end_point),face)
        if 'corbel' in spec:
            name, props = effective(state(spec['corbel']))
            if not name.endswith('_stairs') or shape != FULL:
                raise ValueError('Corbels require stair material under a full beam')
            a,b,c = end_point
            bracket = [a,b-1,c]
            value = state(dict(Name=name,Properties=dict(props,facing=face,half='top',shape='straight',waterlogged='false')))
            blocks.append((bracket,value))
            support(bracket,face)

    floor_y = spec.get('floor_y',0)
    if type(floor_y) is not int or not 0 <= floor_y < y:
        raise ValueError('Ceiling frame floor_y must be an in-bounds floor level below the beam')
    lights = spec.get('lights',[])
    if not isinstance(lights,list) or len(lights)>span:
        raise ValueError('Ceiling frame lights must be a list of distinct interior beam offsets')
    fixtures, offsets = [], set()
    for light in lights:
        if not isinstance(light,dict) or set(light) != {'offset','drop'}:
            raise ValueError('Ceiling frame lights require precisely offset and drop')
        index, drop = light['offset'], light['drop']
        if type(index) is not int or not 0 < index < span-1 or index in offsets or type(drop) is not int or not 0 <= drop <= 6:
            raise ValueError('Ceiling frame lights require distinct interior offsets and 0 to 6 chains')
        if y-drop-1 <= floor_y:
            raise ValueError('Ceiling frame light is too low for the floor level')
        offsets.add(index)
        fixtures.append(dict(mount=blocks[index][0],drop=drop))

    points = [p for p,_ in blocks]+[p for _,p,_ in joints]
    points.extend([f['mount'][0],floor_y,f['mount'][2]] for f in fixtures)
    read_box = [list(map(min,zip(*points))),list(map(max,zip(*points)))]
    return dict(span=span,blocks=blocks,joints=joints,fixtures=fixtures,read_box=read_box)


def verify_ceiling_frame(model, effect):
    bearings = []
    for member, wall, face in effect['joints']:
        material, socket = _geometry(model.get(tuple(member))), _geometry(model.get(tuple(wall)))
        contact = (material[face] & socket[face ^ 1]).bit_count() if material and socket else 0
        if contact < 2:
            return None, dict(code='CEILING_SOCKET_UNBACKED',member=member,socket=wall,half_faces=contact)
        bearings.append(dict(member=member,socket=wall,half_faces=contact))
    mounts = effect['fixtures']
    lighting = []
    if mounts:
        lo,hi = effect['read_box']
        try:
            edits, report = pendant_lights_plan(model,dict(kind='pendant_lights',lo=lo,hi=hi,
                       fixtures=mounts,write_bounds=dict(lo=lo,hi=hi),min_clearance=2.5))
        except ValueError as error:
            return None, dict(code='CEILING_LIGHT_UNVERIFIED',reason=str(error))
        if edits:
            return None, dict(code='CEILING_LIGHT_MISSING',position=list(edits[0][0]))
        lighting = report['fixtures']
    return dict(span=effect['span'],bearings=bearings,lights=lighting), None
