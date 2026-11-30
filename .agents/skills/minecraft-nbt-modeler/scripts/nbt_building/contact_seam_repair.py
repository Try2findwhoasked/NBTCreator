"""Generate exact-state repairs for missing contact and filled empty faces."""

from collections import defaultdict
from functools import reduce
from itertools import combinations, product
from operator import and_, or_
from typing import NamedTuple

from nbt_building.contact_seam import MASK_AXIS, MASK_FACES, contact_observations, empty_face_observations, seam_face_masks
from nbt_building.detail_selection import interleave
from nbt_model import AIR, state
from nbt_registry import effective


class RepairBounds(NamedTuple):
    domains: dict
    required: tuple
    minimum_writes: int
    issue: str | None
    proof: dict


class RepairDomains(NamedTuple):
    choices: dict
    required: tuple
    issue: str | None
    sites: list


class ContactFaces(NamedTuple):
    resolution: int
    retained: dict
    missing: dict
    empty: dict
    required: set
    values: dict


def _state_key(value):
    name,props = effective(value)
    return name,tuple(sorted(props.items()))


def _repair_shape(value,resolution,key):
    shape = seam_face_masks(value,resolution)
    if shape and (value==AIR or any(shape)) and ('waterlogged','true') not in key[1]:
        return shape
    return None


def _compile_recipes(raw,resolution):
    if not isinstance(raw,list) or not 1<=len(raw)<=16:
        raise ValueError('Seam repair needs 1 to 16 exact-state replacement rules')
    lookup = {}
    for row in raw:
        if not isinstance(row,dict) or row.keys()!={'from','to'}:
            raise ValueError('Seam repair rules require from and to states')
        before = _state_key(state(row['from']))
        targets = row['to']
        if before in lookup or not isinstance(targets,list) or not 1<=len(targets)<=4:
            raise ValueError('Seam repair rules require distinct sources and 1 to 4 target states')
        values = {}
        for target in targets:
            value = state(target)
            key = _state_key(value)
            shape = _repair_shape(value,resolution,key)
            if key==before or key in values or shape is None:
                raise ValueError('Seam repair targets must be distinct dry shapes or air')
            values[key] = value
        lookup[before] = tuple(values.values())
    return lookup


def _check_replacement(value,masks,keep,add,clear,required,cell_area):
    if value==AIR and not required:
        return dict(code='SEAM_REMOVE_REQUIRES_INTRUSION')
    unknown = [MASK_FACES[face] for face in sorted(keep.keys()|add.keys()|clear.keys()) if masks[face] is None]
    if unknown:
        return dict(code='SEAM_REPLACEMENT_FACE_UNVERIFIED',faces=unknown)
    loss = [dict(face=MASK_FACES[face],area=(bits&~masks[face]).bit_count()*cell_area)
            for face,bits in sorted(keep.items()) if bits&~masks[face]]
    filled = [dict(face=MASK_FACES[face],area=(bits&masks[face]).bit_count()*cell_area)
              for face,bits in sorted(clear.items()) if bits&masks[face]]
    if loss or filled:
        return dict(code='SEAM_REPLACEMENT_LOSES_CONTACT' if loss else 'SEAM_REPLACEMENT_FILLS_VOID',
                    lost_contact=loss,filled_void=filled)
    return None


def _contact_faces(model,effect):
    missing,retained,empty = defaultdict(dict),defaultdict(dict),defaultdict(dict)
    required,values = set(),{}
    for sample,(a,b),(lower,upper) in contact_observations(model,effect):
        if a is None or b is None:
            return None,'CONTACT_SEAM_UNVERIFIED'
        lane,_,low,high,bit,_ = sample
        index = MASK_AXIS[lane[0]]
        values.update({low:lower,high:upper})
        for pos,occupied,face in ((low,a,index+1),(high,b,index)):
            collection = retained if occupied else missing
            collection[pos][face] = collection[pos].get(face,0)|bit
    for (_,_,_,_,bit,_),_,_,watched in empty_face_observations(model,effect):
        for pos,face,occupied,value in watched:
            if occupied is None:
                return None,'CONTACT_SEAM_VOID_UNVERIFIED'
            if occupied:
                required.add(pos)
            values[pos] = value
            empty[pos][face] = empty[pos].get(face,0)|bit
    return ContactFaces(effect['resolution'],retained,missing,empty,required,values),None


