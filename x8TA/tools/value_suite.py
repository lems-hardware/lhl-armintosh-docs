#!/usr/bin/env python3
"""Qualify value-lifetime NEON windows and bounded dependency-chain packing."""
import argparse
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import random
import subprocess
import baseline
import instruction_oracle as oracle
import adaptive_suite as adaptive
import packing_suite as packing
import simd_atomic_checks as checks
import state_codegen
from profile_codegen import Measurement
ROOT=baseline.ROOT
MODES={k:dict(simd_mode=k) for k in ('sse2','avx2','packed','adaptive','values','values-packed')}
QUAL_MODES={k:MODES[k] for k in ('values','values-packed')}


def workloads():
    rows=adaptive.workloads()
    rows['value-chain']='loop:\n'+'\n'.join('add v0.4s,v0.4s,v1.4s' for _ in range(40))+'\nsubs x0,x0,#1\nb.ne loop'
    rows['interleaved-chains']='loop:\n'+'\n'.join(line for _ in range(10) for line in ('add v0.4s,v0.4s,v2.4s','eor v8.16b,v8.16b,v9.16b','add v1.4s,v1.4s,v3.4s'))+'\nsubs x0,x0,#1\nb.ne loop'
    rows['broadcast-chains']='loop:\n'+'\n'.join(line for _ in range(12) for line in ('add v7.4s,v7.4s,v3.4s','add v19.4s,v19.4s,v3.4s'))+'\nsubs x0,x0,#1\nb.ne loop'
    return rows


