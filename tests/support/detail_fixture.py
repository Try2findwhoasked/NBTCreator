"""Shared window bay, eave and fixed camera for render and authoring pilots."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
ENGINE = ROOT / '.agents/skills/minecraft-nbt-modeler/scripts'
sys.path.insert(0, str(ENGINE))
from nbt_assembly import Volume


SIZE = (18, 15, 8)
IMAGE_SIZE = (352, 288)
WINDOW = dict(id='window', crop=[69, 96, 284, 232], bounds=[[4, 3, 1], [13, 10, 2]])
EAVE = dict(id='eave', crop=[39, 36, 312, 100], bounds=[[1, 10, 0], [16, 13, 2]])
VIEW = dict(id='front', role='立面', eye=[9, 7.5, -35], target=[9, 7.5, 3],
            up=[0, 1, 0], fov=60, projection='orthographic', ortho_height=18,
            lighting='day', layer='all', cuts=[])


def sha(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def write_json(file, value):
    file.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


def model(case):
    facade = Volume(SIZE)
    detail_offset = 2 if case == 'matched_detail' else 0
    for y in range(1, 12):
        for x in range(2, 16):
            if 7 <= x <= 10 and 5 <= y <= 8:
                continue
            material = 'stone_bricks'
            if case == 'texture' and (x + y) % 3 == 0:
                material = 'chiseled_stone_bricks'
            if case == 'sparse_detail':
                material = 'light_gray_concrete'
            elif case == 'dense_detail' and (x // 2 + y // 2) % 2 == 0:
                material = 'polished_deepslate'
            elif case in ('level_reference', 'matched_detail') and ((x + detail_offset) // 2 + y // 2) % 2 == 0:
                material = 'polished_andesite'
            facade.put((x, y, 3), material)
    for x in range(2, 16):
        facade.put((x, 0, 3), 'polished_andesite')
    for x in (2, 15):
        for y in range(1, 11):
            facade.put((x, y, 2), 'stripped_spruce_log[axis=y]')
    for x in range(5, 13):
        for y in range(4, 10):
            if y in (4, 9) or x in (5, 12):
                facade.put((x + (case in ('shifted', 'damaged')), y, 2), 'stripped_oak_log[axis=x]')
    for x in range(1, 17):
        if case in ('missing', 'damaged') and 7 <= x <= 10:
            continue
        facade.put((x, 11, 2), 'spruce_planks')
        facade.put((x, 12, 1), 'spruce_stairs[facing=south,half=bottom,shape=straight,waterlogged=false]')
        facade.put((x, 12, 2), 'spruce_slab[type=bottom,waterlogged=false]')
    return facade


def annotated_reference(workspace, picture):
    """Known drawing landmarks for the controlled facade regression."""
    anchors = [dict(world=[x, y, 3], pixel=[320 - 16 * x, 264 - 16 * y], use=use)
               for x, y, use in [(2, 0, 'fit'), (16, 0, 'fit'), (2, 12, 'fit'), (16, 12, 'check')]]
    return dict(kind='concept', image=dict(file=picture.relative_to(workspace).as_posix(), sha256=sha(picture)),
                anchors=anchors, foreground=[[64, 58], [288, 58], [288, 263], [64, 263]],
                parts=dict(window=dict(complete=False, edges=[
                    [[112, 104], [240, 104], [240, 200], [112, 200], [112, 104]]]),
                    eave=dict(complete=False, edges=[[[100, 56], [250, 56]]])))


def render_source(workspace, source, camera, output, *, size=IMAGE_SIZE, glazing=False, preview=False):
    run = subprocess.run([sys.executable, '-B', str(ENGINE / 'nbt_task.py'), 'render',
                          '--snapshot' if preview else '--source', str(source),
                          '--cameras', str(camera), '--output', str(output),
                          '--glazing-buffers' if glazing else '--detail-buffers', '--width', str(size[0]), '--height', str(size[1])],
                         cwd=workspace, capture_output=True, text=True, encoding='utf8', timeout=90)
    if run.returncode:
        raise RuntimeError(run.stdout + run.stderr)
    manifest = output / 'render_manifest.json'
    return dict(manifest=manifest.relative_to(workspace).as_posix(), sha256=sha(manifest))
