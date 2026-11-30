
"""Window and corner-eave construction domains and a complete reading pavilion."""
from itertools import product

from nbt_assembly import Volume
from nbt_composition.working_model import WorkingModel

NAME = '栖雨阅览馆'
SIZE = (34, 19, 29)
WINDOW_BOX = [[7, 3, 3], [12, 8, 4]]
EAVE_BOX = [[2, 9, 3], [29, 10, 14]]
READ_BOX = [[2, 2, 3], [30, 11, 15]]
START = [16.5, 2, 2.5]
TARGETS = dict(entry=[16.5, 2, 8.5], desk=[21.5, 2, 13.5], reading=[9.5, 2, 17.5])
IMAGE_SIZE = (384, 288)
DETAIL_VIEWS = [
    dict(id='front', role='正立面', eye=[16, 7.5, -30], target=[16, 7.5, 5],
         projection='orthographic', ortho_height=22, up=[0, 1, 0]),
    dict(id='side', role='檐口转角', eye=[-28, 7.5, 10], target=[4, 7.5, 10],
         projection='orthographic', ortho_height=22, up=[0, 1, 0]),
]
FULL_VIEWS = [
    dict(id='overview', role='整栋外观', eye=[-19, 23, -26], target=[17, 6, 13], fov=40),
    dict(id='entry', role='入口玩家视角', eye=[16.5, 3.62, 2.5], target=[16.5, 4.8, 11], fov=79),
    dict(id='interior', role='服务台和室内顶构', eye=[15.5, 3.62, 10.5], target=[23, 5.2, 17.5], fov=84),
    dict(id='corner', role='窗套和外檐转角', eye=[.5, 4, -.5], target=[7.5, 7, 5], fov=86),
]
REGIONS = {
    'front': [dict(id='window', crop=[223, 125, 322, 210], bounds=WINDOW_BOX),
              dict(id='eave', crop=[1, 96, 377, 133], bounds=EAVE_BOX)],
    'side': [dict(id='corner', crop=[99, 94, 294, 134], bounds=EAVE_BOX)],
}


def block(x, y, z, value):
    return [[x, y, z], value]


def spec(case):
    lower = [block(x, 3, 4, 'stone_brick_slab[type=bottom]') for x in range(7, 13)]
    upper = [block(x, 3, 4, 'stone_brick_slab[type=top]') for x in range(7, 13)]
    frame = [block(x, y, 4, 'stripped_spruce_log[axis=y]' if y < 8 else 'stripped_spruce_log[axis=x]')
             for x in range(7, 13) for y in range(4, 9) if x in (7, 12) or y == 8]
    trim = [block(x, y, 3, 'smooth_sandstone') for x in (7, 12) for y in (4, 7, 8)]
    front = [block(x, 10, 4, 'dark_oak_slab[type=bottom]') for x in range(3, 30)]
    front_relief = front + [block(x, 9, 4, 'dark_prismarine_stairs[facing=south,half=top]')
                            for x in range(4, 30, 3)]
    side = [block(3, 10, z, 'dark_oak_slab[type=bottom]') for z in range(5, 15)]
    side_relief = side + [block(3, 9, z, 'dark_prismarine_stairs[facing=east,half=top]')
                          for z in range(6, 15, 3)]
    separated = [block(2, 10, z, 'dark_oak_slab[type=bottom]') for z in range(5, 15)]

    def options(key, bounds, items, remove=()):
        return dict(id=key, box=bounds, variants=[dict(id=name, blocks=blocks) for name, blocks in items],
                    replace=[row[0] for row in remove])

    nodes = [
        options('sill', [[7, 3, 4], [12, 3, 4]], [('lower', lower), ('upper', upper)],
                upper if case == 'repair' else ()),
        options('frame', [[7, 4, 3], [12, 8, 4]], [('plain', frame), ('rebated', frame + trim)]),
        options('front', [[3, 9, 4], [29, 10, 4]], [('plain', front), ('bracketed', front_relief)]),
        options('return', [[2, 9, 5], [3, 10, 14]],
                [('plain', side), ('bracketed', side_relief), ('separated', separated)],
                separated if case == 'repair' else ()),
    ]
    hosts = dict(sill_wall=[[7, 3, 5], [12, 3, 5]], front_wall=[[4, 4, 5], [29, 10, 5]],
                 west_wall=[[4, 9, 5], [4, 10, 14]])
    contacts = [dict(part='sill', target='sill_wall', face='south', min_faces=12),
                dict(part='frame', target='front_wall', face='south'),
                dict(part='front', target='front_wall', face='south'),
                dict(part='return', target='west_wall', face='east'),
                dict(part='return', target='front', face='north')]
    return dict(nodes=nodes, hosts=hosts, contacts=contacts, mode=case), upper + separated


