"""Score block and face localization on two frozen, independent building samples."""

import argparse
from copy import copy
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'support'))
from authoring_fixture import box
from nbt_agent.authoring_seam_repair import search_seam_repair
from nbt_agent.protocol import ProtocolError
from nbt_building.contact_seam import compile_contact_seam
from nbt_building.detail_requirements import enforce_detail_checks
from nbt_building.detail_effect import verify_variant_geometry
from nbt_composition.working_model import WorkingModel, value_at
from nbt_model import state
from nbt_registry import effective
from nbt_review.regional_geometry import geometry_changes, measure_region
from nbt_review.seam_template import SeamFrame, SeamReferenceError, derive_seam_template, open_repair_references


WINDOWS = {
    'archive': [((8,6,25),'x'),((14,6,25),'x')],
    'reading': [((8,4,5),'x'),((4,4,11),'z')],
}
REFERENCE_BOXES = {
    'archive': box((7,5,25),(17,6,25)),
    'reading': box((4,3,5),(29,4,23)),
}


def region(start,along,reverse):
    axis = 'xyz'.index(along)
    cross = 2-axis
    floor_end = list(start)
    floor_end[axis] += 3
    floor_end[cross] += 1
    link = list(start)
    link[axis] += 2
    link_end = list(link)
    link_end[1] += 1
    link_end[cross] += 1
    direction = {'x':('east','west'),'z':('south','north')}[along][int(reverse)]
    return [dict(lo=list(start),hi=floor_end,face='down' if reverse else 'up',along=along),
            dict(lo=link,hi=link_end,face=direction,along='y')]


def center(start,along):
    axis = 'xyz'.index(along)
    return tuple(value+int(i==axis) for i,value in enumerate(start))


def recolor(value):
    name,props = effective(value)
    target = 'cyan_stained_glass_pane' if name!='minecraft:cyan_stained_glass_pane' else 'light_gray_stained_glass_pane'
    return state(dict(Name=f'minecraft:{target}',Properties=props))


def observe(model,package,edits):
    altered = copy(model)
    altered.blocks = dict(model.blocks)
    for pos,material in edits.items():
        altered.put(pos,material)
    try:
        proof, = enforce_detail_checks(package,model,altered)
        return None,proof
    except ProtocolError as error:
        if error.code!='DETAIL_CHECK_FAILED':
            raise
        return error.details['code'],error.details


