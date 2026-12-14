"""Bounded pure-integer NEON SSA windows with value-lifetime allocation.

Windows commit at their boundary; generic guest-PC entries and short budgets
remain in state_codegen. No guest loads, stores, branches or faults move.
"""
from collections import Counter
from dataclasses import dataclass
import a64_extensions


@dataclass(frozen=True)
class Node:
    pc: int
    result: int
    sources: tuple
    op: str
    lane: int
    q: bool

    @property
    def opcode(self):
        return {'and':'pand','or':'por','xor':'pxor'}.get(self.op) or 'p'+self.op+{1:'b',2:'w',4:'d',8:'q'}[self.lane]


def lift(words):
    """One definition per value; architectural outputs are explicit live-outs."""
    current={};inputs={};nodes=[];next_value=0
    for pc,w in enumerate(words):
        e=a64_extensions.decode(w)
        if not e or e['kind']!='simd':raise ValueError('value windows admit only pure integer NEON')
        sources=[]
        for reg in ((w>>5)&31,(w>>16)&31):
            if reg not in current:
                current[reg]=next_value;inputs[next_value]=reg;next_value+=1
            sources.append(current[reg])
        result=next_value;next_value+=1
        current[w&31]=result
        nodes.append(Node(pc,result,tuple(sources),e['op'],e['lane'],e['q']))
    written={w&31 for w in words}
    outputs={reg:current[reg] for reg in sorted(written)}
    return nodes,inputs,outputs


def windows(words):
    result=[];start=None
    for i in range(len(words)+1):
        e=a64_extensions.decode(words[i]) if i<len(words) else None
        if e and e['kind']=='simd':
            if start is None:start=i
        elif start is not None:
            if i-start>=2:result.append((start,i))
            start=None
    return result


def schedule(nodes,packing,lookahead=8):
    """Bounded ready-node pairing, with commutative source alignment.

Source-pair reuse links dependency chains. All actual dependencies use SSA IDs,
so overwriting an architectural register cannot hide a RAW/WAR dependency.
"""
    remaining=list(nodes);done=set();produced={n.result for n in nodes};groups=[]
    paired=set()
    consumers=set()
    for a in nodes:
        for b in nodes:
            if not 0<b.pc-a.pc<lookahead:continue
            if (a.op,a.lane,a.q)!=(b.op,b.lane,True):continue
            consumers.update((x,y) for x in a.sources for y in b.sources)
    while remaining:
        ready=[n for n in remaining if all(v not in produced or v in done for v in n.sources)]
        first=ready[0];chosen=None;best=-1
        if packing and first.q:
            for other in ready[1:lookahead]:
                if other.pc-first.pc>=lookahead:continue
                if (other.op,other.lane,other.q)!=(first.op,first.lane,first.q):continue
                orders=[other.sources]
                if first.op!='sub':orders.append(other.sources[::-1])
                for sources in orders:
                    edges=tuple(zip(first.sources,sources))
                    reuse=sum(edge in paired for edge in edges)
                    # Prefer pair chains; shared sources are legal splats.
                    future=int((first.result,other.result) in consumers)
                    score=2*reuse+future+sum(x==y for x,y in edges)
                    if score>best and (reuse or future):best=score;chosen=(other,sources)
        if chosen:
            other,sources=chosen
            groups.append(((first,other),(first.sources,sources)))
            paired.add((first.result,other.result))
            remaining.remove(other);done.add(other.result)
        else:groups.append(((first,),(first.sources,)))
        remaining.remove(first);done.add(first.result)
    return groups


