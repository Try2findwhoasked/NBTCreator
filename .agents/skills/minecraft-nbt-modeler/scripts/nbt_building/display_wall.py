"""Build a shallow, backed display with cabinets, framed recesses and shelves."""

from itertools import product

from nbt_building.fixture_support import lantern_mount
from nbt_collision import FACING, collision_cells
from nbt_composition.working_model import point
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


PALETTE = dict(post='stripped_dark_oak_log[axis=y]', drawers='chiseled_bookshelf',
               books='bookshelf', shelf='spruce_slab', cap='dark_oak_slab', corbel='dark_oak_stairs',
               plinth='chiseled_stone_bricks', lantern='lantern')
ROLES = {'books','drawers','display'}
LOWER_HALF = {(x,0,z) for x,z in product((0,1),repeat=2)}


def compile_display_wall(spec):
    required = {'start','end','face','height','bays'}
    if not isinstance(spec,dict) or not required<=spec.keys()<=required | {'materials','light_bay'}:
        raise ValueError('Display wall requires start, end, face, height and bays')
    start,end = point(spec['start']),point(spec['end'])
    face = spec['face']
    if not isinstance(face,str) or face not in FACING:
        raise ValueError('Display wall face must be horizontal')
    x,y,z = start
    dx,dy,dz = (b-a for a,b in zip(start,end))
    vx,vz = FACING[face]
    span = abs(dx)+abs(dz)+1
    height = spec['height']
    if (dy or dx*dz or dx*vx+dz*vz or not 4<=span<=10
            or type(height) is not int or height not in (3,4)):
        raise ValueError('Display wall needs a level 4 to 10 block span and 3 or 4 block height')
    bays = spec['bays']
    if (not isinstance(bays,list) or not 1<=len(bays)<=min(span-2,4)
            or any(not isinstance(role,str) or role not in ROLES for role in bays)):
        raise ValueError('Display wall bays must fit the inside width and use books, drawers or display')
    light_bay = spec.get('light_bay')
    if 'light_bay' in spec and (height!=4 or type(light_bay) is not int
                                or not 0<=light_bay<len(bays) or bays[light_bay]!='display'):
        raise ValueError('A display light needs an indexed display bay with four-block height')
    material = spec.get('materials',{})
    if not isinstance(material,dict) or material.keys()-PALETTE.keys():
        raise ValueError('Invalid display wall materials')
    palette = {key:state(value) for key,value in (PALETTE | material).items()}
    for key in ('post','drawers','books','plinth'):
        cells, reason = collision_cells(palette[key])
        if reason or len(cells)!=8:
            raise ValueError('Display wall posts and enclosed units require exact full blocks')
        name,props = effective(palette[key])
        if key!='post' and props.get('facing') in FACING:
            palette[key] = state(dict(Name=name,Properties=dict(props,facing=face)))
    for key in ('shelf','cap'):
        cells, reason = collision_cells(palette[key])
        if reason or set(cells)!=LOWER_HALF or effective(palette[key])[1].get('waterlogged')!='false':
            raise ValueError('Display wall ledges and caps require dry lower slabs')
    stair, props = effective(palette['corbel'])
    if not stair.endswith('_stairs'):
        raise ValueError('Display wall corbels require stairs')
    lamp, lamp_props = effective(palette['lantern'])
    if lamp not in ('minecraft:lantern','minecraft:soul_lantern'):
        raise ValueError('Display lighting requires a lantern material')
    lamp = state(dict(Name=lamp,Properties=dict(lamp_props,hanging='false',waterlogged='false')))
    tx,tz = dx//(span-1),dz//(span-1)
    directions = {vector:direction for direction,vector in FACING.items()}

    def spot(offset, lift):
        return [x+tx*offset,y+lift,z+tz*offset]

    cap = height-1
    blocks = [(spot(offset,cap),palette['cap']) for offset in range(span)]
    for offset, direction in ((0,directions[tx,tz]),(span-1,directions[-tx,-tz])):
        blocks.extend((spot(offset,level),palette['post']) for level in range(cap-1))
        corner = state(dict(Name=stair,Properties=dict(props,facing=direction,half='top',
                                                       waterlogged='false',shape='straight')))
        blocks.append((spot(offset,cap-1),corner))
    width,remainder = divmod(span-2,len(bays))
    sections, recesses, lights, offset = [],[],[],1
    for index, role in enumerate(bays):
        count = width+int(index<remainder)
        sections.append(dict(role=role,first=offset,last=offset+count-1))
        for column in range(offset,offset+count):
            blocks.append((spot(column,0),palette['drawers']))
            if index==light_bay and column==offset+(count-1)//2:
                plinth, light = spot(column,1),spot(column,2)
                blocks.extend(((plinth,palette['plinth']),(light,lamp)))
                lights.append(dict(position=light,footing=plinth))
                continue
            for level in range(1,cap):
                if role=='books':
                    blocks.append((spot(column,level),palette['books']))
                elif role=='drawers' and level==1:
                    blocks.append((spot(column,level),palette['drawers']))
                else:
                    if level==1:
                        blocks.append((spot(column,level),palette['shelf']))
                    recesses.append(dict(position=spot(column,level),whole_block=level>1))
        offset += count
    backing = [[xx-vx,yy,zz-vz] for u,level in product(range(span),range(height))
               for xx,yy,zz in [spot(u,level)]]
    bounds = [*backing,*(pos for pos,_ in blocks)]
    return dict(blocks=sorted(blocks),backing=backing,recesses=recesses,sections=sections,face=face,lights=lights,
                read_box=[list(map(min,zip(*bounds))),list(map(max,zip(*bounds)))])


def display_backing_issue(before, after, effect):
    for pos in effect['backing']:
        old, new = before.get(tuple(pos)),after.get(tuple(pos))
        solid, reason = collision_cells(old)
        if reason or len(solid)!=8 or 'glass' in old.partition('[')[0]:
            return dict(code='DISPLAY_BACKING_REQUIRED',position=pos,state=old)
        if effective(old)!=effective(new):
            return dict(code='DISPLAY_BACKING_CHANGED',position=pos,expected=old,actual=new)
    return None


def verify_display_wall(before, after, effect):
    if issue := display_backing_issue(before,after,effect):
        return None,issue
    for recess in effect['recesses']:
        pos = recess['position']
        value = after.get(tuple(pos))
        if recess['whole_block']:
            clear = value in AIR_NAMES
        else:
            cells, reason = collision_cells(value)
            clear = not reason and not any(y==1 for _,y,_ in cells)
        if not clear:
            return None,dict(code='DISPLAY_RECESS_BLOCKED',position=pos,state=value)
    for lamp in effect['lights']:
        actual = after.get(tuple(lamp['position']))
        footing = after.get(tuple(lamp['footing']))
        name,props = effective(actual)
        if (name not in ('minecraft:lantern','minecraft:soul_lantern') or props['hanging']!='false'
                or props['waterlogged']!='false' or lantern_mount(actual,footing) is not True):
            return None,dict(code='DISPLAY_LAMP_UNBACKED',**lamp)
    return dict(sections=effect['sections'],backing_cells=len(effect['backing']),
                exposed_half_cells=sum(8 if r['whole_block'] else 4 for r in effect['recesses']),
                supported_lights=effect['lights']),None