def contact_repair_domains(model,effect,recipes=None,*,writable,reference_states=None,scope_issue=None):
    return joint_contact_repair_domains(model,{None:effect},recipes,writable=writable,
                                        reference_states=reference_states,scope_issue=scope_issue)


def joint_contact_repair_domains(model,effects,recipes=None,*,writable,reference_states=None,scope_issue=None):
    resolution = max(effect['resolution'] for effect in effects.values())
    lookup = _compile_recipes(recipes,resolution) if reference_states is None else None
    constraints,values,required,gains = {},{},set(),defaultdict(float)
    for key,effect in effects.items():
        faces,issue = _contact_faces(model,effect)
        if issue:
            return RepairDomains({},(),issue,[])
        constraints[key] = faces
        values.update(faces.values)
        required.update(faces.required)
        for pos,missing in faces.missing.items():
            gains[pos] += sum(bits.bit_count() for bits in missing.values())/faces.resolution**2
    if not gains and not required:
        return RepairDomains({},(),'SEAM_ALREADY_CLOSED',[])
    domains,sites = {},[]
    ordered = sorted(gains.keys()|required,key=lambda pos:(pos not in required,-gains.get(pos,0),pos))
    for pos in ordered:
        row = dict(position=list(pos),state=values[pos],eligible_states=[],rejected_states=[])
        sites.append(row)
        if not writable(pos):
            row['code'] = scope_issue(pos) if scope_issue is not None else 'SEAM_REPAIR_OUTSIDE_WRITE'
            continue
        options = []
        current = _state_key(values[pos])
        if lookup is not None:
            choices = lookup.get(current,())
            if not choices:
                row['code'] = 'SEAM_REPLACEMENT_RULE_MISSING'
        else:
            value = reference_states[pos]
            key = _state_key(value)
            shape = _repair_shape(value,resolution,key)
            choices = (value,) if key!=current and shape is not None else ()
            if not choices:
                row['code'] = 'SEAM_REFERENCE_STATE_UNCHANGED' if key==current else 'SEAM_REPLACEMENT_FACE_UNVERIFIED'
        for value in choices:
            gain = 0.
            rejection = None
            for check,faces in constraints.items():
                if pos not in faces.values:
                    continue
                keep,add,clear = (masks.get(pos,{}) for masks in (faces.retained,faces.missing,faces.empty))
                masks = seam_face_masks(value,faces.resolution)
                cell_area = 1/faces.resolution**2
                issue = (_check_replacement(value,masks,keep,add,clear,pos in required,cell_area)
                         if masks is not None else dict(code='SEAM_REPLACEMENT_FACE_UNVERIFIED'))
                if issue:
                    rejection = dict(state=value,**issue)
                    if check is not None:
                        rejection['check'] = check
                    break
                gain += sum((masks[face]&bits).bit_count() for face,bits in add.items())*cell_area
            if rejection:
                row['rejected_states'].append(rejection)
            elif gain or pos in required:
                options.append((gain,value))
            else:
                row['rejected_states'].append(dict(state=value,code='SEAM_REPLACEMENT_NO_IMPROVEMENT'))
        if options:
            domains[pos] = tuple(value for _,value in sorted(options,key=lambda row:(-row[0],row[1])))
            row['eligible_states'] = list(domains[pos])
        elif choices:
            row['code'] = 'SEAM_REPLACEMENT_INCOMPATIBLE'
    required_positions = tuple(sorted(required))
    if required-domains.keys():
        return RepairDomains(domains,required_positions,'CONTACT_SEAM_VOID_FILLED',sites)
    return RepairDomains(domains,required_positions,None if domains else 'SEAM_REPAIR_NO_ELIGIBLE_EDITS',sites)


def _unfilled_by_position(model,effect):
    """Allocate adjacent bits only for samples in the same continuous missing lane."""
    rows = sorted((sample,occupancy) for sample,occupancy,_ in contact_observations(model,effect)
                  if not all(occupancy))
    by_position = defaultdict(list)
    previous_lane,previous_step = None,None
    index = -1
    for (lane,step,low,high,face_bit,_),(left,right) in rows:
        index += 1 if previous_lane==lane and step==previous_step+1 else 2
        previous_lane,previous_step = lane,step
        face = MASK_AXIS[lane[0]]
        if not left:
            by_position[low].append((face+1,face_bit,1<<index))
        if not right:
            by_position[high].append((face,face_bit,1<<index))
    return by_position


