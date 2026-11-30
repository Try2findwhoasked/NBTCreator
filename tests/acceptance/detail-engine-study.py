
"""Run bounded construction search, real scoring, and supervised publication on an isolated project."""
import argparse
from copy import copy
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import Inn, ENGINE, box
from detail_fixture import render_source, sha, write_json
from detail_search_fixture import (
    DETAIL_VIEWS, EAVE_BOX, FULL_VIEWS, IMAGE_SIZE, READ_BOX, REGIONS, WINDOW_BOX, create_base, spec,
)
from nbt_agent.authoring_supervision import _scoped_source
from nbt_agent.machine import dispatch
from nbt_building.detail_search import search_details
from nbt_composition.working_model import WorkingModel, value_at
from nbt_project import batches
from nbt_review.detail_candidate_review import review_detail_candidates
from nbt_review.detail_diagnostics import compare_detail
from nbt_snbt import read_snbt


def relative(workspace, path):
    return Path(path).resolve().relative_to(workspace).as_posix()


def target_model(working, destination):
    """A frozen, authored target for checking the prototype, rather than a visual benchmark."""
    request, _ = spec('generate')
    target, walls = read_snbt(working.source)
    box_limits = box(*READ_BOX)
    _, flawed = spec('repair')
    for pos, _ in flawed:
        target.put(tuple(pos), 'air')
    for node, chosen in zip(request['nodes'], ('lower', 'rebated', 'bracketed', 'bracketed')):
        variant = next(row for row in node['variants'] if row['id'] == chosen)
        for pos, value in variant['blocks']:
            target.put(tuple(pos), value)
    return _scoped_source(working.workspace, destination, target, walls, [box_limits])


def layout_cameras(workspace):
    detail = workspace / 'detail-cameras.json'
    write_json(detail, DETAIL_VIEWS)
    single = {}
    for view in DETAIL_VIEWS:
        single[view['id']] = workspace / (view['id'] + '-camera.json')
        write_json(single[view['id']], [view])
    return detail, single


