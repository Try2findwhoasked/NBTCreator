"""Restore registered same-cell geometry without needlessly changing its finish."""
from nbt_building.detail_occupancy import above, equivalent_geometry, world_box_owners
from nbt_building.wall_states import FIELDS as WALL_FIELDS, _neighbors
from nbt_collision import fixture_outline_boxes, is_stone_wall
from nbt_composition.object_scene import inside
from nbt_composition.working_model import value_at
from nbt_connections import DIRECTIONS, family
from nbt_model import AIR
from nbt_registry import effective, normalize
from nbt_review.fixture_shape_visibility import _tall_fixture, fixture_changes, wall_outline_changes
from nbt_review.half_shape_visibility import _half_shape, same_block_changes


SHAPE_PROPERTIES = {'_slab':('type',), '_stairs':('facing','half','shape')}


def _fixture_family(value):
    name = value.partition('[')[0]
    kind = family(name)
    if kind=='pane' and name.removeprefix('minecraft:')!='iron_bars':
        return kind
    if kind in ('wood_fence','nether_fence') and _tall_fixture(value):
        return kind
    return None


def _fixture_repairs(reference,candidate,in_scope):
    owners = {pos for pos in reference.keys() & candidate.keys()
              if in_scope(pos) and (old:=reference[pos])!=candidate[pos]
              and (kind:=_fixture_family(old)) and kind==_fixture_family(candidate[pos])
              and equivalent_geometry(old,candidate[pos]) is not True}
    if not owners:
        return {}
    delta = fixture_changes(reference,candidate)
    unknown = {p for p in owners if p in delta['unverified']
               or (_tall_fixture(reference[p]) and above(p) in delta['unverified'])}
    changes = {}
    for sign,model in (('removed',reference),('added',candidate)):
        for cell,(boxes,sources) in delta[sign].items():
            if not owners.intersection(sources):
                continue
            for box in boxes:
                matches = world_box_owners(lambda p: model.get(p,AIR),cell,box)
                eligible = owners & sources & matches
                if len(matches)==1 and eligible:
                    owner, = eligible
                    changes.setdefault(owner,dict(boxes=dict(removed=set(),added=set())))['boxes'][sign].add((cell,box))
                else:
                    unknown.update(eligible if matches else owners & sources)
    changes.update((p,dict(unverified=True)) for p in unknown)
    return changes


def shape_changes_in_region(reference,candidate,bounds,excluded):
    area = dict(zip(('lo','hi'),bounds,strict=True))

    def in_scope(pos):
        return pos not in excluded and inside(pos,area)

    observed = same_block_changes(reference,candidate)
    positions = {}
    for sign in ('removed','added'):
        for pos,cell in observed[sign]:
            if in_scope(pos):
                positions.setdefault(pos,dict(removed=set(),added=set()))[sign].add(cell)
    for pos in observed['unverified']:
        if in_scope(pos):
            positions[pos] = dict(unverified=True)
    positions.update(_fixture_repairs(reference,candidate,in_scope))
    outlines = wall_outline_changes(reference,candidate)
    for sign in ('removed','added'):
        for pos,(boxes,_) in outlines[sign].items():
            if in_scope(pos):
                row = positions.setdefault(pos,dict(outline=dict(removed=set(),added=set())))
                row['outline'][sign].update((pos,part) for part in boxes)
    for pos in outlines['unverified']:
        if in_scope(pos):
            positions[pos] = dict(unverified=True)
    return positions


def _repair_state(current,reference,*,geometry):
    name,old = effective(current)
    expected,desired = effective(reference)
    if name==expected:
        return reference
    if geometry=='outline':
        properties = WALL_FIELDS
    elif geometry=='fixture':
        properties = DIRECTIONS
    else:
        properties = next((keys for suffix,keys in SHAPE_PROPERTIES.items()
                           if name.endswith(suffix) and expected.endswith(suffix)),())
    if not properties:
        return reference
    repair = normalize(dict(Name=name,Properties=old|{key:desired[key] for key in properties}))
    if geometry=='outline':
        same = is_stone_wall(repair) and fixture_outline_boxes(repair)==fixture_outline_boxes(reference)
    elif geometry=='fixture':
        same = equivalent_geometry(repair,reference) is True
    else:
        same = _half_shape(repair)==_half_shape(reference)
    return repair if same else reference


def plan_shape_values(model,walls,reference,changes,views,*,fixture_views=None,outline_views=None,readable,writable):
    if any(not readable(p) for p in changes):
        return {},[],dict(code='SHAPE_REPAIR_OUTSIDE_READ')
    unknown = sorted(p for p,row in changes.items() if row.get('unverified'))
    if unknown:
        return {},[],dict(code='SHAPE_REPAIR_GEOMETRY_UNVERIFIED',positions=[list(p) for p in unknown[:16]])
    values,records,unseen = {},[],[]
    for pos,row in sorted(changes.items()):
        if 'outline' in row:
            if any(model.in_bounds(p) and not readable(p) for p in (*_neighbors(pos).values(),above(pos))):
                return {},[],dict(code='WALL_UPDATE_UNVERIFIED',position=list(pos))
            geometry,unit,differences,observations = 'outline','outline_boxes',row['outline'],outline_views or {}
        elif 'boxes' in row:
            geometry,unit,differences,observations = 'fixture','boxes',row['boxes'],fixture_views or {}
        else:
            geometry,unit,differences,observations = 'half','half_cells',row,views
        evidence = {}
        for direction,side in (('removed','reference'),('added','candidate')):
            if not differences[direction]:
                continue
            keys = ({(pos,cell) for cell in differences[direction]} if geometry=='half'
                    else {key for key in differences[direction] if readable(key[0])})
            evidence[side] = [view for view,samples in observations.items() if keys & samples[direction]]
        if not all(evidence.values()):
            unseen.append(pos)
        if not writable(pos):
            return {},[],dict(code='SHAPE_REPAIR_OUTSIDE_WRITE',position=list(pos))
        state,wall = value_at(model,walls,pos)
        replacement = _repair_state(state,reference.get(pos),geometry=geometry)
        values[pos] = [replacement,wall]
        counts = {f'restore_{unit}':len(differences['removed']),f'remove_{unit}':len(differences['added'])}
        records.append(dict(position=list(pos),**counts,confirmed_views=evidence,
                            material_preserved=effective(state)[0]==effective(replacement)[0]))
    if unseen:
        return {},records,dict(code='SHAPE_REPAIR_VISIBLE_CONFIRMATION_REQUIRED',unconfirmed_blocks=len(unseen),
                              positions=[list(p) for p in unseen[:16]])
    return values,records,None