class Allocator:
    def __init__(self,inputs,outputs,groups):
        self.inputs=inputs;self.outputs=outputs;self.out=[];self.units={};self.location={};self.spills={};self.free=list(range(2,16));self.spill_count=0;self.splats=set()
        self.uses=Counter(v for ns,ss in groups for sources in ss for v in sources)
        self.uses.update(outputs.values())
        self.positions={};self.step=0
        for i,(_,ss) in enumerate(groups):
            for sources in ss:
                for v in sources:self.positions.setdefault(v,[]).append(i)
        for v in outputs.values():self.positions.setdefault(v,[]).append(len(groups))

    def memory(self,v):
        if v in self.inputs:return f'{288+16*self.inputs[v]}(%rdi)'
        if v not in self.spills:raise AssertionError('unmaterialized SSA value')
        return f'{16*self.spills[v]}(%rsp)'

    def operand(self,v,scratch):
        if v not in self.location:return self.memory(v)
        host,half=self.location[v]
        if half:
            self.out.append(f'vextracti128 $1,%ymm{host},%xmm{scratch}')
            return f'%xmm{scratch}'
        return f'%xmm{host}'

    def pair(self,values,scratch):
        a,b=values
        if a==b and a in self.location and self.location[a][0] in self.splats:
            return f'%ymm{self.location[a][0]}'
        if a in self.location and b in self.location:
            h,half=self.location[a];k,other=self.location[b]
            if h==k and half==0 and other==1:return f'%ymm{h}'
        low=self.operand(a,scratch)
        if low!=f'%xmm{scratch}':self.out.append(f'vmovdqu {low},%xmm{scratch}')
        if a==b:self.out.append(f'vinserti128 $1,%xmm{scratch},%ymm{scratch},%ymm{scratch}')
        elif b in self.location:
            h,half=self.location[b]
            if half:self.out.append(f'vperm2i128 $48,%ymm{h},%ymm{scratch},%ymm{scratch}')
            else:self.out.append(f'vinserti128 $1,%xmm{h},%ymm{scratch},%ymm{scratch}')
        else:self.out.append(f'vinserti128 $1,{self.memory(b)},%ymm{scratch},%ymm{scratch}')
        return f'%ymm{scratch}'

    def consume(self,values):
        for v in values:self.uses[v]-=1
        for h,unit in list(self.units.items()):
            if all(self.uses[v]==0 for v in unit):
                for v in unit:self.location.pop(v,None)
                del self.units[h];self.free.append(h)

    def allocate(self,values):
        if not self.free:
            # Evict the unit whose nearest remaining use is furthest away.
            def distance(h):
                return min((p for v in self.units[h] for p in self.positions.get(v,()) if p>self.step),default=1<<30)
            h=max(self.units,key=lambda h:(distance(h),-h))
            for half,v in enumerate(self.units.pop(h)):
                if self.uses[v] and v not in self.inputs and v not in self.spills:
                    self.spills[v]=self.spill_count;self.spill_count+=1
                    instruction=f'vextracti128 $1,%ymm{h}' if half else f'vmovdqu %xmm{h}'
                    self.out.append(f'{instruction},{self.memory(v)}')
                self.location.pop(v,None)
        else:
            h=min(self.free);self.free.remove(h)
        self.splats.discard(h)
        self.units[h]=tuple(values)
        for half,v in enumerate(values):self.location[v]=(h,half)
        return h

    def emit(self,groups):
        for step,(nodes,sources) in enumerate(groups):
            self.step=step
            # Repeated immutable input columns can stay packed. This avoids
            # rebuilding loop-invariant pair/splat operands at every operation.
            if len(nodes)==2:
                for values in zip(*sources):
                    a,b=values
                    if any(v not in self.inputs or v in self.location or self.uses[v]<=1 for v in values):continue
                    h=self.allocate(tuple(dict.fromkeys(values)))
                    self.out.append(f'vmovdqu {self.memory(a)},%xmm{h}')
                    if a==b:
                        self.out.append(f'vinserti128 $1,%xmm{h},%ymm{h},%ymm{h}')
                        self.splats.add(h)
                    else:self.out.append(f'vinserti128 $1,{self.memory(b)},%ymm{h},%ymm{h}')
            # Retain repeated inputs lazily. Single-use inputs stay as legal
            # memory operands; pressure eviction can reload immutable inputs.
            for v in dict.fromkeys(v for ss in sources for v in ss):
                if v in self.inputs and v not in self.location and self.uses[v]>1:
                    h=self.allocate((v,))
                    self.out.append(f'vmovdqu {self.memory(v)},%xmm{h}')
            if len(nodes)==2:
                left=self.pair((sources[0][0],sources[1][0]),0)
                right=self.pair((sources[0][1],sources[1][1]),1)
                self.consume(v for ss in sources for v in ss)
                h=self.allocate([n.result for n in nodes])
                self.out.append(f'v{nodes[0].opcode} {right},{left},%ymm{h}')
            else:
                n=nodes[0];a,b=sources[0]
                left=self.operand(a,0)
                if not left.startswith('%'):self.out.append(f'vmovdqu {left},%xmm0');left='%xmm0'
                right=self.operand(b,1)
                self.consume((a,b));h=self.allocate((n.result,))
                self.out.append(f'v{n.opcode} {right},{left},%xmm{h}')
                if not n.q:self.out.append(f'vmovq %xmm{h},%xmm{h}')
            self.consume(())  # Release results with no uses or live-out.
        for reg,v in self.outputs.items():
            source=self.operand(v,0)
            if not source.startswith('%'):self.out.append(f'vmovdqu {source},%xmm0');source='%xmm0'
            self.out.append(f'vmovdqu {source},{288+16*reg}(%rdi)')
        size=16*self.spill_count
        if size:return [f'lea -{size}(%rsp),%rsp']+self.out+[f'lea {size}(%rsp),%rsp']
        return self.out


def compile_window(words,packing=True):
    nodes,inputs,outputs=lift(words)
    def compile_variant(pack):
        groups=schedule(nodes,pack);allocator=Allocator(inputs,outputs,groups);body=allocator.emit(groups)
        return body,dict(nodes=len(nodes),pairs=sum(len(ns)==2 for ns,_ in groups),spills=allocator.spill_count,instructions=len(body))
    body,stats=compile_variant(False)
    if packing:
        packed,packed_stats=compile_variant(True)
        # Compare complete construction/materialization cost with the same
        # allocator. This is an instruction-count guard, not a latency oracle.
        if len(packed)<len(body):return packed,dict(packed_stats,selected='packed',single_instructions=len(body))
        stats.update(rejected_packed_instructions=len(packed),rejected_pairs=packed_stats['pairs'])
    return body,dict(stats,selected='single')
