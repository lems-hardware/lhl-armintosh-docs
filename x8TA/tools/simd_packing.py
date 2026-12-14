"""Bounded SIMD allocation and adjacent independent instruction pairing.

This is an adaptation of asymmetric register packing, not saSLP's combining
 graph, memory reordering, alias versioning or calibrated spill cost model.
"""
from collections import Counter
import a64_extensions

MODES=('state','sse2','avx2','packed','auto','adaptive','values','values-packed')

def plan(words,mode='state',fusion=True):
    if mode not in MODES:raise ValueError('unknown SIMD allocation mode')
    if mode in ('values','values-packed'):return dict(mode=mode,registers={},pairs={},fusions={})
    if mode=='adaptive':
        import adaptive_packing
        return adaptive_packing.plan(words,fusion)
    uses=Counter()
    for w in words:
        ext=a64_extensions.decode(w)
        if not ext:continue
        if ext['kind']=='simd':uses.update([w&31,(w>>5)&31,(w>>16)&31])
        elif ext['kind']=='memory' and ext['op']=='vector':uses.update([w&31])
    if mode=='state':return dict(mode=mode,registers={},pairs={},fusions={})
    if mode=='auto':
        short=plan(words,'sse2',False);long=plan(words,'packed',fusion)
        # Static body instruction counts expose the packing/unpacking tradeoff.
        # Entry/exit cost, dynamic path weights and host latency remain unmodeled.
        chosen=long if cost(words,long)<cost(words,short) else short
        return dict(chosen,requested='auto',estimated_short=cost(words,short),estimated_long=cost(words,long))
    if mode!='packed':
        selected=sorted(uses,key=lambda n:(-uses[n],n))[:14]
        return dict(mode=mode,registers={n:host for n,host in zip(selected,range(2,16))},pairs={},fusions={})
    frequency=Counter()
    for n,count in uses.items():frequency[n//2]+=count
    pairs={n:host for n,host in zip(sorted(frequency,key=lambda n:(-frequency[n],n))[:14],range(2,16))}
    fusions={}
    if fusion:
        for i in range(len(words)-1):
            a,b=words[i:i+2];ea,eb=a64_extensions.decode(a),a64_extensions.decode(b)
            if not ea or ea!=eb or ea['kind']!='simd' or not ea['q']:continue
            operands=[((w&31),(w>>5)&31,(w>>16)&31) for w in (a,b)]
            if any(x%2 or y!=x+1 or x//2 not in pairs for x,y in zip(*operands)):continue
            if operands[0][0] in operands[1][1:]:continue
            fusions[i]=dict(rd=pairs[operands[0][0]//2],rn=pairs[operands[0][1]//2],rm=pairs[operands[0][2]//2])
    return dict(mode=mode,registers={},pairs=pairs,fusions=fusions)

def cost(words,p):
    result=0;i=0
    while i<len(words):
        w=words[i];ext=a64_extensions.decode(w)
        if i in p['fusions']:result+=1;i+=2;continue
        if ext and ext['kind']=='simd':
            # Loads/copies + ALU + store/insert, plus 64-bit upper clearing.
            rd,rn,rm=w&31,(w>>5)&31,(w>>16)&31
            if p['mode'] in ('sse2','avx2') and rd in p['registers'] and ext['q']:
                if p['mode']=='avx2':result+=1+(rn not in p['registers'])
                elif rd==rn or (rd==rm and ext['op']!='sub'):result+=1
                elif rd==rm:result+=3
                else:result+=2
            else:result+=4+(not ext['q'])
        elif ext and ext['kind']=='memory' and ext['op']=='vector':
            rd=w&31
            direct=rd in p['registers'] or (not ext['load'] and rd%2==0 and rd//2 in p['pairs'])
            result+=1 if direct else 2
        i+=1
    return result
