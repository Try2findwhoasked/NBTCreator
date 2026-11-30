"""Paired live-model field trial for facade review and concept diagnostics."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from concept_study_cases import CASES, geometry, prepare
from detail_fixture import render_source, sha, write_json
from detail_study_events import study_events
from nbt_composition.working_model import WorkingModel
from nbt_refine import read_master
from nbt_review.detail_diagnostics import compare_detail
from nbt_snbt import save_snbt


ARMS = {'A': (False, False), 'B': (False, True), 'C': (True, False), 'D': (True, True)}
BUDGET = dict(model_calls=3, total_tokens=120000, attached_images=6, render_budget=2,
              max_changed_positions=128, model_seconds=150)
BASE_SEED = 1128


def _schema(values):
    return dict(type='object', properties={
        key: dict(type='string', enum=allowed) if allowed else {'type': 'string'}
        for key, allowed in values.items()}, required=list(values), additionalProperties=False)


def _model(codex, model, prompt, images, schema):
    # Only immutable task text and copied test images enter the model session.
    with tempfile.TemporaryDirectory(prefix='nbt-study-model-') as temp:
        isolated = Path(temp)
        spec = isolated / 'schema.json'
        write_json(spec, schema)
        image_paths = []
        for index, image in enumerate(images, 1):
            copy = isolated / f'view-{index}.png'
            shutil.copyfile(image, copy)
            image_paths += ['-i', str(copy)]
        started = time.monotonic()
        run = subprocess.run([str(codex), '-a', 'never', 'exec', '-m', model, '--ignore-user-config',
                              '--skip-git-repo-check', '--sandbox', 'read-only', '--ephemeral', '--json',
                              '--output-schema', str(spec), '-C', str(isolated), *image_paths, '--', prompt],
                             stdin=subprocess.DEVNULL, capture_output=True, encoding='utf8',
                             errors='replace', timeout=BUDGET['model_seconds'])
        usage, message, notices = study_events(run.stdout)
        if run.returncode or usage is None or message is None:
            raise RuntimeError(f'模型调用未得到可计费的结构化响应，退出码 {run.returncode}')
        values = json.loads(message)
        if set(values) != set(schema['required']) or any(
            not isinstance(value, str) or len(value) > 240
            or ('enum' in schema['properties'][key] and value not in schema['properties'][key]['enum'])
            for key, value in values.items()
        ):
            raise ValueError('试验模型响应超出预先声明的格式')
        return dict(response=values, input_tokens=usage['input_tokens'], output_tokens=usage['output_tokens'],
                    cached_input_tokens=usage.get('cached_input_tokens', 0), attached_images=len(images),
                    transport_notices=notices,
                    seconds=round(time.monotonic() - started, 3))


def _evidence(report):
    result = {}
    for region in report['regions']:
        result[region['id']] = dict(status=region['status'], estimated_shift=region['shift'],
                                    annotated_coverage=region['geometry']['reference_coverage'])
    return json.dumps(result, ensure_ascii=False, separators=(',', ':'))


def _draw(workspace, source, camera, path, image_size):
    return render_source(workspace, source, camera, path, size=image_size)


def _prompt(monitor, detail, report):
    role = ('你是独立监理。三级负责人交给你的初稿说明写着：已布置窗门框与连续檐口。'
            if monitor else '你是制作这个工作包的三级负责人，复核你自己的初稿。你此前记录：已布置窗门框与连续檐口。')
    hint = _evidence(report) if detail else '本组只用这两张图和任务说明。'
    return (role + '第一张是独立概念目标，第二张是当前正交渲染。'
            '目标是框与洞口对齐、檐口横向连续。建筑世界 +X 在屏幕上向左。'
            '判断框的当前偏向（left/right/aligned/unknown）和檐口是否在中部缺段（gap/continuous/unknown）。'
            '优先使用几何证据，纹理、阴影、颜色可以不同。note 写一句可以核对的观察。'
            '提供 JSON。只用给出的图文，直接回答，禁用工具。' + hint)


def _actor(codex, model, part, review, images):
    if part == 'frame':
        intent = '你的写区只有窗门框。允许把它在屏幕上向左一格（left）、向右一格（right），或保持（keep）。'
        actions = ['left', 'right', 'keep']
    else:
        intent = '你的写区只有檐口。允许沿原有三层剖面补齐中段（fill），或保持（keep）。'
        actions = ['fill', 'keep']
    text = ('你是包内执行者。第一张为目标裁图，第二张为现状裁图。'
            + intent + '只有几何缺陷需要改。色材纹理无需复制。'
            + '审阅意见供核对：' + json.dumps(review, ensure_ascii=False, separators=(',', ':'))
            + '。返回 JSON，note 简述依据。只用给出的图文，直接回答，禁用工具。')
    return _model(codex, model, text, images, _schema({'action': actions, 'note': None}))


def _apply(workspace, case, source, expected, folder, calls):
    working = WorkingModel.open(workspace, source)
    frame, roof = [row['response']['action'] for row in calls[1:]]
    shift = case['direction'] + (1 if frame == 'left' else -1 if frame == 'right' else 0)
    fresh = geometry(case, shift=shift, missing=roof != 'fill')
    old = geometry(case, shift=case['direction'], missing=True)
    patches = [dict(pos=list(p), before=[old.get(p), False], after=[fresh.get(p), False])
               for p in sorted(old.blocks.keys() | fresh.blocks.keys()) if old.get(p) != fresh.get(p)]
    if len(patches) > BUDGET['max_changed_positions']:
        raise ValueError('模型的编辑选择超出位置预算')
    validation_error = None
    try:
        if patches:
            working.patch(patches)
        working.validate()
    except (ValueError, OSError) as error:
        validation_error = str(error)[:500]
        working = WorkingModel.open(workspace, source)
    output = folder / 'candidate.snbt'
    save_snbt(output, working.model, working.walls)
    before, _ = read_master(source)
    required = {p for p in before.blocks.keys() | expected.blocks.keys() if before.get(p) != expected.get(p)}
    all_points = before.blocks.keys() | working.model.blocks.keys()
    wrong_edits = sum(working.model.get(p) != before.get(p) and working.model.get(p) != expected.get(p) for p in all_points)
    by_part = {'frame': [], 'roof': []}
    for pos in required:
        roof_y = min(item[0] for item in case['roof_layers'])
        by_part['roof' if pos[1] >= roof_y else 'frame'].append(pos)
    repaired = {name: all(working.model.get(p) == expected.get(p) for p in points)
                for name, points in by_part.items()}
    return output, dict(repaired=repaired, wrong_edits=wrong_edits, blocked=validation_error,
                        patches=len(patches), floor_preserved=all(working.model.get(p) == before.get(p)
                            for p in before.blocks if p[1] == 0 and p[2] >= 4))


def _crops(workspace, report, regions):
    folder = Path(report['report']).parent
    result = {}
    for region in regions:
        images = []
        for name in ('reference', 'candidate'):
            path = workspace / f'{region["id"]}-{name}.png'
            with Image.open(folder / f'{name}.png') as image:
                image.crop(region['crop']).save(path)
            images.append(path)
        result[region['id']] = images
    return result


def _arm(codex, model, arm, workspace, case, source, expected, camera, image_size, report, crops):
    monitor, detail = ARMS[arm]
    folder = workspace / 'arms' / arm
    folder.mkdir(parents=True)
    report_folder = Path(report['report']).parent
    images = [report_folder / f'{name}.png' for name in ('reference', 'candidate')]
    started = time.monotonic()
    review = _model(codex, model, _prompt(monitor, detail, report), images,
                    _schema(dict(frame=['left', 'right', 'aligned', 'unknown'],
                                 roof=['gap', 'continuous', 'unknown'], note=None)))
    calls = [review, *[_actor(codex, model, part, {part: review['response'][part], 'note': review['response']['note']},
                             crops[part]) for part in ('frame', 'roof')]]
    used = sum(row['input_tokens'] + row['output_tokens'] for row in calls)
    if used > BUDGET['total_tokens'] or sum(row['attached_images'] for row in calls) != BUDGET['attached_images']:
        raise ValueError('模型回执超出冻结预算')
    selection, scores = _apply(workspace, case, source, expected, folder, calls)
    final = _draw(workspace, selection, camera, folder / 'render', image_size)
    result = dict(arm=arm, monitor=monitor, diagnostics=detail, calls=calls, total_tokens=used,
                  render_budget_used=2, seconds=round(time.monotonic() - started, 3), final_render=final, **scores)
    write_json(folder / 'result.json', result)
    return result


def _trial(case_id, source_image, output, args, order):
    case, source, camera, reference, regions, image_size, evidence = prepare(case_id, source_image, output)
    draft = _draw(output, source, camera, output / 'initial', image_size)
    report = compare_detail(output, dict(reference=reference, candidate=draft, view='front',
                            regions=regions, output='nbt_models/_workspaces/reference-reviews/frozen-draft'))
    crops = _crops(output, report, regions)
    expected, _ = read_master(output / 'answer.snbt')
    rows = []
    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        futures = {arm: pool.submit(_arm, args.codex, args.model, arm, output, case, source, expected,
                   camera, image_size, report, crops) for arm in order}
        for arm in order:
            rows.append(futures[arm].result())
    return dict(case=case_id, evidence=evidence, order=order, diagnostics=report['report'], rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--images', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--codex', type=Path, required=True)
    parser.add_argument('--model', default='gpt-6.2-sol')
    parser.add_argument('--parallel', type=int, choices=(1, 2), default=2)
    args = parser.parse_args()
    destination = args.output.resolve()
    rng = random.Random(BASE_SEED)
    orders = {case: rng.sample(list(ARMS), k=len(ARMS)) for case in CASES}
    destination.mkdir(parents=True)
    manifest = dict(seed=BASE_SEED, model=args.model, budget=BUDGET, arms=ARMS, orders=orders,
                    outcomes=['exact repair by part', 'wrong edits', 'route violations', 'token use', 'elapsed time'],
                    holdouts={case: sha(args.images / f'{case}.png') for case in CASES},
                    calibration_excluded='timber')
    write_json(destination / 'registered-study.json', manifest)
    results = []
    for case in CASES:
        rows = _trial(case, args.images / f'{case}.png', destination / case, args, orders[case])
        results.append(rows)
        write_json(destination / 'results.json', results)
        print(case, [(row['arm'], row['repaired'], row['total_tokens']) for row in rows['rows']], flush=True)


if __name__ == '__main__':
    main()
