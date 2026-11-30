const labels = {planned: '待绑定参考图', references_bound: '待绑定制作源', baseline_bound: '制作与复验',
  review_ready: '候选审阅完成', draft_saved: '制作版已保存', pending: '待领取', claimed: '已领取',
  submitted: '已回传', checked: '已预检', adopted: '已采纳'}

function element(tag, text, className) {
  const node = document.createElement(tag)
  if (text) node.textContent = text
  if (className) node.className = className
  return node
}

const bounds = box => `${box.lo.join(', ')} → ${box.hi.join(', ')}`
const reviewLabels = {accepted: '复验通过', needs_changes: '待返工', inconclusive: '证据不足'}
const issueLabels = {open: '待处理', resolved: '已解决', inconclusive: '待复核', escalated: '已报区域负责人'}

const detailLabels = {matched: '匹配', too_little: '偏少', too_much: '偏多',
  less_relief: '起伏偏少', more_relief: '起伏偏多', different_scales: '尺度分布不同', inconclusive: '证据不足'}
const geometryLabels = {matched: '匹配', missing: '缺段', extra: '多出', shifted: '错位',
  geometry_changed: '形体有差异', appearance_only: '外观有差异', inconclusive: '证据不足'}
const referenceLabels = {target: '独立目标', concept: '概念图', baseline: '原稿'}
const bandGaps = {projection_clipped: '调整取景', lighting_mismatch: '统一光照',
  insufficient_span: '区域投影跨度不足', insufficient_shared_surface: '共同可见面积不足',
  insufficient_luminance: '表面亮度不足'}