def repair_controls(working,package,sill,pane,pane_face,scope,*,joint_checks=None,reference_box=None):
    # Use the normal authoring search with fixed task scopes on in-memory test faults.
    specimen = copy(working)
    edits = {sill:'minecraft:air',pane:'minecraft:light_gray_stained_glass'}
    specimen.patch([dict(pos=list(pos),before=value_at(working.model,working.walls,pos),
                         after=[material,False]) for pos,material in edits.items()])
    package = dict(package,revision=1,source_binding=dict(source_sha256=working.source_sha256),protected_boxes=[])
    rules = [{'from':value,'to':[working.model.get(pos)]} for pos,value in edits.items()]

    def search(replacements=None,*,write=None,protected=None,budget=2,checks=None,selector=None,reference=None):
        task = dict(id='fix',revision=0,read_box=scope,write_box=write or scope)
        team = dict(fence=1,tasks=dict(fix=task))
        chosen = selector or dict(check='window_joints')
        keys = chosen.get('checks') or [chosen['check']]
        provider = dict(reference=reference) if reference is not None else dict(replacements=replacements)
        request = dict(task_map=dict.fromkeys(keys,'fix'),search=dict(seam_repair=dict(chosen,max_writes=budget,**provider)))
        active = dict(package,protected_boxes=protected or [])
        if checks is not None:
            active['detail_checks'] = checks
        return search_seam_repair(specimen,active,team,request)

    correct = search(rules)
    winner, = correct['candidates']
    assert {tuple(row['pos']) for row in winner['patches']}==edits.keys()
    assert correct['attempted']==1 and correct['repairability']['blocked_position_count']==0
    constraints = [
        ('write_scope',search(rules,write=box(pane,pane)),'SEAM_REPAIR_OUTSIDE_WRITE'),
        ('protected',search(rules,protected=[box(sill,sill)]),'SEAM_REPAIR_PROTECTED_POSITION'),
        ('missing_rule',search(rules[1:]),'SEAM_REPLACEMENT_RULE_MISSING'),
    ]
    for name,result,code in constraints:
        assert result['status']=='infeasible' and result['attempted']==0,(name,result['status'])
        assert result['contact_bounds']['unavoidable_positions']==[dict(position=list(sill),area=.125)]
        assert result['repairability']['blockers']=={code:1}
        site = next(row for row in result['repairability']['positions'] if row.get('code')==code)
        assert site['position']==list(sill)
    narrow = search(rules,budget=1)
    assert narrow['issues'][0]==dict(code='SEAM_REPAIR_WRITE_BUDGET',minimum_writes=2,max_writes=1)
    invalid = search([rules[0],dict(rules[1],to=['glass'])])
    assert invalid['status']=='infeasible' and invalid['attempted']==0
    assert invalid['repairability']['blockers']=={'SEAM_REPLACEMENT_INCOMPATIBLE':1}
    pane_site = next(row for row in invalid['repairability']['positions'] if row['position']==list(pane))
    rejected, = pane_site['rejected_states']
    assert rejected['code']=='SEAM_REPLACEMENT_FILLS_VOID'
    assert rejected['filled_void']==[dict(face='down',area=.875),dict(face=pane_face,area=.875)]
    half_stair = 'stone_brick_stairs[facing=east,half=bottom]'
    partial = search([dict(rules[0],to=[*rules[0]['to'],half_stair]),rules[1]])
    assert partial['attempted']==1 and len(partial['candidates'])==1
    rejected, = partial['contact_bounds']['rejected_states']
    assert rejected==dict(position=list(sill),state=state(half_stair),missing_area_floor=.0625,longest_gap_floor=.5)
    results = dict(correct=correct,write_budget=narrow,incompatible=invalid,partial_replacement=partial,
                   **{name:result for name,result,_ in constraints})
    if joint_checks:
        ids = [row['id'] for row in joint_checks]
        alone = [search(rules,checks=joint_checks,selector=dict(check=key)) for key in ids]
        assert all(row['status']=='infeasible' and row['attempted']==1 for row in alone)
        for result,other in zip(alone,reversed(ids),strict=True):
            denied, = result['issues']
            assert denied['code']=='DETAIL_CHECK_FAILED' and denied['check']==other,denied
        joined = search(rules,checks=joint_checks,selector=dict(checks=ids))
        winner, = joined['candidates']
        assert {tuple(row['pos']) for row in winner['patches']}==edits.keys() and joined['attempted']==1
        assert joined['minimum_writes']==2 and all(proof['block_defects']['position_count']==0
                                                   for proof in winner['detail_checks'])
        limited = search(rules,checks=joint_checks,selector=dict(checks=ids),budget=1)
        assert limited['attempted']==0 and limited['issues'][0]['code']=='SEAM_REPAIR_WRITE_BUDGET'
        results['joint_controls'] = dict(single=alone,joined=joined,limited=limited)
        if reference_box is not None:
            reference = dict(source=working.source.relative_to(working.workspace).as_posix(),
                             source_sha256=working.source_sha256,match=dict(source_box=reference_box))
            ambiguous = {}
            for key in ids:
                try:
                    search(checks=joint_checks,selector=dict(check=key),reference=reference)
                except SeamReferenceError as error:
                    assert error.code=='SEAM_REFERENCE_AMBIGUOUS'
                    ambiguous[key] = error.details
                else:
                    raise AssertionError(f'{key} must be ambiguous when aligned alone')
            aligned = search(checks=joint_checks,selector=dict(checks=ids),reference=reference)
            match = aligned['reference_match']
            assert match['offsets_tested']>1 and match['matching_offsets']==1 and match['unresolved_offsets']==0
            assert match['matches'][0]['translation']==[0,0,0]
            assert aligned['attempted']==1 and aligned['candidates'][0]['patches']==winner['patches']
            results['alignment'] = dict(single=ambiguous,joint=aligned)
    return results


