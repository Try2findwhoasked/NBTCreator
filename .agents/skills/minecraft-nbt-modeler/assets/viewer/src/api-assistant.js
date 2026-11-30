import './selection-edit.css'
import {linkRange} from './range-control.js'
import {componentPresets} from './components/component-presets.js'
import {requestAI,previewAI,cancelAI} from './ai-request.js'
import {previewKnowledge,externalSummaries} from './knowledge/knowledge-preview.js'
import {initInternalAISettings} from './knowledge/internal-ai-settings.js'
import {validateAICandidate} from './ai-candidate.mjs'
import {previewRepair} from './target-preview-repair.js'
import {initAPIAdvanced} from './api-advanced.js'
export function initApiAssistant(hooks){
 const $=id=>document.getElementById(id),dialog=document.createElement('dialog');dialog.id='api-dialog';dialog.className='api-dialog'
 dialog.innerHTML=`<div class="ai-heading"><div><small>OPTIONAL CONNECTION</small><h2>AI 与知识库</h2><p>设置编写提示词和辅助建造所用的 AI，选择参考资料与设计偏好。</p></div><button type="button" id="close-api" aria-label="关闭 AI 助手">关闭</button></div>
 <div class="ai-layout"><section class="ai-config"><h3>连接设置</h3><label class="inline"><input id="api-enabled" type="checkbox">启用 AI 连接</label><label>服务<select id="api-provider"><option value="deepseek">DeepSeek</option><option value="compatible">兼容 Chat Completions 接口</option></select></label><label>服务地址<input id="api-base" type="url" placeholder="https://api.deepseek.com"></label><label>模型名称<input id="api-model" list="api-model-list"><datalist id="api-model-list"></datalist></label><label>访问密钥<input id="api-key" type="password" autocomplete="off" placeholder="留空继续使用已保存的密钥"></label><label class="inline"><input id="api-json" type="checkbox" checked>结构任务使用 JSON 模式</label><label>同时生成的任务数<select id="api-concurrency"><option value="1">1 · 依次生成</option><option value="2">2 · 推荐</option><option value="3">3</option><option value="4">4</option></select></label><p class="muted">多个提示词可同时编写；同一建筑的采用和保存仍依次进行。</p><div class="ai-buttons"><button id="api-save" class="primary" type="button">保存连接</button><button id="api-models" type="button">连接测试与模型列表</button><button id="api-clear" type="button">移除密钥</button></div><p id="api-key-state" class="muted"></p><p class="muted">点击测试或生成时才会连接服务。访问密钥加密保存在本机，不会随建筑或参数文件导出。</p></section>
 <section class="ai-task"><div class="ai-task-heading"><h3>本次任务</h3><select id="ai-mode" aria-label="AI 任务类型"><option value="prompt">编写完整提示词</option><option value="small_structure">AI 添加小型结构</option><option value="structure">局部编辑 / 精确换块</option><option value="selection_edit">选区自然语言工具编辑</option></select></div><label id="ai-small-field">构件参考<select id="ai-small-kind"><option>石柱 / 支承构件</option><option>拱门 / 门框</option><option>台阶 / 楼梯</option><option>小型平台 / 桥段</option><option>矮墙 / 护栏</option></select></label><label>希望完成什么<textarea id="ai-instruction" rows="5" maxlength="12000" placeholder="例如：整理一份废弃石构工坊的建模提示词，强调梁端承托、地板分区和墙面收口。"></textarea></label><p id="ai-context" class="muted">AI 会收到本次要求、建筑尺寸、选区和材质摘要。仅在工作流开启截图时发送预览图；本地路径和评论不会自动发送。</p><div class="ai-buttons"><button id="ai-generate" type="button" class="primary">生成建议</button><button id="ai-cancel" type="button" disabled>终止生成</button></div><p id="ai-status" role="status"></p><textarea id="ai-result" readonly rows="12" aria-label="AI 生成结果" placeholder="结果显示在这里，不会自动修改建筑。"></textarea><div class="ai-buttons"><button id="ai-copy" type="button" disabled>复制结果</button><button id="ai-download" type="button" disabled>下载结果</button><button id="ai-apply" type="button" class="primary" disabled>载入参数并预览</button></div><p class="muted">先选择构件或编辑方式，再说明尺寸、材质和用途。采用建议后只更新预览；保护区和改动上限仍生效。满意后请另存新版本。</p></section></div>`
 document.body.append(dialog)
 const advancedAPI=initAPIAdvanced(dialog.querySelector('.ai-config'))
 const editPanel=document.createElement('section');editPanel.id='ai-selection-panel';editPanel.hidden=true;editPanel.innerHTML='<p>用自然语言描述选区内的修改，支持共用建模工具。生成前更新现有参数预览，并发送完整选区摘要；按XYZ体积包含所有图层，剖切只影响观察。最多65536格，过大时请缩小范围。</p><div class="selection-shape-actions"><button id="ai-edit-pick" type="button">框选</button><button id="ai-edit-add" type="button">加入范围</button><button id="ai-edit-subtract" type="button">扣除范围</button></div><label class="inline"><input id="ai-edit-overwrite" type="checkbox" checked>允许修改选区内已有方块</label><p>保护区和最多允许修改的方块数仍然生效。勾选的步骤会加入工具序列，全部建议保留供参考；采用并预览后可从操作历史撤销。</p><p id="ai-edit-summary" role="status"></p><ol id="ai-edit-steps"></ol>'; $('ai-context').after(editPanel);
 for(const [id,mode] of [['ai-edit-pick','replace'],['ai-edit-add','add'],['ai-edit-subtract','subtract']]){
  $(id).onclick=async()=>{try{await hooks.pickEditRegion(mode)}catch(error){message(error.message,true)}}
 }
 const referenceButton=document.createElement('button');referenceButton.id='ai-references';referenceButton.type='button';referenceButton.textContent='检索本地参考';$('ai-generate').after(referenceButton);const referenceSources=document.createElement('div');referenceSources.id='ai-reference-sources';referenceSources.className='ai-reference-sources';$('ai-result').before(referenceSources);referenceButton.onclick=()=>window.nbtReferencePicker.open({workflow:$('ai-mode').value,query:$('ai-instruction').value}).catch(error=>message(error.message,true))
 const referenceSelection=document.createElement('p');referenceSelection.className='muted';referenceSelection.id='ai-reference-selection';referenceButton.after(referenceSelection);const refreshReferences=()=>{const items=window.nbtReferencePicker?.summary($('ai-mode').value)??[];referenceSelection.textContent=items.length?'已选参考：'+items.map(item=>item.label).join('、'):'可选择本地参考资料，帮助 AI 理解本次要求。'};window.addEventListener('nbt-reference-change',refreshReferences);refreshReferences()
 const baseContextText=$('ai-context').textContent
 function reviewEdit(){refreshReferences();editPanel.hidden=$('ai-mode').value!=='selection_edit';$('ai-context').textContent=editPanel.hidden?baseContextText:'发送内容：本次要求与当前选区的完整方块、材质和墙层摘要；坐标相对选区起点。不发送选区外方块、本地路径或评论。图片仅在此工作流启用截图时发送。';$('ai-edit-steps').replaceChildren();$('ai-edit-summary').textContent=result?.mode==='selection_edit'?result.summary:'';if(result?.mode!=='selection_edit')return;for(const [i,op]of result.settings_patch.operations.entries()){const li=document.createElement('li'),label=document.createElement('label'),check=document.createElement('input');check.type='checkbox';check.checked=op.enabled!==false;check.dataset.editStep=i;check.onchange=()=>{op.enabled=check.checked;$('ai-result').value=JSON.stringify({summary:result.summary,settings_patch:result.settings_patch},null,2);changed();syncControls()};label.append(check,document.createTextNode((i+1)+'. '+(op.label||op.kind)+' · '+op.kind));li.append(label);$('ai-edit-steps').append(li)}}
 const presets=$('ai-small-kind');presets.replaceChildren();for(const [group,names]of Object.entries(componentPresets)){const section=document.createElement('optgroup');section.label=group;for(const name of names){const option=document.createElement('option');option.textContent=name;section.append(option)}presets.append(section)}
 const configStatus=document.createElement('p');configStatus.id='api-config-status';configStatus.setAttribute('role','status');dialog.querySelector('.ai-config').append(configStatus)
 const task=dialog.querySelector('.ai-task');$('ai-model-panel').append(task);$('ai-mode').value='small_structure';$('ai-instruction').placeholder='可直接选构件并生成；也可补充风格、材质和用途。例如：石柱顶部加柱头，保留通路。'
 const placement=document.createElement('div');placement.innerHTML='<button id="ai-pick-placement" type="button">3D 选点放置</button><label>放置范围 XYZ（格）<span class="two"><input id="ai-place-width" type="number" min="1" max="64" value="7" aria-label="放置宽度"><input id="ai-place-height" type="number" min="1" max="64" value="8" aria-label="放置高度"><input id="ai-place-depth" type="number" min="1" max="64" value="7" aria-label="放置深度"></span></label><p id="ai-placement-status" class="muted">点击建筑表面确定放置中心，范围框会同步更新；左键拖动仍可旋转。也可使用修改范围中的现有选区。</p>'
 $('ai-small-field').after(placement)
 const overwrite=document.createElement('label');overwrite.className='inline';overwrite.innerHTML='<input id="ai-allow-overwrite" type="checkbox">允许AI构件覆盖现有方块';const overwriteHelp=document.createElement('p');overwriteHelp.className='muted';overwriteHelp.textContent='默认关闭；打开后仅覆盖AI步骤触及的位置，不清空整块选区，仍保留保护区和改动预算。';placement.append(overwrite,overwriteHelp);const clip=document.createElement('label');clip.innerHTML='<input id="ai-skip-protected" type="checkbox" checked>自动移除建议中与保护区冲突的方块（保留保护区原状）';placement.append(clip)
 const newRange=document.createElement('button');newRange.id='ai-pick-new-range';newRange.type='button';newRange.textContent='另选范围生成新构件';placement.append(newRange)
 $('ai-pick-placement').onclick=async()=>{try{const size=['width','height','depth'].map(k=>Number($('ai-place-'+k).value));if(!size.every(v=>Number.isInteger(v)&&v>0&&v<=64))throw Error('放置尺寸须为1到64格整数');await hooks.pickPlacement(size,true);message(hooks.componentState?.()?'请点击表面放置最近构件，随后自动刷新3D':'请在3D中点击生成范围的放置表面')}catch(e){message(e.message,true)}}
 $('ai-pick-new-range').onclick=async()=>{try{const size=['width','height','depth'].map(k=>Number($('ai-place-'+k).value));if(!size.every(v=>Number.isInteger(v)&&v>0&&v<=64))throw Error('放置尺寸须为1到64格整数');await hooks.pickPlacement(size,false);message('请选择新构件的生成范围；现有构件保留')}catch(e){message(e.message,true)}}
 const generatePreview=document.createElement('button');generatePreview.id='ai-generate-preview';generatePreview.type='button';generatePreview.className='primary';generatePreview.textContent='生成并立即预览';$('ai-generate').after(generatePreview)
 const movement=document.createElement('details');movement.className='ai-component-movement';movement.innerHTML=`<summary>整体移动与旋转最近生成的 AI 构件</summary><p class="muted">相对于生成位置调整，绕整组构件包围盒左下角旋转；按90°对齐方块。拖动滑块选择数值，再点击预览。</p><div class="two">${['x','y','z'].map(axis=>`<label>${axis.toUpperCase()} 偏移<input id="ai-move-${axis}" type="number" value="0" step="1"><input id="ai-move-${axis}-slider" type="range" step="1" min="-64" max="64" value="0" aria-label="AI构件${axis.toUpperCase()}偏移滑块"></label>`).join('')}</div><label>绕 Y 轴旋转<select id="ai-rotate-turns"><option value="0">0°</option><option value="1">90°</option><option value="2">180°</option><option value="3">270°</option></select><input id="ai-rotate-slider" type="range" min="0" max="3" step="1" value="0" aria-label="AI构件旋转滑块"></label><button id="ai-move-preview" type="button">移动 / 旋转并预览</button><p class="muted">XYZ 与旋转都归零可恢复初始状态。朝向和水平轴随旋转更新；暂不支持旋转的方块状态会提示。边界、保护与预算继续生效。</p>`
 $('ai-result').after(movement)
 const movementSync=['x','y','z'].map((axis,i)=>linkRange($('ai-move-'+axis),$('ai-move-'+axis+'-slider'),()=>{const c=hooks.componentState?.();if(!c)return [-64,64];const b=c.base_bounds,shape=b.hi.map((n,j)=>n-b.lo[j]+1);if(Number($('ai-rotate-turns').value)%2)[shape[0],shape[2]]=[shape[2],shape[0]];return [-b.lo[i],c.size[i]-b.lo[i]-shape[i]]}))
 $('ai-rotate-slider').oninput=()=>{$('ai-rotate-turns').value=$('ai-rotate-slider').value;movementSync.forEach(sync=>sync())}
 $('ai-rotate-turns').onchange=()=>{$('ai-rotate-slider').value=$('ai-rotate-turns').value;movementSync.forEach(sync=>sync())}

 const viewDetails=document.createElement('div');viewDetails.innerHTML='<p id="ai-component-name"></p><button type="button" id="ai-view-component" disabled>查看构件视角</button><details><summary>构件视角参数</summary><pre id="ai-component-view-details"></pre></details>';movement.prepend(viewDetails)
 $('ai-view-component').onclick=async()=>{try{await hooks.focusComponent();message('已切换到构件观察视角')}catch(error){message(error.message,true)}}
 const adopt=document.createElement('details');adopt.innerHTML='<summary>从已有工具步骤恢复构件</summary><p class="muted">旧版本草稿没有构件记录时，选择这组构件的首尾步骤。只建立移动记录，不修改建筑。</p><label>第一步<select id="ai-group-first"></select></label><label>最后一步<select id="ai-group-last"></select></label><button id="ai-group-adopt" type="button">设为最近构件</button>';movement.append(adopt);adopt.ontoggle=()=>{if(adopt.open){const choices=hooks.operationChoices?.()??[];for(const id of ['ai-group-first','ai-group-last']){$(id).replaceChildren(...choices.map(item=>{const option=document.createElement('option');option.value=item.index;option.textContent=(item.index+1)+'. '+item.label;return option}))}if(choices.length)$('ai-group-last').value=choices.at(-1).index}};$('ai-group-adopt').onclick=()=>{try{hooks.adoptComponent(Number($('ai-group-first').value),Number($('ai-group-last').value));message('已有步骤已设为最近构件；XYZ 偏移以当前位置为起点')}catch(error){message(error.message,true)}}
 $('ai-move-preview').onclick=async()=>{if(running)return;try{locked(true);const offset=['x','y','z'].map(k=>Number($('ai-move-'+k).value));message('正在移动、旋转构件并计算预览…');await previewAI(componentResult,()=>hooks.moveComponent(offset,$('ai-allow-overwrite').checked,Number($('ai-rotate-turns').value)));message('最近一组AI构件已移动 / 旋转并更新预览；尚未导出')}catch(e){message(e.message,true)}finally{locked(false)}}
 let componentResult=null
 let immediate=false
 generatePreview.onclick=async()=>{immediate=true;try{await $('ai-generate').onclick()}finally{immediate=false}}
 const knowledge=document.createElement('section');knowledge.className='knowledge-config';knowledge.innerHTML='<h3>外部 Agent 的参考资料</h3><p class="muted">自定义资料供当前工作区的外部 Agent 读取。内置 API 的资料授权在「软件内的 AI」设置。</p><div class="ai-buttons"><button type="button" id="knowledge-import">导入资料</button><button type="button" id="knowledge-sync">重新同步助手入口</button><button type="button" id="knowledge-folder">打开配置目录</button></div><p id="knowledge-status" role="status"></p><h4>自定义资料</h4><div id="custom-knowledge-list"></div><div id="knowledge-groups"></div>'
 const entryPreview=document.createElement('button');entryPreview.type='button';entryPreview.textContent='查看助手使用说明';entryPreview.onclick=()=>previewKnowledge({scope:'external',entry:true});knowledge.prepend(entryPreview)
 const agentPreview=document.createElement('button');agentPreview.id='external-agent-entry-preview';agentPreview.type='button';agentPreview.textContent='查看 Agent 触发 Skill';agentPreview.onclick=()=>previewKnowledge({scope:'external',entry:'agent'});entryPreview.after(agentPreview)
 dialog.querySelector('.ai-layout').append(knowledge)
 initInternalAISettings(dialog,knowledge)
 async function editExternal(action,id,options={}){
  try{await window.nbtDesktop.exposureEdit({action,id,...options});await refreshKnowledge()}
  catch(error){$('knowledge-status').textContent=error.message}
 }
 $('knowledge-import').onclick=()=>editExternal('import')
 $('knowledge-sync').onclick=()=>editExternal('sync')
 $('knowledge-folder').onclick=async()=>{try{const error=await window.nbtDesktop.settingsOpenFolder('config');if(error)$('knowledge-status').textContent=error}catch(error){$('knowledge-status').textContent=error.message}}
 async function refreshKnowledge(){
  if(!window.nbtDesktop?.exposureConfig){$('knowledge-status').textContent='查看对外资料需要 Electron 桌面版';return}
  try{
   const config=await window.nbtDesktop.exposureConfig(),custom=config.custom_knowledge??[]
   if(config.error)throw Error('检查配置目录下的 skill-exposure.json 后重新同步。'+config.error)
   const recoveryButton=(label,setting,row)=>{
    const control=document.createElement('button');control.type='button';control.textContent=label
    control.onclick=()=>editExternal('recover',undefined,{setting,row,sha256:config.config_sha256})
    return control
   }
   if(config.config_error){
    $('knowledge-status').textContent=config.config_error+'。可在配置目录修正原文件，或备份原件后重新选择阅读范围。'
    $('custom-knowledge-list').replaceChildren(recoveryButton('备份原配置并仅启用核心资料','reset-core'))
    $('knowledge-groups').replaceChildren()
    return
   }
   const button=(label,input)=>{const item=document.createElement('button');item.type='button';item.textContent=label;item.onclick=()=>previewKnowledge({scope:'external',...input});return item}
   const issues=new Map((config.custom_issues??[]).map(item=>[item.id,item.error]))
   $('custom-knowledge-list').replaceChildren(...custom.map(item=>{
    const row=document.createElement('article'),info=document.createElement('p'),actions=document.createElement('div')
    const issue=issues.get(item.id)
    row.className='knowledge-description';row.dataset.knowledgeId=item.id;actions.className='ai-buttons'
    info.textContent=[item.label||item.id,item.enabled?'已启用':'已停用',issue&&item.path,issue].filter(Boolean).join(' · ')
    const edit=(label,action)=>{const control=document.createElement('button');control.type='button';control.textContent=label;control.onclick=()=>editExternal(action,item.id);return control}
    if(!issue)actions.append(button('查看正文',{id:item.id}))
    if(item.enabled||!issue)actions.append(edit(item.enabled?'停用':'启用',item.enabled?'disable':'enable'))
    actions.append(edit('移除登记','remove'));row.append(info,actions);return row
   }))
   for(const issue of config.registration_issues??[]){
    const row=document.createElement('article'),info=document.createElement('p')
    row.className='knowledge-description';info.textContent=issue.label+' · '+issue.error
    row.append(info,recoveryButton('从原文件恢复为停用资料','restore',issue.row),recoveryButton('备份并移除坏登记','remove',issue.row))
    $('custom-knowledge-list').append(row)
   }
   if(!custom.length&&!config.registration_issues?.length)$('custom-knowledge-list').textContent='当前没有自定义资料。'
   const groups=config.groups.filter(group=>config.enabled_groups.includes(group.id))
   $('knowledge-groups').replaceChildren(...groups.map(group=>{
    const card=document.createElement('article'),label=document.createElement('strong'),summary=document.createElement('p'),files=document.createElement('details'),heading=document.createElement('summary')
    card.className='knowledge-description';card.dataset.knowledgeGroup=group.id;label.textContent=group.label
    summary.textContent=externalSummaries[group.id]||'当前知识组的参考文档'
    heading.textContent=`${group.files.length} 份文档 · 查看内容`;files.append(heading,...group.files.map(file=>button(file,{group:group.id,file})))
    card.append(label,summary,files);return card
   }))
   const syncStatus={interrupted:'上次资料同步未完成，请重试同步。',changed:'工作区资料与生效版本有差异，请重新同步。',unsynced:'当前工作区的外部助手资料尚未同步。'}
   $('knowledge-status').textContent=config.notice||syncStatus[config.sync?.state]||`工作区资料已同步，助手可读取 ${groups.length} 类参考资料，${issues.size+(config.registration_issues?.length??0)} 份自定义资料待修复。`
  }catch(error){$('custom-knowledge-list').replaceChildren();$('knowledge-groups').replaceChildren();$('knowledge-status').textContent=error.message}
 }

 let result=null,binding=null,running=false,generation=0
 let targetFailure=null,originalRequest=null,resultPolicy=null,repairAttempts=0
 const repairButton=document.createElement('button');repairButton.type='button';repairButton.id='ai-target-repair';repairButton.hidden=true
 repairButton.textContent='修复失败步骤并重新预览';$('ai-apply').after(repairButton)
 const placementOptions=()=>({overwrite:result.mode==='selection_edit'?$('ai-edit-overwrite').checked:$('ai-allow-overwrite').checked,
  skipProtected:result.mode==='small_structure'&&$('ai-skip-protected').checked})
 function matchesFailure(){
  return repairAttempts<2&&targetFailure&&bindingCurrent()&&JSON.stringify(result.settings_patch)===targetFailure.patch&&
   JSON.stringify(placementOptions())===targetFailure.options
 }
 async function applyResult(){
  const epoch=generation,check=()=>{if(epoch!==generation)throw new DOMException('预览已取消','AbortError')}
  const options=placementOptions()
  if(resultPolicy&&resultPolicy.options!==JSON.stringify(options))throw Error('覆盖或保护裁剪设置已变化，请重新生成候选')
  try{
   await previewAI(result,()=>hooks.apply(result.settings_patch,{mode:result.mode,summary:result.summary,...options,
    presentation:{structure_name:result.structure_name,camera:result.camera},guard:{policy:resultPolicy?.sha256,check}}))
   targetFailure=null
  }catch(error){
   targetFailure=originalRequest&&error.targetFailure&&bindingCurrent()?{issue:error.targetFailure,
    patch:JSON.stringify(result.settings_patch),options:JSON.stringify(options)}:null
   throw error
  }finally{repairButton.hidden=!matchesFailure()}
 }
 repairButton.onclick=async()=>{
  if(running||!matchesFailure())return
  const failure=targetFailure,epoch=++generation,check=()=>{if(epoch!==generation||!bindingCurrent()||failure!==targetFailure||
   failure.patch!==JSON.stringify(result.settings_patch)||failure.options!==JSON.stringify(placementOptions()))throw Error('修复已取消或候选发生变化')}
  try{
   locked(true);repairButton.disabled=true;message('正在读取当前选区并请求失败步骤修复…')
   const options=placementOptions(),context=result.mode==='selection_edit'?await hooks.selectionContext(options.overwrite):hooks.context()
   check()
   const preview_repair=previewRepair(result,failure.issue,context,JSON.parse(binding).source_sha256,options)
   repairAttempts++
   const repaired=await requestAI({mode:result.mode,instruction:originalRequest,context,preview_repair},hooks.captureViewport,{scope:'model-editor'})
   check();result=repaired;resultPolicy={sha256:failure.issue.policy_sha256,options:failure.options};targetFailure=null
   $('ai-result').value=JSON.stringify({summary:result.summary,settings_patch:result.settings_patch},null,2);reviewEdit();changed()
   await applyResult();message('已修复失败步骤并在当前建筑上重新预览完整候选。')
  }catch(error){message(error.message+(repairAttempts>=2?'；本候选两次修复已用完，请调整后重新生成。':''),true)}finally{locked(false);repairButton.disabled=false;repairButton.hidden=!matchesFailure()}
 }
 function message(text,error=false){$('ai-status').textContent=text;$('ai-status').classList.toggle('error',error);if(document.body.dataset.workspace==='ai'){configStatus.textContent=text;configStatus.classList.toggle('error',error)}}
 function bindingCurrent(){try{return binding===hooks.binding()}catch{return false}}
 function refreshComponent(updateFields=false){const component=hooks.componentState?.();$('ai-view-component').disabled=running||!!hooks.isBusy?.()||!component;$('ai-component-name').textContent=component?'最近构件：'+component.structure_name:'';$('ai-component-view-details').textContent=component?JSON.stringify({structure_name:component.structure_name,...component.camera_details},null,2):'';$('ai-pick-placement').textContent=component?'3D 放置最近构件':'3D 选择生成范围';$('ai-move-preview').disabled=running||!!hooks.isBusy?.()||!component;if(updateFields&&component){for(const [i,k]of ['x','y','z'].entries())$('ai-move-'+k).value=component.offset[i];$('ai-allow-overwrite').checked=!!component.overwrite;$('ai-rotate-turns').value=component.quarter_turns??0;$('ai-rotate-slider').value=component.quarter_turns??0}movementSync.forEach(sync=>sync())}
 function syncControls(){repairButton.hidden=!matchesFailure();const value=running||!!hooks.isBusy?.();advancedAPI.lock(value);for(const id of ['api-save','api-models','api-clear','api-provider','api-base','api-model','api-key','api-enabled','api-json','api-concurrency','ai-generate','ai-generate-preview','ai-mode','ai-small-kind','ai-instruction','ai-allow-overwrite','ai-skip-protected','ai-pick-placement','ai-pick-new-range','ai-move-x','ai-move-y','ai-move-z','ai-move-x-slider','ai-move-y-slider','ai-move-z-slider','ai-rotate-turns','ai-rotate-slider','ai-edit-pick','ai-edit-add','ai-edit-subtract','ai-edit-overwrite','ai-references'])$(id).disabled=value;$('ai-cancel').disabled=!running;$('ai-apply').disabled=value||!result?.settings_patch||!bindingCurrent();$('ai-copy').disabled=!$('ai-result').value;$('ai-download').disabled=!$('ai-result').value;generatePreview.hidden=$('ai-mode').value!=='small_structure';for(const check of editPanel.querySelectorAll('[data-edit-step]'))check.disabled=value;if(result?.mode==='selection_edit'&&!result.settings_patch.operations.some(op=>op.enabled!==false))$('ai-apply').disabled=true;refreshComponent()}
 function locked(value){running=value;syncControls();advancedAPI.lock(value)}
 window.addEventListener('creator-editor-state',syncControls)
 window.addEventListener('nbt-ai-component-state',event=>refreshComponent(!event.detail?.restored));window.addEventListener('nbt-ai-placement-start',()=>{locked(true);message('正在放置最近构件并更新3D预览…')});window.addEventListener('nbt-ai-placement-result',event=>{locked(false);message(event.detail.text,event.detail.error)});refreshComponent()

 function configInput(clearKey=false){return {maxConcurrent:Number($('api-concurrency').value),enabled:$('api-enabled').checked,provider:$('api-provider').value,baseUrl:$('api-base').value.trim(),model:$('api-model').value.trim(),jsonMode:$('api-json').checked,key:$('api-key').value,clearKey,...advancedAPI.read()}}
 function reflect(c){advancedAPI.fill(c);$('api-concurrency').value=c.maxConcurrent??2;$('api-enabled').checked=c.enabled;$('api-provider').value=c.provider;$('api-base').value=c.baseUrl;$('api-model').value=c.model;$('api-json').checked=c.jsonMode;$('api-key').value='';$('api-key-state').textContent=c.hasKey?'访问密钥已保存；填写新值可替换':'尚未保存访问密钥；本机服务可按需留空';$('api-badge').textContent=c.enabled?'AI 已启用':'本地模式'}
 async function save(clear=false){reflect(await window.nbtDesktop.apiSave(configInput(clear)))}
 const changed=()=>window.dispatchEvent(new Event('creator-ai-candidate-change'))
 function clearResult(){result=null;binding=null;targetFailure=null;originalRequest=null;resultPolicy=null;repairAttempts=0;repairButton.hidden=true;$('ai-edit-steps').replaceChildren();$('ai-edit-summary').textContent='';referenceSources.replaceChildren();delete $('ai-status').dataset.promptPath;$('ai-status').title='';$('ai-result').value='';for(const id of ['ai-copy','ai-download','ai-apply'])$(id).disabled=true;changed()}
 $('open-api').onclick=async()=>{if(!dialog.open){$('internal-ai-tab').click();dialog.show();}window.creatorWorkspace?.opened('ai');if(!window.nbtDesktop?.apiConfig){message('API 助手仅在 Electron 桌面版提供；浏览器与CLI仍可离线使用',true);for(const e of dialog.querySelectorAll('button,input,select,textarea'))if(e.id!=='close-api')e.disabled=true;return}try{reflect(await window.nbtDesktop.apiConfig());await refreshKnowledge()}catch(e){message(e.message,true)}}
 $('close-api').onclick=()=>dialog.close()
 $('api-provider').onchange=()=>{if($('api-provider').value==='deepseek'){$('api-base').value='https://api.deepseek.com';$('api-model').value='deepseek-flash'}}
 $('api-save').onclick=async()=>{try{await save();message('连接已保存，尚未发起网络请求')}catch(e){message(e.message,true)}}
 $('api-clear').onclick=async()=>{try{$('api-key').value='';await save(true);message('已删除保存的 Key')}catch(e){message(e.message,true)}}
 $('api-models').onclick=async()=>{locked(true);try{await save();const ids=await window.nbtDesktop.apiModels();$('api-model-list').replaceChildren(...ids.map(id=>{const o=document.createElement('option');o.value=id;return o}));message(`连接成功，获取 ${ids.length} 个模型；可在模型名称 输入框选择`)}catch(e){message(e.message,true)}finally{locked(false)}}
 $('ai-mode').onchange=()=>{hooks.cancelEditPick?.();clearResult();reviewEdit();const hidden=$('ai-mode').value!=='small_structure';$('ai-small-field').hidden=hidden;placement.hidden=hidden;movement.hidden=hidden;syncControls()}
 $('ai-generate').onclick=async()=>{if(running)return;const token=++generation,check=()=>{if(token!==generation)throw Error('请求已取消；未采用任何 AI 步骤')};clearResult();try{
  if(!window.nbtDesktop?.apiGenerate)throw Error('AI生成需要Electron桌面版');const mode=$('ai-mode').value;if(['structure','selection_edit'].includes(mode)&&!hooks.localSelection())throw Error('请先在“修改范围”中取消整座建筑并指定局部 XYZ 选区')
  let instruction=$('ai-instruction').value.trim();if(!instruction&&mode==='small_structure')instruction='按当前可用范围设计，采用现有材质，简洁实用并保留通路。';if(!instruction)throw Error('先填写任务要求');if(mode==='small_structure')instruction='构件参考：'+$('ai-small-kind').value+'。请在当前选区内生成可预览的小型结构。'+instruction;let context;if(mode==='selection_edit'){locked(true);message('正在更新现有参数预览并读取完整选区…');context=await hooks.selectionContext($('ai-edit-overwrite').checked);check()}else context=hooks.context();binding=hooks.binding()
  locked(true);message('正在生成建议…')
  originalRequest=instruction;const generated=await requestAI({mode,instruction,context},hooks.captureViewport,{scope:'model-editor'});check();result=generated;window.nbtReferencePicker?.sources(referenceSources,result)
  $('ai-result').value=mode==='prompt'?result.text:JSON.stringify({structure_name:result.structure_name,camera:result.camera,summary:result.summary,settings_patch:result.settings_patch},null,2);$('ai-copy').disabled=false;$('ai-download').disabled=false
  changed();reviewEdit()
  if(immediate){if(mode!=='small_structure')throw Error('立即预览仅用于小型结构');if(!bindingCurrent())throw Error('模型或选区已改变，请重新生成');await applyResult();if(result.mode==='small_structure'&&result.settings_patch.operations)componentResult=result;for(const k of ['x','y','z'])$('ai-move-'+k).value='0';message('AI构件已插入修改预览中的建筑并刷新3D；原稿保留，满意后导出下一版');return}
  $('ai-result').value=mode==='prompt'?result.text:JSON.stringify({structure_name:result.structure_name,camera:result.camera,summary:result.summary,settings_patch:result.settings_patch},null,2)
  $('ai-copy').disabled=false;$('ai-download').disabled=false;$('ai-apply').disabled=mode==='prompt';let archiveMessage='';if(mode==='prompt'&&hooks.archivePrompt)try{const saved=await hooks.archivePrompt(result.text,binding);if(saved){archiveMessage='；提示词已自动导出';$('ai-status').dataset.promptPath=saved.prompt;$('ai-status').title=saved.prompt}}catch(error){archiveMessage='；自动导出未完成：'+error.message}message('建议已生成；尚未修改模型'+archiveMessage)
 }catch(e){message(e.message,true)}finally{locked(false)}}
 $('ai-cancel').onclick=async()=>{generation++;try{await cancelAI('model-editor');message('本次生成已终止；已保存的内容保留')}catch(error){message(error.message,true)}}
 $('ai-copy').onclick=async()=>{try{await navigator.clipboard.writeText($('ai-result').value);message('结果已复制')}catch{$('ai-result').select();message(document.execCommand('copy')?'结果已复制':'已选中，请按 Ctrl+C')}}
 $('ai-download').onclick=()=>{const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([$('ai-result').value],{type:result?.mode==='prompt'?'text/markdown':'application/json'}));a.download=result?.mode==='prompt'?'AI建模提示词.md':'ai_candidate.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)}
 $('ai-apply').onclick=async()=>{try{if(running)return;if(!result?.settings_patch)throw Error('请先生成结构计划');if(!bindingCurrent())throw Error('模型或参数已改变，请重新生成计划');locked(true);message('正在本地校验并计算预览…');await applyResult();if(result.mode==='small_structure'&&result.settings_patch.operations)componentResult=result;for(const k of ['x','y','z'])$('ai-move-'+k).value='0';message('参数已载入，预览已更新；尚未导出正式建筑');dialog.close()}catch(e){message('未完成预览：'+e.message,true)}finally{locked(false)}}
 window.nbtDesktop?.apiConfig().then(reflect).catch(()=>{})
 return {
  capture(){try{if(!result||!binding)return null;const bound=JSON.parse(binding),current=JSON.parse(hooks.binding());if(bound.source!==current.source||bound.source_sha256!==current.source_sha256)return null;const candidate={schema_version:1,source_sha256:bound.source_sha256,settings:bound.settings,can_apply:!resultPolicy&&bindingCurrent(),result:Object.fromEntries(['mode','summary','text','settings_patch','structure_name','camera','reference_sources'].filter(key=>result[key]!==undefined).map(key=>[key,structuredClone(result[key])]))};return validateAICandidate(candidate,bound.source_sha256)}catch{return null}},
  restore(saved,legacyText=''){result=null;binding=null;targetFailure=null;originalRequest=null;resultPolicy=null;repairAttempts=0;repairButton.hidden=true;const mode=$('ai-mode').value,hidden=mode!=='small_structure';$('ai-small-field').hidden=hidden;placement.hidden=hidden;movement.hidden=hidden
   try{if(saved){const current=JSON.parse(hooks.binding());validateAICandidate(saved,current.source_sha256);result=structuredClone(saved.result);$('ai-result').value=result.mode==='prompt'?result.text:JSON.stringify({structure_name:result.structure_name,camera:result.camera,summary:result.summary,settings_patch:result.settings_patch},null,2);if(saved.can_apply&&result.mode===mode&&JSON.stringify(saved.settings)===JSON.stringify(current.settings)&&(mode!=='selection_edit'||JSON.stringify(result.settings_patch.selection??null)===JSON.stringify(current.edit_selection??null)))binding=hooks.binding();message(binding?'已恢复尚未采用的 AI 候选，可继续载入预览。':'已恢复历史 AI 建议供参考；模型或参数已变化，请重新生成候选。')}else{$('ai-result').value=legacyText; if(legacyText)message('这是旧草稿中的建议文本，未保存候选绑定。可复制或下载参考，请重新生成后再预览。')}}catch(error){$('ai-result').value='';message(error.message,true)}window.nbtReferencePicker?.sources(referenceSources,result);reviewEdit();syncControls()
  },sync:syncControls
 }
}
