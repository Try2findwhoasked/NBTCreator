"""Derive exact contact strips from the observed geometry of a frozen reference."""

from collections import defaultdict
from functools import cache
from itertools import groupby, product
from math import prod

from nbt_building.contact_seam import (
    MAX_CONTACT_CELLS, MAX_CONTACT_STRIPS, compile_contact_seam, contact_observations, empty_face_observations,
    verify_contact_seam,
)
from nbt_composition.large_assembly import _workspace_path, require_creative_workspace
from nbt_composition.scene_interfaces import FACES
from nbt_composition.working_model import WorkingModel, digest, point, world_position
from nbt_registry import effective
from nbt_tools import transformed_state


MAX_PROBE_CELLS = 16384
MAX_MATCH_SAMPLES = 1_048_576
MAX_MATCH_OFFSETS = 4096
FACE_NAMES = {direction:face for face,direction in FACES.items()}


class SeamReferenceError(ValueError):
    def __init__(self,code,message,details):
        super().__init__(message)
        self.code = code
        self.details = details


class SeamFrame:
    """Map the reference canvas and its face grid into the target orientation."""

    def __init__(self,size,translation=(0,0,0),quarter_turns=0,mirror=None):
        if type(quarter_turns) is not int or mirror not in (None,'x','z'):
            raise ValueError('Seam orientation requires integer quarter_turns and an optional x or z mirror')
        self.translation = point(translation)
        self.turns, self.mirror = quarter_turns%4,mirror
        self.component = dict(size=size,anchor=(0,0,0))
        self.transform = dict(position=[0,0,0],quarter_turns=self.turns,mirror=mirror)
        self.axes = []
        target_size = [0,0,0]
        for axis,width in enumerate(size):
            basis = tuple(int(i==axis) for i in range(3))
            direction = world_position(basis,self.component,self.transform)
            target,sign = next((i,n) for i,n in enumerate(direction) if n)
            self.axes.append((target,sign))
            target_size[target] = width
        self.size = tuple(target_size)
        for target,sign in self.axes:
            self.transform['position'][target] = self.translation[target]+(self.size[target]-1 if sign<0 else 0)
        self.corner_origin = self.position((0,0,0),continuous=True)

    def position(self,pos,*,continuous=False):
        return world_position(pos,self.component,self.transform,continuous=continuous)

    def source_block(self,target):
        origin = self.transform['position']
        return tuple(sign*(target[axis]-origin[axis]) for axis,sign in self.axes)

    def state(self,value):
        return transformed_state(value,self.turns,self.mirror) if self.turns or self.mirror else value

    def receipt(self):
        return dict(quarter_turns=self.turns,mirror=self.mirror) if self.turns or self.mirror else {}


def _intervals(values):
    for _, group in groupby(enumerate(sorted(values)),key=lambda row:row[1]-row[0]):
        occupied = [n for _,n in group]
        yield occupied[0],occupied[-1]+1


def _pack_rows(cells):
    rows, ranges = defaultdict(list),defaultdict(list)
    for u,v in cells:
        rows[v].append(u)
    for v,values in rows.items():
        for interval in _intervals(values):
            ranges[interval].append(v)
    return sorted((u0,v0,u1,v1) for (u0,u1),positions in ranges.items() for v0,v1 in _intervals(positions))


def _rectangles(cells):
    direct = _pack_rows(cells)
    swapped = sorted((v0,u0,v1,u1) for u0,v0,u1,v1 in _pack_rows([(v,u) for u,v in cells]))
    return min((direct,swapped),key=lambda rows:(len(rows),rows))