function diagnosticPanel(detail) {
  const panel = element('details', '', 'authoring-detail-evidence')
  const kind = detail.supplemental ? `${referenceLabels[detail.reference_kind]} · 补拍` : referenceLabels[detail.reference_kind]
  panel.append(element('summary', `细节证据 · ${detail.view} · ${kind}`))
  if (detail.target_from_view) panel.append(element('p', `本次补拍沿用 ${detail.target_from_view} 的目标制作源`))
  const table = element('table')
  table.setAttribute('aria-label', '构件轮廓和细节频带')
  const head = element('thead')
  const columns = element('tr')
  const showRelief = detail.regions.some(region => region.relief || region.fine_relief)
  const headings = ['区域', '轮廓', '细节程度', '分频带变化']
  if (showRelief) headings.push(detail.geometry_surface === 'glazing' ? '几何起伏（含玻璃）' : '几何起伏')
  for (const label of headings) columns.append(element('th', label))
  head.append(columns)
  table.append(head)
  const body = element('tbody')
  for (const region of detail.regions) {
    const row = element('tr')
    const geometry = element('td', geometryLabels[region.geometry] ?? region.geometry)
    const local = region.local_alignment
    if (local?.multiple_offsets) geometry.append(element('p', '同一区域内有多处独立位移'))
    for (const movement of local?.translations ?? []) {
      const from = movement.reference_blocks?.lo
      const position = from ? ` · 参考块位 ${from.join(', ')}` : ''
      const sight = movement.visual_confirmation === 'confirmed' ? '' : ' · 模型已确认，实图轮廓未完整确认'
      geometry.append(element('p', `局部位移 ${movement.world_blocks.join(', ')} 格${position}${sight}`))
    }
    const fixture = region.fixture_visibility
    const outline = region.wall_outline_visibility
    const coverage = [[region.change_visibility,'格'],[region.shape_visibility,'个半格单元'],
      [fixture,'个薄件差异盒'],[outline,'个石墙轮廓差异盒']]
    for (const [visibility, unit] of coverage) {
      if (visibility?.added.total) geometry.append(element('p', `新增 ${visibility.added.visible}/${visibility.added.total} ${unit}入镜`))
      if (visibility?.removed.total) geometry.append(element('p', `移除 ${visibility.removed.visible}/${visibility.removed.total} ${unit}在原稿入镜`))
    }
    const volume = region.fixture_volume
    if (volume?.added_half_cells || volume?.removed_half_cells) geometry.append(element('p',
      `薄件占用量 · 新增 ${volume.added_half_cells} · 移除 ${volume.removed_half_cells} 个半格体积`))
    if (coverage.some(([visibility]) => visibility?.status === 'unseen')) geometry.append(element('p', '变动未入镜，需换机位复核'))
    if (fixture?.first_unseen_position) geometry.append(element('p', `薄件未观测位置 ${fixture.first_unseen_position.join(', ')}`))
    if (fixture?.first_unverified_position) geometry.append(element('p',
      `薄件形状待核实 ${fixture.unverified_positions} 格 · 位置 ${fixture.first_unverified_position.join(', ')}`))
    if (outline?.first_unverified_position) geometry.append(element('p',
      `石墙轮廓待核实 ${outline.unverified_positions} 格 · 位置 ${outline.first_unverified_position.join(', ')}`))
    const projected = region.projected_detail_level
    const level = projected ? `可测频带 ${projected.filter(band => band.status === 'measured').length}/${projected.length}`
      : detailLabels[region.status] ?? region.status
    row.append(element('th', region.id), geometry, element('td', level))
    const bands = element('td')
    if (region.projection_clipped) bands.append(element('p', '区域部分超出取景范围，仅供复核'))
    if (region.basis === 'concept_lighting_unverified') bands.append(element('p', '概念图光照待核验'))
    const evidenceBands = projected ?? region.bands
    if (!evidenceBands.length) bands.append(element('p', '本次没有可比较频带'))
    for (const band of evidenceBands) {
      const scale = band.scale_blocks.join('–')
      const value = band.delta === null ? '' : ` · Δ ${band.delta > 0 ? '+' : ''}${band.delta.toFixed(3)}`
      const status = projected ? bandGaps[band.coverage_gap] ?? '已量测' : detailLabels[band.status] ?? band.status
      const samples = projected && band.eligible_samples ? ` · ${band.samples}/${band.eligible_samples} 个样本` : ''
      const coverage = !projected || band.eligible_samples ? ` · 覆盖 ${Math.round(band.coverage * 100)}%` : ''
      bands.append(element('p', `${scale} 格 · ${status}${value}${samples}${coverage}`))
    }
    row.append(bands)
    if (showRelief) {
      const depths = element('td')
      for (const band of [...(region.fine_relief?.bands ?? []), ...(region.relief?.bands ?? [])]) {
        const scale = band.scale_blocks.join('–')
        const delta = band.delta_blocks
        const value = delta === null ? '' : ` · Δ ${delta > 0 ? '+' : ''}${delta.toFixed(3)} 格`
        const location = band.candidate_block ? ` · 方块 ${band.candidate_block.join(', ')}` : ''
        const percentage = `${Math.round(band.coverage * 100)}%`
        const coverage = band.eligible_samples === undefined ? `覆盖 ${percentage}`
          : `采样线 ${band.samples}/${band.eligible_samples} · ${percentage}`
        const gap = band.coverage_gap === 'insufficient_pixel_span' ? ' · 像素分辨率不足'
          : band.coverage_gap === 'insufficient_span' ? ' · 区域内跨度不足'
            : band.coverage_gap === 'insufficient_shared_surface' ? ' · 共同可见样本不足' : ''
        depths.append(element('p', `${scale} 格 · ${detailLabels[band.status] ?? band.status}${value} · ${coverage}${gap}${location}`))
      }
      row.append(depths)
    }
    body.append(row)
  }
  table.append(body)
  const scroll = element('div', '', 'authoring-detail-table')
  scroll.append(table)
  panel.append(scroll)
  return panel
}

function jointVisibilityPanel(visibility) {
  const panel = element('details')
  panel.append(element('summary', '多机位入镜'))
  for (const region of visibility.regions) {
    const unit = {half: '个半格单元', fixture: '个薄件差异盒', wall_outline: '个石墙轮廓差异盒'}[region.channel] ?? '格'
    const type = region.surface === 'glazing' ? ' · 含玻璃' : ''
    panel.append(element('h5', `${region.id} · ${referenceLabels[region.reference_kind]}${type}`))
    for (const [key, label] of [['added', '新增'], ['removed', '移除']]) {
      const group = region[key]
      if (!group.total) continue
      panel.append(element('p', `联合入镜 · ${label} ${group.visible}/${group.total} ${unit}`))
      if (group.unseen_examples.length) {
        const points = group.unseen_examples.map(point => {
          const position = `(${(point.position ?? point).join(', ')})`
          if (point.half) return `${position} 半格 (${point.half.join(', ')})`
          if (point.box) return `${position} 格内盒 (${point.box.join(', ')})`
          return position
        })
        panel.append(element('p', `仍未入镜示例 · ${points.join('、')}`))
      }
    }
    if (region.preferred_views.length) {
      const views = region.preferred_views.map(view => `${view.view} +${view.added + view.removed}`)
      panel.append(element('p', `保住已见范围的最少机位 · ${views.join(' → ')}`))
    }
  }
  return panel
}

