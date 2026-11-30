
"""Measure authoring page and trial costs on a synthetic multi-level SNBT source."""
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tests/support'))
from authoring_fixture import Inn, box
from nbt_agent import authoring_tasks
from nbt_assembly import Volume
from nbt_project.batches import sha
from nbt_refine import save_master


def median_ms(samples):
    return round(median(samples) * 1000, 1)


def main():
    fixture = Inn()
    fixture.setUp()
    try:
        volume = Volume((144, 24, 144))
        for y in (0, 4, 8, 12):
            volume.box((0, y, 0), (143, y, 143), 'stone_bricks')
        walls = {(32, 5, 32)}
        volume.put(next(iter(walls)), 'oak_planks')
        save_master(fixture.source, volume, walls)
        fixture.parent_hash = sha(fixture.source)
        fixture.baseline()
        root = fixture.claim('root')
        fixture.issue(root, dict(id='north', write_boxes=[box((20, 5, 20), (70, 8, 70))]))
        region = fixture.claim('north')
        first = box((30, 4, 30), (35, 7, 35))
        second = box((50, 4, 50), (53, 7, 53))
        fixture.issue(region, dict(id='components', write_boxes=[box((31, 5, 31), (34, 6, 34))],
                                   read_boxes=[first, second], required_pages=[0], components=[
                                       dict(id='table', position=[31, 5, 31], intent='Place a table')]))
        lease = fixture.call('claim', package_id='components', package_revision=1, owner='benchmark', ttl_seconds=300)
        worker = dict(package_id='components', package_revision=1, lease_token=lease['lease_token'], fence=lease['lease']['fence'])

        def cold(method, **params):
            start = perf_counter()
            process = subprocess.run(
                [sys.executable, '-B', str(ROOT / '.agents/skills/minecraft-nbt-modeler/scripts/nbt_machine.py'),
                 '--workspace', str(fixture.workspace), '--request', '-'],
                input=json.dumps(fixture.request(method, **params)), capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONUTF8='1'),
            )
            elapsed = perf_counter() - start
            if not process.stdout:
                raise RuntimeError(process.stderr)
            result = json.loads(process.stdout)
            if not result['ok']:
                raise RuntimeError(result['error'])
            return result['data'], elapsed

        startup = []
        for _ in range(3):
            start = perf_counter()
            subprocess.run([sys.executable, '-B', '-c', 'pass'], check=True)
            startup.append(perf_counter() - start)

        phase_times = {'open_baseline': [], 'encode_context': []}

        def clock(name):
            original = getattr(authoring_tasks, name)

            def timed(*args, **kwargs):
                start = perf_counter()
                result = original(*args, **kwargs)
                phase_times[name].append(perf_counter() - start)
                return result

            return timed

        with patch.object(authoring_tasks, 'open_baseline', clock('open_baseline')), \
                patch.object(authoring_tasks, 'encode_context', clock('encode_context')):
            for _ in range(3):
                fixture.call('context', **worker)
        cold_one = [cold('context', **worker) for _ in range(3)]
        cold_two = [cold('context', page=1, **worker) for _ in range(3)]
        batched, batch_duration = cold('context', pages=[0, 1], **worker)
        assert batched['contexts'] == [cold_one[0][0], cold_two[0][0]]
        engine = ROOT / '.agents/skills/minecraft-nbt-modeler/scripts/nbt_engine_session.py'
        times = []
        start = perf_counter()
        with subprocess.Popen([sys.executable, '-B', str(engine), '--workspace', str(fixture.workspace)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding='utf-8', env=dict(os.environ, PYTHONUTF8='1')) as session:
            try:
                for index, page_id in enumerate([0, 1, 0, 1]):
                    params = fixture.request('context', page=page_id, **worker)
                    request = dict(id=f'page-{index}', method='authoring_context', params=params)
                    session.stdin.write(json.dumps(request) + '\n')
                    session.stdin.flush()
                    response = json.loads(session.stdout.readline())
                    elapsed = perf_counter() - start
                    assert response['ok'], response
                    assert response['result']['data'] == batched['contexts'][page_id]
                    times.append(elapsed)
                    start = perf_counter()
            finally:
                session.stdin.close()
        page = cold_one[0][0]
        trial = dict(read_sha256=page['read_sha256'], page_receipts=[page['page_receipt']],
                     edit_groups=[dict(write_box=0, operations=[
                         dict(kind='box', lo=[0, 0, 0], hi=[0, 0, 0], state='oak_planks')])], **worker)
        tried = [cold('try_edit', **trial) for _ in range(3)]
        assert page['selection']['runs'][-1][-1] == 1
        assert all(result['ready_to_submit'] for result, _ in tried)
        print(json.dumps(dict(
            solid_blocks=len(volume.blocks), source_bytes=fixture.source.stat().st_size,
            python_start_ms=median_ms(startup),
            cold_small_page_ms=median_ms([ms for _, ms in cold_one]),
            cold_second_page_ms=median_ms([ms for _, ms in cold_two]),
            cold_trial_ms=median_ms([ms for _, ms in tried]),
            cold_two_page_batch_ms=median_ms([batch_duration]),
            session_first_page_ms=median_ms(times[:1]), session_followup_page_ms=median_ms(times[1:]),
            warm_open_baseline_ms=median_ms(phase_times['open_baseline']),
            warm_encode_page_ms=median_ms(phase_times['encode_context']),
            page_origin=page['origin'], page_bytes=page['payload_bytes'],
        ), ensure_ascii=False))
    finally:
        fixture.doCleanups()


if __name__ == '__main__':
    main()