class Trial(Inn):
    def __init__(self, workspace):
        super().__init__()
        self.workspace = workspace
        batch = batches.dispatch(workspace, 'create', {'name': '细部引擎实测'})
        batch = batches.dispatch(workspace, 'run', dict(id=batch['id'], revision=batch['revision'], stage='authoring'))
        self.ids = dict(batch_id=batch['id'], run_id=batch['runs'][0]['id'])

    def actor(self, session, method, **params):
        result = dispatch(self.workspace, self.request(method, **params), session=session)
        self.assertTrue(result['ok'], result)
        return result['data']

    def setup_review(self, source, references):
        self.parent_hash = sha(source)
        self.call('create', mode='image_guided', task='窗跨与檐口转角构造搜索和实图复验')
        ref = self.call('bind_reference', run_revision=1, pack=dict(images=[
            dict(id=key, path=relative(self.workspace, image), sha256=sha(image), kind='orthographic',
                 role='受控细部目标', source=dict(kind='synthetic_renderer'))
            for key, image in references.items()]))
        read, window, eave = box(*READ_BOX), box(*WINDOW_BOX), box(*EAVE_BOX)
        self.call('bind_baseline', run_revision=ref['revision'], source=str(source), source_sha256=self.parent_hash,
                  spaces=[dict(id='front_zone', purpose='窗跨和檐角', box=read)],
                  protected_boxes=[box((15, 2, 5), (18, 5, 5))])
        root = self.claim('root', '整体负责人')
        self.call('heartbeat', ttl_seconds=600, **root)
        self.issue(root, dict(id='front_area', write_boxes=[read], read_boxes=[read], reference_refs=list(references)))
        area = self.claim('front_area', '立面负责人')
        self.issue(area, dict(id='detail_package', write_boxes=[window, eave], read_boxes=[read],
                              reference_refs=list(references), expected_views=['front', 'side'], components=[
                dict(id='window', intent='窗台接墙且保留洞口', position=[7, 3, 4]),
                dict(id='eave', intent='檐口沿西墙转角连续接合', position=[3, 10, 5])]))
        leaf = self.claim('detail_package', '细部负责人')
        self.call('heartbeat', ttl_seconds=600, **leaf)
        opened = self.call('supervision_open', **leaf, tasks=[
            dict(id='window_worker', components=['window'], write_box=window,
                 read_box=box((7, 3, 3), (12, 8, 5))),
            dict(id='eave_worker', components=['eave'], write_box=eave,
                 read_box=box((2, 9, 3), (30, 10, 15)))])
        actors = {row['participant']: row for row in opened['invitations']}
        return root, leaf, actors

    def selected(self, leaf, actors, candidate):
        proposed = {}
        for actor, scoped in sorted(candidate['task_patches'].items()):
            session = actors[actor]
            context = self.actor(session, 'supervision_context')
            accepted = self.actor(session, 'supervision_propose', task_revision=context['revision'],
                                  depends_on=context['depends_on'], patches=scoped)
            proposed[actor] = accepted['sha256']
        return self.call('supervision_checkpoint', **leaf, proposals=proposed)

    def evidence(self, leaf, checkpoint, cameras, target, folder):
        renders = {key: render_source(self.workspace, self.workspace / checkpoint[key]['source'],
                   cameras, self.workspace / 'images' / folder / key, size=IMAGE_SIZE)
                   for key in ('baseline', 'candidate')}
        report = compare_detail(self.workspace, dict(reference=target, candidate=renders['candidate'], view='front',
                               regions=REGIONS['front'], output=review_path(folder, 'official-front')))
        evidence = self.call('supervision_evidence', **leaf, checkpoint_sha256=checkpoint['sha256'],
                             manifests=renders, diagnostic=dict(report=report['report'], sha256=report['report_sha256']),
                             target=dict(target, ref='front_target'))
        return report, dict(checkpoint_sha256=checkpoint['sha256'], evidence_sha256=evidence['sha256']), renders

    def multiview_evidence(self, leaf, checkpoint, cameras, targets, folder, *, projected=False):
        workspace = self.workspace
        manifests = {side: render_source(workspace, workspace/checkpoint[side]['source'], cameras,
                                        workspace/'images'/folder/side, size=IMAGE_SIZE)
                     for side in ('baseline', 'candidate')}
        side = dict(REGIONS['side'][0], id='eave', crop=[99, 96, 294, 133])
        regions = {'front': REGIONS['front'], 'side': [side]}
        if projected:
            regions = {view: [{key: region[key] for key in ('id', 'bounds')} for region in rows]
                       for view, rows in regions.items()}
        reports, diagnostics = {}, []
        for view, target in targets.items():
            report = compare_detail(workspace, dict(reference=target, candidate=manifests['candidate'], view=view,
                                    regions=regions[view], output=review_path(folder, 'official-'+view)))
            reports[view] = report
            diagnostics.append(dict(report=report['report'], sha256=report['report_sha256'],
                                    target=dict(target, ref=view+'_target')))
        args = dict(leaf, checkpoint_sha256=checkpoint['sha256'], manifests=manifests)
        evidence = self.call('supervision_evidence', **args, diagnostics=diagnostics)
        guards = []
        if folder == 'first':
            self.call('supervision_evidence', **args, diagnostics=[diagnostics[0], diagnostics[0]], error='EVIDENCE_INVALID')
            wrong_target = dict(diagnostics[1], target=dict(diagnostics[1]['target'], ref='front_target'))
            self.call('supervision_evidence', **args, diagnostics=[diagnostics[0], wrong_target], error='EVIDENCE_INVALID')
            original = Path(reports['side']['report'])
            forged = original.with_name('forged-relief.json')
            payload = json.loads(original.read_text(encoding='utf8'))
            payload['regions'][0]['relief']['bands'][0]['delta_blocks'] = -9
            write_json(forged, payload)
            tampered = dict(diagnostics[1], report=str(forged), sha256=sha(forged))
            self.call('supervision_evidence', **args, diagnostics=[diagnostics[0], tampered], error='EVIDENCE_INVALID')
            forged.unlink()
            shifted_box = [EAVE_BOX[0], [EAVE_BOX[1][0], EAVE_BOX[1][1], EAVE_BOX[1][2]-1]]
            different_region = compare_detail(workspace, dict(reference=targets['side'], candidate=manifests['candidate'],
                view='side', regions=[dict(regions['side'][0], bounds=shifted_box)],
                output=review_path(folder, 'mismatched-region')))
            shifted = dict(diagnostics[1], report=different_region['report'], sha256=different_region['report_sha256'])
            self.call('supervision_evidence', **args, diagnostics=[diagnostics[0], shifted], error='EVIDENCE_INVALID')
            guards = ['duplicate_view', 'wrong_target_image', 'forged_relief', 'different_world_bounds']
        binding = dict(checkpoint_sha256=checkpoint['sha256'], evidence_sha256=evidence['sha256'])
        write_json(workspace/(folder+'-multiview.json'), dict(reports={key: relative(workspace, row['report'])
                   for key, row in reports.items()}, evidence_sha256=evidence['sha256'], rejected_controls=guards))
        return reports['front'], binding, manifests