function supervisionPanel(team) {
  const panel = element('details')
  const currentReview = team.review?.current ? team.review : null
  const heading = team.status === 'expired' ? '租约失效'
    : team.evidence_status === 'changed' ? '实图或诊断证据已变化'
      : currentReview ? reviewLabels[currentReview.status] : team.checkpoint ? '待登记复验' : '待合并检查点'
  panel.append(element('summary', `包内监理 · ${heading}`))
  const proposed = team.tasks.filter(task => task.proposal_sha256).length
  panel.append(element('p', `已回传 ${proposed} / ${team.tasks.length} 个执行提案`))
  if (team.checkpoint && team.evidence_status === 'verified') {
    panel.append(element('p', `已核验候选 · 改动 ${team.checkpoint.changed_positions} 格`))
    if (team.detail) {
      if (team.detail.joint_visibility) panel.append(jointVisibilityPanel(team.detail.joint_visibility))
      for (const detail of team.detail.views ?? [team.detail]) panel.append(diagnosticPanel(detail))
    }
  }
  if (team.issues.length) {
    const list = element('ul')
    for (const issue of team.issues) {
      const stale = !issue.current
      list.append(element('li', `${issue.owner} · ${issue.pos.join(', ')} · ${issue.note} · ${issueLabels[issue.state]}${stale ? '（旧候选）' : ''}`))
    }
    panel.append(list)
  }
  return panel
}

function image(row, label) {
  const area = element('figure')
  if (row.url) {
    const img = element('img')
    img.src = row.url
    img.alt = label
    img.loading = 'lazy'
    img.addEventListener('error', () => img.replaceWith(element('p', '图像已变化或无法读取')))
    area.append(img)
  }
  area.append(element('figcaption', label))
  return area
}

function drawPackages(run) {
  const nodes = new Map(run.packages.map(pack => [pack.id, element('li')]))
  const tree = element('ul', '', 'authoring-package-tree')
  for (const pack of run.packages) {
    const node = nodes.get(pack.id)
    node.dataset.packageId = pack.id
    node.append(element('strong', `${pack.id} · ${labels[pack.status] ?? pack.status}`))
    if (pack.write_boxes.length) node.append(element('p', `写区 ${pack.write_boxes.map(bounds).join(' / ')}`))
    if (pack.depth > 1 && pack.read_boxes.length) node.append(element('p', `读取 ${pack.read_boxes.map(bounds).join(' / ')}`))
    if (pack.protected_boxes.length) node.append(element('p', `保护 ${pack.protected_boxes.map(bounds).join(' / ')}`))
    if (pack.components?.length) node.append(element('p', pack.components.map(row => `${row.id} · ${row.intent}`).join(' / ')))
    if (pack.supervision) node.append(supervisionPanel(pack.supervision))
    node.append(element('ul'))
  }
  for (const pack of run.packages) {
    const parent = nodes.get(pack.parent_id)
    const container = parent?.lastChild ?? tree
    container.append(nodes.get(pack.id))
  }
  return tree
}