def _strips(groups,resolution,frame):
    strips = []
    for (axis,plane,along,cross,sign,side),cells in sorted(groups.items()):
        for u0,v0,u1,v1 in _rectangles(cells):
            bounds = []
            for u,v in ((u0,v0),(u1,v1)):
                corner = [0.,0.,0.]
                corner[axis],corner[along],corner[cross] = plane/resolution,u/resolution,v/resolution
                bounds.append(frame.position(corner,continuous=True))
            target_axis,normal = frame.axes[axis]
            row = dict(lo=[min(values) for values in zip(*bounds)],hi=[max(values) for values in zip(*bounds)],
                       face=FACE_NAMES[target_axis,sign*normal],along='xyz'[frame.axes[along][0]])
            if side:
                row['side'] = side
            strips.append(row)
    return strips


def _expected(groups,resolution,frame):
    expected = set()
    for (axis,plane,along,cross,sign,side),cells in groups.items():
        normal,direction = frame.axes[axis]
        run,run_sign = frame.axes[along]
        lane,lane_sign = frame.axes[cross]
        origin = frame.corner_origin
        target_plane = origin[normal]*resolution+direction*plane
        run_offset = origin[run]*resolution-int(run_sign<0)
        lane_offset = origin[lane]*resolution-int(lane_sign<0)
        expected.update(((normal,target_plane,run,lane,lane_offset+lane_sign*v),run_offset+run_sign*u,
                         sign*direction,side) for u,v in cells)
    return expected


def derive_seam_template(model,regions,*,resolution=16,max_missing_area=0,max_gap=0,translation=(0,0,0),
                         preserve_voids=False,quarter_turns=0,mirror=None):
    """Keep exactly the known contacts within the requested source faces."""
    frame = SeamFrame(model.size,translation,quarter_turns,mirror)
    policy = dict(resolution=resolution,max_missing_area=max_missing_area,max_gap=max_gap)
    probe = compile_contact_seam(dict(policy,strips=regions),model.size,sample_limit=MAX_PROBE_CELLS)
    if type(preserve_voids) is not bool:
        raise ValueError('preserve_voids must be boolean')
    occupied,empty = defaultdict(set),defaultdict(set)
    unknown_examples = []
    located = unknown = 0
    for sample,(low,high),states in contact_observations(model,probe):
        lane,step,first,second,_,sign = sample
        if low is None or high is None:
            unknown += 1
            if len(unknown_examples)<8:
                unknown_examples.append(dict(positions=[list(first),list(second)],states=list(states)))
        else:
            axis,plane,along,cross,lane_coordinate = lane
            key = axis,plane,along,cross,sign
            if low and high:
                occupied[(*key,'')].add((step,lane_coordinate))
                located += 1
            elif preserve_voids:
                a,b = (low,high) if sign>0 else (high,low)
                side = 'both' if not a and not b else 'first' if not a else 'second'
                empty[(*key,side)].add((step,lane_coordinate))
    count = len(probe['samples'])
    cell_area = 1/resolution**2
    summary = dict(resolution=resolution,scanned_area=count*cell_area,contact_area=located*cell_area,
                   noncontact_area=(count-located-unknown)*cell_area,unverified_area=unknown*cell_area)
    if preserve_voids:
        summary['guarded_empty_area'] = summary['noncontact_area']
    if unknown:
        return dict(status='reference_unverified',measurements=summary,unknown_examples=unknown_examples)
    if not located:
        return dict(status='no_observed_contact',measurements=summary)
    if (count if preserve_voids else located)>MAX_CONTACT_CELLS:
        return dict(status='contact_area_too_large',measurements=summary,maximum_cells=MAX_CONTACT_CELLS)
    strips = _strips(occupied,resolution,frame)
    empty_strips = _strips(empty,resolution,frame)
    if len(strips)+len(empty_strips)>MAX_CONTACT_STRIPS:
        return dict(status='contact_shape_too_fragmented',measurements=summary,
                    strips_required=len(strips)+len(empty_strips),maximum_strips=MAX_CONTACT_STRIPS)
    template = dict(policy,strips=strips)
    if empty_strips:
        template['empty_strips'] = empty_strips
    compiled = compile_contact_seam(template,frame.size)
    actual = {(lane,step,sign,'') for lane,step,_,_,_,sign in compiled['samples']}
    actual.update((sample[0],sample[1],sample[-1],side) for sample,side in compiled['empty_samples'])
    expected = _expected(occupied,resolution,frame)|_expected(empty,resolution,frame)
    if actual!=expected:
        raise ValueError('Extracted strips do not preserve the measured contact and empty cells')
    return dict(status='template_ready',measurements=summary,translation=list(frame.translation),contact_seam=template,
                **frame.receipt())


