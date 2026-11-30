"""Search physical reductions of blockers observed on a fixed approach."""
from collections import Counter, deque
from copy import copy

from nbt_building.detail_occupancy import _boxes, box_difference
from nbt_building.intent import _location_shape
from nbt_building.operation_route import operation_room
from nbt_building.operation_visibility import verify_route_approaches
from nbt_model import AIR, AIR_NAMES, state
from nbt_registry import effective


MAX_QUEUED_STATES = 4096


def _state_key(value):
    name,props = effective(value)
    return name,tuple(sorted(props.items()))


def compile_approach_replacements(raw):
    if not isinstance(raw,list) or not 1<=len(raw)<=32:
        raise ValueError('Approach repair needs one to 32 explicit blocker replacement rules')
    rules = {}
    for row in raw:
        if (not isinstance(row,dict) or set(row)!={'from','to'} or not isinstance(row['from'],str)
                or not isinstance(row['to'],list) or not 1<=len(row['to'])<=8
                or any(not isinstance(value,str) for value in row['to'])):
            raise ValueError('Each blocker replacement needs a state and one to eight proposed states')
        before = state(row['from'])
        origin = _state_key(before)
        if origin in rules or before in AIR_NAMES:
            raise ValueError('Blocker source states must be unique and occupied')
        collision = _boxes(before)
        outline,reason = _location_shape(before)
        if collision is None or reason or not outline:
            raise ValueError('Blocker clearance and optical outline must both be verified')
        values = {}
        for raw_state in row['to']:
            after = state(raw_state)
            if after in AIR_NAMES:
                after = AIR
            remaining = _boxes(after)
            shape,reason = _location_shape(after)
            if remaining is None or reason or (not shape and after!=AIR):
                raise ValueError('Replacement clearance and optical outline must both be verified')
            added,removed = box_difference(outline,shape)
            if added or not removed or box_difference(collision,remaining)[0]:
                raise ValueError('Blocker replacements must remove outline volume and add no collision volume')
            key = _state_key(after)
            if key in values:
                raise ValueError('Blocker replacement states must be unique')
            values[key] = after
        rules[origin] = tuple(values[key] for key in sorted(values))
    return rules


def approach_repair_options(model,effect,walking,rules,*,writable,max_writes,max_trials):
    origin = effect['room'][0]

    def local(pos):
        return tuple(value-base for value,base in zip(pos,origin,strict=True))

    scoped = operation_room(model,effect['room'])
    paths = [[local(pos) for pos in row['path']] for row in walking['legs']]
    protected_targets = {row['target']['position'] for row in effect['approaches']}
    pending,scheduled = deque(),{()}
    discovered,options,exclusions = {},[],{}
    capacity = False
    uncertain = False

    def sample(edits):
        trial = copy(scoped)
        trial.blocks = dict(scoped.blocks)
        for pos,value in edits:
            trial.put(local(pos),value)
        blockers = Counter()
        rows,issue = verify_route_approaches(trial,paths,effect['approaches'],origin,blocker_counts=blockers)
        return rows,issue,blockers

    def expand(edits,blockers):
        nonlocal capacity
        used = dict(edits)
        for pos in sorted(blockers,key=lambda p:(-blockers[p],p)):
            if pos in used:
                continue
            variants = rules.get(_state_key(model.get(pos)))
            if not variants:
                exclusions.setdefault(pos,'no_replacement_rule')
                continue
            if pos in protected_targets or not writable(pos):
                exclusions.setdefault(pos,'outside_write_or_target')
                continue
            discovered.setdefault(pos,dict(position=list(pos),samples=blockers[pos],
                                          revealed_after=[list(p) for p,_ in edits]))
            if len(edits)>=max_writes:
                continue
            for value in variants:
                key = tuple(sorted((*edits,(pos,value))))
                if key in scheduled:
                    continue
                if len(scheduled)>=MAX_QUEUED_STATES:
                    capacity = True
                    return
                scheduled.add(key)
                pending.append(key)

    baseline,initial_issue,blockers = sample(())
    uncertain = bool(initial_issue and initial_issue['code']=='OPERATION_APPROACH_UNVERIFIED')
    expand((),blockers)
    tried = 0
    while pending and tried<max_trials:
        edits = pending.popleft()
        tried += 1
        rows,issue,blockers = sample(edits)
        if issue and issue['code']=='OPERATION_APPROACH_UNVERIFIED':
            uncertain = True
        if rows and (baseline is None or any(a['longest_visible_run']>b['longest_visible_run']
                                             for a,b in zip(rows,baseline,strict=True))):
            options.append(dict(edits=dict(edits),approaches=rows))
        expand(edits,blockers)
    stats = dict(trials=tried,search_truncated=bool(pending or capacity),evidence_incomplete=uncertain,
                 discovered_positions=len(discovered),blockers=list(discovered.values())[:32],
                 excluded_positions=len(exclusions),exclusions=[dict(position=list(pos),reason=why)
                     for pos,why in sorted(exclusions.items())[:32]])
    return options,stats,baseline,initial_issue
