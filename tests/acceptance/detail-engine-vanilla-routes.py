"""Replay saved routes against exact Minecraft Java 1.20.1 collision boxes."""
import argparse
from collections import Counter, defaultdict
from functools import lru_cache
import hashlib
from itertools import combinations, product
import json
import math
from pathlib import Path
import runpy
import tempfile

oracle = runpy.run_path(str(Path(__file__).with_name('detail-engine-vanilla-stairs.py')))
ROOT, WorkingModel = oracle['ROOT'], oracle['WorkingModel']
PROBE = ROOT/'tests/support/VanillaCollisionProbe.java'

from nbt_assembly import Volume
from nbt_collision import (EPS, PLAYER_HEIGHT, PLAYER_WIDTH, TALL_OBSTACLES, bounded_obstacle,
                           check_routes, collision_cells, fixture_clearance_boxes)


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def read_model(workspace):
    record = read(workspace/'trial.json')
    return WorkingModel.open(workspace, workspace/record['source'], source_sha256=record['source_sha256']), record


def probe(model, staging):
    request = ''.join(f'{x}\t{y}\t{z}\t{state}\n' for (x, y, z), state in sorted(model.blocks.items()))
    answer = oracle['run_java_probe'](request, staging, PROBE)
    actual = {}
    for line in answer.splitlines():
        if '\t' not in line:
            continue
        x, y, z, *fields = line.split('\t')
        pos = int(x), int(y), int(z)
        assert pos not in actual and len(fields) % 6 == 0, line
        bounds = [float(value) for value in fields]
        boxes = tuple(sorted(tuple(bounds[i:i+6]) for i in range(0, len(bounds), 6)))
        assert all(all(math.isfinite(v) and -1 <= v <= 2 for v in box) and
                   all(box[i] < box[i+3] for i in range(3)) for box in boxes), (pos, boxes)
        actual[pos] = boxes
    assert actual.keys() == model.blocks.keys(), (len(actual), len(model.blocks))
    return actual


def overlap_volume(first, second):
    return math.prod(max(0., min(first[i+3], second[i+3])-max(first[i], second[i])) for i in range(3))


def covered_by(targets, cover):
    return all(abs(overlap_volume(target, target) -
                   sum(overlap_volume(target, part) for part in cover)) < EPS for target in targets)


@lru_cache(maxsize=4096)
def shape_relation(state, vanilla):
    assert all(overlap_volume(a, b) == 0 for a, b in combinations(vanilla, 2))
    if fine := fixture_clearance_boxes(state):
        if not covered_by(vanilla, fine):
            return 'outside_engine'
        return 'fractional_exact' if covered_by(fine, vanilla) else 'overstated_exact'
    cells, reason = collision_cells(state)
    if reason:
        if reason != 'unsupported_collision_shape' or not bounded_obstacle(state):
            return 'unverified'
        name = state.split('[', 1)[0].removeprefix('minecraft:')
        height = 1.5 if name in TALL_OBSTACLES else 1.
        envelope = ((0., 0., 0., 1., height, 1.),)
        return 'bounded' if covered_by(vanilla, envelope) else 'outside_engine'
    precise = tuple(tuple((c+d)/2 for d in (0, 1) for c in cell) for cell in cells)
    if not covered_by(vanilla, precise):
        return 'outside_engine'
    return 'exact' if covered_by(precise, vanilla) else 'overstated_exact'


def shape_summary(model, boxes):
    counts, names = Counter(), defaultdict(Counter)
    for pos, state in model.blocks.items():
        status = shape_relation(state, boxes[pos])
        counts[status] += 1
        if status != 'exact':
            names[status][state] += 1
    return dict(counts=dict(counts), non_exact_states={status:dict(rows) for status, rows in names.items()})


def player_bounds(a, b, width):
    r = width / 2
    return (min(a[0], b[0])-r, min(a[1], b[1]), min(a[2], b[2])-r,
            max(a[0], b[0])+r, max(a[1], b[1])+PLAYER_HEIGHT, max(a[2], b[2])+r)


def overlaps(first, second):
    return all(min(first[i+3], second[i+3])-max(first[i], second[i]) > EPS for i in range(3))