def _open_reference(workspace,request):
    supplied = request['source_sha256']
    if not isinstance(supplied,str) or len(supplied)!=64 or any(c not in '0123456789abcdef' for c in supplied):
        raise ValueError('Seam reference requires a source SHA256')
    return WorkingModel.open(workspace,_workspace_path(workspace,request['source']),source_sha256=supplied)


def _alignment_status(model,effect,values):
    unknown = False
    for _,occupancy,_ in contact_observations(model,effect,edits=values):
        if False in occupancy:
            return 'rejected'
        unknown |= None in occupancy
    for _,_,_,watched in empty_face_observations(model,effect,edits=values):
        for _,_,occupied,_ in watched:
            if occupied is True:
                return 'rejected'
            unknown |= occupied is None
    return 'unresolved' if unknown else 'matching'


def _orientation_frames(size,match,fixed):
    if 'orientations' not in match:
        return [fixed]
    raw = match['orientations']
    if not isinstance(raw,list) or not 1<=len(raw)<=8:
        raise ValueError('Seam reference matching accepts 1 to 8 distinct orientations')
    frames,seen = [],set()
    for row in raw:
        if not isinstance(row,dict) or row.keys()-{'mirror'}!={'quarter_turns'}:
            raise ValueError('Each seam orientation needs quarter_turns and an optional mirror')
        frame = SeamFrame(size,quarter_turns=row['quarter_turns'],mirror=row.get('mirror'))
        equivalent = (frame.turns+2*int(frame.mirror=='z'))%4,frame.mirror is not None
        if equivalent in seen:
            raise ValueError('Seam reference orientations must be geometrically distinct')
        seen.add(equivalent)
        frames.append(frame)
    return frames


def _alignment_offsets(frame,lo,hi,footprint):
    corners = zip(frame.position(lo),frame.position(hi),strict=True)
    return [range(max(axis)-max(bounds),min(axis)-min(bounds)+1)
            for bounds,axis in zip(corners,zip(*footprint),strict=True)]


def _scan_orientation(model,effects,frame,offsets,expected,read_positions,footprint,counts,record,matrix):
    @cache
    def turn(value):
        try:
            return frame.state(value)
        except ValueError:
            return None

    selection = None
    orientation = dict(quarter_turns=frame.turns,mirror=frame.mirror) if matrix else {}
    for offset in product(*offsets):
        record['offsets_tested'] += 1

        def source(pos):
            return frame.source_block(tuple(p-d for p,d in zip(pos,offset,strict=True)))

        anchor_values = {pos:turn(model.get(source(pos))) for pos in expected}
        if any(value is not None and effective(value)!=expected[pos] for pos,value in anchor_values.items()):
            record['anchor_rejected'] += 1
            continue
        values = {pos:turn(model.get(source(pos))) for pos in read_positions}
        statuses = []
        for key,effect in effects.items():
            status = _alignment_status(model,effect,values)
            counts[key][status] += 1
            statuses.append(status)
        if 'rejected' in statuses:
            continue
        if 'unresolved' in statuses or None in anchor_values.values() or None in values.values():
            record['unresolved_offsets'] += 1
            continue
        record['matching_offsets'] += 1
        if len(record['matches'])<8:
            record['matches'].append(dict(translation=list(offset),source_block=list(source(footprint[0])),
                                          **orientation))
        if selection is None:
            selection = frame,offset,values
    return selection


