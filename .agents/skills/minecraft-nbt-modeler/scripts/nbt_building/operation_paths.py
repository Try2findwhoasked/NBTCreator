"""Select the widest, least-turning paths among shortest half-grid routes."""

from collections import deque
from functools import cache

from nbt_collision import EPS, _Space


HORIZONTAL = ((1,0),(-1,0),(0,1),(0,-1))


def _feet(node):
    return tuple(n/2 for n in node)


def _axis(a,b):
    return tuple((b[i]>a[i])-(b[i]<a[i]) for i in (0,2))


def route_turns(path):
    directions = [_axis(a,b) for a,b in zip(path,path[1:])]
    return sum(a!=b for a,b in zip(directions,directions[1:]))


def _shortest_graph(start,target,can_move,cap):
    distance = {start:0}
    parents = {start:[]}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        depth = distance[node]+1
        if target in distance and depth>distance[target]:
            break
        x,y,z = node
        for dx,dz in HORIZONTAL:
            for dy in (0,1,-1):
                step = x+dx,y+dy,z+dz
                if depth==distance.get(target) and step!=target:
                    continue
                if distance.get(step,depth)<depth or not can_move(node,step):
                    continue
                if step not in distance:
                    if len(distance)>=cap:
                        return None,'search_limit_reached'
                    distance[step] = depth
                    parents[step] = []
                    queue.append(step)
                parents[step].append(node)
    if target not in distance:
        return None,'unreachable_with_walking_and_half_block_steps'
    needed = {target}
    graph = {}
    for node in reversed(parents):
        if node in needed:
            graph[node] = parents[node]
            needed.update(parents[node])
    return dict(reversed(tuple(graph.items()))),None


def _widest_shortest(graph,edge_width):
    widths = {}
    for node,parents in graph.items():
        widths[node] = max((min(widths[p],edge_width(p,node)) for p in parents),default=2)
    return widths[next(reversed(graph))]


def _fewest_turns(graph,edge_width,minimum):
    # The net clearance is fixed before optimizing turns. Retain the incoming
    # direction so a cheaper prefix cannot hide an extra turn at its junction.
    labels = {}
    for node,parents in graph.items():
        current = {} if parents else {None:(0,None,None)}
        for p in parents:
            if edge_width(p,node)+EPS<minimum:
                continue
            direction = _axis(p,node)
            for incoming,(turns,_,_) in labels[p].items():
                cost = turns+int(incoming is not None and incoming!=direction)
                if direction not in current or cost<current[direction][0]:
                    current[direction] = cost,p,incoming
        labels[node] = current
    node = next(reversed(graph))
    heading = min(labels[node],key=lambda direction:labels[node][direction][0])
    path = []
    while node is not None:
        path.append(_feet(node))
        _,node,heading = labels[node][heading]
    return list(reversed(path))


def optimize_operation_paths(model,positions,*,width,max_poses):
    """Certify shortest legs, then maximize the sequence's minimum width and minimize turns."""
    space = _Space(model,clearance_width=width)

    @cache
    def can_move(a,b):
        return space.move(_feet(a),_feet(b))

    @cache
    def edge_width(a,b):
        return space.move_clearance(_feet(a),_feet(b),1)[0]

    nodes = [tuple(round(n*2) for n in feet) for feet in positions]
    graphs = []
    for index,(a,b) in enumerate(zip(nodes,nodes[1:])):
        reason = None
        if space.unknown:
            reason = 'unsupported_collision_shape'
        elif not space.standing(_feet(a)) or not space.standing(_feet(b)):
            reason = 'invalid_or_obstructed_feet_pose'
        else:
            graph,reason = _shortest_graph(a,b,can_move,max_poses)
        if reason:
            return None,dict(index=index,reason=reason,
                             unverified=reason in ('unsupported_collision_shape','search_limit_reached'))
        graphs.append(graph)
    floor = min(_widest_shortest(graph,edge_width) for graph in graphs)
    return [_fewest_turns(graph,edge_width,floor) for graph in graphs],None
