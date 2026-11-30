"""Propose supported half-height edges and thin side panels for a slab worktop."""

from itertools import product

from nbt_building.intent import _location_shape
from nbt_building.stair_states import CARDINAL, neighbours, updated_stair
from nbt_collision import fixture_clearance_boxes
from nbt_composition.working_model import point
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


LOWER_HALF = {(x,0,z) for x,z in product((0,1),repeat=2)}
TRIAL_LIMIT = 64


def _slab(value):
    name, props = effective(value)
    return name.endswith('_slab') and props['type']=='bottom' and props['waterlogged']=='false'


def _relief_volume(edits, plane):
    return sum((x1-x0)*max(0,y1-max(y0,plane-pos[1]))*(z1-z0)
               for pos,value in edits.items() for x0,y0,z0,x1,y1,z1 in _location_shape(value)[0])


def _raised_width(edits, sites, axis):
    def depth(pos):
        upper = [b for b in _location_shape(edits[pos])[0] if b[4]>.5]
        return max(b[axis+3] for b in upper)-min(b[axis] for b in upper)
    return max(map(depth,sites))


def measure_trim(option,get,plane):
    dx,dz = CARDINAL[option['face']]
    sites = [tuple(p) for p in option['edge']]
    if option['form']=='panel':
        sites = [(x+dx,y,z+dz) for x,y,z in sites]
    values = {p:get(p) for p in sites}
    return dict(relief_volume=_relief_volume(values,plane),width=_raised_width(values,sites,0 if dx else 2))


def _edge_runs(lo, hi, faces, lengths, level):
    for face in faces:
        dx,dz = CARDINAL[face]
        axis = 0 if dx else 1
        outside = dx or dz
        edge = lo[axis] if outside<0 else hi[axis]-1
        indices = range(lo[1-axis],hi[1-axis])
        row = [(edge,level,n) if dx else (n,level,edge) for n in indices]
        for span in lengths:
            for offset in range(len(row)-span+1):
                yield face, row[offset:offset+span]


def worktop_trim_options(model, effect, spec, *, writable, readable):
    lo,hi,y = effect['lo'],effect['hi'],effect['y']
    if not y%2 or any(n%2 for n in (*lo,*hi)):
        raise ValueError('Trim generation requires full XZ columns and a lower slab worktop')
    lo,hi = tuple(n//2 for n in lo),tuple(n//2 for n in hi)
    faces,lengths = spec['faces'],spec['lengths']
    if (not isinstance(faces,list) or not faces or any(not isinstance(f,str) or f not in CARDINAL for f in faces)
            or len(set(faces))!=len(faces)):
        raise ValueError('Trim generation requires unique horizontal faces')
    if (not isinstance(lengths,list) or not lengths or any(type(n) is not int or not 1<=n<=8 for n in lengths)
            or len(set(lengths))!=len(lengths)):
        raise ValueError('Trim generation requires unique lengths from 1 to 8 blocks')
    base, stair, panel = (state(spec[key]) for key in ('slab','stair','panel'))
    stair_name, stair_props = effective(stair)
    panel_name, panel_props = effective(panel)
    if not _slab(base) or not stair_name.endswith('_stairs') or not panel_name.endswith('_trapdoor'):
        raise ValueError('Trim materials need a dry lower slab, stair and trapdoor')
    runs = list(_edge_runs(lo,hi,faces,sorted(lengths,reverse=True),y//2))
    if not runs or 2*len(runs)>TRIAL_LIMIT:
        raise ValueError('Trim range needs 1 to 64 bounded combinations of side, length and form')

    restore = {}
    if not isinstance(spec['level'],list):
        raise ValueError('Trim leveling requires an explicit position list')
    for p in map(point,spec['level']):
        if (p in restore or p[1]!=y//2 or not lo[0]<=p[0]<hi[0] or not lo[1]<=p[2]<hi[1]
                or not readable(p) or not writable(p)):
            raise ValueError('Trim leveling position exceeds the authorized worktop')
        name, props = effective(model.get(p))
        if name!=stair_name or props['half']!='bottom' or props['waterlogged']!='false':
            raise ValueError('Trim leveling can only replace the declared dry stair material')
        restore[p] = base

    candidates, issues = [], []
    for face, edge in runs:
        info = dict(face=face,length=len(edge),edge=[list(p) for p in edge])
        if not all(readable(p) for p in edge):
            issues.append(dict(info,code='WORKTOP_TRIM_OUTSIDE_READ'))
            continue
        if not all(_slab(restore.get(p,model.get(p))) for p in edge):
            issues.append(dict(info,code='WORKTOP_TRIM_NO_SLAB_EDGE'))
            continue
        dx,dz = CARDINAL[face]
        outside = [(x+dx,level,z+dz) for x,level,z in edge]
        for form,sites in (('stair',edge),('panel',outside)):
            option = dict(info,form=form)
            if not all(model.in_bounds(p) and writable(p) and readable(p) for p in sites):
                issues.append(dict(option,code='WORKTOP_TRIM_OUTSIDE_SCOPE'))
                continue
            if form=='panel':
                if any(model.get(p) not in AIR_NAMES for p in sites):
                    issues.append(dict(option,code='WORKTOP_TRIM_OCCUPIED'))
                    continue
                value = state(dict(Name=panel_name,Properties=dict(panel_props,facing=face,half='bottom',
                                                                   open='true',powered='false',waterlogged='false')))
                if not fixture_clearance_boxes(value):
                    raise ValueError('Trim panel has no verified dry geometry')
                edits = restore | dict.fromkeys(sites,value)
            else:
                value = state(dict(Name=stair_name,Properties=dict(stair_props,facing=face,half='bottom',
                                   shape='straight',waterlogged='false')))
                edits = restore | dict.fromkeys(sites,value)
                halo = {q for p in sites for q in neighbours(p).values()}
                if any(model.in_bounds(p) and not readable(p) for p in halo):
                    issues.append(dict(option,code='WORKTOP_TRIM_OUTSIDE_READ'))
                    continue
                get = lambda p: edits.get(p,model.get(p))
                edits.update({p:updated_stair(get,p) for p in sites})
            patch = {p:value for p,value in edits.items() if effective(model.get(p))!=effective(value)}
            if patch:
                candidates.append(dict(option,edits=patch,**measure_trim(option,edits.__getitem__,y/2)))
    return candidates,issues
