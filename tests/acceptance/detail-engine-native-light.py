"""Measure the saved clerestory with Java 1.20.1's real chunk light engine."""

import argparse
from collections import Counter
import csv
import hashlib
from itertools import product
from pathlib import Path
import runpy
import tempfile

native = runpy.run_path(str(Path(__file__).with_name('detail-engine-vanilla-routes.py')))
oracle, ROOT = native['oracle'], native['ROOT']
PROBE = ROOT/'tests/support/VanillaLightProbe.java'
from nbt_assembly import Volume
from nbt_model import AIR_NAMES
from nbt_snbt import save_snbt

ROOM = [[5,2,6],[28,16,22]]
ZONES = {
    'door_side': [[14,2,6],[19,4,10]],
    'reading_desks': [[6,2,13],[14,4,21]],
    'service_counter': [[19,2,8],[27,4,15]],
    'north_clerestory': [[14,10,6],[19,14,10]],
    'south_clerestory': [[14,10,18],[19,14,22]],
}


def coordinates(bounds):
    return product(*(range(lo,hi+1) for lo,hi in zip(*bounds)))


def measure(model, points, staging, *, margin=1):
    size = ('size', *model.size, margin)
    rows = [size]
    rows.extend(('block', *p, value) for p,value in sorted(model.blocks.items()))
    rows.extend(('sample', *p) for p in points)
    request = ''.join('\t'.join(map(str,row))+'\n' for row in rows)
    response = oracle['run_java_probe'](request,staging,PROBE)
    light = {}
    for line in response.splitlines():
        if '\t' in line:
            x,y,z,sky,block = map(int,line.split('\t'))
            assert (x,y,z) not in light and 0 <= sky <= 15 and 0 <= block <= 15, line
            light[x,y,z] = sky,block
    assert light.keys()==set(points)
    return light


def controls(staging):
    test = Volume((12,12,12))
    test.box((2,1,2),(8,8,8),'stone')
    test.box((3,2,3),(7,7,7),'air')
    exterior, core, column = (0,9,0),(5,4,5),(5,7,5)
    samples = [exterior,core,column]
    sealed = measure(test,samples,staging)
    assert sealed[exterior]==(15,0) and sealed[core]==sealed[column]==(0,0),sealed
    test.put((5,8,5),'glass')
    glazed = measure(test,samples,staging)
    assert glazed[core]==glazed[column]==(15,0),glazed
    test.put((5,8,5),'stone')
    test.put((5,3,5),'lantern')
    lit = measure(test,samples+[(5,3,5)],staging)
    assert lit[core]==(0,14) and lit[(5,3,5)]==(0,15),lit
    return dict(outside=sealed[exterior],sealed_room=sealed[core],glazed_roof=glazed[core],
                lantern_beam=lit[core],lantern_block=lit[(5,3,5)])


def closed_variant(workspace,before,after,record):
    closed = Volume(after.model.size)
    closed.blocks = dict(after.model.blocks)
    holes = {p for row in record['checks'] for p in coordinates(row['window']['opening'])}
    assert len(holes)==24
    for pos in holes:
        prior = before.model.get(pos)
        assert prior=='minecraft:spruce_planks' and '_pane' in after.model.get(pos)
        closed.put(pos,prior)
    copy = workspace/'high-windows-closed.snbt'
    save_snbt(copy,closed,after.walls)
    return closed, dict(source=copy.name,sha256=hashlib.sha256(copy.read_bytes()).hexdigest(),
                        rebuilt_aperture_cells=sorted(holes))


def common_air(before,after,closed):
    highest = {}
    for x,y,z in before.blocks:
        highest[x,z] = max(highest.get((x,z),y),y)
    return [p for p in coordinates(ROOM) if p[1] < highest.get((p[0],p[2]),0)
            and all(model.get(p) in AIR_NAMES for model in (before,after,closed))]


