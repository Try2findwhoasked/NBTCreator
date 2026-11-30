"""Build a backed eave trim, dry rain chain and one-cell catch basin."""
from nbt_building.detail_bearing import FULL, SIDES, _geometry
from nbt_building.structural_members import full
from nbt_building.window_frames import cornice_material
from nbt_collision import FACING
from nbt_composition.working_model import point
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


def compile_rain_chain(spec):
    required = {'gutter','mouth','floor_y','face'}
    if not isinstance(spec,dict) or not required <= spec.keys() or spec.keys()-required-{'materials'}:
        raise ValueError('Invalid rain_chain fields')
    raw, face, floor = spec['gutter'],spec['face'],spec['floor_y']
    if (not isinstance(raw,list) or len(raw)!=2 or not isinstance(face,str) or face not in FACING
            or type(floor) is not int or floor<0):
        raise ValueError('Rain chain needs two gutter endpoints, an exterior face and a floor level')
    (x,y,z),(u,v,w) = sorted(map(point,raw))
    dx,dz = FACING[face]
    span = abs(u-x)+abs(w-z)
    if y!=v or (u-x)*dx or (w-z)*dz or not 1<=span<=31 or not 4<=y-floor<=18:
        raise ValueError('Rain gutter must be a level straight run, with room for a dry chain below')
    gutter = [(x+i*(u-x)//span,y,z+i*(w-z)//span) for i in range(span+1)]
    mouth = point(spec['mouth'])
    if mouth not in gutter:
        raise ValueError('Rain-chain mouth must lie on the gutter')
    materials = spec.get('materials',{})
    if not isinstance(materials,dict) or materials.keys()-{'gutter','outlet'}:
        raise ValueError('Invalid rain-chain materials')
    cap = cornice_material(materials.get('gutter','waxed_weathered_cut_copper_slab'))
    outlet = full(materials.get('outlet','waxed_weathered_cut_copper'))
    mx,_,mz = mouth
    mount = (mx,y-1,mz)
    basin = (mx,floor+1,mz)
    stem = [(mx,level,mz) for level in range(floor+2,y-1)]
    blocks = [(p,cap) for p in gutter] + [(mount,outlet), (basin,state('cauldron'))]
    blocks += [(p,state('chain[axis=y,waterlogged=false]')) for p in stem]
    inward = (-dx,0,-dz)
    backing = [(px-dx,py,pz-dz) for px,py,pz in [*gutter,mount]]
    footing = (mx,floor,mz)
    scope = [p for p,_ in blocks] + backing + [footing]
    bounds = [list(map(limit,zip(*scope))) for limit in (min,max)]
    return dict(blocks=[[list(p),value] for p,value in blocks], gutter=gutter, inward=SIDES.index(inward),
                mount=mount, basin=basin, footing=footing, stem=stem, backing=backing,
                fixtures=[basin,*stem], read_box=bounds)


def verify_rain_chain(before, after, effect):
    edge = effect['inward']
    cap_proof = []
    for p,q in zip(effect['gutter'],effect['backing'][:-1],strict=True):
        original = before.get(p)
        old_faces = _geometry(original)
        if old_faces != _geometry(after.get(p)) or effective(original)[1].get('waterlogged')=='true':
            return None, dict(code='RAIN_CHAIN_GUTTER_HEIGHT',position=list(p))
        old, actual = _geometry(before.get(q)),_geometry(after.get(q))
        shared = old_faces[edge] & old[edge^1] & actual[edge^1] if old_faces and old and actual else 0
        if not shared:
            return None, dict(code='RAIN_CHAIN_GUTTER_UNBACKED',position=list(p),backing=list(q))
        cap_proof.append(dict(position=list(p), backing=list(q), contact_half_faces=shared.bit_count()))
    for pos, name, code in ((effect['backing'][-1],'outlet','RAIN_CHAIN_MOUNT_UNBACKED'),
                            (effect['footing'],'basin','RAIN_CHAIN_BASIN_UNBACKED')):
        if _geometry(before.get(pos))!=FULL or _geometry(after.get(pos))!=FULL:
            return None, dict(code=code,position=list(pos),component=name)
    original_cells = set(effect['gutter'])
    for raw, expected in effect['blocks']:
        pos = tuple(raw)
        previous = before.get(pos)
        if pos not in original_cells and previous not in AIR_NAMES and effective(previous)!=effective(expected):
            return None, dict(code='RAIN_CHAIN_SITE_OCCUPIED',position=raw,state=previous)
    return dict(gutter=cap_proof,mount=list(effect['mount']),mount_host=list(effect['backing'][-1]),
                chain_links=len(effect['stem']),basin=list(effect['basin']),footing=list(effect['footing'])),None