def review_path(folder, name):
    return f'nbt_models/_workspaces/reference-reviews/{folder}-{name}'


def compare(workspace, rendered, targets, prefix=''):
    details = {}
    for view, regions in REGIONS.items():
        items = [dict(item, output=review_path(prefix + view, item['id'])) for item in rendered]
        details[view] = review_detail_candidates(workspace, dict(
            reference=targets[view], candidates=items, view=view, regions=regions))
    return details


def select_candidate(cohort, details):
    comparable = [review for review in details.values() if review['comparison_scope']['status'] == 'comparable']
    if not comparable:
        return cohort[0], [dict(candidate_sha256=row['candidate_sha256'],
                                ranking=[None, None, len(row['patches']), row['candidate_sha256']])
                           for row in cohort]

    def rank(candidate):
        rows = [row for review in comparable for row in review['candidates']
                if row['candidate_sha256'] == candidate['candidate_sha256']]
        visual_changes = sum(edge['status'] in ('shifted', 'missing', 'extra', 'geometry_changed')
                             for row in rows for edge in row['geometry_evidence'])
        difference = sum(abs(band['delta']) for row in rows for score in row['detail_level']
                         for band in score['bands'] if band['delta'] is not None)
        return visual_changes, round(difference, 6), len(candidate['patches']), candidate['candidate_sha256']
    return min(cohort, key=rank), [dict(candidate_sha256=row['candidate_sha256'], ranking=list(rank(row)))
                                    for row in cohort]


def full_images(workspace, source):
    camera = workspace / 'building-cameras.json'
    write_json(camera, FULL_VIEWS)
    output = workspace / 'building-preview'
    result = subprocess.run([sys.executable, '-B', str(ENGINE / 'nbt_task.py'), 'render',
                             '--source', str(source), '--cameras', str(camera), '--output', str(output),
                             '--width', '864', '--height', '576'], cwd=workspace,
                            capture_output=True, text=True, encoding='utf8', timeout=150)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return output


