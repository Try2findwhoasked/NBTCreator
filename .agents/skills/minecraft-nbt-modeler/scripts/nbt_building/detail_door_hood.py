"""Compile and verify a supported half-step hood above an existing doorway."""
from itertools import product

from nbt_building.detail_windows import PLANES
from nbt_building.wavelet_eave import face_contacts, stair_conflicts
from nbt_collision import collision_cells
from nbt_composition.working_model import point
from nbt_model import state
from nbt_registry import effective


PALETTE = dict(roof_slab='dark_prismarine_slab', roof_stair='dark_prismarine_stairs',
               edge_slab='dark_oak_slab', edge_stair='dark_oak_stairs', bracket='spruce_stairs')


def _stair(value, face, half):
    name, properties = effective(value)
    if not name.endswith('_stairs'):
        raise ValueError('Door hood stair and bracket materials must be stairs')
    return state(dict(Name=name, Properties=dict(properties, facing=face, half=half,
                                                  shape='straight', waterlogged='false')))


def _bounds(*points):
    return tuple(tuple(choose(values) for values in zip(*points)) for choose in (min, max))



LANDING_PALETTE = dict(foundation='stone_bricks', path='polished_deepslate',
                       edge='polished_andesite', tread='polished_andesite_slab',
                       plinth='chiseled_stone_bricks', plinth_cap='stone_brick_slab',
                       column='stripped_spruce_log[axis=y]', sconce='dark_oak_slab')


def _landing_plan(spec, world, tangent, width, bottom, top, projection):
    if not isinstance(spec, dict) or spec.keys() - {'apron','tread_depth','clearance_width','materials'}:
        raise ValueError('Invalid door landing fields')
    apron, tread_depth = spec.get('apron',1), spec.get('tread_depth',2)
    clearance = spec.get('clearance_width',1.2)
    if (type(apron) is not int or not 1 <= apron <= 3 or type(tread_depth) is not int or not 1 <= tread_depth <= 3
            or type(clearance) not in (int,float) or not .6 <= clearance <= min(2.,width)
            or bottom < 2 or top-bottom < 2):
        raise ValueError('Invalid door landing depth, clearance, or plinth height')
    materials = spec.get('materials',{})
    if not isinstance(materials,dict) or materials.keys() - LANDING_PALETTE.keys():
        raise ValueError('Invalid door landing materials')
    palette = {role:state(value) for role,value in (LANDING_PALETTE | materials).items()}
    for role,value in palette.items():
        cells, reason = collision_cells(value)
        partial = role in ('tread','plinth_cap','sconce')
        wanted = {(x,y,z) for x,y,z in product((0,1),repeat=3) if y==0 or not partial}
        if reason or set(cells)!=wanted or effective(value)[1].get('waterlogged')=='true':
            raise ValueError(f'Door landing material {role} must match its dry supporting shape')
    blocks, mounts = {}, []
    edge = projection+tread_depth
    for offset in range(-1,width+1):
        outer = offset in (-1,width)
        for depth in range(1,projection+1):
            blocks[world(offset,bottom-1,depth)] = palette['edge' if outer else 'path']
        if not outer:
            blocks[world(offset,bottom-1,0)] = palette['path']
        for depth in range(projection+1,edge+apron+1):
            blocks[world(offset,bottom-2,depth)] = palette['foundation']
        for depth in range(projection+1,edge+1):
            blocks[world(offset,bottom-1,depth)] = palette['tread']
        if outer:
            blocks[world(offset,bottom,2)] = palette['plinth_cap']
            blocks[world(offset,bottom,1)] = palette['plinth']
            for y in range(bottom+1,top+1):
                blocks[world(offset,y,1)] = palette['column']
            mount = world(offset,top,2)
            blocks[mount] = palette['sconce']
            mounts.append(list(mount))

    def stance(level,depth):
        site = [value+.5 for value in world(0,0,depth)]
        site[tangent] += (width-1)/2
        site[1] = level
        return site

    poses = [stance(bottom-1,edge+apron),stance(bottom-.5,projection+(tread_depth+1)/2),
             stance(bottom,projection),stance(bottom,0)]
    return blocks, dict(apron=apron,tread_depth=tread_depth,poses=poses,clearance_width=clearance,sconce_mounts=mounts)


def _verify_landing(model, effect):
    from nbt_assembly import Volume
    from nbt_collision import PLAYER_WIDTH, check_routes

    lo,hi = effect['read_box']
    local = Volume(tuple(b-a+1 for a,b in zip(lo,hi)))
    def transform(p):
        return tuple(value-base for value,base in zip(p,lo))
    for p in product(*(range(a,b+1) for a,b in zip(lo,hi))):
        value = model.get(p)
        if value!='minecraft:air':
            local.put(transform(p),value)
    layout = effect['landing']
    paths = []
    for a,b in zip(layout['poses'],layout['poses'][1:]):
        width = layout['clearance_width'] if a[1] == b[1] else PLAYER_WIDTH
        route = check_routes(local,transform(a),{'next':transform(b)},clearance_width=width)
        step, = route['targets']
        if not route['passed']:
            return None, dict(code='DOOR_LANDING_ROUTE_FAILED', start=a, target=b, clearance_width=width)
        points = [[value+base for value,base in zip(p,lo)] for p in step['path']]
        paths.append(dict(clearance_width=width, points=points))
    return dict(layout, paths=paths), None


