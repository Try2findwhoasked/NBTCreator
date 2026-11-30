"""Track continuous half-cell risers for local roof trials."""
from collections import Counter


SHORT_RETURN_MAX_HALF_BLOCKS = 4


def _runs(mask):
    while mask:
        start = (mask & -mask).bit_length()-1
        tail = mask >> start
        length = (tail ^ (tail+1)).bit_length()-1
        yield start,start+length
        mask &= ~(((1<<length)-1)<<start)


class InteriorRisers:
    """Represent each directed seam and elevation pair as a separate strip."""
    def __init__(self,heights,interior,*,exposed=False):
        self.inside = {(x,z) for x,z in heights if (x//2,z//2) in interior}
        self.exposed = exposed
        greatest = max((max(p) for p in self.inside),default=0)+1
        self.lengths = tuple(range(greatest,0,-1))
        self.zero = (0,)*len(self.lengths)
        self.strips = {}
        for x,z in sorted(self.inside):
            a = x,z
            for b in ((x+1,z),(x,z+1)):
                if b in self.inside and heights[a]!=heights[b]:
                    for line,k in self._keys(a,b,heights[a],heights[b]):
                        self.strips[line] = self.strips.get(line,0)|(1<<k)

    @staticmethod
    def _edge(a,b,negative,positive):
        x,z = a
        axis,line,k = (0,x+1,z) if a[0]!=b[0] else (1,z+1,x)
        return (axis,line,negative,positive),k

    def _keys(self,a,b,negative,positive):
        edge,k = self._edge(a,b,negative,positive)
        if not self.exposed:
            yield edge,k
            return
        axis,line,_,_ = edge
        rising = negative<positive
        low,high = sorted((negative,positive))
        for y in range(low,high):
            sides = (y,y+1) if rising else (y+1,y)
            yield (axis,line,*sides),k

    @staticmethod
    def _ends(axis,line,k):
        return ((line,k),(line,k+1)) if axis==0 else ((k,line),(k+1,line))

    def _incident(self,axis,line,k,low,high,updates):
        first,second = (axis,line,low,high),(axis,line,high,low)
        mask = updates.get(first,self.strips.get(first,0))|updates.get(second,self.strips.get(second,0))
        return ((mask >> (k-1))&1 if k else 0),(mask >> k)&1

    def _turns_at(self,x,z,low,high,updates):
        return sum(self._incident(0,x,z,low,high,updates))*sum(self._incident(1,z,x,low,high,updates))

    def _vertices(self, strips):
        for (axis,line,a,b),mask in strips.items():
            low,high = min(a,b),max(a,b)
            for start,end in _runs(mask):
                for k in range(start,end):
                    for x,z in self._ends(axis,line,k):
                        yield x,z,low,high

    def turn_sites(self):
        return {vertex:turns for vertex in set(self._vertices(self.strips))
                if (turns:=self._turns_at(*vertex,{}))}

    def total_turns(self):
        return sum(self.turn_sites().values())

    def turn_delta(self,updates):
        changed = {line:mask^self.strips.get(line,0) for line,mask in updates.items()}
        return sum(self._turns_at(*vertex,updates)-self._turns_at(*vertex,{})
                   for vertex in set(self._vertices(changed)))

    def longest(self):
        return max((end-start for mask in self.strips.values() for start,end in _runs(mask)),default=0)

    def longest_run(self):
        return min(((*key,start,end) for key,mask in self.strips.items() for start,end in _runs(mask)),
                   key=lambda row:(row[4]-row[5],row),default=None)

    def covering_run(self,key,start,end,updates):
        return next(((*key,lo,hi) for lo,hi in _runs(updates.get(key,self.strips.get(key,0)))
                     if lo<=start<end<=hi),None)

    def _short_returns(self,keys,updates):
        for key in keys:
            axis,line,a,b = key
            low,high = min(a,b),max(a,b)
            for start,end in _runs(updates.get(key,self.strips.get(key,0))):
                if end-start>SHORT_RETURN_MAX_HALF_BLOCKS:
                    continue
                if (self._incident(axis,line,start,low,high,updates)!=(0,1) or
                        self._incident(axis,line,end,low,high,updates)!=(1,0)):
                    continue
                first = self._incident(1-axis,start,line,low,high,updates)
                last = self._incident(1-axis,end,line,low,high,updates)
                if first==last and sum(first)==1:
                    yield (*key,start,end),1 if first[1] else -1

    def short_return_sites(self):
        return dict(self._short_returns(self.strips,{}))

    def short_return_delta(self,updates):
        changed = {key:mask^self.strips.get(key,0) for key,mask in updates.items()}
        # Same-level lines through the changed endpoints can lose or gain a return.
        keys = {(axis,line,a,b) for x,z,low,high in set(self._vertices(changed))
                for axis,line in ((0,x),(1,z)) for a,b in ((low,high),(high,low))}
        return sum(1 for _ in self._short_returns(keys,updates))-sum(1 for _ in self._short_returns(keys,{}))

    def edge_priorities(self,*,contours=False,short_returns=False):
        priorities = {}
        returns = self.short_return_sites() if short_returns else {}
        for (axis,line,a,b),mask in self.strips.items():
            low,high = min(a,b),max(a,b)
            for start,end in _runs(mask):
                for k in range(start,end):
                    edge = ((line-1,k),(line,k)) if axis==0 else ((k,line-1),(k,line))
                    length = (end-start,-abs(2*k+1-start-end))
                    turns = sum(self._turns_at(x,z,low,high,{}) for x,z in self._ends(axis,line,k)) if contours else 0
                    weight = (turns,*length) if contours else length
                    candidate = (int((axis,line,a,b,start,end) in returns),*weight) if short_returns else weight
                    priorities[edge] = max(priorities.get(edge,candidate),candidate)
        return priorities

    def evaluate(self,heights,trial,edges):
        updates = {}
        for a,b,_ in edges:
            if a not in self.inside or b not in self.inside:
                continue
            before = heights[a],heights[b]
            after = trial.get(a,before[0]),trial.get(b,before[1])
            if before==after:
                continue
            if before[0]!=before[1]:
                for line,k in self._keys(a,b,*before):
                    updates[line] = updates.get(line,self.strips.get(line,0))&~(1<<k)
            if after[0]!=after[1]:
                for line,k in self._keys(a,b,*after):
                    updates[line] = updates.get(line,self.strips.get(line,0))|(1<<k)
        counts = Counter()
        for line,mask in updates.items():
            old = self.strips.get(line,0)
            if mask!=old:
                counts.update(end-start for start,end in _runs(mask))
                counts.subtract(end-start for start,end in _runs(old))
        return tuple(counts[length] for length in self.lengths),updates

    def apply(self,updates):
        for line,mask in updates.items():
            if mask:
                self.strips[line]=mask
            else:
                self.strips.pop(line,None)
