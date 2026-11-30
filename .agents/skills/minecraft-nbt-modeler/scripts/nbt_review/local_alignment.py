"""Partition a paired contour into separate affected screen components."""
from collections import defaultdict

import numpy as np


METHOD = 'separate-modeled-and-visible-components-v1'
MAX_WINDOWS = 12


def movement_key(row):
    location = row['location']
    return (tuple(row['world_blocks']),*(tuple(location[name][side])
            for name in ('reference_blocks','candidate_blocks') for side in ('lo','hi')))


def component_key(offset,old,new):
    bounds = tuple(zip(*old,strict=True)),tuple(zip(*new,strict=True))
    return offset,*(tuple(edge(axis) for axis in positions) for positions in bounds for edge in (min,max))


def translated_components(reference,candidate,bounds,radius):
    """Find exact same-state translations of separate affected modeled components."""
    lo,hi = bounds

    def inside(pos):
        return all(a<=n<=b for a,n,b in zip(lo,pos,hi,strict=True))

    lost = {p for p in reference.keys()-candidate.keys() if inside(p)}
    added = {p for p in candidate.keys()-reference.keys() if inside(p)}
    shared = {reference[p] for p in lost}&{candidate[p] for p in added}
    if not shared:
        return []
    first,second = defaultdict(set),defaultdict(set)
    for states,groups in ((reference,first),(candidate,second)):
        for pos,value in states.items():
            if value in shared and inside(pos):
                groups[value].add(pos)
    found = []
    for value in sorted(shared):
        old,new = first[value],second[value]
        starts = sorted((old&lost)|(new&added))
        pending = old|new
        for seed in starts:
            if seed not in pending:
                continue
            pending.remove(seed)
            group = [seed]
            continues_outside = False
            for x,y,z in group:
                for p in ((x-1,y,z),(x+1,y,z),(x,y-1,z),(x,y+1,z),(x,y,z-1),(x,y,z+1)):
                    if p in pending:
                        pending.remove(p)
                        group.append(p)
                    elif not inside(p) and (reference.get(p)==value or candidate.get(p)==value):
                        continues_outside = True
            a,b = old.intersection(group),new.intersection(group)
            if continues_outside or not a or len(a)!=len(b) or not a&lost or not b&added:
                continue
            offset = tuple(n-p for p,n in zip(min(a),min(b),strict=True))
            if 0<sum(d*d for d in offset)<=radius*radius and {
                    (x+offset[0],y+offset[1],z+offset[2]) for x,y,z in a}==b:
                found.append((offset,a,b))
    return sorted(found,key=lambda item:(-len(item[1]),min(item[1]),item[0]))


def owned_pixels(frame,positions,crop,valid):
    """Select actual first surfaces owned by one modeled component."""
    depth,width = frame.size[2],frame.size[0]

    def key(x,y,z):
        return (y*depth+z)*width+x

    keys = [key(*p) for p in positions]
    x,y,z = np.moveaxis(frame.blocks[crop],-1,0)
    return frame.visible[crop]&valid[crop]&np.isin(key(x,y,z),keys)


def contour_windows(reference,candidate,missing,extra,pixels_per_block):
    """Find bounded, disjoint components with residual pixels on both sides."""
    height,width = reference.shape[-2:]
    stride = max(1,round(pixels_per_block/2))
    tile_width = (width+stride-1)//stride
    tile_height = (height+stride-1)//stride
    shape = tile_height,tile_width

    def counts(edges):
        y,x = np.where(edges.any(axis=0))
        return np.bincount(y//stride*tile_width+x//stride,minlength=tile_height*tile_width).reshape(shape)

    removed,added = counts(missing),counts(extra)
    pending = set(map(tuple,np.argwhere(counts(reference|candidate))))
    components = []
    while pending:
        seed = pending.pop()
        queue = [seed]
        for y,x in queue:
            for dy,dx in ((-1,-1),(-1,0),(-1,1),(0,-1),(0,1),(1,-1),(1,0),(1,1)):
                neighbour = y+dy,x+dx
                if neighbour in pending:
                    pending.remove(neighbour)
                    queue.append(neighbour)
        y,x = np.array(queue).T
        first,second = int(removed[y,x].sum()),int(added[y,x].sum())
        if first and second:
            components.append((min(first,second),int(y.min()),int(x.min()),min(queue),y,x))

    windows = []
    for _,top,left,_,y,x in sorted(components,key=lambda group:(-group[0],*group[1:4]))[:MAX_WINDOWS]:
        y0,x0 = top*stride,left*stride
        y1,x1 = min(height,(int(y.max())+1)*stride),min(width,(int(x.max())+1)*stride)
        tiles = np.zeros((int(y.max())-top+1,int(x.max())-left+1),dtype=bool)
        tiles[y-top,x-left] = True
        mask = np.repeat(np.repeat(tiles,stride,axis=0),stride,axis=1)[:y1-y0,:x1-x0]
        windows.append(((x0,y0,x1,y1),mask))
    return windows,len(components)
