"""Sign a physical exterior surround, one pane plane and a clear outer reveal."""
from itertools import product

from nbt_building.detail_glazing import compile_glazing_panel, verify_glazing_panel
from nbt_building.detail_occupancy import equivalent_geometry, slab_profile_state
from nbt_building.detail_windows import PLANES, compile_window_bay, transparent_aperture
from nbt_building.wavelet_eave import face_contacts
from nbt_connections import family
from nbt_model import AIR, AIR_NAMES, state
from nbt_registry import effective


def _positions(bounds):
    return product(*(range(a,b+1) for a,b in zip(*bounds,strict=True)))


def _is_glass_pane(value):
    name,_ = effective(value)
    return family(name)=='pane' and name!='minecraft:iron_bars'


def compile_window_assembly(spec, size):
    if (not isinstance(spec,dict) or set(spec)!={'surround','glazing'} or not isinstance(spec['glazing'],dict)
            or not spec['glazing'].keys()<={'material','mullions','mullion_material','sill_material'}):
        raise ValueError('Window assembly needs a surround and single-plane glazing settings')
    bay = compile_window_bay(spec['surround'])
    panes = compile_glazing_panel(dict(spec['glazing'],face=bay['face'],opening=bay['opening']))
    axis,outward,inward = PLANES[bay['face']]
    lo,hi = bay['opening']
    tangent = 2-axis
    surround = {tuple(pos):value for pos,value in bay['blocks']}
    plate = {tuple(pos):value for pos,value in panes['blocks']}
    reveal = {pos:AIR for pos in _positions(bay['view_box']) if pos[axis]!=lo[axis]}
    if (surround.keys()&reveal.keys()) or (surround.keys()&plate.keys()) or (plate.keys()&reveal.keys()):
        raise ValueError('Window assembly roles must occupy distinct positions')
    jambs = []
    for col in (lo[tangent]-1,hi[tangent]+1):
        jamb = []
        for height in range(lo[1],hi[1]+1):
            wall = list(lo)
            wall[tangent],wall[1] = col,height
            rim = wall.copy()
            rim[axis] += outward
            jamb.append((tuple(rim),tuple(wall)))
        jambs.append(jamb)
    roles = (dict.fromkeys(surround,'surround')|dict.fromkeys(plate,'glazing')|
             dict.fromkeys(panes['sill'],'glazing_sill')|dict.fromkeys(reveal,'reveal'))
    course = surround|plate|reveal
    reads = course.keys()|set(_positions(panes['read_box']))|{wall for jamb in jambs for _,wall in jamb}
    if any(not all(0<=value<limit for value,limit in zip(pos,size,strict=True)) for pos in reads):
        raise ValueError('The signed window or its supporting frame exceeds the model boundary')
    return dict(course=course,roles=roles,read_positions=sorted(reads),panes=panes,
                jambs=jambs,inward=inward,face=bay['face'],profile=spec['surround']['profile'])


def window_profile_issue(actual,expected,role):
    if role=='reveal':
        return 'filled_reveal' if actual not in AIR_NAMES else None
    if actual in AIR_NAMES:
        return 'missing'
    if role=='glazing_sill':
        name,props = effective(actual)
        return (None if name.endswith('_slab') and props['type']=='double' and props['waterlogged']=='false'
                else 'profile_mismatch')
    if _is_glass_pane(expected):
        return (None if _is_glass_pane(actual) and effective(actual)[1]==effective(expected)[1]
                else 'pane_state_mismatch')
    if transparent_aperture(actual):
        return 'opaque_frame_required'
    shape = equivalent_geometry(actual,expected)
    return None if shape is True else 'profile_mismatch' if shape is False else 'unverified'


def window_assembly_defects(model,effect):
    defects = []
    for pos,expected in sorted(effect['course'].items()):
        actual = model.get(pos)
        role = effect['roles'][pos]
        reason = window_profile_issue(actual,expected,role)
        if reason:
            defects.append(dict(position=list(pos),role=role,expected=expected,actual=actual,reason=reason))
    return defects


def verify_window_assembly(model,effect):
    defects = window_assembly_defects(model,effect)
    if defects:
        return {},dict(code='WINDOW_ASSEMBLY_PROFILE',defects=len(defects),positions=defects[:32])
    panes = effect['panes']
    # The state/geometry check already constrained the profile. Preserve the
    # installed palette when reusing the exact glazing attachment verifier.
    installed = dict(panes,glass=[[pos,model.get(tuple(pos))] for pos,_ in panes['glass']],
                     sill={pos:model.get(pos) for pos in panes['sill']})
    glazing,issue = verify_glazing_panel(model,model,installed)
    if issue:
        return {},issue
    jambs = []
    for jamb in effect['jambs']:
        area = 0
        for rim,wall in jamb:
            if not transparent_aperture(model.get(wall)):
                area += len(face_contacts(model,rim,wall,effect['inward'])[1])/4
        if not area:
            return {},dict(code='WINDOW_ASSEMBLY_JAMB_UNANCHORED',position=list(jamb[0][0]))
        jambs.append(dict(position=list(jamb[0][0]),contact_area=area))
    return dict(face=effect['face'],profile=effect['profile'],checked_positions=len(effect['course']),jambs=jambs,
                glazing=glazing,open_reveal_cells=sum(role=='reveal' for role in effect['roles'].values())),None


def window_repair_value(actual,expected):
    if _is_glass_pane(actual) and _is_glass_pane(expected) and effective(actual)[1]['waterlogged']=='false':
        return state(dict(Name=effective(actual)[0],Properties=effective(expected)[1]))
    return slab_profile_state(actual,expected)
