"""Measure unexpected material joins on verified flat and wrapping surfaces."""

from collections import Counter, defaultdict
from hashlib import sha256
from heapq import heapify, heappop, heappush, nsmallest
from itertools import combinations
import json
from math import comb

import numpy as np

from nbt_collision import collision_cells
from nbt_model import AIR, AIR_NAMES
from nbt_registry import effective
from nbt_review.detail_diagnostics import _camera_axes, _scale, projected_footprint
from nbt_review.detail_level import qualified_block_samples
from nbt_review.half_shape_visibility import _visible_cells
from nbt_review.material_review import shared_material_hits


FACE_NORMALS = {
    'west':(0,-1),'east':(0,1),'down':(1,-1),'up':(1,1),'north':(2,-1),'south':(2,1),
}
EXACT_TRIALS = 30_000
METHOD = 'observed-coplanar-material-half-edges-v1'
CORNER_METHOD = 'observed-convex-corner-material-half-edges-v1'
FOLD_METHOD = 'observed-corner-material-half-edges-with-backing-v1'
RUN_METHOD = 'collinear-observed-material-breaks-v1'


def layout_faces(spec):
    if isinstance(spec,dict) and set(spec)=={'face'}:
        face = spec['face']
        if isinstance(face,str) and face in FACE_NORMALS:
            return (face,)
    if isinstance(spec,dict) and set(spec) in ({'faces'}, {'faces','views'}):
        faces = spec['faces']
        if (isinstance(faces,list) and len(faces)==2
                and all(isinstance(face,str) and face in FACE_NORMALS for face in faces)
                and FACE_NORMALS[faces[0]][0]!=FACE_NORMALS[faces[1]][0]):
            return tuple(sorted(faces))
    raise ValueError('材质边界需要一个六向可见表面，或两个垂直相交的可见表面')


def _step(point,axis,amount):
    return tuple(value+amount if i==axis else value for i,value in enumerate(point))


def half_edges(cells,axis):
    """Count shared half edges only between adjacent cells on the same plane."""
    return {((p,q),cell) for p,cell in cells for tangent in range(3) if tangent!=axis and cell[tangent]==1
            and ((q:=_step(p,tangent,1)),_step(cell,tangent,-1)) in cells}


def _visible_layout_cells(reference,candidate,valid,region,view,face):
    frames = [frame.visual or frame for frame in (reference,candidate)]
    x0,y0,x1,y1 = region['crop']
    crop = np.s_[y0:y1,x0:x1]
    footprint = projected_footprint(region,view)
    common = shared_material_hits(frames,valid,region,footprint)
    axis,sign = FACE_NORMALS[face]
    normal = np.zeros(3)
    normal[axis] = sign
    for frame in frames:
        common &= np.all(np.abs(frame.normal[crop]-normal)<.02,axis=-1)
    matched,positions = qualified_block_samples(frames[0].blocks[crop],common)
    if not positions:
        return set()
    mask = np.zeros_like(valid)
    mask[crop] = matched
    seen = _visible_cells(frames[0],mask,region['crop'],positions,view,_camera_axes(view['camera']),_scale(view))
    exact = set()
    for p,cell in seen:
        state = reference.block_states[p]
        cells,reason = collision_cells(state)
        if reason is None and effective(state)[1].get('waterlogged')!='true' and cell in cells:
            exact.add((p,cell))
    return exact


def visible_layout_edges(reference,candidate,valid,region,view,face):
    cells = _visible_layout_cells(reference,candidate,valid,region,view,face)
    return half_edges(cells,FACE_NORMALS[face][0])


def _world_half(position,cell):
    return tuple(2*x+h for x,h in zip(position,cell,strict=True))


