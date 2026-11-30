"""Audit budgets and produce blinded A/D comparisons from a completed study."""
import argparse
import json
from pathlib import Path
import runpy
from statistics import mean
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from concept_study_cases import CASES
from detail_fixture import sha, write_json
from nbt_review.blind_review import prepare_review, record_review, verify_review


def _read(path):
    return json.loads(path.read_text(encoding='utf8'))


def _blind(workspace, rows, codex, model):
    prefix = 'nbt_models/_workspaces/reference-reviews'
    renders = [rows[arm]['final_render'] for arm in ('A', 'D')]
    api = runpy.run_path(str(Path(__file__).with_name('facade-supervision-study.py')))
    packets = []
    for pass_index, suffix in enumerate(('blind-ad', 'blind-da')):
        request = dict(renders=renders, scope='比较立面的构件完成度和视觉偏好', crop=None, output=prefix + '/' + suffix)
        if packets:
            request['reverse_of'] = {key: packets[0][key] for key in ('binding', 'binding_sha256')}
        packet = prepare_review(workspace, request)
        public = Path(packet['public'])
        diff = _read(public)['views'][0]['changed_pixels']
        usage = None
        if diff == 0:
            choice, note = 'tie', '本轮两张匿名原图逐像素一致。'
        else:
            judge = api['_model'](
                codex, model, '两张是匿名立面图。按可见构件连续性、对齐和视觉协调给出 A 或 B；无显著偏好可选 tie，证据不足选 inconclusive。'
                '写一句原因。只用这两张图，直接输出 JSON，禁用工具。',
                [public.parent / label / 'view-01.png' for label in ('A', 'B')],
                api['_schema'](dict(decision=['A', 'B', 'tie', 'inconclusive'], note=None)))
            choice, note = judge['response']['decision'], judge['response']['note']
            usage = {key: judge[key] for key in ('input_tokens', 'output_tokens', 'seconds')}
        observed = record_review(workspace, dict(public=str(public), public_sha256=packet['public_sha256'],
                                  decision=choice, actor='agent', observations=[dict(
                                      view='view-01', note=note, remaining='游戏内行为不在图像评分范围内')],
                                  output=prefix + '/' + suffix + '-observation.json'))
        verify_review(workspace, packet['binding'], packet['binding_sha256'], observed['record'], observed['record_sha256'])
        packets.append(dict(packet, order=pass_index + 1, decision=choice, changed_pixels=diff,
                            method='pixel_identity' if diff == 0 else 'independent_model', model_usage=usage,
                            observation=observed['record']))
    return packets


def _check(case, manifest):
    rows = {row['arm']: row for row in case['rows']}
    if len(case['rows']) != 4 or set(rows) != set(manifest['arms']) or case['order'] != manifest['orders'][case['case']]:
        raise ValueError('实验组或次序与冻结清单不同')
    budget = manifest['budget']
    for arm, row in rows.items():
        if [row['monitor'], row['diagnostics']] != manifest['arms'][arm]:
            raise ValueError('实验组角色与冻结定义冲突')
        if (len(row['calls']) != budget['model_calls']
                or sum(call['attached_images'] for call in row['calls']) != budget['attached_images']
                or row['total_tokens'] != sum(call['input_tokens'] + call['output_tokens'] for call in row['calls'])
                or row['total_tokens'] > budget['total_tokens'] or row['patches'] > budget['max_changed_positions']
                or row['render_budget_used'] != budget['render_budget']):
            raise ValueError('预算审计失败')
    return rows


def summarize(root, codex):
    registered = _read(root / 'registered-study.json')
    trials = _read(root / 'results.json')
    if {row['case'] for row in trials} != set(registered['holdouts']):
        raise ValueError('留出案例没有全数完成')
    totals = {arm: [] for arm in registered['arms']}
    notes = []
    lines = [
        '# 独立生成概念图的四组对照', '',
        f"模型固定为 `{registered['model']}`。砂岩门楼与工业立面独立于木石校准样本。"
        '每组由一次审阅和两次执行者调用组成，执行者只能选择各自范围的动作。'
        '所有动作通过完整制作源的静态验证，效果按冻结的方块目标核对。', '',
        '| 留出场景 | 组 | 修复 | 误改方块 | 阻塞 | 输入与输出令牌总数 | 耗时秒 |',
        '| --- | --- | ---: | ---: | --- | ---: | ---: |',
    ]
    for case in trials:
        name = case['case']
        workspace = root / name
        if sha(workspace / 'concept.png') != registered['holdouts'][name]:
            raise ValueError('留出概念图发生变化')
        if _read(workspace / 'frozen-inputs.json') != case['evidence']:
            raise ValueError('立面冻结输入发生变化')
        if sha(workspace / 'answer.snbt') != case['evidence']['answer_sha256']:
            raise ValueError('留出案例参考答案发生变化')
        rows = _check(case, registered)
        packets = _blind(workspace, rows, codex, registered['model'])
        scored = _read(Path(case['diagnostics']))['regions']
        expected_frame = 'left' if CASES[name]['direction'] > 0 else 'right'
        notes.append(dict(case=name, blind=packets,
                          pre_repair=[dict(part=item['id'], status=item['status'],
                                           coverage=item['geometry']['reference_coverage']) for item in scored],
                          expected_frame=expected_frame))
        for arm, row in sorted(rows.items()):
            repaired = sum(row['repaired'].values())
            totals[arm].append(repaired / 2)
            lines.append(f"| {name} | {arm} | {repaired}/2 | {row['wrong_edits']} | "
                         f"{'有' if row['blocked'] else '无'} | {row['total_tokens']} | {row['seconds']:.1f} |")
    means = {arm: mean(values) for arm, values in totals.items()}
    monitor = ((means['C'] - means['A']) + (means['D'] - means['B'])) / 2
    detail = ((means['B'] - means['A']) + (means['D'] - means['C'])) / 2
    lines.extend([
        '', 'A 由三级自审并看图，B 给三级额外提供卷积报告，C 由独立监理看图，D 由独立监理看图和报告。',
        f'观察到的监理增量为 {100 * monitor:+.0f} 个百分点，卷积报告增量为 {100 * detail:+.0f} 个百分点。'
        '样本量和动作空间均较小，组间差异仅适用于这个试跑。', '', '## 结构诊断与匿名审阅', '',
    ])
    for row in notes:
        diagnosis = '、'.join(f"{part['part']} {part['status']}（覆盖 {part['coverage']}）"
                             for part in row['pre_repair'])
        blind_paths = '、'.join(f"[第 {packet['order']} 轮]({Path(packet['public']).relative_to(root).as_posix()})"
                               for packet in row['blind'])
        decisions = '、'.join(f"{packet['decision']}（差异像素 {packet['changed_pixels']}）" for packet in row['blind'])
        lines.append(f"- {row['case']} 的初稿诊断为 {diagnosis}。A 和 D 匿名对照结果为 {decisions}。{blind_paths}")
    lines.extend(['', '外观盲审独立于模型调用预算，逐像素相同的匿名图按平局登记。该试验验收静态模型修复和保护，游戏运行行为另需实测。', ''])
    (root / 'study-report.md').write_text('\n'.join(lines), encoding='utf8')
    write_json(root / 'study-audit.json', dict(arm_repair_rates=means, monitor_effect=monitor, diagnostic_effect=detail,
                                              blind_and_diagnostic=notes, model=registered['model']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--study', required=True, type=Path)
    parser.add_argument('--codex', required=True, type=Path)
    args = parser.parse_args()
    summarize(args.study.resolve(), args.codex.resolve())
