import assert from 'node:assert/strict'
import {spawnSync} from 'node:child_process'
import fs from 'node:fs/promises'
import {createRequire} from 'node:module'
import path from 'node:path'
import {root, skill, python} from '../../scripts/paths.mjs'
import {minimizedScreenshots} from '../support/minimized-screenshots.mjs'

const require = createRequire(path.join(skill, 'assets/viewer/package.json'))
const {_electron} = require('playwright')
const output = path.join(root, 'build', `authoring-desktop-${Date.now()}`)
const workspaceFlag = process.argv.indexOf('--supervised-workspace')
const supervised = workspaceFlag >= 0
const detailCandidate = process.argv.includes('--detail-candidate')
const reliefEvidence = process.argv.includes('--relief-evidence')
const multiviewEvidence = process.argv.includes('--multiview-evidence')
const projectedRelief = process.argv.includes('--projected-relief-evidence')
const supervisedPackage = detailCandidate ? 'detail_package' : 'live_leaf'
if (supervised && !process.argv[workspaceFlag + 1]) throw Error('缺少 --supervised-workspace 路径')
const workspace = supervised ? path.resolve(process.argv[workspaceFlag + 1]) : path.join(output, 'workspace')
const env = {...process.env, NBTCREATOR_AUTOMATION: '1', PYTHONIOENCODING: 'utf-8'}
delete env.ELECTRON_RUN_AS_NODE
let ids
if (!supervised) {
  const fixture = spawnSync(python, ['-B', path.join(root, 'tests/engine/authoring-review.py'), '--desktop-fixture', workspace],
    {cwd: root, encoding: 'utf8', env, windowsHide: true, timeout: 120000})
  assert.equal(fixture.status, 0, fixture.stdout + fixture.stderr)
  ids = JSON.parse(fixture.stdout)
  await fs.mkdir(path.join(workspace, '.nbtcreator'), {recursive: true})
  await fs.writeFile(path.join(workspace, '.nbtcreator/preferences.json'), JSON.stringify({startPage:'project', autoPreview:false}))
}

let app
const errors = []
async function launch() {
  app = await _electron.launch({executablePath: path.join(root, 'node_modules/electron/dist/electron.exe'),
    args: [root, '--workspace', workspace, '--user-data-dir', path.join(output, 'profile')], env, timeout: 60000})
  const page = await app.firstWindow()
  await minimizedScreenshots(app, page)
  page.setDefaultTimeout(45000)
  page.on('pageerror', error => errors.push(error.message))
  if (supervised) {
    await page.waitForFunction(() => window.detailControl?.state.catalogReady)
    await page.locator('button[data-workspace=project]').evaluate(node => node.click())
  }
  await page.waitForFunction(() => document.querySelector('.project-card') && !window.detailControl?.state.busy)
  await page.locator('#batch-workspaces-open').evaluate(node => node.click())
  await page.waitForFunction(() => [...document.querySelectorAll('.authoring-workflow button')].some(button => !button.disabled))
  await page.getByRole('button', {name: '读取制作运行'}).evaluate(node => node.click())
  const expected = supervised ? supervisedPackage : 'chest_batch'
  try { await page.locator(`[data-package-id="${expected}"]`).waitFor({timeout: 12000}) }
  catch (error) {
    console.error(await page.locator('.authoring-workflow').textContent().catch(() => ''))
    throw error
  }
  return page
}

