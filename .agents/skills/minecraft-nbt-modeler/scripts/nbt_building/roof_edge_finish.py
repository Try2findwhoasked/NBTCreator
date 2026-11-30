"""Make finish variants of the existing edge tiles without changing their geometry."""

from nbt_building.roof_continuity import roof_perimeter, roof_surface
from nbt_building.roofs import _roof_materials
from nbt_collision import collision_cells
from nbt_model import state
from nbt_project.authoring_runs import identifier
from nbt_registry import effective


def _convert(value,palette):
    cube,slab,(stair,_) = palette
    name,props = effective(value)
    if name.endswith('_stairs'):
        return state(dict(Name=stair,Properties=props))
    if name.endswith('_slab'):
        return state(dict(Name=effective(slab)[0],Properties=props))
    return cube


def roof_finish_options(model,effect,spec,*,writable):
    if not effect.get('preserve_eave_profile'):
        raise ValueError('Roof finish search requires a signed fixed eave profile')
    raw = spec['palettes']
    if not isinstance(raw,list) or not 1<=len(raw)<=8:
        raise ValueError('Roof finish search needs 1 to 8 named roof palettes')
    palettes = {}
    for row in raw:
        if not isinstance(row,dict) or row.keys()!={'id','cube','slab','stairs'}:
            raise ValueError('Each roof finish palette requires id, cube, slab and stairs')
        key = identifier(row['id'])
        if key in palettes:
            raise ValueError('Roof finish palette IDs must be unique')
        palettes[key] = _roof_materials(dict(state=row['cube'],slab_state=row['slab'],stair_state=row['stairs']))
    source = spec['source_materials']
    if not isinstance(source,list) or not 1<=len(source)<=16 or any(not isinstance(name,str) for name in source):
        raise ValueError('Roof finish needs 1 to 16 authorized source material names')
    allowed = {state(value) for value in source}
    if len(allowed)!=len(source) or any('[' in value for value in allowed):
        raise ValueError('Authorized roof source materials must be distinct names')
    surface = roof_surface(model,effect)
    sites = [(x,surface[x,z],z) for x,z in roof_perimeter(effect)]
    original = {pos:model.get(pos) for pos in sites}
    for pos,value in original.items():
        name,props = effective(value)
        if name not in allowed or props.get('waterlogged')=='true':
            return [],[dict(code='ROOF_FINISH_SOURCE_MATERIAL',position=list(pos),state=value)]

    candidates,issues = [],[]
    for key,palette in palettes.items():
        writes = {}
        for pos,value in original.items():
            target = _convert(value,palette)
            if effective(target)==effective(value):
                continue
            if not writable(pos):
                issues.append(dict(code='ROOF_FINISH_OUTSIDE_WRITE',palette=key,position=list(pos)))
                break
            old,old_reason = collision_cells(value)
            new,new_reason = collision_cells(target)
            if old_reason or new_reason or set(old)!=set(new):
                issues.append(dict(code='ROOF_FINISH_GEOMETRY_CHANGED',palette=key,position=list(pos)))
                break
            writes[pos] = target
        else:
            if writes:
                candidates.append(dict(palette=key,edits=writes))
    return candidates,issues
