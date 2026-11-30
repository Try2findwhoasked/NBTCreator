"""Repair a real high window's sill and pane link using sixteenth-grid contact."""

import argparse
from copy import copy
from pathlib import Path
import runpy
from shutil import copyfile

fixture = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-contact-seam.py')))
archive,Trial,WorkingModel,box,read,write_json = (
    fixture[key] for key in ('archive','Trial','WorkingModel','box','read','write_json'))

from nbt_building.contact_seam import compile_contact_seam, verify_contact_seam
from nbt_agent.authoring_detail_candidates import validate_detail_edits
from nbt_composition.working_model import value_at
from nbt_refine import save_master
from nbt_review.seam_template import extract_seam_template


SILL = dict(lo=[8,6,25.4375],hi=[11,6,25.5625],face='up',along='x')
LINK = dict(lo=[10,6,25.4375],hi=[10,7,25.5625],face='east',along='y')
SEAM = dict(strips=[SILL,LINK],resolution=16,max_missing_area=0,max_gap=0)
SILL_POS, PANE_POS = (9,5,25),(9,6,25)
FAULTS = {SILL_POS:'minecraft:stone_brick_stairs[facing=east,half=bottom]',
          PANE_POS:'minecraft:light_gray_stained_glass_pane[east=false,north=false,south=false,west=true,waterlogged=false]'}
CUTS = [dict(axis=axis,position=at,removed_side=side)
        for axis,lo,hi in (('x',7,12),('y',4,8),('z',25,26)) for at,side in ((lo,'below'),(hi,'above'))]
SECTION = dict(id='window_join',role='北向高窗与窗台剖切',eye=[9.5,6.05,12],target=[9.5,6.05,25],
               projection='orthographic',ortho_height=16,cuts=CUTS)
ITEM = dict(id='window_join',write=[[8,5,25],[10,6,25]],camera=SECTION)
SIDE_VIEW = dict(SECTION,id='reveal',role='斜看玻璃的厚度与原留空',eye=[15,10,15],target=[9.5,6,25.5])
SOLID_GLASS = 'minecraft:light_gray_stained_glass'


def shifted_camera(view,shift):
    output = dict(view)
    for name in ('eye','target'):
        x,y,z = view[name]
        output[name] = [x+shift,y,z]
    output['cuts'] = [dict(cut,position=cut['position']+shift) if cut['axis']=='x' else cut for cut in view['cuts']]
    return output


