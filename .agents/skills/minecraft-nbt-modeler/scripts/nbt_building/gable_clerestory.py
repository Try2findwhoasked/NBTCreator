"""Compile a recessed, backed clerestory in an explicitly declared gable panel."""

from nbt_building.detail_bearing import FULL, _geometry
from nbt_building.detail_glazing import compile_glazing_panel, verify_glazing_panel
from nbt_building.detail_windows import PLANES, transparent_aperture
from nbt_building.structural_members import full, grain
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


FIELDS = {'opening','face','panel_material','material','frame','tie','tie_end','brace','tie_extension','end_steps'}
FACE_INDEX = {'west':2, 'east':3, 'north':4, 'south':5}


def compile_gable_clerestory(spec):
    if not isinstance(spec,dict) or not {'opening','face','panel_material'} <= spec.keys() <= FIELDS:
        raise ValueError('Invalid gable_clerestory fields')
    face = spec['face']
    window = compile_glazing_panel(dict(opening=spec['opening'],face=face,
                                      material=spec.get('material','light_gray_stained_glass_pane')))
    lo,hi = window['opening']
    axis,outward,inward = PLANES[face]
    tangent = 2-axis
    along = 'x' if tangent==0 else 'z'
    width = hi[tangent]-lo[tangent]+1
    extension = spec.get('tie_extension',4)
    if type(extension) is not int or not 1 <= extension <= 12:
        raise ValueError('Tie beam extension must be 1 to 12 blocks')
    tapered = spec.get('end_steps', min(3, extension-1))
    if type(tapered) is not int or not 0 <= tapered < extension:
        raise ValueError('Tie beam taper must fit inside its extensions')

    def world(u,y,depth=0):
        p = list(lo)
        p[tangent] += u
        p[1] = y
        p[axis] += depth*outward
        return tuple(p)

    panel = full(spec['panel_material'])
    frame = full(spec.get('frame','stripped_spruce_log'))
    tie = full(spec.get('tie','stripped_dark_oak_log'))
    if any(transparent_aperture(value) for value in (panel,frame,tie)):
        raise ValueError('Gable backing and timber members require opaque materials')
    edge = state(spec.get('tie_end','dark_oak_slab[type=bottom]'))
    name,props = effective(edge)
    if not name.endswith('_slab') or props['type']!='bottom' or props['waterlogged']!='false':
        raise ValueError('Gable tie ends need dry bottom slabs')
    name,props = effective(state(spec.get('brace','spruce_stairs')))
    if not name.endswith('_stairs'):
        raise ValueError('Gable braces need a stair material')
    brace = state(dict(Name=name,Properties=dict(props,facing=inward,half='bottom',shape='straight',waterlogged='false')))

    outside = {}
    offsets = range(-1-extension,width+extension+1)
    for u in offsets:
        trim = min(u-offsets.start,offsets.stop-1-u) < tapered
        outside[world(u,lo[1]-1,1)] = edge if trim else grain(tie,along)
    for u in range(-1,width+1):
        outside[world(u,hi[1]+1,1)] = grain(frame,along)
    for u in (-1,width):
        for y in range(lo[1],hi[1]+1):
            outside[world(u,y,1)] = grain(frame,'y')
    for u in (-2,width+1):
        outside[world(u,lo[1],1)] = brace

    headers = {world(u,hi[1]+1):grain(tie,along) for u in range(-1,width+1)}
    glass = {tuple(pos):value for pos,value in window['blocks']}
    states = outside | headers | glass
    contacts = []
    for pos in outside:
        back = list(pos)
        back[axis] -= outward
        contacts.append((pos,tuple(back),FACE_INDEX[inward],'gable_back'))
        if pos[1]==lo[1]-1 or outside[pos]==brace:
            contacts.append((pos,(pos[0],pos[1]-1,pos[2]),0,'seat'))
    tangent_faces = (2,3) if tangent==0 else (4,5)
    for u,sign,side in ((-1,-1,tangent_faces[0]),(width,1,tangent_faces[1])):
        contacts.append((world(u,hi[1]+1),world(u+sign,hi[1]+1),side,'header_end'))
    points = [*states,*[host for _,host,_,_ in contacts],*window['read_box']]
    read_box = [list(map(min,zip(*points))),list(map(max,zip(*points)))]
    return dict(blocks=[[list(p),v] for p,v in sorted(states.items())], outside=outside, headers=headers,
                panel=panel, window=window, contacts=contacts, read_box=read_box)


def verify_gable_clerestory(before,after,effect):
    if not all(before.in_bounds(tuple(p)) for p in effect['read_box']):
        return None,dict(code='GABLE_OUTSIDE_MODEL',bounds=effect['read_box'])
    for pos,expected in effect['outside'].items():
        prior = before.get(pos)
        if prior not in AIR_NAMES and effective(prior)!=effective(expected):
            return None,dict(code='GABLE_TRIM_OCCUPIED',position=list(pos),state=prior)
    for raw,expected in [*effect['window']['blocks'],*[(list(p),v) for p,v in effect['headers'].items()]]:
        prior = before.get(tuple(raw))
        if effective(prior) not in (effective(effect['panel']),effective(expected)):
            return None,dict(code='GABLE_PANEL_CHANGED',position=raw,state=prior)
    joins = []
    for pos,host,side,role in effect['contacts']:
        part,body = _geometry(after.get(pos)),_geometry(after.get(host))
        faces = (part[side] & body[side^1]).bit_count() if part and body else 0
        wanted = part[side].bit_count() if part else 0
        if not wanted or faces!=wanted or (role=='header_end' and body!=FULL):
            return None,dict(code='GABLE_BEARING_MISSING',position=list(pos),neighbour=list(host),
                             role=role,half_faces=faces)
        joins.append(dict(position=list(pos),neighbour=list(host),role=role,half_faces=faces))
    glass,issue = verify_glazing_panel(before,after,effect['window'],aperture_source=effect['panel'])
    if issue:
        return None,issue
    return dict(window=glass,contacts=joins,exterior_members=len(effect['outside']),header_blocks=len(effect['headers'])),None
