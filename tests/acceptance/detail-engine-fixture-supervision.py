"""Replay fixture loss and recovery through the real archive authoring protocol."""
import argparse
from pathlib import Path
import runpy

fixtures = runpy.run_path(str(Path(__file__).with_name('detail-engine-fixture-support.py')))
archive, native, write_json = (fixtures[k] for k in ('archive','native','write_json'))
ceiling = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-ceiling.py')))
Trial, WorkingModel, box, sha = (archive[k] for k in ('Trial','WorkingModel','box','sha'))

from nbt_composition.working_model import value_at


CUT = (24,7,10)
AT = (24,5,10)
CAMERA = dict(id='hanger',role='从分拣位看梁下灯链',eye=[23.5,3.62,9.5],
              target=[24.5,6.6,10.5],fov=62,lighting_options=dict(emissive_scale=.5))


def authoring(workspace, before, *, readable):
    trial = Trial(workspace)
    trial.parent_hash = before.source_sha256
    trial.call('create',mode='text_only',task='折岸真实灯具承托监理复验')
    room = box((23,4,9),(25,8,11))
    site = box(CUT,CUT)
    trial.call('bind_baseline',run_revision=1,source=str(before.source),source_sha256=trial.parent_hash,
               spaces=[dict(id='hanger',purpose='分拣台上方灯链和梁端',box=room)])
    root = trial.claim('root','档案廊整体负责人')
    trial.call('heartbeat',ttl_seconds=600,**root)
    trial.issue(root,dict(id='lighting',write_boxes=[room],read_boxes=[room]))
    region = trial.claim('lighting','顶构负责人')
    trial.call('heartbeat',ttl_seconds=600,**region)
    spec = dict(id='hanger',write_boxes=[site],read_boxes=[room if readable else site],
                components=[dict(id='link',intent='复验已安装链段的路径',position=list(CUT))])
    trial.issue(region,spec)
    return trial,root,spec


def controlled_cut(origin, workspace):
    working = fixtures['saved_copy'](origin,workspace,'折岸档案廊')
    patch = dict(pos=list(CUT),before=value_at(working.model,working.walls,CUT),after=['minecraft:air',False])
    visible, _, _ = authoring(workspace,working,readable=True)
    lease = visible.claim('hanger')
    opened = visible.call('supervision_open',**lease,tasks=[
        dict(id='hanger',components=['link'],write_box=box(CUT,CUT),read_box=box(CUT,CUT))])
    actor = next(row for row in opened['invitations'] if row['participant']=='hanger')
    proposal = visible.actor(actor,'supervision_propose',task_revision=0,depends_on={},patches=[patch])
    failed = visible.call('supervision_checkpoint',error='FIXTURE_SUPPORT_LOST',**lease,
                          proposals=dict(hanger=proposal['sha256']))
    assert not failed['details']['outside_read_scope']
    positions = {tuple(row['position']) for row in failed['details']['findings']}
    assert positions == {AT,(24,6,10)} and CUT not in positions
    assert all(row['detached_at'] == [dict(position=list(CUT),owner='hanger')]
               for row in failed['details']['findings'])

    narrow, _, specs = authoring(workspace,working,readable=False)
    withheld = narrow.submit(narrow.claim('hanger'),specs,[patch],error='FIXTURE_SUPPORT_LOST')
    assert withheld['details']['findings']==[] and withheld['details']['outside_read_scope']
    assert sha(working.source)==working.source_sha256
    return dict(frozen_sha256=working.source_sha256,checkpoint=failed,limited_submission=withheld)


def controlled_repair(origin, workspace):
    working = fixtures['saved_copy'](origin,workspace,'折岸档案廊')
    reference = dict(source=str(working.source),source_sha256=working.source_sha256)
    working.patch([dict(pos=list(CUT),before=value_at(working.model,working.walls,CUT),after=['minecraft:air',False])])
    dropped = working.save_draft()
    before = WorkingModel.open(workspace,dropped['source'],source_sha256=dropped['source_sha256'])
    patch, = before.support_audit(reference=reference)['fixture_repair']['candidates']
    trial,root,spec = authoring(workspace,before,readable=True)
    spec['expected_views'] = []
    receipt, review = ceiling['submit'](workspace,trial,spec,patch['patches'],camera_view=CAMERA,
                                       review_note='原链格补回后复验灯、链与梁的连续承托。')
    result = receipt['fixture_support']
    assert result['reattached_existing_fixtures']==2 and result['checked_fixtures']==3
    candidates = trial.select(receipt)
    merged = trial.call('plan_merge',**trial.merge_params(root,candidates))
    proof = merged['validation']['fixture_support']
    assert proof['reattached_existing_fixtures']==2 and proof['checked_fixtures']==39
    saved = trial.call('save_draft',**trial.merge_params(root,candidates),merge_sha256=merged['merge_sha256'],
                       technical_trial='pending_visual_review')
    assert not saved['approval_created']
    result = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert result.model.fingerprint()==origin.model.fingerprint()
    assert result.walls==origin.walls and sha(origin.source)==origin.source_sha256
    matches = len(result.support_audit()['fixtures']['findings'])==0
    assert matches
    return dict(source=str(result.source),source_sha256=saved['source_sha256'],review=review,
                submitted_fixture_proof=receipt['fixture_support'],merged_fixture_proof=proof,geometry_matches=True)



def reading_control(workspace):
    from nbt_assembly import Volume
    from nbt_building.fixture_support import FixtureSupportBaseline

    source, _ = native['read_model'](workspace)
    cut = (12,10,12)
    variant = Volume(source.model.size)
    variant.blocks = dict(source.model.blocks)
    variant.put(cut,'air')
    _, failure = FixtureSupportBaseline(source.model,source.context['start']).audit(variant,{cut:'timber_mount'})
    assert failure['code']=='FIXTURE_SUPPORT_LOST'
    assert {tuple(row['position']) for row in failure['findings']}=={(12,y,12) for y in range(6,10)}
    assert all(row['detached_at']==[dict(position=list(cut),owner='timber_mount')] for row in failure['findings'])
    assert sha(source.source)==source.source_sha256
    return dict(source_sha256=source.source_sha256, cut=list(cut), prior_state=source.model.get(cut), result=failure)


def run(args):
    workspace = args.output.resolve()
    workspace.mkdir(parents=True)
    source, _ = native['read_model'](args.source.resolve())
    cut = controlled_cut(source,workspace/'cut')
    repaired = controlled_repair(source,workspace/'repair')
    report = dict(cut=cut,repaired=repaired,original_source_sha256=source.source_sha256)
    if args.reading:
        report['reading_control'] = reading_control(args.reading.resolve())
    write_json(workspace/'trial.json',report)
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','output'):
        parser.add_argument('--'+key,type=Path,required=True)
    parser.add_argument('--reading',type=Path)
    run(parser.parse_args())
