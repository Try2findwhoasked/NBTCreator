"""Conservative static walking routes for nbt_model.Model (Minecraft 1.20.1).

check_routes(model, start, targets) takes actual player-feet coordinates, NOT
block indices: a block-centred player above block (2, 0, 3) is (2.5, 1, 3.5).
The 0.6 x 1.8 player AABB uses a half-block horizontal/height graph, with a
continuous level-walking fallback. Swept AABBs and continuous support checks
handle ordinary walking and <=0.5 steps. Jumps, long falls, swimming and
climbing are omitted.

Full cubes use an explicit material allowlist; bottom/top/double slabs and all
five stair shapes are represented exactly as unions of half-block cubes. Other
blocks become full cubes for diagnostics and make passed=False. A small,
version-verified allowlist may instead use full-block obstacle supersets: these
proxies never provide floor support, and reports distinguish this conservative
route witness from exact shape support. All other unknown shapes still fail.
Dry chains, lanterns, explicit panes, trapdoors and lecterns use fractional boxes for clearance and do not
provide modeled walking support. This is a geometric authoring check, not a
substitute for an in-game walk test.
"""
from collections import Counter, deque
from copy import copy
from functools import lru_cache
from heapq import nsmallest
from itertools import product
import math
from nbt_registry import effective


EPS = 1e-8
RADIUS = 0.3
PLAYER_WIDTH = 2 * RADIUS
PLAYER_HEIGHT = 1.8
FLAT_BRIDGE_POSES = 16
AIR_NAMES = {'air', 'cave_air', 'void_air'}
# Constructors and collision inheritance verified in the pinned 1.20.1 server.
NO_COLLISION_PLANTS = frozenset({'allium', 'lilac'})
FACING = {'east': (1, 0), 'west': (-1, 0),
          'south': (0, 1), 'north': (0, -1)}
# These collision shapes are full unit cubes. Do not broaden this to "anything
# not air": e.g. honey, soul sand, chests, panes and fences are not full cubes.
FULL_CUBES = set('''
stone granite polished_granite diorite polished_diorite andesite polished_andesite
deepslate cobbled_deepslate polished_deepslate calcite tuff dripstone_block
grass_block dirt coarse_dirt rooted_dirt podzol mycelium packed_mud
cobblestone mossy_cobblestone stone_bricks mossy_stone_bricks cracked_stone_bricks
chiseled_stone_bricks deepslate_bricks cracked_deepslate_bricks deepslate_tiles
cracked_deepslate_tiles chiseled_deepslate bricks mud_bricks bedrock obsidian
crying_obsidian netherrack nether_bricks red_nether_bricks cracked_nether_bricks
chiseled_nether_bricks basalt polished_basalt smooth_basalt blackstone
polished_blackstone polished_blackstone_bricks cracked_polished_blackstone_bricks
chiseled_polished_blackstone end_stone end_stone_bricks sandstone cut_sandstone
chiseled_sandstone smooth_sandstone red_sandstone cut_red_sandstone
chiseled_red_sandstone smooth_red_sandstone quartz_block quartz_bricks
chiseled_quartz_block quartz_pillar smooth_quartz smooth_stone prismarine
prismarine_bricks dark_prismarine sea_lantern glowstone glass tinted_glass
amethyst_block budding_amethyst gold_block iron_block diamond_block emerald_block
lapis_block coal_block netherite_block redstone_block raw_iron_block raw_gold_block
raw_copper_block copper_block exposed_copper weathered_copper oxidized_copper
cut_copper exposed_cut_copper weathered_cut_copper oxidized_cut_copper
waxed_copper_block waxed_exposed_copper waxed_weathered_copper waxed_oxidized_copper
waxed_cut_copper waxed_exposed_cut_copper waxed_weathered_cut_copper
waxed_oxidized_cut_copper terracotta packed_ice blue_ice ice snow_block clay
sand red_sand gravel sponge wet_sponge bone_block dried_kelp_block hay_block
melon pumpkin carved_pumpkin jack_o_lantern bookshelf chiseled_bookshelf
crafting_table barrel target reinforced_deepslate moss_block shroomlight ochre_froglight
verdant_froglight pearlescent_froglight brown_mushroom_block red_mushroom_block
mushroom_stem nether_wart_block warped_wart_block sculk
'''.split())
WOODS = 'oak spruce birch jungle acacia dark_oak mangrove cherry bamboo crimson warped'.split()
COLORS = 'white orange magenta light_blue yellow lime pink gray light_gray cyan purple blue brown green red black'.split()
for _wood in WOODS:
    FULL_CUBES.add(_wood + '_planks')
    for _suffix in ('log', 'wood', 'stem', 'hyphae'):
        FULL_CUBES.update((_wood + '_' + _suffix, 'stripped_' + _wood + '_' + _suffix))
    FULL_CUBES.add(_wood + '_leaves')
FULL_CUBES.update(('bamboo_block', 'stripped_bamboo_block', 'bamboo_mosaic', 'azalea_leaves', 'flowering_azalea_leaves'))
for _color in COLORS:
    FULL_CUBES.update(_color + '_' + suffix for suffix in
                      ('wool', 'concrete', 'terracotta', 'glazed_terracotta', 'stained_glass'))
