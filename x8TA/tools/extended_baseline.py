#!/usr/bin/env python3
"""Native x86-64 / QEMU baselines beyond the admitted x8TA instruction set."""
import argparse
import json
import os
from pathlib import Path
import random
import statistics
import struct
import time
import baseline
import instruction_oracle as oracle

ROOT=baseline.ROOT
KINDS=['memory2m','indirect-c','scalar-fp','simd128','atomic-uncontended']

def reference(count,seed,kind):
    mask=baseline.MASK;x=seed;total=0
    if kind==2:
        value=float(seed&1023)*0.5+1.0
        for _ in range(count):value=value*1.00000001+0.125
        return struct.unpack('<Q',struct.pack('<d',value))[0]
    if kind==3:
        v=[seed,seed^0xa5a55a5a12345678]
        for _ in range(count):
            for n,k in enumerate((0x123456789abcdef0,0xfedcba9876543210)):
                v[n]^=(v[n]<<13)&mask;v[n]^=v[n]>>7;v[n]=(v[n]+k)&mask
        return v[0]^v[1]
    memory=[seed^j for j in range(262144)] if kind==0 else None
    counter=seed
    for _ in range(count):
        x^=(x<<13)&mask;x^=x>>7;x^=(x<<17)&mask
        if kind==0:
            at=x&262143;total=(total+memory[at])&mask;memory[at]=total^x
        elif kind==1:x^=x>>11 if x&1 else (x<<11)&mask
        else:
            total^=counter;counter=(counter+(x|1))&mask
    return total^x


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--qemu')
    p.add_argument('--iterations',type=int,default=2000000);p.add_argument('--repeats',type=int,default=7);p.add_argument('--cpu',type=int)
    p.add_argument('--output',type=Path,default=ROOT/'results/extended-baseline.json');args=p.parse_args()
    if args.iterations<1 or args.repeats<3:p.error('positive iterations and at least three repeats required')
    os.sched_setaffinity(0,{args.cpu if args.cpu is not None else min(os.sched_getaffinity(0))})
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker);qemu=baseline.tool('qemu-aarch64',args.qemu)
    root=ROOT/'build/extended-baseline';root.mkdir(parents=True,exist_ok=True)
    # Preserve the existing baseline adapter and its warmup/timing protocol.
    adapter=root/'linux.c';adapter.write_text((ROOT/'bench/linux.c').read_text().replace('in[2] > 2','in[2] > 4'))
    binaries={};commands=[];inspections={}
    for arch,march in [('x86_64','x86-64-v3'),('aarch64','armv8-a')]:
        common=[clang,'--target='+arch+'-linux-gnu','-march='+march,'-O2','-ffp-contract=off',
                '-fno-vectorize','-fno-slp-vectorize','-fno-unroll-loops','-ffreestanding','-fno-builtin','-fno-stack-protector',
                '-Wall','-Wextra','-Werror','-I'+str(ROOT/'bench')]
        if arch=='aarch64':common+=['-mno-outline-atomics']
        assembly=root/(arch+'.S');command=common+['-S',str(ROOT/'bench/extended.c'),'-o',str(assembly)]
        oracle.invoke(command);commands.append(command)
        binary=root/arch;command=common+['--ld-path='+linker,'-nostdlib','-static','-fno-pie',
             str(ROOT/'bench/extended.c'),str(adapter),str(ROOT/'bench'/('start_'+arch+'.S')),'-o',str(binary)]
        oracle.invoke(command);commands.append(command);binaries[arch]=binary
        asm=assembly.read_text()
        inspections[arch]=dict(assembly_sha256=baseline.digest(assembly),
           indirect_call_present=('blr\t' in asm if arch=='aarch64' else 'callq\t*' in asm),
           atomic_present=('ldaxr\t' in asm and 'stlxr\t' in asm if arch=='aarch64' else 'lock' in asm),
           simd_present=('v0.2d' in asm or 'v1.2d' in asm if arch=='aarch64' else '%xmm' in asm))
        if not all(inspections[arch][n] for n in ('indirect_call_present','atomic_present','simd_present')):raise RuntimeError('expected instruction family absent: '+arch)
    backends={'native':[str(binaries['x86_64'])],'qemu':[qemu,'-cpu','max',str(binaries['aarch64'])]}
    checks=0
    for seed in (0,1,baseline.MASK,0x123456789abcdef0):
        for count in (0,1,17,257):
            for kind in range(len(KINDS)):
                expected=f'{reference(count,seed,kind):016x}'
                for name,command in backends.items():
                    got=baseline.execute(command,count,seed,kind)
                    if got['checksum']!=expected:raise RuntimeError(f'{name}/{KINDS[kind]}: independent checksum mismatch')
                    checks+=1
    result={};rng=random.Random(78385441)
    for kind,label in enumerate(KINDS):
        samples={name:[] for name in backends};expected=None
        for repeat in range(args.repeats+1):
            order=list(backends);rng.shuffle(order)
            for name in order:
                sample=baseline.execute(backends[name],args.iterations,0x123456789abcdef0,kind)
                if expected is None:expected=sample['checksum']
                if sample['checksum']!=expected:raise RuntimeError('timed output mismatch '+label)
                if repeat:samples[name].append(sample)
        medians={name:statistics.median(s['elapsed_ns'] for s in runs) for name,runs in samples.items()}
        result[label]=dict(x8ta_status='unsupported; native/QEMU baseline only',samples=samples,medians_ns=medians,
             qemu_over_native=medians['qemu']/medians['native'])
        print(label,round(result[label]['qemu_over_native'],3),'QEMU/native',flush=True)
    report=dict(schema=1,timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),scope='Equivalent C workloads; native x86-64-v3 vs ARMv8-A QEMU user TCG; bounded finite FP inputs, single-thread atomics, explicit 128-bit vectors; no x8TA support or general FP correctness claim',
       host=baseline.metadata(),iterations=args.iterations,repeats=args.repeats,correctness_checks=checks,skipped=0,mismatches=0,
       tools={n:dict(path=v,sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]},
       commands=commands,execution_commands=backends,binaries={n:baseline.digest(p) for n,p in binaries.items()},inspections=inspections,
       sources={n:baseline.digest(ROOT/n) for n in ('tools/extended_baseline.py','bench/extended.c','bench/linux.c','bench/kernel.h','bench/start_x86_64.S','bench/start_aarch64.S','tools/baseline.py','tools/instruction_oracle.py')},benchmarks=result)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Wrote',args.output)

if __name__=='__main__':main()
