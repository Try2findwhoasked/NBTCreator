"""Compare engine stair resolution with Mojang's Java 1.20.1 neighbour update."""
import argparse
import hashlib
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / '.agents/skills/minecraft-nbt-modeler/scripts'))
from nbt_building.stair_states import CARDINAL, neighbours, stair_shape, updated_stair
from nbt_composition.working_model import WorkingModel
from nbt_registry import effective


BUNDLE_SHA1 = '84194a2f286ef7c14ed7ce0090dba59902951553'
PROBE = ROOT/'tests/support/VanillaStairProbe.java'


def unpack_server(bundle, folder):
    with ZipFile(bundle) as archive:
        jars = [entry for entry in archive.namelist() if entry.endswith('.jar')
                and entry.startswith(('META-INF/libraries/', 'META-INF/versions/'))]
        for entry in jars:
            (folder/Path(entry).name).write_bytes(archive.read(entry))


def run_java_probe(request, folder, probe, *args):
    result = subprocess.run(['java', '-cp', str(folder/'*'), str(probe), *args], cwd=folder, input=request,
                            encoding='utf8', capture_output=True, timeout=100)
    if result.returncode:
        raise RuntimeError(f'{probe.name} failed ({result.returncode})\n{result.stderr[-4000:]}\n{result.stdout[-4000:]}')
    return result.stdout


def run_probe(bundle, cases, folder):
    unpack_server(bundle, folder)
    request = ''.join('\t'.join((key, *values))+'\n' for key, values in cases.items())
    response = run_java_probe(request, folder, PROBE)
    answers = dict(line.split('\t', 1) for line in response.splitlines() if '\t' in line)
    assert answers.keys() == cases.keys(), (len(answers), len(cases), result.stderr)
    return answers


def serialize(value):
    name, fields = effective(value)
    if not name.endswith('_stairs'):
        return '-'
    assert fields['waterlogged'] == 'false', value
    return ','.join((name.removeprefix('minecraft:').removesuffix('_stairs'), fields['facing'],
                     fields['half'], fields['shape']))


def archive_cases(path, tag, cases, predictions):
    receipt = json.loads(path.read_text(encoding='utf8'))
    work = WorkingModel.open(path.parent, path.parent/receipt['source'], source_sha256=receipt['source_sha256'])
    model = work.model
    stairs = {}
    for p, value in sorted(model.blocks.items()):
        if not value.partition('[')[0].endswith('_stairs'):
            continue
        key = tag+'/'+','.join(map(str, p))
        cases[key] = [serialize(value), *(serialize(model.get(q)) for q in neighbours(p).values())]
        predictions[key] = effective(updated_stair(model.get, p))[1]['shape']
        stairs[key] = dict(position=list(p), saved=effective(value)[1]['shape'])
    return dict(source_sha256=receipt['source_sha256'], stair_count=len(stairs), stairs=stairs)


def run(args):
    assert hashlib.sha1(args.server_jar.read_bytes()).hexdigest() == BUNDLE_SHA1, 'Expected the official 1.20.1 bundle'
    cases, predictions = {}, {}
    variants = list(product(CARDINAL, ('bottom', 'top')))

    def stair(value, material):
        return ','.join((material, *value, 'inner_right')) if value else '-'

    nearby = [None, *variants]
    for i, (centre, *beside) in enumerate(product(variants, nearby, nearby, nearby, nearby)):
        key = f'fixture/{i}'
        cases[key] = [stair(centre, 'spruce'), *(stair(value, 'dark_prismarine') for value in beside)]
        predictions[key] = stair_shape(centre, dict(zip(CARDINAL, beside, strict=True)))
    exhaustive = len(cases)
    archives = {tag: archive_cases(path.resolve(), tag, cases, predictions)
                for tag, path in (('before', args.before), ('after', args.after))}
    with tempfile.TemporaryDirectory(prefix='vanilla-stairs-', dir=args.output.resolve().parent) as staging:
        measured = run_probe(args.server_jar, cases, Path(staging))
    errors = [key for key in measured if measured[key] != predictions[key]]
    for obj in archives.values():
        obj['drift'] = [dict(row, vanilla=measured[key]) for key, row in obj.pop('stairs').items()
                        if measured[key] != row['saved']]
    report = dict(minecraft='Java Edition 1.20.1', server_bundle_sha1=BUNDLE_SHA1,
                  combinations=exhaustive, predictions=len(predictions), engine_disagreements=errors[:32],
                  engine_disagreement_count=len(errors), archives=archives, world_loaded=False)
    with args.output.open('x', encoding='utf8') as file:
        file.write(json.dumps(report, ensure_ascii=False, indent=2)+'\n')
    assert not errors, errors[:32]
    assert not archives['after']['drift'], archives['after']['drift']
    print(args.output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server-jar', type=Path, required=True)
    parser.add_argument('--before', type=Path, required=True)
    parser.add_argument('--after', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    run(parser.parse_args())