def run(root,workspace,template=None,try_solid_glass=False,repair_solid_glass=False,use_reference=False,
        match_reference=False,split_seams=False,auto_align=False,orientation_search=False):
    old = read(root/'trial.json')
    original = WorkingModel.open(root,root/old['source'],source_sha256=old['source_sha256'])
    shift = 6 if match_reference else 0
    def shifted(pos):
        x,y,z = pos
        return x+shift,y,z
    sill_pos,pane_pos = shifted(SILL_POS),shifted(PANE_POS)
    section,oblique = shifted_camera(SECTION,shift),shifted_camera(SIDE_VIEW,shift)
    reference = None
    if use_reference or match_reference:
        model = workspace/'references/window-original.snbt'
        model.parent.mkdir()
        copyfile(original.source,model)
        reference = dict(source=model.relative_to(workspace).as_posix(),source_sha256=original.source_sha256)
    if match_reference:
        regions = [dict(lo=[8,6,25],hi=[11,6,26],face='up',along='x'),
                   dict(lo=[10,6,25],hi=[10,7,26],face='east',along='y')]
        template = extract_seam_template(workspace,
                       dict(reference,regions=regions,preserve_voids=True,translation=[shift,0,0]))
    claim = SEAM
    if template is not None:
        assert template['status']=='template_ready' and template['source_sha256']==original.source_sha256
        assert template['measurements']['scanned_area']==4 and template['measurements']['noncontact_area']==3.5
        claim = template['contact_seam']
    effect = compile_contact_seam(claim,original.model.size)
    before, issue = verify_contact_seam(original.model,effect)
    assert issue is None and before['contact_area']==.5
    if try_solid_glass or repair_solid_glass or match_reference:
        assert before['guarded_empty_area']==3.5 and before['intruded_area']==0
    sill = [row for row in claim['strips'] if row['face']=='up']
    _, sill_only = verify_contact_seam(original.model,
                         compile_contact_seam(dict(claim,strips=sill),original.model.size),
                         edits={sill_pos:FAULTS[SILL_POS]})
    assert (sill_only['missing_area'],sill_only['longest_gap'])==(.0625,.5)
    draft = WorkingModel(workspace,original.model.size,original.context)
    draft.model.blocks,draft.walls = dict(original.model.blocks),set(original.walls)
    draft.open_declared()
    faults = {pane_pos:SOLID_GLASS} if repair_solid_glass else {shifted(pos):value for pos,value in FAULTS.items()}
    draft.patch([dict(pos=list(p),before=value_at(original.model,original.walls,p),
                      after=[value,p in original.walls]) for p,value in faults.items()])
    saved = draft.save_draft(name_zh='折岸档案廊')
    baseline = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])

    trial = Trial(workspace)
    trial.parent_hash = baseline.source_sha256
    title = '高侧窗留空的实模修复' if repair_solid_glass else '高侧窗窄接面与窗板连接的实模修复'
    scope,area = box(shifted((7,4,24)),shifted((11,7,26))),box(min(faults),max(faults))
    trial.call('create',mode='text_only',task=title)
    trial.call('bind_baseline',run_revision=1,source=str(baseline.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='window',purpose=title,box=scope)])
    lead = trial.claim('root','整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**lead)
    trial.issue(lead,dict(id='window',write_boxes=[area],read_boxes=[scope]))
    owner = trial.claim('window','窗构负责人')
    signed = [dict(id='thin',contact_seam=claim)]
    if split_seams:
        common = {key:value for key,value in claim.items() if key not in ('strips','empty_strips')}
        signed = [dict(id=name,contact_seam=dict(common,**{
            field:[row for row in claim[field] if (row['face']=='up')==floor]
            for field in ('strips','empty_strips')
        })) for name,floor in (('sill',True),('pane_join',False))]
    trial.issue(owner,dict(id='window_join',write_boxes=[area],read_boxes=[scope],expected_views=['window_join'],
                components=[dict(id='sill_and_pane',position=list(min(faults)),intent=title)],
                detail_checks=signed))
    leaf = trial.claim('window_join')
    trial.call('heartbeat',ttl_seconds=600,**leaf)
    opened = trial.call('supervision_open',**leaf,tasks=[dict(id='repair',components=['sill_and_pane'],
                        write_box=area,read_box=scope)])
    actors = {row['participant']:row for row in opened['invitations']}
    checks = [row['id'] for row in signed]
    recipe = dict(max_writes=len(faults),**(dict(checks=checks) if split_seams else dict(check='thin')))
    if reference:
        recipe['reference'] = reference
        if auto_align:
            recipe['reference'] = dict(reference,match=dict(source_box=box((7,5,25),(11,6,25))))
        if orientation_search:
            recipe['reference'] = dict(reference,match=dict(source_box=box((7,4,24),(11,7,26)),
                                       anchors=[[7,5,26]],orientations=[dict(quarter_turns=n) for n in range(4)]))
        if match_reference:
            assert original.model.get((16,4,25))=='minecraft:oak_slab[type=bottom]'
            assert original.model.get((10,4,25))=='minecraft:air'
            broad = box((8,4,25),(16,6,25))
            recipe['reference'] = dict(reference,match=dict(source_box=broad,anchors=[[16,4,25]]))
    else:
        recipe['replacements'] = [{'from':value,'to':[original.model.get(p)]} for p,value in faults.items()]
        if repair_solid_glass:
            recipe['replacements'][0]['to'].append('air')
    alternative = None
    if try_solid_glass:
        next(row for row in recipe['replacements'] if row['from']==FAULTS[PANE_POS])['to'].append(SOLID_GLASS)
        no_void = {key:value for key,value in claim.items() if key!='empty_strips'}
        comparable = dict(id='window_join',write_boxes=[area],read_boxes=[scope],
                          detail_checks=[dict(id='thin',contact_seam=no_void)])
        raw = validate_detail_edits(baseline,comparable,'repair',
                                    {SILL_POS:original.model.get(SILL_POS),PANE_POS:SOLID_GLASS})
        assert raw['detail_checks'][0]['contact_area']==.5
        alternative = copy(baseline)
        alternative.patch(raw['patches'])
        assert alternative.validate()['model_sha256']==raw['model_sha256']

    def search(writes,*,error=None,**changes):
        return trial.call('supervision_detail_search',**leaf,task_map=dict.fromkeys(checks,'repair'),
                          search=dict(seam_repair=dict(recipe,max_writes=writes,**changes)),error=error)

    result = search(len(faults))
    match_controls = {}
    if match_reference:
        alignment = result['reference']
        assert alignment['translation']==[0,0,0] and alignment['match']['matching_offsets']==1
        ambiguous = search(2,reference=dict(reference,match=dict(source_box=broad)),error='SEAM_REFERENCE_AMBIGUOUS')
        offsets = {tuple(row['translation']) for row in ambiguous['details']['matches']}
        assert offsets=={(0,0,0),(6,0,0)}
        left = box((8,5,25),(10,6,25))
        transferred = search(2,reference=dict(reference,match=dict(source_box=left)))
        assert transferred['reference']['translation']==[6,0,0]
        assert transferred['candidates'][0]['patches']==result['candidates'][0]['patches']
        missing = search(2,reference=dict(reference,match=dict(source_box=box((11,4,25),(13,6,25)))),
                         error='SEAM_REFERENCE_NOT_FOUND')
        denied = search(2,reference=dict(reference,match=dict(source_box=broad,anchors=[list(pane_pos)])),
                        error='SCOPE_EXCEEDED')
        match_controls = dict(ambiguous=ambiguous,transferred=transferred['reference'],
                              missing=missing,untrusted_anchor=denied)
    elif use_reference and not split_seams:
        assert result['reference']['source_sha256']==original.source_sha256
        assert result['reference']['contact_area']==.5
        for changes,error in ((dict(source_sha256='0'*64),'STALE_SOURCE'),
                              (dict(translation=[1,0,0]),'VALIDATION_ERROR')):
            bad = dict(recipe,reference=dict(recipe['reference'],**changes))
            trial.call('supervision_detail_search',**leaf,task_map=dict(thin='repair'),
                       search=dict(seam_repair=bad),error=error)
    if repair_solid_glass:
        assert result['baseline']['code']=='CONTACT_SEAM_VOID_FILLED'
        assert (result['baseline']['missing_area'],result['baseline']['intruded_area'])==(0,1.75)
        assert (result['attempted'],result['eligible_positions'],result['geometry_rejected'])==(1,1,0)
        assert result['required_positions']==[list(PANE_POS)]
        assert result['selection']['pool_complete']
    else:
        constrained = search(1)
        assert not constrained['candidates'] and constrained['minimum_writes']==2
        assert constrained['issues'][0]['code']=='SEAM_REPAIR_WRITE_BUDGET'
        if split_seams:
            assert [result['baselines'][key]['missing_area'] for key in checks]==[.1171875,.125]
            if use_reference:
                assert all(row['source_sha256']==original.source_sha256 for row in result['references_by_check'].values())
            if auto_align:
                assert result['reference_match']['matching_offsets']==1
                if orientation_search:
                    match, = result['reference_match']['matches']
                    assert match['quarter_turns']==0 and match['mirror'] is None
                else:
                    assert result['reference_match']['offsets_tested']==3
        else:
            assert result['baseline']['missing_area']==.2421875
        assert result['attempted']==1 and result['geometry_rejected']==0
    solid_proof = None
    if try_solid_glass:
        _, excluded = verify_contact_seam(alternative.model,effect)
        assert excluded['code']=='CONTACT_SEAM_VOID_FILLED'
        assert excluded['intruded_area']==1.75 and excluded['contact_area']==.5
        site = next(row for row in result['repairability']['positions'] if row['position']==list(pane_pos))
        rejected, = site['rejected_states']
        assert rejected['code']=='SEAM_REPLACEMENT_FILLS_VOID' and rejected['state']==SOLID_GLASS
        assert rejected['filled_void']==[dict(face='down',area=.875),dict(face='east',area=.875)]
        solid_proof = dict(unguarded=raw['detail_checks'][0],guarded=excluded,replacement_rejection=rejected)
    choice, = result['candidates']
    assert {tuple(row['pos']) for row in choice['patches']}==set(faults)
    checkpoint = trial.selected(leaf,actors,choice)
    checked_rows = checkpoint['validation']['detail_checks']
    if split_seams:
        assert checked_rows==choice['detail_checks']
        edited = {tuple(row['pos']):row['after'][0] for row in choice['patches']}
        repaired, issue = verify_contact_seam(baseline.model,effect,edits=edited)
        assert issue is None
    else:
        repaired, = checked_rows
    assert repaired['contact_area']==.5 and repaired['missing_area']==0
    if try_solid_glass or repair_solid_glass or match_reference or split_seams:
        assert repaired['intruded_area']==0 and repaired['guarded_empty_area']==3.5
    item = dict(ITEM,write=[list(min(faults)),list(max(faults))],camera=section)
    note = '核对窗台上方恢复留空且板间接点保持闭合。' if repair_solid_glass else '核对窗板下侧窄缝及板间接点的完整闭合。'
    receipt,evidence = fixture['previous']['accept_worktop'](trial,workspace,item,leaf,actors,choice,checkpoint,
                            review_note=note,component_id='sill_and_pane')
    selected = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(lead,selected))
    saved = trial.call('save_draft',**trial.merge_params(lead,selected),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==original.validate()['model_sha256']
    assert not saved['approval_created']
    cameras = workspace/'section.json'
    write_json(cameras,[section,oblique] if repair_solid_glass or match_reference else [section])
    for stage,work in (('before',baseline),('after',after)):
        archive['render'](workspace,work.source,workspace/stage,cameras)
    if alternative:
        oblique = workspace/'reveal-cameras.json'
        write_json(oblique,[SIDE_VIEW])
        alternative_path = workspace/'solid-glass.snbt'
        save_master(alternative_path,alternative.model,alternative.walls)
        archive['render'](workspace,alternative_path,workspace/'solid-glass',oblique)
        archive['render'](workspace,after.source,workspace/'thin-glass',oblique)
    report = workspace/'trial.json'
    write_json(report,dict(source=saved['source'],source_sha256=saved['source_sha256'],
                           original_sha256=original.source_sha256,baseline_sha256=baseline.source_sha256,
                           original_model_sha256=original.validate()['model_sha256'],
                           accepted_model_sha256=after.validate()['model_sha256'],sill_only_fault=sill_only,
                           automatic=result,repaired=repaired,pane_updates=merged['validation'].get('pane_updates'),
                           reference_template=template,solid_glass=solid_proof,match_controls=match_controls,
                           signed_checks=checked_rows,
                           **evidence))
    print(report)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--template',type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--try-solid-glass',action='store_true')
    modes.add_argument('--repair-solid-glass',action='store_true')
    parser.add_argument('--use-reference',action='store_true')
    modes.add_argument('--match-reference',action='store_true')
    modes.add_argument('--split-seams',action='store_true')
    parser.add_argument('--auto-align',action='store_true')
    parser.add_argument('--orientation-search',action='store_true')
    args = parser.parse_args()
    if (args.try_solid_glass or args.repair_solid_glass) and not args.template:
        parser.error('Solid glass experiments require a template with protected empty strips')
    if args.try_solid_glass and args.use_reference:
        parser.error('--try-solid-glass uses explicit replacement options')
    if args.match_reference and args.template:
        parser.error('--match-reference derives its own template for the second window')
    if args.split_seams and not args.template:
        parser.error('--split-seams needs a template with protected empty strips')
    if args.auto_align and not (args.use_reference and args.split_seams):
        parser.error('--auto-align requires --split-seams and --use-reference')
    if args.orientation_search and not args.auto_align:
        parser.error('--orientation-search requires --auto-align')
    args.output.mkdir(parents=True)
    run(args.source.resolve(),args.output.resolve(),read(args.template) if args.template else None,
        args.try_solid_glass,args.repair_solid_glass,args.use_reference,args.match_reference,args.split_seams,
        args.auto_align,args.orientation_search)