for _ore in ('coal', 'iron', 'gold', 'copper', 'lapis', 'redstone', 'emerald', 'diamond'):
    FULL_CUBES.update((_ore + '_ore', 'deepslate_' + _ore + '_ore'))
FULL_CUBES.update(('nether_gold_ore', 'nether_quartz_ore', 'ancient_debris'))

# Verified against the Java 1.20.1 server shape definitions. These classes have
# static collision contained within their own unit block, including dripstone's
# <=1/8 horizontal offset. This is NOT a full-cube collision/support allowlist.
# See references/collision-envelopes.md for the source and proof boundary.
# Explicit vanilla names verified against Blocks constructors and the mapped
# 1.20.1 shape classes; no suffix inference or unverified mod-state admission.
# A wall/fence's 24-pixel collision must never become a unit-height proxy.
BOUNDED_OBSTACLES = frozenset('''
acacia_pressure_plate acacia_trapdoor bamboo_pressure_plate bamboo_trapdoor birch_pressure_plate
birch_trapdoor black_carpet black_stained_glass_pane blue_carpet blue_stained_glass_pane
brown_carpet brown_stained_glass_pane chain cherry_pressure_plate cherry_trapdoor
crimson_pressure_plate crimson_trapdoor cyan_carpet cyan_stained_glass_pane dark_oak_pressure_plate
dark_oak_trapdoor end_rod glass_pane gray_carpet gray_stained_glass_pane
green_carpet green_stained_glass_pane heavy_weighted_pressure_plate iron_bars iron_trapdoor lantern
jungle_pressure_plate jungle_trapdoor lever light_blue_carpet light_blue_stained_glass_pane
light_gray_carpet light_gray_stained_glass_pane light_weighted_pressure_plate lime_carpet lime_stained_glass_pane
magenta_carpet magenta_stained_glass_pane mangrove_pressure_plate mangrove_trapdoor moss_carpet
oak_pressure_plate oak_trapdoor orange_carpet orange_stained_glass_pane pink_carpet
pink_stained_glass_pane pointed_dripstone polished_blackstone_pressure_plate purple_carpet purple_stained_glass_pane
red_carpet red_stained_glass_pane snow spruce_pressure_plate spruce_trapdoor
soul_lantern stone_button stone_pressure_plate warped_pressure_plate warped_trapdoor white_carpet
white_stained_glass_pane yellow_carpet yellow_stained_glass_pane
'''.split())
TALL_OBSTACLES = frozenset('''
acacia_fence andesite_wall bamboo_fence birch_fence blackstone_wall
brick_wall cherry_fence cobbled_deepslate_wall cobblestone_wall crimson_fence
dark_oak_fence deepslate_brick_wall deepslate_tile_wall diorite_wall end_stone_brick_wall
granite_wall jungle_fence mangrove_fence mossy_cobblestone_wall mossy_stone_brick_wall
mud_brick_wall nether_brick_fence nether_brick_wall oak_fence polished_blackstone_brick_wall
polished_blackstone_wall polished_deepslate_wall prismarine_wall red_nether_brick_wall red_sandstone_wall
sandstone_wall spruce_fence stone_brick_wall warped_fence
'''.split())
# The dry walking graph excludes occupied water cells at every liquid level.
# This is a clearance restriction, not a claim about fluid collision/support.
DRY_ROUTE_EXCLUSIONS = frozenset({'water'})
ENVELOPE_VERSION = 'minecraft-java-1.20.1-bounded-obstacles-v6'
FIXTURE_CLEARANCE_VERSION = 'minecraft-java-1.20.1-dry-fixtures-v7'



@lru_cache(maxsize=4096)
def bounded_obstacle(value):
    """Whether the state has an explicitly verified obstacle envelope.

    Registry normalization remains mandatory. A name resembling a supported
    class, an unknown mod block, or an invalid state must not enter this path.
    """
    try:
        name, _ = effective(value)
    except ValueError:
        return False
    return name.removeprefix('minecraft:') in BOUNDED_OBSTACLES | TALL_OBSTACLES | DRY_ROUTE_EXCLUSIONS