def extra_programs():
    rows=[];rng=random.Random(0x535341)
    # Long random overwritten-value chains, narrow writes, duplicate operands,
    # and genuinely live outputs that force stack spills.
    for i in range(24):
        lines=[]
        for j in range(50):
            shape=rng.choice(('16b','8h','4s','2d','8b','4h','2s'))
            op=rng.choice(('add','sub'))
            d,n,m=[rng.randrange(32) for _ in range(3)]
            if j%7==0:m=n
            lines.append(f'{op} v{d}.{shape},v{n}.{shape},v{m}.{shape}')
        rows.append((f'value-random-{i}','\n'.join(lines)))
    rows += [(name,text) for name,text in workloads().items()]
    rows += [('values-live32','\n'.join(f'add v{i}.4s,v{i}.4s,v{(i+1)%32}.4s' for i in range(32))),
             ('values-fault-boundary','add v0.4s,v0.4s,v2.4s\nadd v1.4s,v1.4s,v3.4s\nldr q4,[x20]\nsub v0.8b,v0.8b,v4.8b\nsub v1.8b,v1.8b,v4.8b')]
    return rows


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--iterations',type=int,default=5000000);p.add_argument('--repeats',type=int,default=7)
    p.add_argument('--build-dir',type=Path,default=ROOT/'build/values');p.add_argument('--output',type=Path,default=ROOT/'results/values.json');p.add_argument('--qualification',type=Path)
    args=p.parse_args()
    if args.iterations<1 or args.repeats<3:p.error('positive iterations and at least three repeats required')
    root=args.build_dir.resolve();root.mkdir(parents=True,exist_ok=True)
    clang=baseline.tool('clang');linker=baseline.tool('ld.lld');qemu=baseline.tool('qemu-aarch64')
    probe=root/'avx2-probe';oracle.invoke([clang,str(ROOT/'bench/codegen/avx2_probe.c'),'-o',str(probe)]);oracle.invoke([str(probe)])
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    names=('value_suite','neon_values','state_codegen','simd_packing','adaptive_packing','adaptive_suite','packing_suite','a64_extensions','simd_atomic_checks','execution_suite','instruction_oracle','tune_codegen','elf_checks','elf_image','elf_runtime','profile_codegen','baseline')
    files=[f'tools/{name}.py' for name in names]+['bench/codegen/avx2_probe.c','bench/codegen/perf_probe.c','crates/core/src/lib.rs','crates/oracle-runner/src/main.rs','crates/oracle-runner/src/bin/image.rs']
    sources={name:baseline.digest(ROOT/name) for name in files}
    runners={str(path.relative_to(ROOT)):baseline.digest(path) for path in (ROOT/'target/debug/x8ta-oracle-runner',ROOT/'target/debug/image')}
    tools={n:dict(sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]}
    if args.qualification:
        previous=json.loads(args.qualification.read_text())
        if previous['sources']!=sources or previous['runners']!=runners or previous['tools']!=tools or previous['skipped'] or previous['mismatches']:raise RuntimeError('qualification identity changed')
        qualification=previous['qualification']
    else:
        original=checks.programs;checks.programs=lambda:original()+extra_programs()
        adaptive.QUAL_MODES=QUAL_MODES
        try:qualification=adaptive.qualify(root,clang,linker,qemu,ROOT/'target/debug/x8ta-oracle-runner')
        finally:checks.programs=original
    checkpoint=dict(sources=sources,runners=runners,tools=tools,qualification=qualification,skipped=0,mismatches=0)
    (root/'qualification.json').write_text(json.dumps(checkpoint,indent=2)+'\n')
    helper=root/'perf_probe.so';oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2',str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    library=ctypes.CDLL(str(helper));profile=library.profile_native;profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)];profile.restype=ctypes.c_int
    # Freeze emitter and both old planners, not just the emitter wrapper.
    modules={}
    for name in ('adaptive_packing','simd_packing','state_codegen'):
        path=root/(name+'-50f8386.py');path.write_bytes(subprocess.check_output(['git','show','50f8386:x8TA/tools/'+name+'.py'],cwd=ROOT.parent))
        spec=importlib.util.spec_from_file_location('frozen_'+name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);modules[name]=m
    # adaptive is imported inside plan(), so validate old modes against a
    # subprocess with an isolated module directory instead of modifying globals.
    frozen_dir=root/'frozen';frozen_dir.mkdir(exist_ok=True)
    for name in ('adaptive_packing','simd_packing','state_codegen'):(frozen_dir/(name+'.py')).write_bytes((root/(name+'-50f8386.py')).read_bytes())
    for name in ('a64_decode','a64_extensions','instruction_oracle','baseline'):(frozen_dir/(name+'.py')).write_bytes((ROOT/'tools'/ (name+'.py')).read_bytes())
    original_build=packing.build
    def verified_build(words,label,root,clang,linker,options):
        result=original_build(words,label,root,clang,linker,options)
        if options['simd_mode'] not in QUAL_MODES:
            script='import sys,json,hashlib; sys.path.insert(0,sys.argv[1]); import state_codegen; d=json.loads(sys.argv[2]); print(hashlib.sha256(state_codegen.emit(d["words"],**d["options"]).encode()).hexdigest())'
            expected=subprocess.check_output(['python3','-c',script,str(frozen_dir),json.dumps(dict(words=words,options=dict(packing.COMMON,**options)))]).decode().strip()
            if result[2]['assembly_sha256']!=expected:raise RuntimeError('published control changed: '+label)
        return result
    guest_workloads=workloads()
    packing.build=verified_build;packing.MODES=MODES;packing.workloads=lambda:guest_workloads
    benchmarks=packing.benchmark(root,clang,linker,qemu,args.iterations,args.repeats,modules['state_codegen'],profile)
    if sources!={name:baseline.digest(ROOT/name) for name in files}:raise RuntimeError('sources changed during run')
    host=dict(cpu=cpu,model=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),governor=Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').read_text().strip())
    report=dict(checkpoint,schema=1,date='2026-12-14',scope='Pure integer NEON SSA windows; value-lifetime allocation and bounded ready dependency-chain packing; synthetic workloads, no guest memory reordering',qemu_cpu='max,sve=off',host=host,iterations=args.iterations,repeats=args.repeats,modes=MODES,benchmarks=benchmarks,published_control_revision='50f8386',probe_sha256=baseline.digest(probe),pmu_helper_sha256=baseline.digest(helper),qualification_reused_from_sha256=baseline.digest(args.qualification) if args.qualification else None)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Saved '+str(args.output),flush=True)
if __name__=='__main__':main()