def deltas(points, first, second, layer):
    def sample(level):
        return max(level) if layer=='effective_max' else level[int(layer=='block')]
    diff = {p:sample(second[p])-sample(first[p]) for p in points}
    counts = Counter(diff.values())
    return dict(samples=len(diff), changed=len(diff)-counts[0],
                increased=sum(n for delta,n in counts.items() if delta>0),
                decreased=sum(n for delta,n in counts.items() if delta<0),
                max_gain=max(diff.values(),default=0), max_loss=min(diff.values(),default=0),
                mean_change=round(sum(diff.values())/len(diff),4) if diff else None,
                gain_examples=[list(p) for p,value in diff.items() if value==max(counts,default=0) and value>0][:8],
                histogram=dict(sorted(counts.items())))


def summary(points, measurements):
    fields = ('sky','block','effective_max')
    pairs = {'saved_vs_prior':('before','after'),'opened_vs_closed':('closed','after')}
    return {key:{field:deltas(points,measurements[a],measurements[b],field) for field in fields}
            for key,(a,b) in pairs.items()}


def plot_section(output, sources):
    from PIL import Image, ImageDraw, ImageFont

    font_file = 'C:/Windows/Fonts/msyh.ttc'
    title = ImageFont.truetype(font_file, 28)
    label = ImageFont.truetype(font_file, 20)
    small = ImageFont.truetype(font_file, 15)
    scale = [(18, 36, 50), (38, 139, 134), (252, 225, 149)]
    cell = 20
    panel_width, panel_height = 378, 391
    gutter = 18
    canvas = Image.new('RGB', (panel_width*3+gutter*4, 535), '#e8eff1')
    draw = ImageDraw.Draw(canvas)
    draw.text((18, 15), '栖雨阅览馆  原版天空光沿中轴的分布', font=title, fill='#1b3036')
    draw.text((18, 55), 'x = 16 纵剖面  ·  左侧北高窗  ·  右侧南高窗  ·  灰色为量测范围外或非空气格',
              font=label, fill='#364c53')

    def color(level):
        if level < 0:
            return '#a3385d'
        segment = int(level >= 8)
        amount = (level-8)/7 if segment else level/8
        return tuple(round(a+(b-a)*amount) for a,b in zip(scale[segment],scale[segment+1]))

    for index,name in enumerate(('高窗改造前','高窗完成后','本次天空光变化')):
        x = gutter+(panel_width+gutter)*index
        y = 94
        draw.rounded_rectangle((x,y,x+panel_width,y+panel_height),radius=12,fill='#fbfdfd')
        draw.text((x+12,y+10),name,font=label,fill='#213840')
        x0,y0 = x+26,y+44
        for z in range(6,23):
            for yy in range(2,17):
                point = (16,yy,z)
                xx, yp = x0+(z-6)*cell,y0+(16-yy)*cell
                if point not in sources['before']:
                    fill = '#839299'
                else:
                    a,b = (sources[k][point][0] for k in ('before','after'))
                    fill = color((a,b,b-a)[index])
                draw.rectangle((xx,yp,xx+cell-1,yp+cell-1),fill=fill)
        for yy in (3,7,11,15):
            yp = y0+(16-yy)*cell
            draw.text((x+7,yp+3),str(yy),font=small,fill='#253e45')
        for z in (6,10,14,18,22):
            draw.text((x0+(z-6)*cell,y0+304),str(z),font=small,fill='#253e45')
        draw.text((x+12,y+370),'Y 高度   /   Z 沿厅深',font=small,fill='#34515b')

    for level in range(16):
        start = 25+level*19
        draw.rectangle((start,499,start+18,514),fill=color(level))
    draw.text((25,515),'0',font=small,fill='#25424b')
    draw.text((300,515),'15',font=small,fill='#25424b')
    eyes = [p for p in sources['before'] if p[1] == 3]
    changed = sum(sources['before'][p][0] != sources['after'][p][0] for p in eyes)
    note = f'原版天空光级数。眼高 y = 3 的 {len(eyes)} 个空气格中，{changed} 个有变化。'
    draw.text((360,501),note,font=label,fill='#34515b')
    canvas.save(output)