def orientation_control(working,windows):
    frame = SeamFrame(working.model.size,quarter_turns=1)
    effects = {}
    for i,(start,axis) in enumerate(windows,1):
        target = derive_seam_template(working.model,region(start,axis,i==2),
                                      preserve_voids=True,quarter_turns=1,translation=[1,0,-1])
        effects[f'window_{i}'] = compile_contact_seam(target['contact_seam'],frame.size)
    request = dict(source=working.source.relative_to(working.workspace).as_posix(),
                   source_sha256=working.source_sha256,match=dict(
                       source_box=box((3,3,4),(11,4,14)),orientations=[dict(quarter_turns=n) for n in range(4)]))
    _,_,records,match = open_repair_references(working.workspace,request,effects)
    found, = match['matches']
    assert (found['quarter_turns'],found['translation'])==(1,[1,0,-1])
    assert match['offsets_tested']==28 and match['unresolved_offsets']==0
    return dict(records=records,match=match)


def transition_control(model,p,q):
    checkpoint = copy(model)
    checkpoint.blocks = dict(model.blocks)
    checkpoint.put(p,'light_gray_stained_glass')
    bounds = [list(coords) for coords in zip(*[(min(a,b),max(a,b)) for a,b in zip(p,q,strict=True)])]
    scores = verify_variant_geometry(model,checkpoint,model,bounds,
                                     dict(preserve={},tradeoff={q:('minecraft:air',False)}))
    assert scores['preserve']['status']=='toward_target'
    shifted = scores['tradeoff']
    assert shifted['status']=='mixed_effect'
    assert (shifted['before_half_cells'],shifted['after_half_cells'])==(7,1)
    assert shifted['improvements']==[dict(position=list(p),half_cells=7)]
    assert shifted['regressions']==[dict(position=list(q),half_cells=1)]
    return scores


def world_occupancy_control(model,kind,pane):
    if kind=='reading':
        x,y,z = pane
        upper = x,y+1,z
        altered = copy(model)
        altered.blocks = dict(model.blocks)
        altered.put(pane,'air')
        proof = measure_region(dict(bounds=[upper,upper]),geometry_changes(model.blocks,altered.blocks))
        assert proof['status']=='shape_equivalent' and not proof['changed_positions']
        return dict(cell=list(upper),proof=proof)

    results = []
    for post in ((28,2,2),(34,2,3)):
        x,y,z = post
        upper = x,y+1,z
        assert model.get(post).startswith('minecraft:dark_oak_fence[') and model.get(upper)=='minecraft:air'
        filled = copy(model)
        filled.blocks = dict(model.blocks)
        filled.put(upper,'stone')
        variants = {'empty':{upper:('minecraft:air',False)}}
        result = verify_variant_geometry(filled,filled,model,[upper,upper],variants)['empty']
        assert result['status']=='toward_target' and result['before_half_cells']==7
        assert result['improvements']==[dict(position=list(upper),half_cells=7)]
        denied = verify_variant_geometry(filled,filled,model,[upper,upper],variants,
                                         readable=lambda pos:pos==upper)['empty']
        assert denied['status']=='unverified_geometry' and denied['unverified_examples']==[list(upper)]
        results.append(dict(cell=list(upper),proof=result,scope_control=denied))
    return results