def compile_door_hood(spec):
    required = {'opening', 'face'}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | {'projection', 'materials', 'landing'}:
        raise ValueError('Invalid door_hood fields')
    face = spec['face']
    if not isinstance(face, str) or face not in PLANES:
        raise ValueError('Door hood face must be horizontal')
    projection = spec.get('projection', 2)
    if type(projection) is not int or not 2 <= projection <= 4:
        raise ValueError('Door hood projection must be 2 to 4 blocks')
    if not isinstance(spec['opening'], list) or len(spec['opening']) != 2:
        raise ValueError('Door hood opening needs two XYZ corners')
    lo, hi = map(point, spec['opening'])
    axis, sign, inward = PLANES[face]
    tangent = 2 - axis
    width, height = hi[tangent] - lo[tangent] + 1, hi[1] - lo[1] + 1
    if lo[axis] != hi[axis] or not 2 <= width <= 8 or not 2 <= height <= 8:
        raise ValueError('Door hood opening must be a single plane 2 to 8 blocks wide and tall')

    def world(offset, level, depth):
        pos = list(lo)
        pos[tangent] += offset
        pos[1] = level
        pos[axis] += depth * sign
        return tuple(pos)

    materials = spec.get('materials', {})
    if not isinstance(materials, dict) or materials.keys() - PALETTE.keys():
        raise ValueError('Invalid door hood materials')
    palette = {role: state(value) for role, value in (PALETTE | materials).items()}

    def roof(role):
        slab = palette[role+'_slab']
        occupied, reason = collision_cells(slab)
        if reason or set(occupied) != {(x,0,z) for x in (0,1) for z in (0,1)}:
            raise ValueError('Door hood roof requires lower slabs')
        name, props = effective(slab)
        upper = state(dict(Name=name, Properties=dict(props,type='top',waterlogged='false')))
        return slab, _stair(palette[role+'_stair'],inward,'bottom'), upper

    field, edges = roof('roof'), roof('edge')
    bracket = _stair(palette['bracket'],inward,'top')
    base = hi[1] + 2
    blocks, stairs, pads = {}, [], []
    for offset in range(-1, width+1):
        outside = offset in (-1,width)
        slab, slope, closure = edges if outside else field
        for depth in range(1, projection+1):
            run = projection-depth
            level = base + run//2
            pos = world(offset,level,depth)
            blocks[pos] = slope if run%2 else slab
            if run%2:
                stairs.append(pos)
            if run>=2 and run%2==0:
                blocks[world(offset,level-1,depth)] = closure
        if outside:
            mount_y = base + (projection-1)//2 - 1
            pos = world(offset,mount_y,1)
            blocks[pos] = bracket
            stairs.append(pos)
            pads.append((pos,world(offset,mount_y,0)))
    approach = _bounds(lo,world(width-1,hi[1],projection))
    read_box = _bounds(*approach,*(anchor for _,anchor in pads),*stairs)
    result = dict(opening=[lo,hi], face=face, projection=projection, approach=approach,
                  inward=inward, pads=pads, stairs=stairs, read_box=read_box)
    if 'landing' in spec:
        entry, result['landing'] = _landing_plan(spec['landing'],world,tangent,width,lo[1],hi[1],projection)
        blocks.update(entry)
        front = projection + result['landing']['tread_depth'] + result['landing']['apron'] + 1
        clearance = (world(0,lo[1]-2,front),world(width-1,lo[1]-2,-1))
        result['read_box'] = _bounds(*read_box,*entry,*clearance)
    return dict(result,blocks=[[list(pos),value] for pos,value in sorted(blocks.items())])


def hood_neighbor_positions(effect):
    for x, y, z in effect['stairs']:
        for dx,dz in ((1,0),(-1,0),(0,1),(0,-1)):
            yield x+dx, y, z+dz


def verify_door_hood(model, effect):
    for pos in product(*(range(a,b+1) for a,b in zip(*effect['approach']))):
        occupied, reason = collision_cells(model.get(pos))
        if occupied or reason:
            return None, dict(code='DOOR_HOOD_APPROACH_BLOCKED', position=list(pos))
    contacts = []
    for pad, host in effect['pads']:
        _, faces = face_contacts(model,pad,host,effect['inward'])
        if not faces:
            return None, dict(code='DOOR_HOOD_PAD_UNBACKED', position=list(pad), host=list(host))
        contacts.append(dict(pad=list(pad),host=list(host),contact_half_faces=len(faces)))
    clashes = stair_conflicts(model, [dict(pos=pos) for pos in effect['stairs']])
    if clashes:
        return None, dict(code='DOOR_HOOD_STAIR_NEIGHBOR_CONFLICT', positions=clashes[0]['positions'])
    proof = dict(pads=contacts, approach=[list(row) for row in effect['approach']])
    if 'landing' in effect:
        landing, failure = _verify_landing(model,effect)
        if failure:
            return None, failure
        proof['landing'] = landing
    return proof, None