class NativeBoxes:
    def __init__(self, boxes):
        self.at = {
            pos: tuple(tuple(value + pos[i % 3] for i, value in enumerate(box)) for box in local)
            for pos, local in boxes.items() if local
        }

    def nearby(self, bounds):
        # The probe enforces local coordinates in [-1, 2]. Include neighbours
        # whose shapes can extend outside their authoring block.
        for pos in product(*(range(math.floor(bounds[i])-1, math.floor(bounds[i+3])+2) for i in range(3))):
            for box in self.at.get(pos, ()):
                yield pos, box

    def blockers(self, bounds):
        return sorted({p for p, box in self.nearby(bounds) if overlaps(bounds, box)})

    def supports(self, a, b):
        axis = 0 if abs(a[0]-b[0]) > EPS else 2
        cross = 2-axis
        r = PLAYER_WIDTH/2
        lo, hi = sorted((a[axis], b[axis]))
        bounds = player_bounds(a, b, PLAYER_WIDTH)
        intervals = []
        for _, box in self.nearby(bounds):
            if (any(abs(box[4]-y) < EPS for y in (a[1], b[1])) and
                    min(box[cross+3], bounds[cross+3])-max(box[cross], bounds[cross]) > EPS):
                intervals.append((box[axis]-r, box[axis+3]+r))
        covered = lo
        for left, right in sorted(intervals):
            if right <= covered+EPS:
                continue
            if left >= covered-EPS:
                return False
            covered = max(covered, right)
            if covered > hi+EPS:
                return True
        return False

    def replay(self, path, width):
        assert path
        for i, p in enumerate(path):
            blockers = self.blockers(player_bounds(p, p, width))
            if blockers:
                return dict(reason='occupied_pose', vertex=i, feet=p, blockers=blockers)
            if not self.supports(p, p):
                return dict(reason='missing_floor_support', vertex=i, feet=p)
            if i == 0:
                continue
            a, b = path[i-1], p
            dx, dy, dz = (abs(a[c]-b[c]) for c in range(3))
            assert min(dx, dz) <= EPS and EPS < max(dx, dz) <= .5+EPS and dy <= .5+EPS, (a, b)
            high = max(a[1], b[1])
            up, over = (a[0], high, a[2]), (b[0], high, b[2])
            blockers = sorted({pos for begin, end in ((a, up), (up, over), (over, b))
                               for pos in self.blockers(player_bounds(begin, end, width))})
            if blockers:
                return dict(reason='blocked_sweep', edge=i-1, start=a, end=b, blockers=blockers)
            if not self.supports(a, b):
                return dict(reason='gap_under_sweep', edge=i-1, start=a, end=b)
        return None


def saved_paths(work, record, reading_receipt=None):
    if reading_receipt:
        routes = reading_receipt['after']
        assert routes['geometry_sha256'] == work.model.fingerprint() and routes['passed']
        assert routes['start'] == work.context['start']
        return [(row['name'], PLAYER_WIDTH, row['path']) for row in routes['targets']]
    widths = defaultdict(dict)
    widths[PLAYER_WIDTH].update({f'building/{name}': feet for name, feet in work.context['targets'].items()})
    for stop in record['operating_stops']['stops']:
        widths[stop.get('clearance_width', PLAYER_WIDTH)][stop['id']] = stop['feet']
    rows = []
    for width, targets in widths.items():
        routes = check_routes(work.model, work.context['start'], targets, clearance_width=width)
        assert routes['passed'], routes
        rows.extend((row['name'], width, row['path']) for row in routes['targets'])
    return rows


def counterexamples(work, paths, staging, native):
    name, width, path = next(row for row in paths if row[0] == 'counter/counter/visitor')
    x, y, z = next(p for p in path[2:-2] if p[0] % 1 == p[2] % 1 == .5 and p[1] == int(p[1]) and
                   work.model.get((int(p[0]), int(p[1]), int(p[2]))) == 'minecraft:air' and
                   native.get((int(p[0]), int(p[1])-1, int(p[2]))) == ((0., 0., 0., 1., 1., 1.),))
    p = int(x), int(y), int(z)
    floor = p[0], p[1]-1, p[2]
    findings = {}
    for kind, site, value in (('obstacle', p, 'stone_bricks'), ('floor_gap', floor, 'air')):
        sample = Volume(work.model.size)
        sample.blocks = dict(work.model.blocks)
        sample.put(site, value)
        failure = NativeBoxes(probe(sample, staging)).replay(path, width)
        assert failure, (kind, name)
        if kind == 'obstacle':
            assert site in failure['blockers'], failure
        else:
            assert failure['reason'] in ('missing_floor_support', 'gap_under_sweep'), failure
        findings[kind] = dict(target=name, changed_position=site, failure=failure)
    return findings



