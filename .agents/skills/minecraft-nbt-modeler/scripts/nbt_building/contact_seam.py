"""Measure missing contact area and straight gaps on declared block interfaces."""

from collections import Counter, defaultdict
from functools import lru_cache
from itertools import groupby, product

from nbt_building.detail_bearing import _geometry
from nbt_building.fixture_support import _faces
from nbt_composition.scene_interfaces import FACES


# The shared masks list down/up, west/east, then north/south.
MASK_AXIS = (2,0,4)
MASK_FACES = ('down','up','west','east','north','south')
MAX_CONTACT_CELLS = 4096
MAX_CONTACT_STRIPS = 16
MAX_DEFECT_BLOCKS = 128


class _DefectBlocks:
    def __init__(self):
        self.states = {}
        self.counts = defaultdict(Counter)

    def add(self,pos,state,face,kind):
        self.states[pos] = state
        self.counts[pos][kind,face] += 1

    def report(self,cell_area):
        ordered = sorted(self.counts,key=lambda pos:(-sum(self.counts[pos].values()),pos))
        totals = Counter()
        for counts in self.counts.values():
            totals.update({kind for kind,_ in counts})
        blocks = []
        for pos in ordered[:MAX_DEFECT_BLOCKS]:
            faces = [dict(kind=kind,face=MASK_FACES[face],area=count*cell_area)
                     for (kind,face),count in sorted(self.counts[pos].items())]
            blocks.append(dict(position=list(pos),state=self.states[pos],faces=faces))
        return dict(position_count=len(ordered),complete=len(ordered)<=MAX_DEFECT_BLOCKS,
                    positions_by_kind=dict(sorted(totals.items())),blocks=blocks)


def _coordinate(value,resolution):
    if not isinstance(value,list) or len(value)!=3:
        raise ValueError('Contact seam points need three world coordinates')
    if any(type(n) not in (int,float) or not 0<=n<=1_000_000 or (n*resolution)%1 for n in value):
        raise ValueError('Contact seam coordinates must align with the selected grid')
    return tuple(int(n*resolution) for n in value)


def _interface_positions(axis,plane,u,v,tangent,resolution):
    low = [0,0,0]
    low[axis] = plane//resolution-1
    low[tangent[0]],low[tangent[1]] = u//resolution,v//resolution
    high = list(low)
    high[axis] += 1
    return tuple(low),tuple(high)


def compile_contact_seam(spec,size,*,sample_limit=MAX_CONTACT_CELLS):
    if not isinstance(spec,dict) or spec.keys()-{'resolution','empty_strips'}!={'strips','max_missing_area','max_gap'}:
        raise ValueError('Contact seam requires strips, max_missing_area and max_gap')
    resolution = spec.get('resolution',2)
    if type(resolution) is not int or resolution not in (2,16):
        raise ValueError('Contact seam resolution must be 2 or 16 subdivisions per block')
    area, gap = spec['max_missing_area'],spec['max_gap']
    if type(area) not in (int,float) or not 0<=area<=1024 or (resolution**2*area)%1:
        raise ValueError('Missing contact area must use whole grid-cell areas')
    if type(gap) not in (int,float) or not 0<=gap<=128 or (resolution*gap)%1:
        raise ValueError('Maximum seam gap must align with the selected grid')
    strips = spec['strips']
    empty = spec.get('empty_strips',[])
    if not isinstance(strips,list) or not 1<=len(strips)<=MAX_CONTACT_STRIPS:
        raise ValueError('Contact seam requires 1 to 16 strips')
    if not isinstance(empty,list) or len(strips)+len(empty)>MAX_CONTACT_STRIPS:
        raise ValueError('Contact and empty strips must fit the combined strip limit')
    seen, samples, empty_samples, read = set(),[],[],set()
    bands = [(strip,False) for strip in strips]+[(strip,True) for strip in empty]
    for strip,is_empty in bands:
        fields = {'lo','hi','face','along'}|({'side'} if is_empty else set())
        if not isinstance(strip,dict) or strip.keys()!=fields:
            raise ValueError('Contact strip requires lo, hi, face and along')
        side = strip.get('side')
        if is_empty and side not in ('first','second','both'):
            raise ValueError('Empty strip side must be first, second or both')
        lo,hi = _coordinate(strip['lo'],resolution),_coordinate(strip['hi'],resolution)
        face, along = strip['face'],strip['along']
        if not isinstance(face,str) or face not in FACES or along not in ('x','y','z'):
            raise ValueError('Contact strip needs a known face and direction')
        axis,sign = FACES[face]
        lane_axis = 'xyz'.index(along)
        tangent = tuple(i for i in range(3) if i!=axis)
        plane = lo[axis]
        if (lane_axis==axis or plane!=hi[axis] or plane%resolution or not 0<plane<resolution*size[axis]
                or any(not 0<=lo[i]<hi[i]<=resolution*size[i] for i in tangent)):
            raise ValueError('Contact strip must lie on an in-bounds block face, with positive tangent dimensions')
        cells = (hi[tangent[0]]-lo[tangent[0]])*(hi[tangent[1]]-lo[tangent[1]])
        if len(samples)+len(empty_samples)+cells>sample_limit:
            raise ValueError(f'Contact seam exceeds {sample_limit} sampled face cells')
        cross = next(i for i in tangent if i!=lane_axis)
        for u,v in product(*(range(lo[i],hi[i]) for i in tangent)):
            key = axis,plane,u,v
            if key in seen:
                raise ValueError('Contact strips must not overlap')
            seen.add(key)
            low,high = _interface_positions(axis,plane,u,v,tangent,resolution)
            read.update((low,high))
            across = (u,v)[tangent.index(cross)]
            step = (u,v)[tangent.index(lane_axis)]
            bit = 1 << (resolution*(u%resolution)+(v%resolution))
            sample = ((axis,plane,lane_axis,cross,across),step,low,high,bit,sign)
            if is_empty:
                empty_samples.append((sample,side))
            else:
                samples.append(sample)
    return dict(samples=samples,empty_samples=empty_samples,read_positions=sorted(read),
                max_missing_area=area,max_gap=gap,resolution=resolution)