def evaluate(source,kind,*,repair_search=False,joint_search=False,joint_match=False,geometry_transitions=False,
             world_occupancy=False):
    receipt = json.loads((source/'trial.json').read_text(encoding='utf-8'))
    working = WorkingModel.open(source,source/receipt['source'],source_sha256=receipt['source_sha256'])
    model = working.model
    windows = WINDOWS[kind]
    inputs = [row for i,(start,axis) in enumerate(windows) for row in region(start,axis,bool(i))]
    template = derive_seam_template(model,inputs,preserve_voids=True)
    assert template['status']=='template_ready',template
    assert (template['measurements']['contact_area'],template['measurements']['guarded_empty_area'])==(1,7)
    p,q = [center(start,axis) for start,axis in windows]
    px,py,pz = p
    qx,qy,qz = q
    sill = (px,py-1,pz)
    other_sill = (qx,qy-1,qz)
    pside,qside = ['east' if axis=='x' else 'south' for _,axis in windows]
    scope = box((0,0,0),tuple(n-1 for n in model.size))
    package = dict(id='window_study',read_boxes=[scope],write_boxes=[scope],
                   detail_checks=[dict(id='window_joints',contact_seam=template['contact_seam'])])
    cases = [
        ('baseline',{},None,{},(0,0,0)),
        ('same_shape_recolor',{p:recolor(model.get(p)),q:recolor(model.get(q))},None,{},(0,0,0)),
        ('separate_faults',{sill:'air',q:'light_gray_stained_glass'},'CONTACT_SEAM_GAP',
         {sill:{('missing_contact','up'):.125},q:{('filled_void','down'):.875,('filled_void',qside):.875}},
         (.125,1.75,0)),
        ('two_missing_supports',{sill:'air',other_sill:'air'},'CONTACT_SEAM_GAP',
         {sill:{('missing_contact','up'):.125},other_sill:{('missing_contact','up'):.125}},
         (.25,0,0)),
        ('both_sides_removed',{sill:'air',p:'air'},'CONTACT_SEAM_GAP',
         {sill:{('missing_contact','up'):.125},p:{('missing_contact','down'):.125,('missing_contact',pside):.125}},
         (.25,0,0)),
        ('unknown_and_missing',{sill:'air',p:'torch'},'CONTACT_SEAM_UNVERIFIED',
         {sill:{('missing_contact','up'):.125},
          p:{('contact_unverified','down'):.125,('contact_unverified',pside):.125,
             ('void_unverified','down'):.875,('void_unverified',pside):.875}},
         (0,0,.25)),
    ]
    checked = []
    for case,edits,expected_code,expected,areas in cases:
        code,proof = observe(model,package,edits)
        assert code==expected_code,(case,code,expected_code)
        census = proof['block_defects']
        observed = {tuple(row['position']):{(face['kind'],face['face']):face['area'] for face in row['faces']}
                    for row in census['blocks']}
        assert census['complete'] and census['position_count']==len(expected)
        assert observed==expected,(case,observed,expected)
        assert (proof['missing_area'],proof['intruded_area'],proof['unverified_area'])==areas
        if case=='two_missing_supports':
            assert len(proof['examples'])==2
        checked.append(dict(case=case,status=code or 'passed',
                            edits=[dict(position=list(pos),state=value) for pos,value in edits.items()],
                            missing_area=proof['missing_area'],intruded_area=proof['intruded_area'],
                            unverified_area=proof['unverified_area'],block_defects=census,
                            example_pairs=[row['positions'] for row in proof['examples']]))
    joint_checks = None
    if joint_search or joint_match:
        joint_checks = [dict(id=f'window_{i+1}',contact_seam=derive_seam_template(
            model,region(start,axis,bool(i)),preserve_voids=True)['contact_seam'])
            for i,(start,axis) in enumerate(windows)]
    options = (dict(repair_search=repair_controls(working,package,sill,q,qside,scope,joint_checks=joint_checks,
                                                  reference_box=REFERENCE_BOXES[kind] if joint_match else None))
               if repair_search or joint_search or joint_match else {})
    if joint_match and kind=='reading':
        options['orientation_control'] = orientation_control(working,windows)
    if geometry_transitions:
        options['geometry_transitions'] = transition_control(model,p,q)
    if world_occupancy:
        options['world_occupancy'] = world_occupancy_control(model,kind,p)
    working._unchanged()
    return dict(fixture=kind,source_sha256=working.source_sha256,cases=checked,**options)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--reading',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--repair-search',action='store_true')
    parser.add_argument('--joint-search',action='store_true')
    parser.add_argument('--joint-match',action='store_true')
    parser.add_argument('--geometry-transitions',action='store_true')
    parser.add_argument('--world-occupancy',action='store_true')
    args = parser.parse_args()
    results = [evaluate(getattr(args,kind).resolve(),kind,repair_search=args.repair_search,
                        joint_search=args.joint_search,joint_match=args.joint_match,
                        geometry_transitions=args.geometry_transitions,world_occupancy=args.world_occupancy)
               for kind in WINDOWS]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(dict(results=results),indent=2)+'\n',encoding='utf-8')
    print(args.output.resolve())