export function mountAuthoringWorkflow(detail, task, {api, button, openDraft, getDraft}) {
  const attempts = task.runs ?? []
  if (!attempts.length) return
  const section = element('section', '', 'authoring-workflow')
  section.append(element('h4', '参考图与分区建模'))
  const actions = element('div', '', 'batch-link-actions')
  const body = element('div')
  section.append(actions, body)
  detail.append(section)

  for (const attempt of attempts.filter(row => row.stage === 'authoring')) {
    const command = async (method, params, requestId = crypto.randomUUID()) => {
      const reply = await api(`authoring/${method}`, {request_id: requestId,
        params: {batch_id: task.id, run_id: attempt.id, ...params}})
      if (!reply.ok) {
        const error = reply.error
        throw Object.assign(new Error(error.message), {code: error.code, details: error.details})
      }
      return reply.data
    }

    async function withLead(run, action) {
      const packageRevision = run.packages.find(pack => pack.id === 'root').revision
      const claim = await command('claim', {package_id: 'root', package_revision: packageRevision, owner: '桌面工作台'})
      const lease = {package_id: 'root', package_revision: packageRevision, lease_token: claim.lease_token, fence: claim.lease.fence}
      try { return await action(lease) }
      finally { await command('release', lease).catch(() => {}) }
    }

    async function load() {
      body.replaceChildren(element('p', '正在读取制作运行…'))
      try { draw(await command('inspect', {view: 'full'})) }
      catch (error) { body.replaceChildren(element('p', error.message)) }
    }

    function draw(run) {
      body.replaceChildren(element('p', `${labels[run.phase] ?? run.phase} · ${run.task}`))
      const stale = new Set(run.reference_issues.map(row => row.id))
      if (stale.size) body.append(element('p', '参考图已变化，请恢复冻结图像或开启新运行。', 'authoring-conflict'))
      for (const row of run.references?.images ?? []) {
        body.append(image(row, `${row.role}${stale.has(row.id) ? ' · 已失效' : ''}`))
      }
      if (run.spaces.length) {
        const spaces = element('ul')
        for (const room of run.spaces) spaces.append(element('li', `${room.id} · ${room.purpose} · ${bounds(room.box)}`))
        body.append(spaces)
      }
      if (run.packages.length) body.append(drawPackages(run))
      const failure = element('p', '', 'authoring-conflict')
      failure.setAttribute('role', 'status')
      body.append(failure)
      const root = run.packages.find(pack => pack.id === 'root')
      const candidates = run.packages.filter(pack => ['submitted', 'checked'].includes(pack.status))
        .map(pack => ({package_id: pack.id, sha256: pack.candidate_sha256}))
      const disabled = Boolean(stale.size || root?.status !== 'pending')
      const execute = action => async () => {
        try { await action() }
        catch (error) {
          const positions = error.details?.dependencies ?? error.details?.conflicts
          failure.textContent = positions?.length ? `${error.message} ${JSON.stringify(positions.slice(0, 8))}` : error.message
        }
      }
      if (!run.draft && candidates.length) {
        body.append(button('预检全部已回传工作包', execute(async () => {
          await withLead(run, lease => command('plan_merge', {...lease, run_revision: run.revision,
            parent_source_sha256: run.baseline.source_sha256, candidates}))
          await load()
        }), {disabled}))
      }
      for (const merge of run.merges) {
        const card = element('article', '', 'batch-linked-item')
        card.append(element('strong', `合模候选 · ${merge.difference.changed_blocks} 格`))
        const reviews = run.reviews.filter(row => row.merge_sha256 === merge.merge_sha256)
        const candidate = reviews.filter(row => row.target === 'candidate').sort((a,b) => b.run_revision - a.run_revision)[0]
        const draftReview = reviews.filter(row => row.target === 'draft').sort((a,b) => b.run_revision - a.run_revision)[0]
        const shown = draftReview ?? candidate
        if (shown) {
          if (shown.missing_rooms.length) card.append(element('p', `待复验空间 ${shown.missing_rooms.join('、')}`))
          for (const issue of shown.issues) card.append(element('p', `${issue.id} · ${issue.text}`))
          const pair = element('div', '', 'authoring-images')
          for (const row of shown.observations) {
            pair.append(image(shown.renders.before.images[row.view], `${row.view} · ${row.before}`),
              image(shown.renders.after.images[row.view], `${row.view} · ${row.after}`))
          }
          card.append(pair)
        } else card.append(element('p', '待登记实景观察'))
        if (run.phase === 'review_ready' && candidate?.ready) {
          card.append(button('保存为可编辑制作版', execute(async () => {
            await withLead(run, lease => command('save_draft', {...lease, run_revision: run.revision,
              parent_source_sha256: run.baseline.source_sha256, candidates: merge.candidates,
              merge_sha256: merge.merge_sha256, review_sha256: candidate.sha256}))
            await load()
          }), {disabled}))
        }
        body.append(card)
      }
      if (run.draft) {
        const source = getDraft(run.draft.absolute_source) ?? {source: run.draft.absolute_source,
          name_zh: task.name, object_name: task.name, relative_path: run.draft.source, unverified: true}
        body.append(element('p', run.draft.source), element('p', run.draft.visual_review === 'pending' ? '落盘版待出图复验' : '已有落盘版实景观察'))
        if (source) body.append(button('打开制作版', () => openDraft(source)))
      }
    }
    actions.append(button(attempts.length === 1 ? '读取制作运行' : `读取运行 ${attempt.id.slice(0, 8)}`, load))
  }
  if (!actions.childElementCount) section.remove()
}