def fixture_checks(staging):
    palette = ([f'chain[axis={axis},waterlogged={wet}]' for axis, wet in product('xyz', ('false', 'true'))] +
               [f'{lamp}[hanging={hanging},waterlogged={wet}]'
                for lamp, hanging, wet in product(('lantern', 'soul_lantern'), ('false', 'true'), ('false', 'true'))])
    model = Volume((4, 6, len(palette)))
    model.box((0, 0, 0), (3, 0, len(palette)-1), 'stone')
    for x in (0, 3):
        model.box((x, 1, 0), (x, 5, len(palette)-1), 'stone')
    for x in (1, 2):
        model.put((x, 2, 3), 'lantern[hanging=true]')
        model.put((x, 3, 3), 'chain[axis=y]')
        model.put((x, 4, 3), 'stone')
    states = {(1, 5, z): state for z, state in enumerate(palette)}
    for pos, state in states.items():
        model.put(pos, state)
    local = probe(model, staging)
    for pos, state in states.items():
        dry = state.replace('waterlogged=true', 'waterlogged=false')
        assert local[pos] == tuple(sorted(fixture_clearance_boxes(dry))), state
    for pos in states:
        model.put(pos, 'air')
        del local[pos]
    # Each lamp is 6/16 blocks across. Side-by-side at adjacent centres
    # leave exactly 10/16 between them, just enough for the .6 body.
    narrow = check_routes(model, (2, 1, 1.5), {'beyond_lamps': (2, 1, 5.5)}, conservative_obstacles=False)
    wide = check_routes(model, (2, 1, 1.5), {'beyond_lamps': (2, 1, 5.5)}, clearance_width=1.2)
    assert narrow['passed'] and not wide['passed'] and wide['targets'][0]['standing']
    path = narrow['targets'][0]['path']
    native = NativeBoxes(local)
    assert native.replay(path, PLAYER_WIDTH) is None
    failure = native.replay(path, 1.2)
    assert failure and failure['reason'] in ('blocked_sweep', 'occupied_pose')
    return dict(verified_states=palette, gap_blocks=10/16,
                narrow_witness=path, wide_failure=failure)


def run(args):
    bundle = args.server_jar.resolve()
    assert hashlib.sha1(bundle.read_bytes()).hexdigest() == oracle['BUNDLE_SHA1']
    output = args.output.resolve()
    output.mkdir(parents=True)
    reports = {}
    with tempfile.TemporaryDirectory(prefix='vanilla-collision-', dir=output) as temporary:
        staging = Path(temporary)
        oracle['unpack_server'](bundle, staging)
        fixtures = fixture_checks(staging)
        for key, folder in (('archive', args.archive.resolve()), ('reading', args.reading.resolve())):
            work, record = read_model(folder)
            reading = read(folder/'route-audit.json') if key == 'reading' else None
            paths = saved_paths(work, record, reading)
            assert len(paths) == (11 if key == 'archive' else 14), (key, len(paths))
            boxes = probe(work.model, staging)
            native = NativeBoxes(boxes)
            shapes = shape_summary(work.model, boxes)
            replay = []
            for name, width, path in paths:
                assert path[0] == work.context['start']
                failure = native.replay(path, width)
                replay.append(dict(target=name, requested_width=width, segments=len(path)-1, failure=failure, path=path))
            reports[key] = dict(source_sha256=work.source_sha256, shape_comparison=shapes, routes=replay)
            if key == 'archive':
                reports[key]['controlled_failures'] = counterexamples(work, paths, staging, boxes)
            assert hashlib.sha256(work.source.read_bytes()).hexdigest() == work.source_sha256
    report = dict(minecraft='Java Edition 1.20.1', server_bundle_sha1=oracle['BUNDLE_SHA1'],
                  primitive='BlockState.getCollisionShape/BlockGetter/VoxelShape.toAabbs',
                  replay='continuous_cardinal_swept_player_aabb_and_exact_floor_support',
                  world_loaded=False, entities_simulated=False, models=reports, fixture_checks=fixtures)
    file = output/'report.json'
    with file.open('x', encoding='utf8') as stream:
        stream.write(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    print(file)
    for result in reports.values():
        assert all(row['failure'] is None for row in result['routes']), result['routes']
        assert set(result['shape_comparison']['counts']) <= {'exact', 'fractional_exact', 'bounded'}, result['shape_comparison']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-jar', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--reading', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args())