def run(workspace, case, *, relief_feedback=False, multiview_feedback=False, projected_feedback=False,
        node_feedback=False, geometry_feedback=False):
    workspace.mkdir(parents=True)
    started = monotonic()
    saved, request = create_base(workspace, case == 'building', case)
    source = Path(saved['source'])
    working = WorkingModel.open(workspace, source, source_sha256=sha(source))
    validation = working.validate()
    assert validation['whole_model']['passed']
    request.update(source=str(source), source_sha256=sha(source), write_boxes=[WINDOW_BOX, EAVE_BOX],
                   read_boxes=[READ_BOX], protected_boxes=[[[15, 2, 5], [18, 5, 5]]])
    write_json(workspace / 'search-request.json', request)
    cameras, single = layout_cameras(workspace)
    frozen = target_model(working, workspace / 'nbt_models/_workspaces/detail-engine/target')
    targets = {name: render_source(workspace, workspace / frozen['source'], cam,
                                   workspace / 'images' / 'target' / name, size=IMAGE_SIZE)
               for name, cam in single.items()}
    photos = {name + '_target': (workspace / ref['manifest']).parent / (name + '.png')
              for name, ref in targets.items()}
    trial = Trial(workspace)
    root, leaf, actors = trial.setup_review(source, photos)

    def evidence(checkpoint, folder):
        if multiview_feedback:
            return trial.multiview_evidence(leaf, checkpoint, cameras, targets, folder, projected=projected_feedback)
        return trial.evidence(leaf, checkpoint, cameras, targets['front'], folder)

    original_contexts = {actor: trial.actor(actors[actor], 'supervision_context')
                         for actor in ('window_worker', 'eave_worker')}
    search = {key: request[key] for key in ('nodes', 'hosts', 'contacts', 'mode')}
    task_map = dict(sill='window_worker', frame='window_worker', front='eave_worker', **{'return': 'eave_worker'})
    initial_limits = {}
    if geometry_feedback:
        front = next(row for row in search['nodes'] if row['id'] == 'front')
        plain = next(row['blocks'] for row in front['variants'] if row['id'] == 'plain')
        bracketed = next(row['blocks'] for row in front['variants'] if row['id']=='bracketed')
        wrong = [[[x, 9, 4], 'dark_prismarine'] for x in range(5, 27, 3)]
        front['variants'].append(dict(id='a_wrong', blocks=plain + wrong))
        front['variants'].append(dict(id='a_tradeoff',blocks=bracketed+[wrong[0]]))
        initial_limits['limits'] = dict(candidates=16)
    result = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map, **initial_limits)
    write_json(workspace / 'search-result.json', result)
    assert result['status'] == 'candidates_ready', result
    candidates = result['candidates']
    assert len({row['shape_sha256'] for row in candidates}) >= 2, result
    assert any(row['code'] == 'DISCONNECTED' and row['part'] == 'sill' for row in result['issues'])
    assert any(row['code'] == 'DISCONNECTED' and row['part'] == 'return' for row in result['issues'])
    for actor, original in original_contexts.items():
        current = trial.actor(actors[actor], 'supervision_context')
        assert current == original, 'Search altered the official proposal context'
    findings, guidance, feedback_input, first = [], None, None, None
    if case == 'building':
        initial = candidates[0]
        if node_feedback:
            initial_choices = {'frame': 'plain', 'front': 'plain', 'return': 'bracketed', 'sill': 'lower'}
            initial = next(row for row in candidates if row['choices'] == initial_choices)
        first = trial.selected(leaf, actors, initial)
        first_report, binding, first_renders = evidence(first, 'first')
        hint = dict(action='add', bands=[[1, 2], [2, 4]])
        eave_hint = dict(hint, channel='relief') if relief_feedback else hint
        if multiview_feedback:
            eave_hint = dict(hint, channel='relief', bands=[[2, 4]])
        eave_mapping = dict(region='eave', variants=dict(bracketed=eave_hint))
        if node_feedback:
            eave_mapping['relief_scope'] = 'node'
        feedback_input = dict(binding, nodes=dict(
            frame=dict(region='window', variants=dict(rebated=hint)),
            front=eave_mapping, **{'return': eave_mapping}))
        if geometry_feedback:
            unguarded = dict(eave_mapping,variants=dict(a_tradeoff=eave_hint,a_wrong=eave_hint,bracketed=eave_hint))
            unchecked = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                limits=dict(candidates=1), feedback=dict(binding, nodes=dict(front=unguarded)))
            assert unchecked['candidates'][0]['choices']['front']=='a_tradeoff',unchecked['feedback']
            guarded = {name: dict(option, verify_geometry=True) for name, option in unguarded['variants'].items()}
            feedback_input['nodes']['front'] = dict(unguarded, variants=guarded)
        findings = [dict(id='window_detail', task_id='window_worker', pos=[7, 7, 3], state='open',
                         severity='advisory', note='初轮共同比较中窗跨的细部频带低于冻结目标。',
                         recheck='用相同公共样本对照窗台和窗套。'),
                    dict(id='eave_detail', task_id='eave_worker', pos=[3, 10, 5], state='open',
                         severity='advisory', note='初轮正视檐段需要复核凹凸和尺度。',
                         recheck='保持转角接触，复查正视频带和侧视轮廓。')]
        assert any(band['status'] == 'too_little' for row in first_report['regions']
                   for band in row['detail_level']['bands'])
        trial.actor(actors['supervisor'], 'supervision_review', **binding, status='needs_changes',
                    note='技术试验先提交较简单的合法构造，再按同机位报告寻找改版。', findings=findings)
        if multiview_feedback and not node_feedback:
            side_only = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                limits=dict(candidates=3), feedback=dict(binding, nodes=dict(front=dict(
                    region='eave', views=['side'], variants=dict(bracketed=eave_hint)))))
            lone = side_only['feedback']['mappings'][0]
            if projected_feedback:
                assert lone['variant_decisions']['bracketed']['status'] == 'prioritized'
                assert lone['preferred'] == ['bracketed']
            else:
                assert lone['variant_decisions']['bracketed']['status'] == 'advisory' and not lone['preferred']
            write_json(workspace/'side-only-feedback.json', side_only['feedback'])
        guided = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                            limits=dict(candidates=3), feedback=feedback_input)
        guidance = guided['feedback']
        assert any(row['status'] == 'prioritized' for row in guidance['mappings'])
        if node_feedback:
            front, return_ = (next(row for row in guidance['mappings'] if row['part'] == part)
                              for part in ('front', 'return'))
            assert front['preferred'] == ['bracketed'] and not return_['preferred'], (front, return_)
            assert front['node_relief']['front']['relief']['bands'][1]['status'] == 'less_relief', front
            assert return_['node_relief']['side']['relief']['bands'][1]['status'] == 'matched', return_
            assert return_['status'] == 'no_matching_action', return_
            if geometry_feedback:
                decisions = front['variant_decisions']
                assert decisions['a_wrong']['geometry_effect']['status'] == 'away_from_target', decisions
                tradeoff = decisions['a_tradeoff']['geometry_effect']
                assert tradeoff['status']=='mixed_effect' and tradeoff['after_half_cells']<tradeoff['before_half_cells']
                assert tradeoff['regressions']==[dict(position=[5,9,4],half_cells=8)]
                assert decisions['bracketed']['geometry_effect']['status'] == 'toward_target', decisions
                limited = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                    limits=dict(candidates=1), feedback=dict(binding, nodes=dict(front=feedback_input['nodes']['front'])))
                assert limited['candidates'][0]['choices']['front'] == 'bracketed', limited['feedback']
                write_json(workspace/'geometry-feedback-control.json', dict(
                    before=unchecked['candidates'][0]['choices'], after=limited['candidates'][0]['choices'],
                    decisions=decisions))
            regional = dict(region='eave', variants=eave_mapping['variants'])
            broad_search = trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                limits=dict(candidates=3), feedback=dict(binding, nodes={'front': regional, 'return': regional}))
            assert all(row['preferred'] == ['bracketed'] for row in broad_search['feedback']['mappings'])
            write_json(workspace/'node-feedback-control.json',
                       dict(regional=broad_search['feedback'], local=guidance))
        elif relief_feedback or multiview_feedback:
            eave_mappings = [row for row in guidance['mappings'] if row['part'] in ('front', 'return')]
            assert all(row['preferred'] == ['bracketed'] and row['channels']['relief']['usable'] for row in eave_mappings)
            if multiview_feedback:
                for row in eave_mappings:
                    vote = row['variant_decisions']['bracketed']['bands'][0]
                    expected_votes = dict(front='less_relief')
                    if projected_feedback:
                        expected_votes['side'] = 'less_relief'
                    assert vote == dict(scale_blocks=[2, 4], votes=expected_votes)
        assert (guided['candidates'][0]['choices'] != initial['choices']
                and guided['feedback']['checkpoint_sha256'] == first['sha256'])
        assert trial.call('supervision_status', **leaf)['checkpoint']['sha256'] == first['sha256']
        write_json(workspace / 'guided-search.json', guided)
        cohort = guided['candidates']
    else:
        indices = sorted({0, len(candidates) // 2, len(candidates) - 1})
        cohort = [candidates[index] for index in indices]
    rendered = []
    for index, item in enumerate(cohort):
        temporary = copy(working)
        temporary.patch(item['patches'])
        assert temporary.validate()['model_sha256'] == item['validation']['model_sha256']
        scoped = _scoped_source(workspace, workspace / 'nbt_models/_workspaces/detail-engine/previews', temporary.model, temporary.walls, [box(*READ_BOX)])
        name = f'option-{index + 1}'
        render = render_source(workspace, workspace / scoped['source'], cameras,
                               workspace / 'images' / name, size=IMAGE_SIZE)
        rendered.append(dict(item, id=name, render=render, source_sha256=scoped['source_sha256']))
    details = compare(workspace, rendered, targets)
    chosen, ranks = select_candidate(cohort, details)
    if node_feedback:
        assert chosen['choices']['front'] == 'bracketed'
        assert chosen['choices']['return'] == initial['choices']['return'] == 'bracketed'
    write_json(workspace / 'candidate-comparison.json', dict(views=details, ranking=ranks,
                                                            selected=chosen['candidate_sha256']))
    assert any(row['comparison_scope']['status'] == 'comparable' for row in details.values())
    if first:
        previous = dict(initial, id='initial', render=first_renders['candidate'],
                        source_sha256=first['candidate']['source_sha256'])
        selected_render = next(item for item in rendered if item['candidate_sha256'] == chosen['candidate_sha256'])
        paired = compare(workspace, [previous, selected_render], targets, prefix='rounds-')
        _, paired_ranks = select_candidate([initial, chosen], paired)
        assert paired_ranks[1]['ranking'][:2] < paired_ranks[0]['ranking'][:2], paired_ranks
        if relief_feedback or multiview_feedback:
            def total_eave_relief_error(row):
                region = next(score for score in row['relief'] if score['id'] == 'eave')
                measured = [abs(band['delta_blocks']) for band in region['bands'] if band['delta_blocks'] is not None]
                assert len(measured) >= 1
                return sum(measured)
            first_eave, selected_eave = paired['front']['candidates']
            assert total_eave_relief_error(selected_eave) < total_eave_relief_error(first_eave)
        write_json(workspace / 'feedback-rounds.json', dict(
            view_results=paired, ranking=paired_ranks, feedback=guidance,
            first_choices=initial['choices'], final_choices=chosen['choices']))
    if case == 'repair':
        initial = trial.call('supervision_checkpoint', **leaf, proposals={})
        _, context, _ = trial.evidence(leaf, initial, cameras, targets['front'], 'initial')
        findings = [
            dict(id='sill_contact', task_id='window_worker', pos=[7, 3, 4], state='open', severity='required',
                 note='已知反例的上半砖与下半砖宿主侧面无共同面。', recheck='读取窗台的实际下半面和侧向接触。'),
            dict(id='corner_return', task_id='eave_worker', pos=[2, 10, 5], state='open', severity='required',
                 note='已知反例的回檐离开侧墙。', recheck='读取回檐同时接到侧墙及前檐的证据。'),
        ]
        trial.actor(actors['supervisor'], 'supervision_review', **context, status='needs_changes',
                    note='受控故障由运行脚本登记，保留实际正视和侧视。', findings=findings)
        assert len(trial.actor(actors['window_worker'], 'supervision_status')['issues']) == 1

    checkpoint = trial.selected(leaf, actors, chosen)
    if feedback_input:
        trial.call('supervision_detail_search', **leaf, search=search, task_map=task_map,
                   feedback=feedback_input, error='SUPERVISION_CHECKPOINT_CHANGED')
    assert checkpoint['validation']['required_routes'] == 'passed'
    assert checkpoint['model_sha256'] == chosen['validation']['model_sha256']
    local_report, context, _ = evidence(checkpoint, 'selected')
    closed_note = ('共同样本对照改善，选中构造的接点与通路已复验。' if first else
                   '选中候选的实际半格接面及通路均已复验。')
    closed = [dict(row, state='resolved', note=closed_note) for row in findings]
    review = trial.actor(actors['supervisor'], 'supervision_review', **context, status='accepted',
                         note='技术试验由固定程序核对真实方块接触、图证哈希与声明路线。', findings=closed)
    read = trial.call('context', **leaf)
    pages = [read['page_receipt']] + [trial.call('context', page=page, **leaf)['page_receipt']
                                    for page in range(1, read['pages'])]
    submission = trial.call('submit', **leaf, read_sha256=read['read_sha256'], page_receipts=pages,
                            patches=chosen['patches'], components=[dict(id=id, status='complete') for id in ('window', 'eave')],
                            supervision_review_sha256=review['sha256'])
    selected = trial.select(submission)
    merge = trial.call('plan_merge', **trial.merge_params(root, selected))
    assert merge['model_sha256'] == chosen['validation']['model_sha256']
    draft = trial.call('save_draft', **trial.merge_params(root, selected),
                       merge_sha256=merge['merge_sha256'], technical_trial='pending_visual_review')
    final_source = workspace / draft['source']
    final = WorkingModel.open(workspace, final_source, source_sha256=draft['source_sha256'])
    actual = final.validate()
    assert actual['model_sha256'] == merge['model_sha256']
    assert actual['whole_model']['passed'] and actual['whole_model']['routes']['passed']
    changed = {tuple(row['pos']) for row in chosen['patches']}
    positions = working.model.blocks.keys() | final.model.blocks.keys()
    assert all(value_at(working.model, working.walls, pos) == value_at(final.model, final.walls, pos)
               for pos in positions - changed)
    if node_feedback:
        first_model = copy(working)
        first_model.patch(initial['patches'])
        return_lo, return_hi = next(row['box'] for row in request['nodes'] if row['id'] == 'return')
        return_positions = [pos for pos in first_model.model.blocks.keys() | final.model.blocks.keys()
                            if all(lo <= coordinate <= hi for lo, coordinate, hi in zip(return_lo, pos, return_hi))]
        assert return_positions and all(value_at(first_model.model, first_model.walls, pos) ==
                                      value_at(final.model, final.walls, pos) for pos in return_positions)
        control = json.loads((workspace/'node-feedback-control.json').read_text(encoding='utf8'))
        changed_since_first = sum(value_at(first_model.model, first_model.walls, pos) !=
                                  value_at(final.model, final.walls, pos)
                                  for pos in first_model.model.blocks.keys() | final.model.blocks.keys())
        write_json(workspace/'node-feedback-control.json', dict(control, unchanged_return_cells=len(return_positions),
                                                               changed_since_first=changed_since_first))
    chosen_nodes = [dict(node, variants=[row for row in node['variants'] if row['id'] == chosen['choices'][node['id']]])
                    for node in request['nodes']]
    verify_request = dict(request, nodes=chosen_nodes, mode='repair',
                          source=str(final_source), source_sha256=sha(final_source))
    no_change = search_details(workspace, verify_request)
    assert no_change['status'] == 'no_change_needed', no_change
    output = full_images(workspace, final_source) if case == 'building' else None
    receipt = dict(case=case, source=relative(workspace, final_source), source_sha256=sha(final_source),
                   input_source=relative(workspace, source), validation=actual, blocks=len(final.model.blocks),
                   wall_positions=len(final.walls), changed_positions=len(changed), outside_patch_unchanged=True, final_search_status=no_change['status'],
                   elapsed_seconds=round(monotonic() - started, 3), search=result['search'],
                   legal_candidates=len(candidates), rendered_candidates=len(cohort), choices=chosen['choices'],
                   joints=chosen['joints'], supervision=dict(checkpoint=checkpoint['sha256'], review=review['sha256'],
                       submission=submission['candidate_sha256'], report=relative(workspace, local_report['report']),
                       issue_count=len(findings)),
                   previews=relative(workspace, output) if output else 'images/selected/candidate',
                   selected_render=chosen['candidate_sha256'], feedback_rounds=2 if first else 1,
                   feedback_report='feedback-rounds.json' if first else None, candidate_trial=True, human_rating='pending',
                   approval_created=False, runtime_verified=False, multiview_feedback=multiview_feedback,
                   projected_feedback=projected_feedback, node_feedback=node_feedback,
                   geometry_feedback=geometry_feedback)
    write_json(workspace / 'trial.json', receipt)
    print(f"{case}: {receipt['legal_candidates']} legal candidates, {receipt['changed_positions']} changes, {workspace / 'trial.json'}")
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', choices=('generate', 'repair', 'building'), required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--relief-feedback', action='store_true')
    parser.add_argument('--multiview-feedback', action='store_true')
    parser.add_argument('--projected-feedback', action='store_true')
    parser.add_argument('--node-feedback', action='store_true')
    parser.add_argument('--geometry-feedback', action='store_true')
    args = parser.parse_args()
    local = args.node_feedback or args.geometry_feedback
    projected = args.projected_feedback or local
    if (args.relief_feedback or args.multiview_feedback or projected) and args.case != 'building':
        parser.error('Feedback comparison flags require the building case')
    run(args.output.resolve(), args.case, relief_feedback=args.relief_feedback,
        multiview_feedback=args.multiview_feedback or projected, projected_feedback=projected,
        node_feedback=local, geometry_feedback=args.geometry_feedback)