def _face_mask(rectangles,resolution):
    mask = 0
    for rectangle in rectangles:
        if any(not 0<=n<=1 or (n*resolution)%1 for n in rectangle):
            return None
        u0,v0,u1,v1 = (int(v*resolution) for v in rectangle)
        row = ((1 << (v1-v0))-1) << v0
        for u in range(u0,u1):
            mask |= row << (u*resolution)
    return mask


@lru_cache(maxsize=512)
def seam_face_masks(value,resolution):
    if resolution==2:
        return _geometry(value)
    faces = _faces(value)
    return None if faces is None else tuple(_face_mask(row,resolution) for row in faces)


def _runs(missing,resolution):
    segments = []
    for lane, positions in sorted(missing.items()):
        axis,plane,along,cross,coordinate = lane
        for _, group in groupby(enumerate(sorted(positions)),key=lambda row:row[1]-row[0]):
            values = [n for _,n in group]
            start,end = [0,0,0],[0,0,0]
            start[axis] = end[axis] = plane/resolution
            start[cross] = end[cross] = (coordinate+.5)/resolution
            start[along],end[along] = values[0]/resolution,(values[-1]+1)/resolution
            segments.append(dict(along='xyz'[along],start=start,end=end,length=len(values)/resolution))
    return sorted(segments,key=lambda row:(-row['length'],row['start'],row['end']))


def contact_observations(model,effect, *, edits=None,samples=None):
    """Read each signed interface's geometry once per participating block."""
    known = {}
    edits = edits or {}
    resolution = effect['resolution']
    for sample in effect['samples'] if samples is None else samples:
        lane,_,low,high,bit,_ = sample
        for pos in (low,high):
            if pos not in known:
                value = edits[pos] if pos in edits else model.get(pos)
                known[pos] = value,None if value is None else seam_face_masks(value,resolution)
        lower,low_mask = known[low]
        upper,high_mask = known[high]
        mask = MASK_AXIS[lane[0]]
        a = None if low_mask is None or low_mask[mask+1] is None else bool(low_mask[mask+1]&bit)
        b = None if high_mask is None or high_mask[mask] is None else bool(high_mask[mask]&bit)
        yield sample,(a,b),(lower,upper)


