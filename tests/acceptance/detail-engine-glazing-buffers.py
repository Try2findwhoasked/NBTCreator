"""Repeat the archive glazing comparison with both optical and glass geometry buffers."""

import argparse
from pathlib import Path
import runpy

archive = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-glazing.py')))
read, sha, write_json = (archive[key] for key in ('read', 'sha', 'write_json'))
from detail_fixture import render_source
from nbt_review.detail_diagnostics import compare_detail


def run(glazed, original, workspace):
    workspace.mkdir(parents=True)
    camera = workspace/'cameras.json'
    camera.write_bytes((glazed/'glass-orthographic.json').read_bytes())
    captures = {}
    hashes = {}
    for tag, folder in (('before', original), ('after', glazed)):
        record = read(folder/'trial.json')
        source = folder/record['source']
        fixture = workspace/f'{tag}.snbt'
        fixture.write_bytes(source.read_bytes())
        assert sha(fixture) == record['source_sha256']
        assert sha(source) == record['source_sha256']
        captures[tag] = render_source(workspace, fixture, camera, workspace/tag, size=(320, 240), glazing=True)
        hashes[tag] = record['source_sha256']
        latest = read(workspace/tag/'render_manifest.json')
        prior = read(glazed/f'glass-ortho-{tag}'/'render_manifest.json')
        for row, archived in zip(latest['images'], prior['images'], strict=True):
            assert row['sha256'] == archived['sha256']
            assert row['detail_buffers']['files'] == archived['detail_buffers']['files']
    results = {}
    for key, area in archive['SURROUNDS']:
        regions = archive['diagnostic_regions'](area)
        common = dict(reference=captures['before'], candidate=captures['after'], view=key, regions=regions)
        atlas = compare_detail(workspace, dict(common, output=f'nbt_models/_workspaces/reference-reviews/{key}-atlas'))
        glazing = compare_detail(workspace, dict(common, geometry_surface='glazing',
                                 output=f'nbt_models/_workspaces/reference-reviews/{key}-glazing'))
        for optical, geometry in zip(atlas['regions'], glazing['regions'], strict=True):
            assert optical['appearance'] == geometry['appearance']
            assert optical['detail_level'] == geometry['detail_level']
        a, b = atlas['regions'][0]['relief'], glazing['regions'][0]['relief']
        assert b['common_coverage'] > a['common_coverage'] + .35, (key, a, b)
        assert all(row['status'] == 'more_relief' for row in b['bands'][:2]), (key, b)
        results[key] = dict(atlas=dict(report=atlas['report'], sha256=atlas['report_sha256'], relief=a),
                            glazing=dict(report=glazing['report'], sha256=glazing['report_sha256'], relief=b))
    write_json(workspace/'trial.json', dict(model_sha256=hashes, captures=captures, optics_archived=True, results=results))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--glazed', type=Path, required=True)
    parser.add_argument('--original', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    run(args.glazed.resolve(), args.original.resolve(), args.output.resolve())
