"""Polish the L-shaped archive's real roof junction and replay the saved building."""
import argparse
from pathlib import Path
import runpy

lower = runpy.run_path(str(Path(__file__).with_name('detail-engine-archive-lower-roof.py')))
roof, native, archive, finish = (lower[k] for k in ('roof', 'native', 'archive', 'finish'))
from nbt_building.roof_courses import _roof_heights, _trapped_quadrants, refine_hip_risers, roof_risers


VIEWS = [
    *roof['VIEWS'],
    dict(id='junction', role='近看两翼瓦面交接', eye=[23.5,17,22.5], target=[14.6,11.4,14.5], fov=50),
]


def run(args):
    source, workspace = args.source.resolve(), args.output.resolve()
    workspace.mkdir(parents=True)
    record, before = archive['clone'](source, workspace)
    _, _, footprint = finish['eave_footprint'](finish['ROOF_OUTLINE'], before.model.size)
    surface = roof['top_blocks'](before.model, footprint)
    recipe = {k: roof['MATERIALS'][k] for k in ('cube', 'slab', 'stairs')}
    result = refine_hip_risers(before.model, surface, **recipe)
    edits = result['edits']
    assert edits and result['before'] == record['selected']['risers']
    assert result['after']['block_boundary_edges'] < result['before']['block_boundary_edges']

    saved, after, monitored = roof['submit'](workspace, before, edits,
                                            review_note='核对两翼低坡、瓦阶形态、实接面和整栋路线。')
    changed = {pos for pos in before.model.blocks.keys() | after.model.blocks.keys()
               if before.model.get(pos) != after.model.get(pos)}
    assert changed == edits.keys() and before.walls == after.walls
    assert result['after'] == roof_risers(after.model, surface)
    traps = [len(_trapped_quadrants(_roof_heights(work.model, surface))) for work in (before, after)]
    assert traps == [0, 0], traps
    contacts = finish['roof_face_support'](after.model, surface)
    support = after.support_audit()['counts']
    assert not support['disconnected'] and not support['unverified'], support
    # Verify exact foot-path equality for all public and working positions.
    before_paths = native['saved_paths'](before, record)
    assert native['saved_paths'](after, record) == before_paths
    lining = [(x,9,z) for x,z in surface if 'spruce_slab[type=top' in after.model.get((x,9,z))]
    backs = [(x,3,17) for x in (14,15,16)]
    actual = lower['check_game'](args.server_jar.resolve(), workspace, after, record['operating_stops'], backs, lining)
    assert actual['backed_seats'] == record['vanilla']['backed_seats']
    assert actual['lining_contacts'] == record['vanilla']['lining_contacts']

    report = roof['convolution'](workspace, before, after)
    images = finish['compare'](workspace, before, after, VIEWS)
    lower['write_json'](workspace/'trial.json', dict(
        source=after.source.relative_to(workspace).as_posix(), source_sha256=saved['source_sha256'],
        previous_sha256=record['source_sha256'], before_risers=result['before'], after_risers=result['after'],
        changes=[dict(position=list(p), before=before.model.get(p), after=v) for p,v in edits.items()],
        contacts=contacts, trapped_quadrants=traps, support=support, vanilla=actual, prior_routes_exact=True,
        selected=record['selected'] | dict(risers=result['after'], support=contacts),
        operating_stops=record['operating_stops'],
        supervision=monitored, convolution=report, views=images))
    print(workspace/'trial.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('source','server-jar','output'):
        parser.add_argument('--'+key, type=Path, required=True)
    run(parser.parse_args())