def _match_repair_reference(model,effects,fixed,match,anchor_state,read_positions):
    if not isinstance(match,dict) or match.keys()-{'anchors','orientations'}!={'source_box'}:
        raise ValueError('Seam reference matching requires a source_box and optional anchors')
    box = match['source_box']
    if not isinstance(box,dict) or box.keys()!={'lo','hi'}:
        raise ValueError('Reference source_box requires inclusive lo and hi')
    lo,hi = point(box['lo']),point(box['hi'])
    if any(not 0<=a<=b<n for a,b,n in zip(lo,hi,model.size,strict=True)):
        raise ValueError('Reference source_box must be inside the reference model')
    raw = match.get('anchors',[])
    if not isinstance(raw,list) or len(raw)>32:
        raise ValueError('Seam reference matching accepts up to 32 anchor positions')
    positions = sorted(set(map(point,raw)))
    if len(positions)!=len(raw) or (positions and anchor_state is None):
        raise ValueError('Seam reference anchors must be distinct, authorized read-only positions')
    anchors = {pos:anchor_state(pos) for pos in positions}
    expected = {pos:effective(value) for pos,value in anchors.items()}
    footprint = sorted(set(read_positions)|anchors.keys())
    frames = _orientation_frames(model.size,match,fixed)
    plans = [(frame,_alignment_offsets(frame,lo,hi,footprint)) for frame in frames]
    total = sum(prod(map(len,offsets)) for _,offsets in plans)
    samples = sum(len(effect['samples'])+len(effect['empty_samples']) for effect in effects.values())+len(anchors)
    record = dict(source_box=dict(lo=list(lo),hi=list(hi)),offsets_tested=0,anchor_rejected=0,
                  unresolved_offsets=0,matching_offsets=0,matches=[],
                  anchors=[dict(position=list(pos),state=value) for pos,value in anchors.items()])
    counts = {key:dict(rejected=0,unresolved=0,matching=0) for key in effects}
    if len(effects)>1:
        record['checks'] = counts
    matrix = 'orientations' in match
    if matrix:
        record['orientations'] = [dict(quarter_turns=frame.turns,mirror=frame.mirror,offsets=prod(map(len,offsets)))
                                  for frame,offsets in plans]
    if total>MAX_MATCH_OFFSETS or total*samples>MAX_MATCH_SAMPLES:
        raise SeamReferenceError('SEAM_REFERENCE_RANGE_TOO_LARGE','参考搜索范围超过接面采样预算',
                                 dict(record,offsets=total,offset_budget=MAX_MATCH_OFFSETS,
                                      sample_budget=MAX_MATCH_SAMPLES))

    selection = None
    totals = ('offsets_tested','anchor_rejected','unresolved_offsets','matching_offsets')
    for index,(frame,offsets) in enumerate(plans):
        previous = {key:record[key] for key in totals}
        found = _scan_orientation(model,effects,frame,offsets,expected,read_positions,footprint,counts,record,matrix)
        selection = selection or found
        if matrix:
            record['orientations'][index].update({key:record[key]-previous[key] for key in totals})
    if record['matching_offsets']>1:
        raise SeamReferenceError('SEAM_REFERENCE_AMBIGUOUS','参考区域中有多个满足接面和留空的位置',record)
    if record['unresolved_offsets']:
        raise SeamReferenceError('SEAM_REFERENCE_UNVERIFIED','部分参考位置的几何无法核实，无法确认唯一匹配',record)
    if selection is None:
        raise SeamReferenceError('SEAM_REFERENCE_NOT_FOUND','参考区域中未找到满足接面和留空的位置',record)
    return (*selection,record)