def run(options):
    import json
    output = options.output.resolve()
    output.mkdir(parents=True)
    server = options.server_jar.resolve()
    assert hashlib.sha1(server.read_bytes()).hexdigest()==oracle['BUNDLE_SHA1']
    before,before_record = native['read_model'](options.before.resolve())
    after,after_record = native['read_model'](options.after.resolve())
    assert after_record['previous_sha256']==before_record['source_sha256']
    closed,control = closed_variant(output,before,after,after_record)
    samples = common_air(before.model,after.model,closed)
    assert len(samples)>2000
    fields = {}
    with tempfile.TemporaryDirectory(prefix='vanilla-light-',dir=output) as scratch:
        staging = Path(scratch)
        oracle['unpack_server'](server,staging)
        checks = controls(staging)
        for tag, model in (('before',before.model),('after',after.model),('closed',closed)):
            fields[tag]=measure(model,samples,staging)
        for tag,model in (('before',before.model),('after',after.model)):
            wide = measure(model,samples,staging,margin=2)
            assert fields[tag]==wide, f'{tag} light depends on its chunk edge'
    for work in (before,after):
        assert hashlib.sha256(work.source.read_bytes()).hexdigest()==work.source_sha256
    summary_sections = {'whole':samples,'floor_y2':[p for p in samples if p[1]==2],
                        'eye_y3':[p for p in samples if p[1]==3]}
    known = set(samples)
    summary_sections.update({key:[p for p in coordinates(extent) if p in known] for key,extent in ZONES.items()})
    reports = {key:summary(points,fields) for key,points in summary_sections.items()}
    by_height = {str(y):deltas([p for p in samples if p[1]==y],fields['before'],fields['after'],'sky')
                 for y in range(ROOM[0][1],ROOM[1][1]+1)}
    assert reports['whole']['opened_vs_closed']['sky']['increased']>0
    locations = {}
    floor = native['read'](options.floor.resolve()/'route-audit.json')['after']
    for row in floor['targets']:
        x,y,z = row['feet']
        p=int(x),int(y+1.62),int(z)
        assert p in known,(row,p)
        locations[row['name']]=dict(pos=p,**{tag:field[p] for tag,field in fields.items()})
    csvfile = output/'levels.csv'
    with csvfile.open('x', newline='', encoding='utf8') as target:
        writer = csv.writer(target)
        writer.writerow(['x','y','z','before_sky','before_block','after_sky','after_block','closed_sky','closed_block'])
        for p in samples:
            writer.writerow([*p,*fields['before'][p],*fields['after'][p],*fields['closed'][p]])
    preview = output/'skylight-section.png'
    plot_section(preview,fields)
    result = dict(minecraft='Java Edition 1.20.1',server_bundle_sha1=oracle['BUNDLE_SHA1'],
                  components=['ProtoChunk','ChunkSkyLightSources','LevelLightEngine'],
                  terrain='Stone ground at Y=-1. Loaded surrounding chunks otherwise empty.',
                  boundary=dict(chunk_margin=1,compared_against=2,min_y=-16), world_loaded=False,
                  model_sha256=dict(before=before.source_sha256,after=after.source_sha256),
                  control_closed=control, controls=checks, room_bounds=ROOM, zone_bounds=ZONES,
                  light_level_range=[0,15], samples_csv=csvfile.name,
                  samples_csv_sha256=hashlib.sha256(csvfile.read_bytes()).hexdigest(),
                  opaque_trim_control_matches_prior=fields['closed']==fields['before'],
                  sections=reports, by_height=by_height, operating_eye_samples=locations,
                  comparison_figure=preview.name, figure_sha256=hashlib.sha256(preview.read_bytes()).hexdigest())
    (output/'trial.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(output/'trial.json')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--server-jar',type=Path,required=True)
    cli.add_argument('--before',type=Path,required=True)
    cli.add_argument('--after',type=Path,required=True)
    cli.add_argument('--floor',type=Path,required=True)
    cli.add_argument('--output',type=Path,required=True)
    run(cli.parse_args())