@lru_cache(maxsize=4096)
def collision_cells(value):
    """Return occupied local (x,y,z) half-cubes and unsupported-shape reason.

    Stairs face their raised half. inner_left/right adds the corresponding side
    quadrant; outer_left/right retains only that quarter. Top stairs reflect the
    vertical half, without reflecting facing or left/right in the horizontal plane.
    """
    full = tuple((x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1))
    try:
        name, props = effective(value)
    except ValueError:
        return full, 'invalid_minecraft_1_20_1_state'
    name = name.removeprefix('minecraft:')
    if name in AIR_NAMES or name in NO_COLLISION_PLANTS:
        return (), None
    if name.endswith('_fence_gate') and props['open']=='true':
        return (), None
    if name.endswith('_slab'):
        kind = props.get('type', 'bottom')
        if kind not in ('bottom', 'top', 'double'):
            return full, 'invalid_slab_type'
        return tuple(p for p in full if kind == 'double' or p[1] == (kind == 'top')), None
    if name.endswith('_stairs'):
        facing = props.get('facing', 'north')
        half = props.get('half', 'bottom')
        shape = props.get('shape', 'straight')
        if (facing not in FACING or half not in ('bottom', 'top') or
                shape not in ('straight', 'inner_left', 'inner_right', 'outer_left', 'outer_right')):
            return full, 'invalid_stair_properties'
        dx, dz = FACING[facing]
        lx, lz = dz, -dx
        base_y = 0 if half == 'bottom' else 1
        cells = []
        for x, y, z in full:
            front = (2*x-1)*dx + (2*z-1)*dz > 0
            side = (2*x-1)*lx + (2*z-1)*lz > 0
            if shape.endswith('_right'):
                side = not side
            raised = front if shape == 'straight' else (front or side) if shape.startswith('inner') else (front and side)
            if y == base_y or raised:
                cells.append((x, y, z))
        return tuple(cells), None
    if name in FULL_CUBES:
        return full, None
    return full, 'unsupported_collision_shape'


def state_support(value):
    cells, reason = collision_cells(value)
    contact = not reason and bool(cells)
    if reason == 'unsupported_collision_shape' and fixture_clearance_boxes(value):
        return dict(valid=True, route_collision='exact', exact_contact=False, support_geometry=False, reason=None)
    bounded = reason == 'unsupported_collision_shape' and bounded_obstacle(value)
    return dict(valid=reason != 'invalid_minecraft_1_20_1_state',
                route_collision='bounded' if bounded else 'unknown' if reason else 'exact' if cells else 'empty',
                exact_contact=contact, support_geometry=contact, reason=reason)


def _cross_fixture_boxes(properties, near, height):
    far = 1 - near
    boxes = [(near, 0, near, far, height, far)]
    for side, arm in (
        ('north', (near, 0, 0, far, height, near)),
        ('east', (far, 0, near, 1, height, far)),
        ('south', (near, 0, far, far, height, 1)),
        ('west', (0, 0, near, near, height, far)),
    ):
        if properties[side] == 'true':
            boxes.append(arm)
    return tuple(boxes)


# Four rim walls with leg gaps, and the one-pixel bottom of the inner bowl.
_CAULDRON_SHELL = tuple(tuple(value/16 for value in box) for box in (
    (0,0,0,2,16,4), (0,3,4,2,16,12), (0,0,12,2,16,16),
    (14,0,0,16,16,4), (14,3,4,16,16,12), (14,0,12,16,16,16),
    (2,0,0,4,16,2), (4,3,0,12,16,2), (12,0,0,14,16,2),
    (2,0,14,4,16,16), (4,3,14,12,16,16), (12,0,14,14,16,16),
    (2,3,2,14,4,14),
))


def _gate_box(facing,height):
    if facing in ('north','south'):
        return ((0,0,6/16,1,height,10/16),)
    return ((6/16,0,0,10/16,height,1),)


def is_stone_wall(value):
    name = value.partition('[')[0].removeprefix('minecraft:')
    return name.endswith('_wall') and name in TALL_OBSTACLES


def _wall_boxes(props,*,outline=False):
    top = 1 if outline else 1.5
    near,far = 5/16,11/16
    heights = {side:14/16 if outline and props[side]=='low' else top
               for side in FACING if props[side]!='none'}
    if props['up']=='true':
        lo,hi,middle = 4/16,12/16,top
    elif heights:
        lo,hi,middle = near,far,max(heights.values())
    else:
        return ()
    # The native arms overlap in the middle. Separate that union so volume
    # and sweep consumers can use the same non-overlapping boxes.
    extents = dict(north=(near,0,far,lo),east=(hi,near,1,far),
                   south=(near,hi,far,1),west=(0,near,lo,far))
    return ((lo,0,lo,hi,middle,hi),*((x0,0,z0,x1,heights[side],z1)
             for side,(x0,z0,x1,z1) in extents.items() if side in heights))