def open_repair_references(workspace,request,effects,*,anchor_state=None):
    """Map one reference alignment into the union of several signed check footprints."""
    required = {'source','source_sha256'}
    optional = {'translation','quarter_turns','mirror','match'}
    if not isinstance(request,dict) or not required<=request.keys()<=required|optional:
        raise ValueError('Seam repair reference requires source and source_sha256 with an optional orientation')
    if 'match' in request and 'translation' in request:
        raise ValueError('Seam reference matching and explicit translation are mutually exclusive')
    automatic_orientation = isinstance(request.get('match'),dict) and 'orientations' in request['match']
    if automatic_orientation and request.keys()&{'quarter_turns','mirror'}:
        raise ValueError('Seam reference orientation search and fixed orientation are mutually exclusive')
    work = _open_reference(workspace,request)
    frame = SeamFrame(work.model.size,request.get('translation',(0,0,0)),request.get('quarter_turns',0),request.get('mirror'))
    matching = None
    translation = frame.translation
    read_positions = sorted({pos for effect in effects.values() for pos in effect['read_positions']})
    if 'match' in request:
        try:
            frame,translation,values,matching = _match_repair_reference(
                work.model,effects,frame,request['match'],anchor_state,read_positions)
        except SeamReferenceError as error:
            error.details.update(source_sha256=work.source_sha256)
            if not automatic_orientation:
                error.details.update(frame.receipt())
            raise
        finally:
            work._unchanged()
    else:
        values = {}
        for target in read_positions:
            pos = frame.source_block(target)
            if not all(0<=n<size for n,size in zip(pos,work.model.size,strict=True)):
                raise ValueError('Signed seam translation falls outside its reference model')
            values[target] = frame.state(work.model.get(pos))
    records = {}
    for key,effect in effects.items():
        proof,issue = verify_contact_seam(work.model,effect,edits=values)
        if issue or proof['missing_area']:
            raise ValueError('Translated reference must reproduce the signed contact and empty faces exactly')
        record = dict(source=work.source.relative_to(work.workspace).as_posix(),source_sha256=work.source_sha256,
                      translation=list(translation),read_positions=len(effect['read_positions']),
                      contact_area=proof['contact_area'],**frame.receipt())
        if automatic_orientation:
            record.update(quarter_turns=frame.turns,mirror=frame.mirror)
        if 'guarded_empty_area' in proof:
            record['guarded_empty_area'] = proof['guarded_empty_area']
        records[key] = record
    return work,values,records,matching


def open_repair_reference(workspace,request,effect,*,anchor_state=None):
    """Map a single signed seam using the same alignment as joint repair."""
    work,values,records,matching = open_repair_references(workspace,request,{None:effect},anchor_state=anchor_state)
    record = records[None]
    if matching is not None:
        record['match'] = matching
    return work,values,record


def extract_seam_template(workspace,request):
    workspace = require_creative_workspace(workspace)
    required = {'source','source_sha256','regions'}
    if (not isinstance(request,dict) or not required<=request.keys()
            or request.keys()-required-{'resolution','max_missing_area','max_gap','translation','preserve_voids',
                                       'quarter_turns','mirror'}):
        raise ValueError('Seam template needs a source, its SHA256 and coarse regions')
    work = _open_reference(workspace,request)
    translation = point(request.get('translation',[0,0,0]))
    result = derive_seam_template(work.model,request['regions'],resolution=request.get('resolution',16),
                  max_missing_area=request.get('max_missing_area',0),max_gap=request.get('max_gap',0),
                  translation=translation,preserve_voids=request.get('preserve_voids',False),
                  quarter_turns=request.get('quarter_turns',0),mirror=request.get('mirror'))
    work._unchanged()
    if result['status']=='template_ready':
        binding = [work.source_sha256,request['regions'],result['translation'],result['contact_seam']]
        if 'quarter_turns' in result:
            binding.append(dict(quarter_turns=result['quarter_turns'],mirror=result['mirror']))
        result['template_sha256'] = digest(binding)
    return dict(kind='nbtcreator-seam-template',source_sha256=work.source_sha256,**result)
