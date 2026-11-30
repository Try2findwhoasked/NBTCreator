"""Optional operation write bounds, shared by candidate and final writers."""
from nbt_geometry.box_selection import bounded_selection, includes_position, selection_contains


def scoped_operation(operation,size):
    safe={key:value for key,value in operation.items() if key!='write_bounds'}
    bounds=operation.get('write_bounds')
    if bounds is None:return safe,None
    if not isinstance(bounds,dict) or set(bounds)-{'lo','hi','allow_overwrite','selection'} or not {'lo','hi','allow_overwrite'}<=set(bounds) or type(bounds['allow_overwrite']) is not bool:raise ValueError('工具写入范围字段无效')
    lo,hi=bounds['lo'],bounds['hi']
    if any(not isinstance(p,list) or len(p)!=3 or any(type(n) is not int for n in p) for p in (lo,hi)) or any(lo[i]<0 or hi[i]>=size[i] or lo[i]>hi[i] for i in range(3)):raise ValueError('工具写入范围超出模型')
    if 'selection' in bounds:
        bounds = dict(bounds, selection=bounded_selection(bounds['selection'], [bounds]))
    return safe,bounds

def enforce_scope(bounds,operation,edits):
    if bounds is None:return operation
    selection = bounds.get('selection')
    outside = [p for p, _ in edits if not includes_position(bounds, p)
               or selection is not None and not selection_contains(selection, p)]
    if outside:
        from nbt_composition.change_policy import WriteConflict
        raise WriteConflict('步骤“'+operation.get('label',operation['kind'])+'”实际写入超出限定选区：'+str(outside[:8]),
                            'outside_selection', outside)
    return dict(operation,overwrite=bounds['allow_overwrite'])