@lru_cache(maxsize=128)
def fixture_clearance_boxes(value):
    """Exact dry fixture collision for standing player's clearance, in local blocks."""
    raw_name, _, authored = value.partition('[')
    short = raw_name.removeprefix('minecraft:')
    pane = short == 'glass_pane' or short.endswith('_stained_glass_pane')
    fence = short.endswith('_fence') and short in TALL_OBSTACLES
    wall = is_stone_wall(raw_name)
    gate = short.endswith('_fence_gate')
    trapdoor = short.endswith('_trapdoor')
    if not (pane or fence or wall or gate or trapdoor) and short not in ('chain', 'lantern', 'soul_lantern', 'lectern', 'cauldron'):
        return ()
    try:
        name, props = effective(value)
    except ValueError:
        return ()
    if props.get('waterlogged') == 'true':
        return ()  # Keep the route dry restriction on the full source block.
    if short == 'cauldron':
        return _CAULDRON_SHELL
    if gate:
        return _gate_box(props['facing'],1.5) if props['open']=='false' else ()
    if trapdoor:
        if props['open'] == 'false':
            axis, far = 1, props['half'] == 'top'
        else:
            dx, dz = FACING[props['facing']]
            axis, far = (0 if dx else 2), dx+dz < 0
        lower, upper = [0, 0, 0], [1, 1, 1]
        if far:
            lower[axis] = 13/16
        else:
            upper[axis] = 3/16
        return (tuple(lower + upper),)
    if short == 'lectern':
        return ((0, 0, 0, 1, 2/16, 1), (4/16, 2/16, 4/16, 12/16, 14/16, 12/16))
    if pane or fence or wall:
        explicit = {part.split('=', 1)[0] for part in authored.rstrip(']').split(',')}
        fields = FACING.keys() | {'up'} if wall else FACING.keys()
        if not fields <= explicit:
            return ()
        if wall:
            return _wall_boxes(props)
        return _cross_fixture_boxes(props,6/16,1.5) if fence else _cross_fixture_boxes(props,7/16,1)
    if name == 'minecraft:chain':
        axis = 'xyz'.index(props['axis'])
        lower = tuple(0 if i == axis else 13/32 for i in range(3))
        upper = tuple(1 if i == axis else 19/32 for i in range(3))
        return (lower + upper,)
    offset = 1 if props['hanging'] == 'true' else 0
    return (
        (5/16, offset/16, 5/16, 11/16, (7+offset)/16, 11/16),
        (6/16, (7+offset)/16, 6/16, 10/16, (9+offset)/16, 10/16),
    )


SPARSE_ROW_THRESHOLD = 1_000_000


class _SparseRows(dict):
    """Return an empty bitset without allocating a row on read."""
    def __missing__(self, key):
        return 0


def clearance_radius(width):
    if type(width) not in (int, float) or not math.isfinite(width) or width < PLAYER_WIDTH:
        raise ValueError('Clearance width must be finite and at least the normal player width')
    return width / 2


def _move_sweeps(a,b):
    top = max(a[1],b[1])
    raised_a,raised_b = (a[0],top,a[2]),(b[0],top,b[2])
    return ((a,raised_a),(raised_a,raised_b),(raised_b,b))


@lru_cache(maxsize=128)
def fixture_outline_boxes(value):
    """Known fixture outlines for sightlines, including the lectern's raised top."""
    name = value.partition('[')[0].removeprefix('minecraft:')
    if name.endswith('_fence'):
        return tuple((*b[:4], 1., b[5]) for b in fixture_clearance_boxes(value))
    if is_stone_wall(name) and fixture_clearance_boxes(value):
        return _wall_boxes(effective(value)[1],outline=True)
    if name.endswith('_fence_gate'):
        try:
            _, props = effective(value)
        except ValueError:
            return ()
        return _gate_box(props['facing'],13/16 if props['in_wall']=='true' else 1.)
    if name != 'lectern':
        return fixture_clearance_boxes(value)
    try:
        _, props = effective(value)
    except ValueError:
        return ()
    # North-facing outline has three overlapping tread heights. The pinned
    # server's shape coordinates are floats promoted to doubles.
    front, back = 0.3333333125, 0.6041666875
    plates = ((0, .625, .0625, 1, .875, front),
              (0, .75, front, 1, 1., back),
              (0, .875, back, 1, 1.125, .875))
    transforms = {
        'north': lambda x,z: (x,z), 'east': lambda x,z: (1-z,x),
        'south': lambda x,z: (1-x,1-z), 'west': lambda x,z: (z,1-x),
    }
    rotate = transforms[props['facing']]
    result = list(fixture_clearance_boxes(value))
    for x0,y0,z0,x1,y1,z1 in plates:
        a,b = rotate(x0,z0), rotate(x1,z1)
        result.append((min(a[0],b[0]), y0, min(a[1],b[1]), max(a[0],b[0]), y1, max(a[1],b[1])))
    return tuple(result)


