"""Scoped window trials, with an optional same-source render and replay study."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'support'))
from authoring_fixture import Inn, ROOT, box
from nbt_agent import protocol
from nbt_agent.machine import dispatch
from nbt_assembly import Volume
from nbt_knowledge import retrieval
from nbt_model import state
from nbt_project import batches
from nbt_refine import save_master


SOURCE_WALL = 'minecraft:stone_bricks'
FRAME = 'minecraft:stripped_spruce_wood'
MULLION = 'minecraft:stripped_spruce_log'
GLASS = 'minecraft:light_blue_stained_glass'
SILL = 'minecraft:stone_brick_slab[type=bottom]'
WRONG_SILL = 'minecraft:stone_brick_slab[type=top]'
WRITE_BOX = box((4, 1, 3), (10, 4, 4))
PROTECTED = box((10, 4, 4), (10, 4, 4))


def edit_groups(sill):
    operations = [
        dict(kind='frame', **box((0, 0, 0), (6, 3, 0)), state=FRAME, classification='wall'),
        dict(kind='box', **box((1, 1, 0), (5, 2, 0)), state='air'),
        dict(kind='box', **box((1, 1, 1), (5, 2, 1)), state=GLASS, classification='wall'),
        dict(kind='box', **box((0, 0, 0), (6, 0, 0)), state=sill, classification='wall'),
        dict(kind='box', **box((3, 1, 0), (3, 2, 0)), state=MULLION, classification='wall'),
    ]
    return [dict(write_box=0, operations=operations)]


def manual_patches(sill):
    patches = []
    for x in range(4, 11):
        for y in range(1, 5):
            if y == 1:
                block = sill
            elif x in (4, 10) or y == 4:
                block = FRAME
            elif x == 7:
                block = MULLION
            else:
                block = 'minecraft:air'
            patches.append(dict(pos=[x, y, 3], before=[SOURCE_WALL, True],
                                after=[state(block), block != 'minecraft:air']))
    patches.extend(dict(pos=[x, y, 4], before=[SOURCE_WALL, True], after=[GLASS, True])
                   for x in range(5, 10) for y in (2, 3))
    return patches


def expected(bounds, block, wall):
    return [dict(pos=[x, y, z], value=[block, wall])
            for x in range(bounds['lo'][0], bounds['hi'][0] + 1)
            for y in range(bounds['lo'][1], bounds['hi'][1] + 1)
            for z in range(bounds['lo'][2], bounds['hi'][2] + 1)]


class WindowStudy(Inn):
    def setUp(self):
        super().setUp()
        self.model = Volume((16, 8, 12))
        self.model.box((0, 0, 0), (15, 0, 11), 'smooth_stone')
        walls = set()
        for lo, hi in [((1, 1, 3), (14, 5, 4)), ((1, 1, 5), (1, 5, 10)),
                       ((14, 1, 5), (14, 5, 10)), ((1, 1, 10), (14, 5, 10)),
                       ((1, 6, 3), (14, 6, 10))]:
            self.model.box(lo, hi, SOURCE_WALL)
            walls.update(tuple(row['pos']) for row in expected(box(lo, hi), SOURCE_WALL, True))
        for p in [(8, 1, 10), (8, 2, 10)]:
            self.model.put(p, 'air')
            walls.remove(p)
        save_master(self.source, self.model, walls)
        (self.source.parents[1] / 'coordinates.json').write_text(json.dumps(dict(
            mode='standalone', openings=[], openings_policy='optional', require_enclosure=False,
            require_routes=True, start=[8.5, 1, 11.5], targets={'reading': [7.5, 1, 6.5]})), encoding='utf8')
        self.parent_hash = batches.sha(self.source)
        self.trace = []
        self.query = dict(workflow='prompt', query='窗间墩 下半砖窗台 后退玻璃 窗框 窗洞', source_kind='skill', limit=8)
        search = retrieval.dispatch(self.workspace, 'search', self.query, audience='external_agent')
        ref = next(row['ref'] for row in search['knowledge']
                   if row['heading'] == '凹窗与层带立面' and '玻璃' in row['text'])
        bundle = retrieval.dispatch(self.workspace, 'bundle',
            dict(workflow='prompt', receipt=search['receipt'], selected=[ref]), audience='external_agent')
        self.bundle = {key: bundle[key] for key in ('workflow', 'id', 'sha256')}
        self.passage = bundle['knowledge'][0]
        self.checks = [
            dict(id='lower_sill', component_id='window', citation='R1', instruction='窗台用下半砖，沿外侧连续。',
                 cells=expected(box((4, 1, 3), (10, 1, 3)), SILL, True)),
            dict(id='recessed_glass', component_id='window', citation='R1', instruction='窗玻璃在窗框之后一格，两边窗格透出后退深度。',
                 cells=expected(box((5, 2, 4), (9, 3, 4)), GLASS, True) +
                       expected(box((5, 2, 3), (6, 3, 3)), 'air', False) +
                       expected(box((8, 2, 3), (9, 3, 3)), 'air', False)),
            dict(id='depth_visible', component_id='window', citation='R1', instruction='核对斜视下窗台与窗框遮挡、玻璃后退层次。',
                 view='outside'),
        ]

    def prepare(self, *, with_knowledge=True):
        self.call('create', mode='text_only', task='在阅览室北墙做一扇带窗台和后退玻璃的窗')
        self.call('bind_baseline', run_revision=1, source=str(self.source), source_sha256=self.parent_hash,
                  spaces=[dict(id='reading', purpose='站在窗边阅览', box=box((2, 1, 3), (13, 5, 9)))],
                  protected_boxes=[PROTECTED])
        self.root = self.claim('root')
        self.call('heartbeat', ttl_seconds=900, **self.root)
        self.issue(self.root, dict(id='reading', write_boxes=[box((2, 1, 3), (12, 5, 5))],
                                   **({'knowledge_bundle': self.bundle} if with_knowledge else {})))
        self.region = self.claim('reading')
        self.call('heartbeat', ttl_seconds=900, **self.region)
        self.spec = dict(id='north_window', goal='制作窗框、窗台、竖棂和后退玻璃', write_boxes=[WRITE_BOX],
                         expected_views=['outside', 'inside'],
                         components=[dict(id='window', position=[7, 1, 3], intent='为阅览区采光')])
        if with_knowledge:
            self.spec['knowledge_checks'] = self.checks
            invalid = deepcopy(self.spec)
            invalid['knowledge_checks'][0]['cells'][0]['pos'] = [0, 0, 0]
            self.issue(self.region, invalid, error='VALIDATION_ERROR')
        invitation = self.issue(self.region, self.spec)['invitations'][0]
        self.start_leaf(invitation)

    def start_leaf(self, invitation):
        self.leaf = invitation
        reply = self.scoped('claim', owner='window worker', ttl_seconds=900)
        self.leaf = dict(invitation, lease_token=reply['lease_token'], fence=reply['lease']['fence'])
        self.brief = self.scoped('brief')
        page = self.scoped('context')
        self.read = dict(read_sha256=page['read_sha256'], page_receipts=[page['page_receipt']])
        self.completed = [dict(id='window', status='complete')]

    def scoped(self, method, error=None, **params):
        request = self.request(method, **params)
        started = time.perf_counter()
        reply = dispatch(self.workspace, request, session=self.leaf)
        self.trace.append(dict(call=method, request_bytes=len(protocol.canonical(request)),
                               response_bytes=len(protocol.canonical(reply)),
                               ms=round((time.perf_counter() - started) * 1000, 1), ok=reply['ok']))
        if error:
            self.assertFalse(reply['ok'], reply)
            self.assertEqual(reply['error']['code'], error, reply)
            return reply['error']['details']
        self.assertTrue(reply['ok'], reply)
        return reply['data']

    def plan_and_review(self, receipt):
        selected = self.select(receipt)
        merge = self.call('plan_merge', **self.merge_params(self.root, selected))
        views = [
            dict(camera=dict(id='outside', eye=[12.4, 3.7, -4.6], target=[7.1, 2.6, 3.65], fov=49)),
            dict(space='reading', feet=[7.5, 1, 7.5], route_start=[8.5, 1, 11.5],
                 camera=dict(id='inside', eye=[7.5, 2.62, 7.5], target=[7.1, 2.65, 3.5], fov=65)),
        ]
        pack = self.call('prepare_review', **self.root, run_revision=self.call('inspect')['revision'],
                         merge_sha256=merge['merge_sha256'], views=views)
        self.assertTrue(pack['checks']['inside']['route']['passed'], pack['checks'])
        return merge, pack

    def reissue(self):
        region = dict(self.region)
        region['parent_id'] = region.pop('package_id')
        invitation = self.call('reissue', **region, run_revision=self.call('inspect')['revision'],
                               target_id=self.spec['id'], target_revision=1, package=self.spec)['invitations'][0]
        self.start_leaf(invitation)

    def test_trial_evidence_is_scoped_and_merge_rechecks_sources(self):
        self.prepare()
        self.assertEqual(self.brief['knowledge_passages'], [self.passage])
        groups = edit_groups(SILL)
        self.scoped('try_edit', 'PACKAGE_ACCESS_DENIED', package_id='reading', edit_groups=groups, **self.read)
        self.scoped('try_edit', 'READ_PAGE_REQUIRED', edit_groups=groups,
                    **dict(self.read, page_receipts=[]))
        self.scoped('try_edit', 'WRITE_OUT_OF_SCOPE', edit_groups=[dict(groups[0], write_box=-1)], **self.read)
        protected = [dict(write_box=0, operations=[dict(kind='box', **box((6, 3, 1), (6, 3, 1)), state='gold_block'),
                                                   dict(kind='box', **box((6, 3, 1), (6, 3, 1)), state=SOURCE_WALL)])]
        self.scoped('try_edit', 'PROTECTED_POSITION', edit_groups=protected, **self.read)
        wrong = self.scoped('try_edit', edit_groups=edit_groups(WRONG_SILL), **self.read)
        self.assertFalse(wrong['ready_to_submit'])
        self.assertEqual(wrong['blockers'], [dict(code='KNOWLEDGE_CHECK_FAILED', checks=['lower_sill'])])
        self.assertEqual(wrong['knowledge']['checks'][0]['failed'], 7)
        self.scoped('submit', 'KNOWLEDGE_CHECK_FAILED', patches=manual_patches(WRONG_SILL),
                    components=self.completed, **self.read)
        good = self.scoped('try_edit', edit_groups=groups, **self.read)
        self.assertEqual(good['changed_positions'], 38)
        self.assertTrue(good['ready_to_submit'])
        self.assertEqual([row['status'] for row in good['knowledge']['checks']], ['passed', 'passed', 'pending_visual'])
        self.assertEqual([row['updated'] for row in good['knowledge']['checks'][:2]], [7, 18])
        self.scoped('submit', 'TRIAL_CHANGED', edit_groups=groups, trial_sha256=wrong['trial_sha256'],
                    components=self.completed, **self.read)
        self.assertEqual(batches.sha(self.source), self.parent_hash)
        self.reissue()
        self.scoped('submit', 'TRIAL_CHANGED', edit_groups=groups, trial_sha256=good['trial_sha256'],
                    components=self.completed, **self.read)
        good = self.scoped('try_edit', edit_groups=groups, **self.read)
        receipt = self.scoped('submit', edit_groups=groups, trial_sha256=good['trial_sha256'],
                              components=self.completed, **self.read)
        feedback = self.call('brief', section='feedback', **self.region)
        self.assertEqual(feedback['children'][0]['knowledge'], good['knowledge'])
        self.assertEqual(feedback['children'][0]['candidate_sha256'], receipt['candidate_sha256'])
        bundle_file = self.workspace / '.nbtcreator/retrieval/bundles' / (self.bundle['id'] + '.json')
        bundle_file.write_bytes(bundle_file.read_bytes() + b' ')
        self.call('plan_merge', error='KNOWLEDGE_SOURCE_CHANGED',
                  **self.merge_params(self.root, self.select(receipt)))

    def new_run(self):
        current = batches.dispatch(self.workspace, 'get', dict(id=self.ids['batch_id']))
        batch = batches.dispatch(self.workspace, 'run', dict(id=self.ids['batch_id'],
            revision=current['revision'], stage='authoring'))
        self.ids['run_id'] = batch['runs'][-1]['id']

    def render(self, pack, side, output):
        command = ['node', str(ROOT / 'scripts/cli.mjs'), '--workspace', str(self.workspace),
                   *pack['render_commands'][side], '--output', str(output), '--width', '720', '--height', '480']
        result = subprocess.run(command, cwd=self.workspace, encoding='utf8', capture_output=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def study(self):
        self.prepare(with_knowledge=False)
        first = self.scoped('submit', patches=manual_patches(WRONG_SILL), components=self.completed, **self.read)
        first_merge, first_pack = self.plan_and_review(first)
        self.reissue()
        fixed = self.scoped('submit', patches=manual_patches(SILL), components=self.completed, **self.read)
        old_merge, old_pack = self.plan_and_review(fixed)
        manual_trace, self.trace = self.trace, []
        self.new_run()
        self.prepare()
        wrong = self.scoped('try_edit', edit_groups=edit_groups(WRONG_SILL), **self.read)
        self.assertFalse(wrong['ready_to_submit'])
        right = self.scoped('try_edit', edit_groups=edit_groups(SILL), **self.read)
        self.assertTrue(right['ready_to_submit'])
        result = self.scoped('submit', edit_groups=edit_groups(SILL), trial_sha256=right['trial_sha256'],
                             components=self.completed, **self.read)
        new_merge, new_pack = self.plan_and_review(result)
        self.assertEqual(new_pack['visual_knowledge_checks'], [dict(package_id=self.spec['id'], **self.checks[2])])
        self.assertEqual(old_merge['model_sha256'], new_merge['model_sha256'])
        self.assertEqual(old_merge['source_sha256'], new_merge['source_sha256'])
        self.assertEqual(batches.sha(self.source), self.parent_hash)
        output = self.workspace / 'nbt_models/window-study-renders'
        for label, pack, side in [('before', new_pack, 'before'), ('manual-first', first_pack, 'after'),
                                  ('manual-fixed', old_pack, 'after'), ('trial-fixed', new_pack, 'after')]:
            self.render(pack, side, output / label)
        evidence = dict(parent_sha256=self.parent_hash, wrong_merge=dict(first_merge, pack=first_pack['sha256']),
                        manual_merge=dict(old_merge, pack=old_pack['sha256']),
                        trial_merge=dict(new_merge, pack=new_pack['sha256']), wrong_trial=wrong, fixed_trial=right,
                        knowledge_passage=self.passage, trial_checks=self.checks, manual_trace=manual_trace,
                        trial_trace=self.trace, manual_patch_rows=len(manual_patches(SILL)), grouped_operations=5,
                        ids=self.ids, protected=PROTECTED)
        (self.workspace / 'study.json').write_bytes(protocol.canonical(evidence))
        self.call('release', **self.root)


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--study':
        fixture = WindowStudy()
        fixture.workspace_folder = Path(sys.argv[2])
        fixture.setUp()
        fixture.study()
    else:
        unittest.main()