async function verifySupervision() {
  const page = await launch()
  const leaf = page.locator(`[data-package-id="${supervisedPackage}"]`)
  const summary = leaf.getByText('包内监理 · 复验通过')
  await summary.evaluate(node => node.click())
  await leaf.getByText('已回传 2 / 2 个执行提案').waitFor()
  assert.equal(await leaf.locator(':scope > details > ul > li').count(), 2)
  const status = leaf.locator(':scope > details')
  if (detailCandidate) {
    assert.match(await status.textContent(), /window_worker.*已解决/s)
    assert.match(await status.textContent(), /eave_worker.*已解决/s)
    await leaf.getByText('已核验候选 · 改动 75 格').waitFor()
    await leaf.getByText('细节证据 · front · 独立目标').evaluate(node => node.click())
    const table = leaf.getByRole('table', {name: '构件轮廓和细节频带'})
    await table.waitFor()
    assert.equal(await table.locator('tbody tr').count(), 2)
    assert.match(await table.textContent(), /window.*1–2 格.*2–4 格.*4–8 格/s)
    assert.match(await table.textContent(), /eave.*覆盖.*%/s)
    if (reliefEvidence) {
      await table.getByRole('columnheader', {name: '几何起伏'}).waitFor()
      const eave = table.getByRole('row', {name: /^eave/})
      const measured = projectedRelief
        ? /1–2 格 · 匹配 · Δ 0\.000 格 · 采样线 [1-9]\d*\/[1-9]\d*/
        : /1–2 格 · 匹配 · Δ 0\.000 格 · 覆盖/
      assert.match(await eave.textContent(), measured)
    }
    if (multiviewEvidence) {
      const side = leaf.locator('details.authoring-detail-evidence').filter({hasText: '细节证据 · side · 独立目标'})
      await side.locator('summary').evaluate(node => node.click())
      const sideTable = side.getByRole('table', {name: '构件轮廓和细节频带'})
      await sideTable.getByRole('columnheader', {name: '几何起伏'}).waitFor()
      assert.equal(await sideTable.locator('tbody tr').count(), 1)
      assert.match(await sideTable.textContent(), /eave.*1–2 格.*2–4 格/s)
    }
  } else {
    assert.match(await status.textContent(), /frame_worker.*已解决/s)
    assert.match(await status.textContent(), /roof_worker.*已解决/s)
  }
  assert.deepEqual(errors, [])
  const clip = await status.evaluate(node => {
    node.scrollIntoView({block: 'center'})
    const rect = node.getBoundingClientRect()
    return {x: Math.floor(rect.x), y: Math.floor(rect.y), width: Math.ceil(rect.width), height: Math.ceil(rect.height)}
  })
  await page.screenshot({path: path.join(output, 'active-supervision.png'), clip})
  if (detailCandidate) {
    const release = JSON.parse(await fs.readFile(path.join(workspace, 'trial.json'), 'utf8'))
    await page.getByRole('button', {name: '打开制作版'}).evaluate(node => node.click())
    await page.waitForFunction(source => document.body.dataset.workspace === 'model' &&
      window.detailControl?.state.info?.source.replaceAll('\\', '/').endsWith(source), release.source)
    assert.deepEqual(errors, [])
  }
  console.log(JSON.stringify({passed: true, workflow: 'live-supervision', output}))
}

async function verifyAuthoring() {
  let page = await launch()
  const tree = '[data-package-id="root"] [data-package-id="upper"] [data-package-id="chest_batch"]'
  assert.match(await page.locator(tree).textContent(), /写区 9, 5, 2 → 12, 6, 4/)
  await page.getByRole('img', {name: 'attic arrangement'}).scrollIntoViewIfNeeded()
  await page.waitForFunction(() => document.querySelector('img[alt="attic arrangement"]')?.naturalWidth === 32)
  await app.close()
  app = null
  page = await launch()
  await page.getByRole('button', {name: '保存为可编辑制作版'}).waitFor()
  const original = await fs.readFile(path.join(workspace, 'concept.png'))
  await fs.writeFile(path.join(workspace, 'concept.png'), 'replaced')
  await page.getByRole('button', {name: '读取制作运行'}).evaluate(node => node.click())
  await page.getByText('参考图已变化，请恢复冻结图像或开启新运行。').waitFor()
  assert.equal(await page.getByRole('button', {name: '保存为可编辑制作版'}).isDisabled(), true)
  await fs.writeFile(path.join(workspace, 'concept.png'), original)
  await page.getByRole('button', {name: '读取制作运行'}).evaluate(node => node.click())
  await page.waitForFunction(() => [...document.querySelectorAll('.authoring-workflow button')]
    .some(button => button.textContent === '保存为可编辑制作版' && !button.disabled))
  await page.getByRole('button', {name: '保存为可编辑制作版'}).evaluate(node => node.click())
  await page.getByText('落盘版待出图复验').waitFor()
  await page.getByRole('button', {name: '打开制作版'}).evaluate(node => node.click())
  await page.waitForFunction(() => document.body.dataset.workspace === 'model' &&
    window.detailControl?.state.info?.source.includes('v_model_'))
  const envelope = await page.evaluate(async params => {
    const response = await fetch('/__detail__/authoring/inspect', {method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({params})})
    return response.json()
  }, ids)
  assert.equal(envelope.data.phase, 'draft_saved')
  assert.equal(envelope.data.draft.approval_created, false)
  assert.equal(envelope.data.draft.nbt_exported, false)
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({passed: true, workflow: 'authoring', output}))
}

try {
  await (supervised ? verifySupervision() : verifyAuthoring())
} finally {
  await app?.close()
}