class _Space:
    def __init__(self, model, conservative_obstacles=True, *, clearance_width=PLAYER_WIDTH):
        self.size = tuple(model.size)
        self.clearance_radius = clearance_radius(clearance_width)
        self.sx, self.sy, self.sz = (2*n for n in model.size)
        # Each y,z row is an X bitset; a player query usually touches only 8 rows.
        count = self.sy*self.sz
        self.rows = _SparseRows() if count > SPARSE_ROW_THRESHOLD else [0] * count
        # An upper collision envelope cannot prove any supporting surface.
        # Keep exact support cells independent from obstacle rasterization.
        self.support_rows = _SparseRows() if count > SPARSE_ROW_THRESHOLD else [0] * count
        self.unknown = Counter()
        self.unknown_positions = {}
        self.conservative = Counter()
        self.fine = {}
        self.clearance_boxes = ()
        self.fine_states = Counter()
        self.fine_overhang = False
        for (x, y, z), value in model.blocks.items():
            if boxes := fixture_clearance_boxes(value):
                pos = x, y, z
                self.fine[pos] = tuple(tuple(n+pos[i % 3] for i, n in enumerate(box)) for box in boxes)
                self.fine_states[value] += 1
                self.fine_overhang |= any(box[4] > 1 for box in boxes)
                continue   # Thin fixtures participate only in clearance, outside the half-grid support rows.
            cells, reason = collision_cells(value)
            if reason:
                if (conservative_obstacles and reason == 'unsupported_collision_shape'
                        and bounded_obstacle(value)):
                    self.conservative[value] += 1
                    name, _ = effective(value)
                    height = 3 if name.removeprefix('minecraft:') in TALL_OBSTACLES else 2
                    cells = tuple((dx,dy,dz) for dx in (0,1) for dy in range(height) for dz in (0,1))
                else:
                    self.unknown[(value, reason)] += 1
                    positions = self.unknown_positions.setdefault((value, reason), [])
                    if len(positions) < 8:
                        positions.append([x, y, z])
            for dx, dy, dz in cells:
                # Only poses inside model bounds are considered. Tall envelope
                # cells above the model top cannot affect any accepted pose.
                if 2*y+dy >= self.sy:
                    continue
                row = (2*y+dy)*self.sz+2*z+dz
                bit = 1 << (2*x+dx)
                self.rows[row] |= bit
                if not reason:
                    self.support_rows[row] |= bit

    @staticmethod
    def _span(lo, hi):
        return math.floor(2*lo+EPS), math.ceil(2*hi-EPS)

    def clear_box(self, lo, hi):
        if any(a < -EPS or b > n+EPS for a, b, n in zip(lo, hi, self.size)):
            return False
        x0, x1 = self._span(lo[0], hi[0])
        y0, y1 = self._span(lo[1], hi[1])
        z0, z1 = self._span(lo[2], hi[2])
        mask = ((1 << (x1-x0))-1) << x0
        for y in range(y0, y1):
            for z in range(z0, z1):
                if self.rows[y*self.sz+z] & mask:
                    return False
        return (not (self.clearance_boxes and any(
                    all(min(box[d+3],hi[d])-max(box[d],lo[d])>EPS for d in range(3)) for box in self.clearance_boxes))
                and next(self.fine_collisions(lo, hi), None) is None)

    def fine_collisions(self, lo, hi):
        """Find exact fixture boxes intersecting the requested swept volume."""
        for _,box in self._fine_collisions(lo,hi):
            yield box

    def _fine_collisions(self,lo,hi):
        if not self.fine:
            return
        ranges = (range(max(0,math.floor(a+EPS)-int(i==1 and self.fine_overhang)), math.ceil(b-EPS))
                  for i,(a,b) in enumerate(zip(lo,hi)))
        for pos in product(*ranges):
            for box in self.fine.get(pos, ()):
                if all(min(box[d+3], hi[d])-max(box[d], lo[d]) > EPS for d in range(3)):
                    yield pos,box


    def clear_player_sweep(self, a, b):
        radius = self.clearance_radius
        return self.clear_box((min(a[0], b[0])-radius, min(a[1], b[1]), min(a[2], b[2])-radius),
                              (max(a[0], b[0])+radius, max(a[1], b[1])+PLAYER_HEIGHT, max(a[2], b[2])+radius))

    def sweep_clearance(self,a,b,limit):
        """Largest centered horizontal body radius up to the supplied cap."""
        lo = tuple(map(min,zip(a,b,strict=True)))
        hi = tuple(map(max,zip(a,b,strict=True)))
        radius,witness = limit,None
        for axis in (0,2):
            for distance,side in ((lo[axis],'low'),(self.size[axis]-hi[axis],'high')):
                if distance<radius:
                    radius,witness = distance,dict(kind='boundary',axis='xyz'[axis],side=side)
        probe_lo = (lo[0]-radius,lo[1],lo[2]-radius)
        probe_hi = (hi[0]+radius,hi[1]+PLAYER_HEIGHT,hi[2]+radius)

        def limit_by(box,kind,pos=None):
            nonlocal radius,witness
            gap = max(0,box[0]-hi[0],lo[0]-box[3],box[2]-hi[2],lo[2]-box[5])
            if gap<radius:
                radius,witness = gap,dict(kind=kind,box=list(box))
                if pos is not None:
                    witness['position'] = list(pos)

        (x0,x1),(y0,y1),(z0,z1) = [self._span(max(0,l),min(h,n))
                                    for l,h,n in zip(probe_lo,probe_hi,self.size,strict=True)]
        mask = ((1<<(x1-x0))-1)<<x0
        for y,z in product(range(y0,y1),range(z0,z1)):
            bits = self.rows[y*self.sz+z]&mask
            while bits:
                bit = bits&-bits
                x = bit.bit_length()-1
                limit_by((x/2,y/2,z/2,(x+1)/2,(y+1)/2,(z+1)/2),'half_cell',(x//2,y//2,z//2))
                bits ^= bit
        for pos,box in self._fine_collisions(probe_lo,probe_hi):
            limit_by(box,'fixture',pos)
        for box in self.clearance_boxes:
            if min(box[4],probe_hi[1])-max(box[1],probe_lo[1])>EPS:
                limit_by(box,'reserved_clearance')
        return radius,witness

    def move_clearance(self,a,b,limit):
        radius,blocker = limit,None
        for start,end in _move_sweeps(a,b):
            measured,witness = self.sweep_clearance(start,end,radius)
            if measured<radius:
                radius,blocker = measured,witness
        return 2*radius,blocker

    def supported(self, p):
        x, y, z = p
        if abs(2*y-round(2*y)) > EPS or not 0 < y <= self.size[1]:
            return False
        below = round(2*y)-1
        x0, x1 = self._span(x-RADIUS, x+RADIUS)
        z0, z1 = self._span(z-RADIUS, z+RADIUS)
        if x0 < 0 or x1 > self.sx or z0 < 0 or z1 > self.sz:
            return False
        mask = ((1 << (x1-x0))-1) << x0
        return any(self.support_rows[below*self.sz+zz] & mask for zz in range(z0, z1))

    def standing(self, p):
        return self.clear_player_sweep(p, p) and self.supported(p)

    def support_along(self, a, b):
        """Exact union of support intervals along a cardinal horizontal move.

        On a step, support may occur at either endpoint's floor height. There
        must be continuous floor contact in horizontal projection, so stepping
        cannot become a miniature flight across an unsupported gap.
        """
        axis = 0 if abs(a[0]-b[0]) > EPS else 2
        other = 2-axis
        lower, upper = sorted((a[axis], b[axis]))
        cross0, cross1 = self._span(a[other]-RADIUS, a[other]+RADIUS)
        along0 = max(0, math.floor(2*(lower-RADIUS)))
        along1 = min((self.sx if axis == 0 else self.sz), math.ceil(2*(upper+RADIUS)))
        intervals = []
        for foot in {a[1], b[1]}:
            yy = round(2*foot)-1
            if yy < 0 or yy >= self.sy:
                continue
            for along in range(along0, along1):
                for cross in range(cross0, cross1):
                    xx, zz = (along, cross) if axis == 0 else (cross, along)
                    if 0 <= zz < self.sz and 0 <= xx < self.sx and self.support_rows[yy*self.sz+zz] & (1 << xx):
                        intervals.append((along*.5-RADIUS, (along+1)*.5+RADIUS))
                        break
        end = lower
        for lo, hi in sorted(intervals):
            if hi <= end+EPS:
                continue
            # Only touching two expanded edges leaves zero support area there.
            if lo >= end-EPS:
                return False
            if hi > end:
                end = hi
            if end > upper+EPS:
                return True
        return False

    def move(self, a, b):
        if abs(a[0]-b[0]) > EPS and abs(a[2]-b[2]) > EPS:
            return False
        if max(abs(a[0]-b[0]), abs(a[2]-b[2])) > .5+EPS or abs(a[1]-b[1]) > .5+EPS:
            return False
        if not self.standing(b):
            return False
        if a == b:
            return True
        if abs(a[0]-b[0])+abs(a[2]-b[2]) < EPS:
            return False  # No levitation between stacked platforms.
        return all(self.clear_player_sweep(*sweep) for sweep in _move_sweeps(a,b)) and self.support_along(a,b)

    def connector(self, a, b):
        """Axis-aligned short connector for exact off-grid endpoint coordinates."""
        if a == b:
            return [a] if self.standing(a) else None
        if any(abs(a[i]-b[i]) > .5+EPS for i in (0, 1, 2)):
            return None
        if not self.standing(a) or not self.standing(b):
            return None
        for axis in (0, 2):
            for middle_y in {a[1], b[1]}:
                middle = list(a)
                middle[axis] = b[axis]
                middle[1] = middle_y
                middle = tuple(middle)
                if self.move(a, middle) and self.move(middle, b):
                    return [a, middle, b]
        return None


    def flat_path(self,a,b):
        """Verify continuous level walking along a straight or right-angle path."""
        if a[1]!=b[1] or not self.standing(a) or not self.standing(b):
            return None
        for corner in ((b[0],a[1],a[2]),(a[0],a[1],b[2])):
            legs = [(start,end) for start,end in ((a,corner),(corner,b)) if start!=end]
            if not all(self.clear_player_sweep(start,end) and self.support_along(start,end) for start,end in legs):
                continue
            path = [a]
            for start,end in legs:
                pieces = math.ceil(2*math.dist(start,end))
                path.extend(tuple(v+(n-v)*i/pieces for v,n in zip(start,end,strict=True))
                            for i in range(1,pieces))
                path.append(end)
            return path
        return None


def _position(value):
    p = tuple(float(v) for v in value)
    if len(p) != 3 or not all(math.isfinite(v) for v in p):
        raise ValueError('Player feet must be three finite x,y,z coordinates')
    return p


def _clearance_boxes(raw,size):
    boxes = set()
    for box in raw:
        if (not isinstance(box,(list,tuple)) or len(box)!=6
                or any(type(v) not in (int,float) or not math.isfinite(v) for v in box)
                or any(not 0<=lo<hi<=n for lo,hi,n in zip(box[:3],box[3:],size,strict=True))):
            raise ValueError('Reserved clearance requires finite nonempty boxes inside the model')
        boxes.add(tuple(box))
    return tuple(sorted(boxes))


def path_clearance_profiles(model,paths,*,width_cap=2,clearance_boxes=()):
    """Measure the same staged body sweeps used to certify known walking paths."""
    space = _Space(model)
    space.clearance_boxes = _clearance_boxes(clearance_boxes,model.size)
    limit = clearance_radius(width_cap)
    profiles = []
    for path in paths:
        widths,bottleneck = [],None
        for index,(a,b) in enumerate(zip(path,path[1:]),1):
            width,blocker = space.move_clearance(a,b,limit)
            widths.append(width)
            if bottleneck is None or width<bottleneck['width']:
                bottleneck = dict(segment=index,width=width,feet_from=list(a),feet_to=list(b),blocker=blocker)
        if bottleneck is None:
            raise ValueError('Clearance profile requires a route with at least one segment')
        profiles.append(dict(widths=widths,bottleneck=bottleneck,
                             minimum_width=bottleneck['width'],width_cap=width_cap,
                             conservative=bool(space.conservative)))
    return profiles


def check_routes(model, start, targets, *, conservative_obstacles=True, max_poses=None,
                 clearance_width=PLAYER_WIDTH,clearance_boxes=()):
    """Check exact declared walking routes; reuse only identical geometry/inputs."""
    from nbt_runtime.modeling_session import current,canonical,engine_revision
    if max_poses is not None and (type(max_poses) is not int or max_poses<1):raise ValueError('max_poses must be a positive integer')
    clearance_radius(clearance_width)
    start=_position(start)
    named=[(str(name),_position(p)) for name,p in (targets.items() if isinstance(targets,dict) else enumerate(targets))]
    revision=engine_revision();geometry=model.fingerprint();cache=current()
    reserved=_clearance_boxes(clearance_boxes,model.size)
    key=(revision,geometry,canonical([start,named,conservative_obstacles,max_poses,clearance_width,reserved]))
    hit=cache.get('routes',key)
    if hit is not None:return hit
    space_key=(revision,geometry,conservative_obstacles,clearance_width)
    space=cache.get('collision_space',space_key)
    if space is None:
        space=_Space(model,conservative_obstacles=conservative_obstacles,clearance_width=clearance_width)
        weight = len(space.rows)*2*(40+space.sx//8) + len(space.fine)*360
        cache.put('collision_space', space_key, space, weight=weight)
    if reserved:
        space=copy(space)
        space.clearance_boxes=reserved
    result=_check_routes(model,start,named,conservative_obstacles=conservative_obstacles,
                         max_poses=max_poses,space=space,geometry=geometry)
    if reserved:
        result['reserved_clearance_boxes']=[list(box) for box in reserved]
    cache.put('routes',key,result)
    return result


def reachable_floor_centers(model, start, *, space, max_poses):
    """Find centered XZ poses with the same swept-player graph as check_routes."""
    reached = set()
    report = _check_routes(model, start, [], conservative_obstacles=True, max_poses=max_poses,
                           space=space, geometry=model.fingerprint(), reached=reached)
    return reached, report


def _check_routes(model,start,targets,*,conservative_obstacles,max_poses,space,geometry,reached=None):
    """Return a JSON-serializable report; failed routes do not raise assertions.

    Half-block graph sampling is conservative and can miss narrow/off-grid
    manoeuvres. A successful report certifies only the listed static walking
    routes within the model bounds under exact shapes or verified enclosing
    obstacles with exact support only. Set conservative_obstacles=False for a
    strict exact-shape-only report; unknown shapes always prevent certification.
    Targets may be a list of positions or a name -> position dictionary.
    """
    if max_poses is not None and (type(max_poses) is not int or max_poses < 1):
        raise ValueError('max_poses must be a positive integer')
    start = _position(start)
    named = [(str(name), _position(p)) for name, p in targets]
    collision_mode = 'exact_shapes' if space.fine else 'exact_half_cells'
    if space.conservative:
        collision_mode = 'bounded_obstacles_exact_support'
    report = dict(passed=False, method='half_block_graph_swept_player_aabb',
                  size=list(model.size), geometry_sha256=geometry,
                  player_width=.6, player_height=1.8, horizontal_grid=.5,
                  maximum_step_up=.5, maximum_step_down=.5, jumps_allowed=False,
                  runtime_verified=False, registry_verified=False,
                  unknown_shapes=[dict(state=s, reason=r, count=n, positions=space.unknown_positions[(s, r)])
                                  for (s, r), n in sorted(space.unknown.items())],
                  conservative_obstacles=[dict(state=s, count=n) for s, n in sorted(space.conservative.items())],
                  obstacle_envelope_version=ENVELOPE_VERSION if space.conservative else None,
                  exact_clearance_details=[dict(state=s, count=n) for s, n in sorted(space.fine_states.items())],
                  exact_clearance_version=FIXTURE_CLEARANCE_VERSION if space.fine else None,
                  collision_mode=collision_mode,
                  geometry_supported=not space.unknown and not space.conservative,
                  exact_geometry_supported=not space.unknown and not space.conservative,
                  route_geometry_supported=not space.unknown,
                  support_from_proxies_allowed=False, start=list(start),
                  limitations=['Static collision only; fluids, damage, friction, entities and dynamic block updates are not simulated.',
                               'Supported dry fractional fixtures are exact for clearance and do not provide modeled walking support.',
                               'No jumps, long falls, swimming, climbing, crawling or special movement.',
                               'Half-block sampling and limited continuous flat paths may miss finer manoeuvres.',
                               'Unverified shapes are solid diagnostic proxies and prevent a passing report.',
                               'Verified bounded obstacles use solid supersets for clearance only, never for support; routes through real thin gaps may be missed.'])
    if space.clearance_radius != RADIUS:
        report['clearance_width'] = 2 * space.clearance_radius

    @lru_cache(maxsize=None)
    def standing(node):
        return space.standing(tuple(v*.5 for v in node))

    def anchors(p, forward):
        choices = []
        for i in (0, 2):
            choices.append(sorted({math.floor(p[i]*2+EPS), math.ceil(p[i]*2-EPS)}))
        out = {}
        for x in choices[0]:
            for z in choices[1]:
                for y in (round(p[1]*2), round(p[1]*2)-1, round(p[1]*2)+1):
                    node = (x, y, z)
                    if not standing(node):
                        continue
                    position = tuple(v*.5 for v in node)
                    path = space.connector(p, position) if forward else space.connector(position, p)
                    if path:
                        out[node] = path
        return out

    start_ok = space.standing(start)
    report['start_standing'] = start_ok
    starts = anchors(start, True) if start_ok else {}
    target_standing = [space.standing(p) for _,p in named]
    target_anchors = [anchors(p,False) if stable else {}
                      for (_,p),stable in zip(named,target_standing,strict=True)]
    parent = {node: None for node in starts}
    source = {node: node for node in starts}
    queue = deque(starts)
    found = {}
    search_limit_reached = False
    desired = {}
    for i, candidates in enumerate(target_anchors):
        for node in candidates:
            desired.setdefault(node, []).append(i)
    while queue and not search_limit_reached:
        node = queue.popleft()
        for i in desired.get(node, ()):
            found.setdefault(i, node)
        if reached is None and len(found) == len(named):
            break
        x, y, z = node
        a = (x*.5, y*.5, z*.5)
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for dy in (0, 1, -1):
                next_node = (x+dx, y+dy, z+dz)
                if next_node in parent or not standing(next_node):
                    continue
                b = tuple(v*.5 for v in next_node)
                if space.move(a, b):
                    if max_poses is not None and len(parent) >= max_poses:
                        search_limit_reached = True
                        break
                    parent[next_node] = node
                    source[next_node] = source[node]
                    queue.append(next_node)
            if search_limit_reached:
                break
    if reached is not None:
        reached.update((x*.5, y*.5, z*.5) for x, y, z in parent if x % 2 and z % 2)
    def grid_path(node):
        root = source[node]
        chain = []
        while node is not None:
            chain.append(tuple(v*.5 for v in node))
            node = parent[node]
        return starts[root][:-1]+list(reversed(chain))

    def flat_fallback(p):
        path = space.flat_path(start,p)
        if path is not None:
            return path,'continuous_flat'
        nearest = nsmallest(FLAT_BRIDGE_POSES,(node for node in parent if node[1]*.5==p[1]),
                           key=lambda node:(abs(node[0]*.5-p[0])+abs(node[2]*.5-p[2]),node))
        for node in nearest:
            path = space.flat_path(tuple(v*.5 for v in node),p)
            if path is not None:
                return grid_path(node)+path[1:],'grid_then_continuous_flat'
        return None,None

    target_reports = []
    for i, (name, p) in enumerate(named):
        item = dict(name=name,feet=list(p),standing=target_standing[i],reachable=False)
        path = None
        if i in found:
            path = grid_path(found[i])+target_anchors[i][found[i]][1:]
        elif start_ok and item['standing'] and not search_limit_reached:
            path,method = flat_fallback(p)
            if path is not None:
                item['path_method'] = method
        if path is not None:
            item['reachable'] = True
            # Connector choices can repeat the same pose; remove those duplicates.
            item['path'] = [list(v) for j, v in enumerate(path) if not j or v != path[j-1]]
        else:
            item['reason'] = ('invalid_or_obstructed_feet_pose' if not item['standing'] else
                              'no_safe_half_grid_connector' if not target_anchors[i] else
                              'search_limit_reached' if search_limit_reached else
                              'unreachable_with_walking_and_half_block_steps')
        target_reports.append(item)
    reached = all(item['reachable'] for item in target_reports)
    report.update(targets=target_reports,reachable_poses=len(parent),search_limit_reached=search_limit_reached,
                  passed=bool(start_ok and (starts or target_reports) and reached and not space.unknown))
    if not start_ok:
        report['failure'] = 'Start has collision, no support, or extends outside model bounds.'
    elif space.unknown:
        report['failure'] = 'Unsupported collision shapes prevent certification; inspect unknown_shapes.'
    elif not starts and (not reached or not target_reports):
        report['failure'] = 'Start cannot safely connect to the grid or reach every target by level walking.'
    return report