def base(full):
    volume = Volume(SIZE)
    walls = set()

    def mark(lo, hi, material, wall=False):
        volume.box(lo, hi, material)
        if wall:
            walls.update(product(*(range(a, b + 1) for a, b in zip(lo, hi))))

    mark((4, 1, 0), (29, 1, 24), 'polished_andesite')
    mark((4, 2, 5), (29, 10, 5), 'stone_bricks', True)
    mark((4, 2, 6), (4, 10, 23), 'stone_bricks', True)
    if full:
        mark((29, 2, 6), (29, 10, 23), 'stone_bricks', True)
        mark((5, 2, 23), (28, 10, 23), 'stone_bricks', True)
        mark((5, 1, 6), (28, 1, 22), 'spruce_planks')
        for x in (6, 14, 20, 27):
            mark((x, 2, 5), (x, 10, 5), 'stripped_spruce_log[axis=y]', True)
        for x in (7, 22):
            for y in range(4, 8):
                for i in range(x + 1, x + 5):
                    volume.put((i, y, 5), 'glass')
                    walls.add((i, y, 5))
        for x in (4, 29):
            for z in (11, 17):
                mark((x, 4, z), (x, 7, z + 2), 'glass', True)
        for z in (6, 12, 22):
            mark((5, 10, z), (28, 10, z), 'stripped_dark_oak_log[axis=x]')
        for x in range(3, 31):
            rise = min(x - 3, 30 - x) // 2
            mark((x, 11 + rise, 4), (x, 11 + rise, 24), 'dark_prismarine')
            if rise:
                mark((x, 10 + rise, 5), (x, 10 + rise, 23), 'spruce_planks')
                mark((x, 11, 5), (x, 10 + rise, 5), 'spruce_planks', True)
                mark((x, 11, 23), (x, 10 + rise, 23), 'spruce_planks', True)
        for x in range(6, 28):
            if x % 2 == 0:
                volume.put((x, 1, 7), 'chiseled_stone_bricks')
        mark((22, 2, 13), (25, 2, 13), 'stripped_spruce_log[axis=x]')
        mark((22, 3, 13), (25, 3, 13), 'dark_oak_slab[type=bottom]')
        mark((6, 2, 21), (12, 4, 21), 'bookshelf')
        mark((6, 5, 21), (12, 5, 21), 'spruce_slab[type=bottom]')
        for z in (12, 17):
            mark((11, 2, z), (13, 2, z), 'dark_oak_planks')
            mark((11, 3, z), (13, 3, z), 'spruce_slab[type=bottom]')
            mark((11, 2, z + 2), (13, 2, z + 2), 'spruce_stairs[facing=north]')
    for x in range(7, 13):
        volume.put((x, 3, 5), 'stone_brick_slab[type=bottom]')
    for x in range(8, 12):
        for y in range(4, 8):
            volume.put((x, y, 5), 'glass')
            walls.add((x, y, 5))
    for x in range(15, 19):
        for y in range(2, 6):
            volume.put((x, y, 5), 'air')
            walls.discard((x, y, 5))
    return volume, walls


def context():
    return dict(mode='standalone', openings=[], openings_policy='optional', require_enclosure=False,
                require_routes=True, start=START, targets=TARGETS)


def create_base(workspace, full, case):
    volume, walls = base(full)
    request, flawed = spec(case)
    if case == 'repair':
        for pos, material in flawed:
            volume.put(tuple(pos), material)
    working = WorkingModel(workspace, SIZE, context())
    working.model, working.walls = volume, walls
    working.open_declared()
    return working.save_draft(name_zh=NAME if full else '窗跨檐角试件'), request