def _has_run(bits,count):
    if bits.bit_count()<count:
        return False
    size = 1
    while size*2<=count and bits:
        bits &= bits>>size
        size *= 2
    return bool(bits & (bits>>(count-size)))


def _floor_measurements(bits,resolution):
    return dict(missing_area_floor=bits.bit_count()/resolution**2,
                longest_gap_floor=max(map(len,bin(bits)[2:].split('0')))/resolution)


def contact_repair_bounds(model,effect,domains,required):
    """Use best-case contact to discard states or edit counts that cannot pass."""
    resolution = effect['resolution']
    area_limit = int(effect['max_missing_area']*resolution**2)
    gap_limit = int(effect['max_gap']*resolution)
    unfilled = _unfilled_by_position(model,effect)
    before,after,unavoidable = {},{},{}
    for pos,faces in unfilled.items():
        before[pos] = reduce(or_,(bit for _,_,bit in faces),0)
        after[pos] = {}
        for value in domains.get(pos,()):
            shape = seam_face_masks(value,resolution)
            after[pos][value] = reduce(or_,(bit for face,cell,bit in faces if not shape[face]&cell),0)
        unavoidable[pos] = reduce(and_,after[pos].values(),before[pos])
    floor = reduce(or_,unavoidable.values(),0)

    def exceeds(bits):
        return bits.bit_count()>area_limit or _has_run(bits,gap_limit+1)

    proof = dict(mandatory_contact_positions=[],filtered_states=0,rejected_states=[],
                 **_floor_measurements(floor,resolution))
    blocking = sorted(((bits.bit_count(),pos) for pos,bits in unavoidable.items() if bits),
                      key=lambda row:(-row[0],row[1]))
    proof['unavoidable_position_count'] = len(blocking)
    proof['unavoidable_positions'] = [dict(position=list(pos),area=count/resolution**2)
                                      for count,pos in blocking[:128]]
    if exceeds(floor):
        # These cells fail even when every position may use its best state for each cell.
        return RepairBounds({},required,len(required),'CONTACT_SEAM_GAP',proof)

    contact_required = {pos for pos,bits in before.items() if exceeds(floor|bits)}
    mandatory_positions = set(required)|contact_required
    mandatory = tuple(sorted(mandatory_positions))
    proof['mandatory_contact_positions'] = [list(pos) for pos in sorted(contact_required)]
    narrowed = {}
    for pos,states in domains.items():
        choices = after.get(pos,{})
        kept = []
        for value in states:
            remaining = floor|choices.get(value,0)
            if exceeds(remaining):
                proof['filtered_states'] += 1
                if len(proof['rejected_states'])<128:
                    proof['rejected_states'].append(dict(position=list(pos),state=value,
                                                        **_floor_measurements(remaining,resolution)))
            else:
                kept.append(value)
        if kept:
            narrowed[pos] = tuple(kept)
    if any(pos not in narrowed for pos in mandatory):
        return RepairBounds(narrowed,mandatory,len(mandatory),'CONTACT_SEAM_GAP',proof)

    # Count only the potential area improvement. Overlapping gains from a
    # sample missing on both sides make this optimistic, never restrictive.
    waiting = reduce(or_,(bits for pos,bits in before.items() if pos not in mandatory_positions),floor)
    deficit = max(0,waiting.bit_count()-area_limit)
    minimum = len(mandatory)
    gains = []
    for pos,states in narrowed.items():
        if pos in before and pos not in mandatory_positions:
            repairable = before[pos]&~floor
            gains.append(max((repairable&~after[pos][value]).bit_count() for value in states))
    for gain in sorted(gains,reverse=True):
        if not deficit:
            break
        deficit = max(0,deficit-gain)
        minimum += 1
    return RepairBounds(narrowed,mandatory,max(1,minimum),'CONTACT_SEAM_GAP' if deficit else None,proof)


def contact_repair_combinations(domains,max_writes,*,required=(),minimum_writes=1):
    """Give each edit count a turn, starting with the greatest permitted budget."""
    if len(required)>max_writes or not domains.keys()>=set(required):
        return iter(())
    optional = [pos for pos in domains if pos not in required]

    def at_size(count):
        for extra in combinations(optional,count):
            positions = (*required,*extra)
            pools = (domains[pos] for pos in positions)
            for states in product(*pools):
                yield dict(zip(positions,states,strict=True))
    free = max_writes-len(required)
    min_optional = max(int(not required),minimum_writes-len(required))
    return interleave(at_size(count) for count in range(min(len(optional),free),min_optional-1,-1))