def empty_face_observations(model,effect,*,edits=None):
    """Yield the watched block faces in the strip's declared direction."""
    empty = effect['empty_samples']
    observations = contact_observations(model,effect,edits=edits,samples=(sample for sample,_ in empty))
    for (_,side),(sample,occupancy,states) in zip(empty,observations,strict=True):
        lane,_,low,high,_,sign = sample
        face = MASK_AXIS[lane[0]]
        pair = tuple(zip((low,high),(face+1,face),occupancy,states,strict=True))
        if sign<0:
            pair = pair[::-1]
        watched = pair if side=='both' else pair[:1] if side=='first' else pair[1:]
        yield sample,side,pair,watched


def _empty_faces(model,effect,edits,defects):
    empty = effect['empty_samples']
    intrusions,examples = defaultdict(list),[]
    occupied, unresolved = 0,0
    shown = set()
    for sample,side,pair,watched in empty_face_observations(model,effect,edits=edits):
        lane,index,*_ = sample
        occupancy = tuple(row[2] for row in watched)
        for pos,face,hit,value in watched:
            if hit is not False:
                defects.add(pos,value,face,'filled_void' if hit else 'void_unverified')
        if None in occupancy:
            unresolved += 1
            reason = 'unverified'
        elif any(occupancy):
            occupied += 1
            reason = 'intruded'
            intrusions[lane].append(index)
        else:
            continue
        key = reason,tuple(row[0] for row in pair)
        if len(examples)<16 and key not in shown:
            shown.add(key)
            examples.append(dict(side=side,reason=reason,positions=[list(row[0]) for row in pair],
                                 states=[row[3] for row in pair]))
    resolution = effect['resolution']
    cell_area = 1/resolution**2
    segments = _runs(intrusions,resolution)
    return dict(guarded_empty_area=len(empty)*cell_area,intruded_area=occupied*cell_area,
                empty_unverified_area=unresolved*cell_area,longest_intrusion=segments[0]['length'] if segments else 0,
                intrusion_segments=segments[:16],empty_examples=examples)


def verify_contact_seam(model,effect, *, edits=None):
    missing = defaultdict(list)
    deficiencies, examples = Counter(),[]
    defects = _DefectBlocks()
    shown = set()
    contact, unresolved = 0,0
    for sample,(a,b),(lower,upper) in contact_observations(model,effect,edits=edits):
        lane,index,low,high,_,sign = sample
        face = MASK_AXIS[lane[0]]
        if a is not True:
            defects.add(low,lower,face+1,'contact_unverified' if a is None else 'missing_contact')
        if b is not True:
            defects.add(high,upper,face,'contact_unverified' if b is None else 'missing_contact')
        if a is None or b is None:
            unresolved += 1
            reason = 'unverified'
        else:
            first,second = (a,b) if sign>0 else (b,a)
            if first and second:
                contact += 1
                continue
            missing[lane].append(index)
            reason = 'both_missing' if not first and not second else 'first_missing' if not first else 'second_missing'
        deficiencies[reason] += 1
        from_to = (low,high) if sign>0 else (high,low)
        key = reason,from_to
        if len(examples)<16 and key not in shown:
            shown.add(key)
            values = (lower,upper) if sign>0 else (upper,lower)
            examples.append(dict(reason=reason,positions=[list(p) for p in from_to],states=list(values)))
    resolution = effect['resolution']
    cell_area = 1/resolution**2
    segments = _runs(missing,resolution)
    longest = segments[0]['length'] if segments else 0
    area = (len(effect['samples'])-contact-unresolved)*cell_area
    proof = dict(resolution=resolution,expected_area=len(effect['samples'])*cell_area,contact_area=contact*cell_area,
                 missing_area=area,unverified_area=unresolved*cell_area,longest_gap=longest,gap_count=len(segments),gaps=segments[:16],
                 missing_by_side=dict(deficiencies),examples=examples,
                 max_missing_area=effect['max_missing_area'],max_gap=effect['max_gap'])
    if effect['empty_samples']:
        proof.update(_empty_faces(model,effect,edits,defects))
    proof['block_defects'] = defects.report(cell_area)
    if unresolved:
        return None,dict(code='CONTACT_SEAM_UNVERIFIED',**proof)
    if proof.get('empty_unverified_area'):
        return None,dict(code='CONTACT_SEAM_VOID_UNVERIFIED',**proof)
    if area>effect['max_missing_area'] or longest>effect['max_gap']:
        return None,dict(code='CONTACT_SEAM_GAP',**proof)
    if proof.get('intruded_area'):
        return None,dict(code='CONTACT_SEAM_VOID_FILLED',**proof)
    return proof,None
