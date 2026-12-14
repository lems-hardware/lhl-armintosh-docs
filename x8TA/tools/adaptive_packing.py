"""Operand-driven SIMD pairing with mixed single/paired residency.

Bounded static search, not a full saSLP graph or a calibrated latency model.
No guest instructions or memory operations are reordered.
"""
from collections import Counter
import a64_extensions


def candidates(words):
    result=[]
    for i,(a,b) in enumerate(zip(words,words[1:])):
        ea,eb=a64_extensions.decode(a),a64_extensions.decode(b)
        if not ea or ea!=eb or ea['kind']!='simd' or not ea['q']:continue
        d,n,m=a&31,(a>>5)&31,(a>>16)&31
        e,o,p=b&31,(b>>5)&31,(b>>16)&31
        # Both original operations read the pre-pair state. A forward RAW or
        # duplicate destination cannot be represented by one parallel operation.
        if d==e or d in (o,p):continue
        edges=((d,e),(n,o),(m,p))
        if any(x==y for x,y in edges):continue
        if merge((),edges) is not None:result.append((i,edges))
    return result


def merge(existing,added):
    slots={n:(edge,half) for edge in existing for half,n in enumerate(edge)}
    result=list(existing)
    for edge in added:
        a,b=edge
        if a==b:return None
        if any(n in slots and slots[n]!=(edge,half) for half,n in enumerate(edge)):return None
        if edge not in result:
            result.append(edge)
            slots[a]=(edge,0);slots[b]=(edge,1)
    return tuple(sorted(result))


def descriptor(edge,hosts):return dict(members=list(edge),host=hosts.get(edge))

def materialize(words,pairing,fusion):
    uses=Counter()
    for w in words:
        ext=a64_extensions.decode(w)
        if ext and ext['kind']=='simd':uses.update([w&31,(w>>5)&31,(w>>16)&31])
        elif ext and ext['kind']=='memory' and ext['op']=='vector':uses.update([w&31])
    partnered={n for edge in pairing for n in edge}
    units=list(pairing)+[(n,) for n in uses if n not in partnered]
    units.sort(key=lambda group:(-sum(uses[n] for n in group),min(group),group))
    hosts={group:host for group,host in zip(units[:14],range(2,16))}
    singles={group[0]:host for group,host in hosts.items() if len(group)==1}
    groups=[dict(members=list(group),host=host) for group,host in hosts.items() if len(group)==2]
    fusions={};occupied=set()
    if fusion:
        for i,edges in candidates(words):
            if i in occupied:continue
            orientation=edges if all(edge in pairing for edge in edges) else tuple((b,a) for a,b in edges)
            if not all(edge in pairing for edge in orientation):continue
            fusions[i]={name:descriptor(edge,hosts) for name,edge in zip(('rd','rn','rm'),orientation)}
            occupied.add(i+1)
    return dict(mode='adaptive',registers=singles,pairs={},groups=groups,pairing=[list(edge) for edge in pairing],fusions=fusions)



def estimate(words,p):
    slots={n:(group['host'],half) for group in p['groups'] for half,n in enumerate(group['members'])}
    resident={tuple(group['members']) for group in p['groups']}
    # Both split arbitrary gathers and contiguous wide state operands exposed
    # critical-path costs absent from the count model. Keep every pair resident;
    # excess values remain independent instead of emitting wide state spills.
    if any(tuple(edge) not in resident for edge in p['pairing']):return 1<<30
    singles=p['registers'];cost=0;i=0
    while i<len(words):
        if i in p['fusions']:
            cost+=1 # resident wide arithmetic
            i+=2;continue
        w=words[i];ext=a64_extensions.decode(w);rd=w&31
        if ext and ext['kind']=='simd':
            rn,rm=(w>>5)&31,(w>>16)&31
            # High-half shuffles/insertions are weighted above ordinary moves.
            # This exposes critical-path costs omitted by the old count model.
            cost+=1+(not ext['q'])
            cost+=0 if rn in singles else (2 if slots[rn][1] else 0) if rn in slots else 1
            cost+=(2 if slots[rm][1] else 0) if rm in slots else 0
            cost+=2 if rd in slots else 0 if rd in singles else 1
        elif ext and ext['kind']=='memory' and ext['op']=='vector':
            if rd in singles:cost+=1
            elif rd in slots:cost+=3 if ext['load'] or slots[rd][1] else 1
            else:cost+=2
        i+=1
    return cost


def plan(words,fusion=True):
    base=materialize(words,(),fusion);best=base;best_cost=estimate(words,base)
    found=candidates(words) if fusion else []
    proposals=set()
    for _,seed in found:
        for edges in (seed,tuple((b,a) for a,b in seed)):
            initial=merge((),edges)
            if initial is None:continue
            proposals.add(initial);group=initial
            # Grow connected compatible operand constraints. Considering a whole
            # component avoids rejecting a profitable loop one pair at a time.
            changed=True
            while changed:
                changed=False;members={n for edge in group for n in edge}
                for _,extra in found:
                    if not any(n in members for edge in extra for n in edge):continue
                    for orientation in (extra,tuple((b,a) for a,b in extra)):
                        combined=merge(group,orientation)
                        if combined is not None and combined!=group:
                            group=combined;changed=True;break
            proposals.add(group)
    for proposal in tuple(proposals):
        trimmed=proposal
        while trimmed:
            trial=materialize(words,trimmed,fusion)
            resident={tuple(group['members']) for group in trial['groups']}
            reduced=tuple(edge for edge in trimmed if edge in resident)
            if reduced==trimmed:break
            trimmed=reduced
            proposals.add(trimmed)
    current=();proposal_total=len(proposals)
    while proposals:
        winner=None
        for proposal in sorted(proposals):
            combined=merge(current,proposal)
            if combined is None:continue
            trial=materialize(words,combined,fusion);value=estimate(words,trial)
            if value<best_cost and (winner is None or (value,combined)<(winner[0],winner[1])):
                winner=(value,combined,trial)
        if winner is None:break
        best_cost,current,best=winner
        proposals={proposal for proposal in proposals if not set(proposal)<=set(current)}
    best.update(estimated_cost=best_cost,unpacked_cost=estimate(words,base),candidate_count=len(found),proposal_count=proposal_total)
    return best
