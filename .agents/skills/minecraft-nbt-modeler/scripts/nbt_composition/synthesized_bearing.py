"""Fit short exact half-block connectors to the current model's grounded body."""
from nbt_building.detail_bearing import BearingBaseline, SIDES, _fine, _geometry
from nbt_building.support_audit import _component, footing
from nbt_composition.bearing_repair import propose_bearing_repairs
from nbt_composition.support_replay import replay_support
from nbt_composition.working_model import value_at
from nbt_model import AIR_NAMES, state
from nbt_registry import effective


HORIZONTAL = dict(zip(range(2,6),('west','east','north','south')))


def _palette(spec):
    if not isinstance(spec,dict) or spec.keys()-{'slab','stair','max_gap'}:
        raise ValueError('Invalid support synthesis fields')
    gap = spec.get('max_gap',2)
    if type(gap) is not int or not 1<=gap<=2:
        raise ValueError('Support synthesis max_gap must be 1 or 2')
    slab, slab_props = effective(state(spec.get('slab','spruce_slab')))
    stair, stair_props = effective(state(spec.get('stair','spruce_stairs')))
    if not slab.endswith('_slab') or not stair.endswith('_stairs'):
        raise ValueError('Support synthesis requires a slab and a stair material')
    slabs = [state(dict(Name=slab,Properties=dict(slab_props,type=half,waterlogged='false')))
             for half in ('bottom','top')]
    steps = {side:[state(dict(Name=stair,Properties=dict(stair_props,facing=side,half=half,
                 shape='straight',waterlogged='false'))) for half in ('bottom','top')]
             for side in HORIZONTAL.values()}
    return gap,slabs,steps


def _gaps(model, p, grounded, maximum):
    for side in HORIZONTAL:
        dx,_,dz = SIDES[side]
        cells = []
        for distance in range(1,maximum+2):
            q = p[0]+distance*dx,p[1],p[2]+distance*dz
            if not model.in_bounds(q):
                break
            if q in grounded:
                if cells:
                    yield side,cells,q
                break
            if model.get(q) not in AIR_NAMES:
                break
            cells.append(q)


def _fit(model, member, wall, side, cells, slabs, ending):
    best, score = None,(0,0)
    for slab in slabs:
        tails = ending or (slab,)
        for tail in tails:
            values = [slab]*(len(cells)-1)+[tail]
            shapes = [_geometry(value) for value in (model.get(member),*values,model.get(wall))]
            shared = [(a[side]&b[side ^ 1]).bit_count() for a,b in zip(shapes,shapes[1:])]
            quality = min(shared),sum(shared)
            if quality[0] and quality>score:
                score = quality
                best = dict(blocks=dict(zip(cells,values,strict=True)),member=member,wall=wall,
                            face=HORIZONTAL[side],half_faces=shared)
    return best


def _sites(working, disconnected, grounded, maximum, slabs, steps):
    for finding in disconnected:
        seed = tuple(finding['positions'][0]['pos'])
        group,_ = _component(working.model,{seed},grounded)
        options = {}
        for p in sorted(group):
            for side,cells,wall in _gaps(working.model,p,grounded,maximum):
                offer = _fit(working.model,p,wall,side,cells,slabs,steps.get(HORIZONTAL[side]))
                stored = options.get(cells[0])
                if offer and (not stored or (len(cells),-min(offer['half_faces'])) <
                              (len(stored['blocks']),-min(stored['half_faces']))):
                    options[cells[0]] = offer
        yield group,finding['bounds'],options


def _profile(working, disconnected, grounded, anchors, maximum, slabs, steps, name):
    islands, changes, paths, contacts, details, excluded = set(),{}, {},{},[],[]
    for group,bounds,options in _sites(working,disconnected,grounded,maximum,slabs,steps):
        usable = []
        for first,row in sorted(options.items()):
            blocks = row['blocks']
            if (first in paths and paths[first]!=tuple(blocks)) or any(
                    p in changes and changes[p][1]['before'][0]!=value for p,value in blocks.items()):
                continue
            changes.update({p:('synthesized',dict(before=[value,False])) for p,value in blocks.items()})
            paths[first] = tuple(blocks)
            contacts.setdefault(first,dict(member=list(row['member']),wall=list(row['wall']),face=row['face'],
                                           member_half_faces=row['half_faces'][0],wall_half_faces=row['half_faces'][-1],
                                           minimum_half_faces=min(row['half_faces'])))
            usable.append(dict(position=list(first)))
        if usable:
            islands.update(group)
            details.append(dict(detached_faces=usable))
        else:
            excluded.append(bounds)
    targets = {p for p in islands if _fine(working.model.get(p))}

    def replay(restored):
        patches = [dict(pos=list(p),before=value_at(working.model,working.walls,p),after=changes[p][1]['before'])
                   for p in restored]
        result,code = replay_support(working,patches,targets,anchors,'synthesized',[name])
        if result:
            result['contacts'] = [contacts[p] for p in restored if p in contacts]
        return result,code

    result = propose_bearing_repairs(BearingBaseline(working.model),working.model,changes,
                                     dict(findings=details),replay,islands=islands,restore_paths=paths)
    return dict(result,profile=name,unresolved_bounds=excluded,considered_components=len(details))


def synthesize_bearing(working, report, spec, anchors=None):
    maximum,slabs,steps = _palette(spec)
    disconnected = [row for row in report['findings'] if row['status']=='disconnected']
    if not disconnected:
        return dict(status='no_disconnected_findings',profiles=[])
    roots = footing(working.model,working.context.get('start'),anchors)
    grounded,_ = _component(working.model,roots,set())
    profiles = [_profile(working,disconnected,grounded,anchors,maximum,slabs,{},'slab'),
                _profile(working,disconnected,grounded,anchors,maximum,slabs,steps,'stepped')]
    return dict(status='candidates_ready' if any(row['candidates'] for row in profiles) else 'no_verified_repair',
                max_gap=maximum,profiles=profiles)
