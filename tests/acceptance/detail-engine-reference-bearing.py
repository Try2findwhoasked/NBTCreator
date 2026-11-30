"""Restore exact historical backing from a saved whole-building audit fixture."""
import argparse
import json
from pathlib import Path
import runpy
import subprocess


scan = runpy.run_path(str(Path(__file__).with_name('detail-engine-support-audit.py')))
finish = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-finish.py')))
WorkingModel, read, sha, write_json = (scan[key] for key in ('WorkingModel','read','sha','write_json'))
from nbt_composition.working_model import model_hash
from nbt_refine import read_master


ROOT = Path(__file__).resolve().parents[2]


def request(workspace, file, body):
    write_json(file,body)
    run = subprocess.run(['node',str(ROOT/'scripts/cli.mjs'),'--workspace',str(workspace),'model',
                          '--request',str(file)],cwd=ROOT,capture_output=True,encoding='utf8',timeout=60)
    if run.returncode:
        raise RuntimeError(run.stdout+run.stderr)
    reply = json.loads(run.stdout)
    assert reply['ok']
    return reply['result']


def run(scan_workspace, workspace):
    workspace.mkdir(parents=True)
    evidence = read(scan_workspace/'trial.json')
    earlier = workspace/'reference.snbt'
    earlier.write_bytes((scan_workspace/'original-source.snbt').read_bytes())
    assert sha(earlier)==evidence['scans']['archive']['source_sha256']
    damaged = WorkingModel.open(scan_workspace,scan_workspace/evidence['controlled_source'],
                                 source_sha256=evidence['scans']['controlled']['source_sha256'])
    trial = WorkingModel(workspace,damaged.model.size,damaged.context)
    trial.model.blocks,trial.walls=dict(damaged.model.blocks),set(damaged.walls)
    trial.open_declared()
    opened = trial.save_draft(name_zh='折岸档案廊')
    current = WorkingModel.open(workspace,opened['source'],source_sha256=opened['source_sha256'])
    assert model_hash(current.model,current.walls)==model_hash(damaged.model,damaged.walls)

    spec = dict(source=str(current.source),source_sha256=current.source_sha256)
    result = request(workspace,workspace/'diagnose.json',dict(spec,actions=[
        dict(method='support_audit',reference=dict(source=earlier.name,source_sha256=sha(earlier)))]))
    report, = result['actions']
    assert report['counts']==dict(attached=706,disconnected=7,unverified=0)
    plans = report['repair']['candidates']
    assert [len(row['patches']) for row in plans]==[1,2]
    assert [row['contact_distribution']['farthest_face_steps'] for row in plans]==[5,2]
    assert {tuple(row['pos']) for row in plans[1]['patches']}==set(scan['CUTS'])
    assert all(row['validation']['reattached_fine_blocks']==7 and row['validation']['whole_routes_passed'] for row in plans)
    assert sha(current.source)==current.source_sha256
    before, walls = read_master(earlier)
    assert plans[1]['model_sha256']==model_hash(before,walls)

    repaired = request(workspace,workspace/'restore.json',dict(spec,actions=[
        dict(method='patch',changes=plans[1]['patches']),dict(method='support_audit')],
        validate=True,save_draft={}))
    assert repaired['actions'][-1]['status']=='passed'
    assert repaired['actions'][-1]['counts']==dict(attached=713,disconnected=0,unverified=0)
    assert repaired['validation']['model_sha256']==plans[1]['model_sha256']
    saved = repaired['saved']
    assert not saved['approval_created']
    after = WorkingModel.open(workspace,saved['source'],source_sha256=saved['source_sha256'])
    assert after.validate()['model_sha256']==plans[1]['model_sha256']
    assert sha(earlier)==report['repair']['reference_sha256']
    views = finish['compare'](workspace,current,after,[scan['VIEW']])
    write_json(workspace/'trial.json',dict(source=after.source.relative_to(workspace).as_posix(),
               source_sha256=after.source_sha256,damage_input_sha256=evidence['scans']['controlled']['source_sha256'],
               selected=plans[1]['candidate_sha256'],scan=report,verified=repaired['actions'][-1],views=views))
    print(workspace/'trial.json')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scan',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    run(args.scan.resolve(),args.output.resolve())