def _half_occupancy(frame,world):
    pos = tuple(x//2 for x in world)
    if frame.block_states is None or not all(0<=x<n for x,n in zip(pos,frame.size,strict=True)):
        return None
    state = frame.block_states.get(pos,AIR)
    if state in AIR_NAMES:
        return False
    cells,reason = collision_cells(state)
    if reason or not cells or effective(state)[1].get('waterlogged')=='true':
        return None
    return tuple(x%2 for x in world) in cells


def _inside_edges(first_cells,second_cells,a,sign_a,b,sign_b,frames):
    """Find the seam only where three solid quadrants meet one open quadrant."""
    second_owners = {_world_half(p,cell):p for p,cell in second_cells}
    tangent = 3-a-b
    for p,cell in first_cells:
        first = _world_half(p,cell)
        backing = _step(first,b,-sign_b)
        second = _step(backing,a,sign_a)
        q = second_owners.get(second)
        if q is None or p==q:
            continue
        opening = _step(first,a,sign_a)
        quadrants = ((first,True),(second,True),(backing,True),(opening,False))
        if not all(_half_occupancy(frame,point) is expected
                   for frame in frames for point,expected in quadrants):
            continue
        edge = _step(_step(first,a,sign_a>0),b,sign_b<0)
        yield (p,q),('fold',*edge,tangent)


def folded_edges(edges):
    return {row for row in edges if row[1][0]=='fold'}


def corner_layout(cells_by_face,*,frames=()):
    """Keep measured joins reachable from a jointly seen corner."""
    first,second = sorted(cells_by_face)
    a,sign_a = FACE_NORMALS[first]
    b,sign_b = FACE_NORMALS[second]
    tangent = 3-a-b
    planes = {face:half_edges(cells,FACE_NORMALS[face][0]) for face,cells in cells_by_face.items()}
    endpoints = [{p for pair,_ in edges for p in pair} for edges in planes.values()]
    joins = endpoints[0] & endpoints[1]
    # The same occupied half cell must show both signed faces. Their common edge
    # starts at this integer point in world half-block coordinates.
    first_cells,second_cells = cells_by_face[first],cells_by_face[second]
    corners = {(pos,_step(_step(_world_half(pos,cell),a,sign_a>0),b,sign_b>0),tangent)
               for pos,cell in first_cells & second_cells if pos in joins}
    roots = {face:{pos for pos,_,_ in corners} for face in cells_by_face}
    folds = set(_inside_edges(first_cells,second_cells,a,sign_a,b,sign_b,frames)) if frames else set()
    for (p,q),_ in folds:
        roots[first].add(p)
        roots[second].add(q)
    edges = set(folds)
    for face,plane in planes.items():
        neighbors = defaultdict(set)
        for (p,q),_ in plane:
            neighbors[p].add(q)
            neighbors[q].add(p)
        pending,connected = list(roots[face]),set(roots[face])
        while pending:
            pos = pending.pop()
            seen = neighbors[pos]-connected
            connected.update(seen)
            pending.extend(seen)
        edges.update(((p,q),(face,*cell)) for (p,q),cell in plane if p in connected)
    return edges,corners


def visible_layout(reference,candidate,valid,region,view,faces):
    if len(faces)==1:
        return visible_layout_edges(reference,candidate,valid,region,view,faces[0]),set()
    return corner_layout({face:_visible_layout_cells(reference,candidate,valid,region,view,face) for face in faces},
                         frames=(reference,candidate))


def visible_layout_views(inputs,faces):
    """Combine signed half cells whose view bindings refer to the same two models."""
    cells = {face:set() for face in faces}
    coverage = {}
    for name,(reference,candidate,valid,region,view) in inputs.items():
        coverage[name] = {}
        for face,combined in cells.items():
            local = _visible_layout_cells(reference,candidate,valid,region,view,face)
            combined.update(local)
            coverage[name][face] = len(local)
    reference,candidate,*_ = next(iter(inputs.values()))
    edges,corners = corner_layout(cells,frames=(reference,candidate))
    return edges,corners,coverage


def material_names(edges,states):
    positions = {pos for pair,_ in edges for pos in pair}
    return {pos:effective(states[pos])[0] for pos in positions}


def layout_sha256(edges,corners=()):
    payload = [sorted(edges),sorted(corners)] if corners else sorted(edges)
    return sha256(json.dumps(payload,separators=(',',':')).encode('utf8')).hexdigest()


def boundary_errors(edges,reference,before,changes):
    unexpected,missing = 0,0
    for (p,q),_ in edges:
        wanted = reference[p]!=reference[q]
        joined = changes.get(p,before[p])!=changes.get(q,before[q])
        unexpected += joined and not wanted
        missing += wanted and not joined
    return dict(unexpected_half_edges=unexpected,missing_half_edges=missing,
                wrong_half_edges=unexpected+missing)


def _boundary_lines(edges,faces,reference):
    """Index unit edges by physical half-grid line, face and fault kind."""
    lines = defaultdict(list)
    for (p,q),tag in edges:
        if tag[0]=='fold':
            face,*start,tangent = tag
        else:
            face,cell = (faces[0],tag) if len(faces)==1 else (tag[0],tag[1:])
            axis,sign = FACE_NORMALS[face]
            across = next(i for i in range(3) if p[i]!=q[i])
            tangent = 3-axis-across
            start = _step(_step(_world_half(p,cell),axis,sign>0),across,1)
        kind = 'missing' if reference[p]!=reference[q] else 'unexpected'
        origin = _step(start,tangent,-start[tangent])
        lines[face,kind,tangent,origin].append((start[tangent],p,q))
    return lines


def _bit_runs(mask):
    """Yield starts and lengths of consecutive set bits without scanning gaps."""
    while mask:
        first = (mask & -mask).bit_length()-1
        shifted = mask >> first
        length = (shifted ^ (shifted+1)).bit_length()-1
        yield first,length
        mask ^= ((1<<length)-1)<<first


def _run_signature(lengths):
    return tuple(sorted(((length,count) for length,count in lengths.items() if count),reverse=True))


def _boundary_runs(edges,faces,reference,before,changes):
    runs = []
    for (face,kind,axis,origin),entries in _boundary_lines(edges,faces,reference).items():
        offset = min(start for start,_,_ in entries)
        broken = {start-offset for start,p,q in entries
                  if (changes.get(p,before[p])!=changes.get(q,before[q]))!=(kind=='missing')}
        mask = sum(1<<i for i in broken)
        runs.extend((length,kind,face,_step(origin,axis,offset+i),axis) for i,length in _bit_runs(mask))
    examples = [dict(kind=kind,face=face,length_half_edges=length,start_half=list(start),
                     end_half=list(_step(start,axis,length)))
                for length,kind,face,start,axis in nsmallest(8,runs,key=lambda row:(-row[0],*row[1:]))]
    signature = _run_signature(Counter(row[0] for row in runs))
    return dict(method=RUN_METHOD,longest_half_edges=signature[0][0] if signature else 0,
                count=len(runs),histogram=[list(row) for row in signature],examples=examples)


def layout_errors(edges,faces,reference,before,changes):
    result = boundary_errors(edges,reference,before,changes)
    result['runs'] = _boundary_runs(edges,faces,reference,before,changes)
    if len(faces)>1:
        result['by_face'] = {face:boundary_errors([row for row in edges if row[1][0]==face],
                                                   reference,before,changes) for face in faces}
        folds = folded_edges(edges)
        if folds:
            result['at_fold'] = boundary_errors(folds,reference,before,changes)
    return result


def _run_ranker(edges,faces,reference,before,changes,weights):
    """Recompute only lines incident to selected writes during candidate search."""
    masks,incidents = {},defaultdict(list)
    operations = []
    for line,entries in _boundary_lines(edges,faces,reference).items():
        offset = min(start for start,_,_ in entries)
        wanted = line[1]=='missing'
        mask = 0
        for start,p,q in entries:
            bit = 1<<(start-offset)
            a,b = before[p],before[q]
            c,d = changes.get(p,a),changes.get(q,b)
            old = (a!=b)!=wanted
            if old:
                mask |= bit
            flips = tuple(((u!=v)!=wanted)!=old for u,v in ((a,b),(c,b),(a,d),(c,d)))
            if any(flips):
                index = len(operations)
                operations.append((p,q,line,bit,flips))
                for pos in (p,q):
                    if pos in weights:
                        incidents[pos].append(index)
        masks[line] = mask

    lengths = {line:Counter(length for _,length in _bit_runs(mask)) for line,mask in masks.items()}
    original = Counter()
    for counts in lengths.values():
        original.update(counts)

    def score(picked):
        changed = {}
        for index in {index for pos in picked for index in incidents[pos]}:
            p,q,line,bit,flips = operations[index]
            if flips[(p in picked)+2*(q in picked)]:
                changed[line] = changed.get(line,0)^bit
        totals = original.copy()
        for line,change in changed.items():
            totals.subtract(lengths[line])
            totals.update(length for _,length in _bit_runs(masks[line]^change))
        return _run_signature(totals)

    return score


def layout_position_sets(observations,edges,reference,before,changes,budget,limit,*,faces=()):
    weights = {tuple(row['position']):abs(row['delta'])*row['samples'] for row in observations}
    points = sorted(weights)
    take = min(budget,len(points))
    if not take:
        return [],'exact'
    unary = dict.fromkeys(points,0)
    coupled = defaultdict(dict)
    for (p,q),_ in edges:
        if p not in unary and q not in unary:
            continue
        wanted = reference[p]!=reference[q]
        a,b = before[p],before[q]
        c,d = changes.get(p,a),changes.get(q,b)
        original,p_only,q_only,both = (int((u!=v)!=wanted) for u,v in ((a,b),(c,b),(a,d),(c,d)))
        if p in unary:
            unary[p] += p_only-original
        if q in unary:
            unary[q] += q_only-original
        if p in unary and q in unary:
            interaction = both-p_only-q_only+original
            if interaction:
                coupled[p][q] = coupled[p].get(q,0)+interaction
                coupled[q][p] = coupled[q].get(p,0)+interaction

    if take==len(points):
        return [frozenset(points)],'exact'
    run_cost = _run_ranker(edges,faces,reference,before,changes,weights) if faces else lambda picked:()

    def rank(opts):
        picked = set(opts)
        cost = sum(unary[p] + sum(delta for q,delta in coupled[p].items() if p<q and q in picked)
                   for p in picked)
        ordered = sorted(picked)
        return cost,run_cost(picked),-sum(weights[p] for p in ordered),tuple(ordered)

    if len(points)<=28 and comb(len(points),take)<=EXACT_TRIALS:
        return [frozenset(choice) for choice in nsmallest(limit,combinations(points,take),key=rank)],'exact'

    # A one-write lookahead gives bounded search starting points on long seams.
    standalone = {p:run_cost({p}) for p in points}

    def sweep(seed):
        remaining = dict(unary)
        chosen = set()
        heap = [(value,standalone[pos],-weights[pos],pos) for pos,value in remaining.items()]
        heapify(heap)
        if seed is not None:
            heappush(heap,(float('-inf'),standalone[seed],-weights[seed],seed))
        while heap and len(chosen)<take:
            value,_,_,pos = heappop(heap)
            if pos not in remaining or (value!=remaining[pos] and value!=float('-inf')):
                continue
            del remaining[pos]
            chosen.add(pos)
            for neighbor,delta in coupled[pos].items():
                if neighbor in remaining:
                    remaining[neighbor] += delta
                    heappush(heap,(remaining[neighbor],standalone[neighbor],-weights[neighbor],neighbor))
        return frozenset(chosen)

    seeds = nsmallest(6,points,key=lambda pos:(unary[pos],standalone[pos],-weights[pos],pos))
    options = {sweep(seed) for seed in (None,*seeds,points[0],points[-1])}
    return nsmallest(limit,options,key=rank),'bounded'
