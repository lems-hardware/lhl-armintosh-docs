#!/usr/bin/env python3
"""Operand-driven mixed SIMD packing: qualification and paired benchmarks.

Published fixed-pair and retained controls must retain their exact assembly.
QEMU's vector state is NEON128 (max,sve=off), as in the prior packing experiment.
"""
import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import time
import baseline
import instruction_oracle as oracle
import packing_suite as packing
import simd_atomic_checks as checks
import adaptive_packing
import elf_checks
from elf_runtime import Runtime
from profile_codegen import Measurement
ROOT=baseline.ROOT
MODES={'sse2':dict(simd_mode='sse2'),'avx2':dict(simd_mode='avx2'),'packed':dict(simd_mode='packed'),
       'auto':dict(simd_mode='auto'),'adaptive-single':dict(simd_mode='adaptive',pack_fusion=False),'adaptive':dict(simd_mode='adaptive')}
QUAL_MODES={k:MODES[k] for k in ('adaptive-single','adaptive')}
PERMUTATION=[(11*n+7)%32 for n in range(32)]


def rename(text,permutation):
    return re.sub(r'\b([vqd])(\d+)',lambda m:m[1]+str(permutation[int(m[2])]),text)


def workloads():
    rows=packing.workloads()
    for name in ('pressure28','pressure32','streamed'):
        rows['permuted-'+name]=rename(rows[name],PERMUTATION)
    mixed='\n'.join(f'add v{n}.4s,v{n}.4s,v{(n+2)%12}.4s' for n in range(12))
    mixed+='\n'+'\n'.join(f'add v{n}.8b,v{n}.8b,v26.8b' for n in (20,22,24))
    rows['mixed']='loop:\n'+mixed+'\nsubs x0,x0,#1\nb.ne loop'
    rows['shared-operand']='loop:\nadd v7.4s,v7.4s,v3.4s\nadd v19.4s,v19.4s,v3.4s\nsubs x0,x0,#1\nb.ne loop'
    return rows


def extra_programs():
    results=[]
    for shape in ('16b','8h','4s','2d'):
        for op in ('add','sub'):
            original=f'{op} v0.{shape},v0.{shape},v2.{shape}\n{op} v1.{shape},v1.{shape},v3.{shape}\n{op} v2.{shape},v2.{shape},v0.{shape}\n{op} v3.{shape},v3.{shape},v1.{shape}'
            results.append((f'adaptive-permuted-{op}-{shape}',rename(original,PERMUTATION)))
    results += [
      ('adaptive-branch-second','b second\nadd v7.4s,v7.4s,v3.4s\nsecond: add v19.4s,v19.4s,v28.4s'),
      ('adaptive-mixed-halves','add v7.4s,v7.4s,v3.4s\nadd v19.4s,v19.4s,v28.4s\nadd v20.8b,v7.8b,v3.8b\nldr d19,[x20]\nstr q7,[x20,#16]\nstr q19,[x20,#32]'),
      ('adaptive-forward-dependency','add v7.4s,v7.4s,v3.4s\nadd v19.4s,v7.4s,v28.4s'),
      ('adaptive-reverse-orientation','sub v19.4s,v19.4s,v28.4s\nsub v7.4s,v7.4s,v3.4s\neor v19.16b,v19.16b,v28.16b\neor v7.16b,v7.16b,v3.16b'),
      ('adaptive-shared-source','add v7.4s,v7.4s,v3.4s\nadd v19.4s,v19.4s,v3.4s'),
      ('adaptive-aliasing-memory','add v7.4s,v7.4s,v3.4s\nadd v19.4s,v19.4s,v28.4s\nstr q7,[x20]\nldr q19,[x20]\nsub v7.8h,v7.8h,v19.8h'),
    ]
    # Different register naming must not change the architectural result.
    import random
    rng=random.Random(0x41445054)
    for i in range(20):
        permutation=list(range(32));rng.shuffle(permutation)
        text='add v0.4s,v0.4s,v2.4s\nadd v1.4s,v1.4s,v3.4s\nsub v2.8h,v2.8h,v4.8h\nsub v3.8h,v3.8h,v5.8h\neor v4.16b,v4.16b,v0.16b\neor v5.16b,v5.16b,v1.16b'
        results.append((f'adaptive-renaming-{i}',rename(text,permutation)))
    return results


def qualify(root,clang,linker,qemu,runner):
    original=checks.programs
    checks.programs=lambda:original()+extra_programs()
    packing.MODES=QUAL_MODES
    try:report=packing.qualify(root,clang,linker,qemu,runner)
    finally:checks.programs=original
    # Noncanonical pairs and single XMM values must settle inside the same
    # region before a fault, and survive high-half D/Q loads without clobbering
    # partners. Executable stores must also retire live native slots.
    rows=[];image_runner=ROOT/'target/debug/image'
    for source in ('ldr q19,[x21]','str q7,[x21]','ldaddal x1,x2,[x21]'):
        text='add v7.4s,v7.4s,v3.4s\nadd v19.4s,v19.4s,v28.4s\nadd v20.8b,v7.8b,v3.8b\n'+source+'\nret'
        words=checks.text_words(text,root,clang)
        for mode,options in QUAL_MODES.items():
            runtime=Runtime(checks.paged_image(words),root/'adaptive-cache',clang,linker,compiler_options=options,host_features=('avx2',),block_words=32)
            for address in (0x500000,0x500ff8,0x501000,0xffffffffffffffff):
                for flags in (0,1,2,3):
                    for budget in (0,1,2,3,4,5,8):
                        runtime.reset();runtime.protect(0x501000,4096,flags);runtime.put(160,0x500000);runtime.put(168,address)
                        ctypes.memmove(ctypes.addressof(runtime.buffer)+288,packing.record(1)[288:800],512)
                        expected=elf_checks.reference(runtime,budget,image_runner);result=runtime.run(budget)
                        if elf_checks.snapshot(runtime,result)!=expected:raise RuntimeError(f'{source}/{mode}/{address:x}/{flags}/{budget}: mixed fault mismatch')
                        rows.append(dict(access=source,mode=mode,address=hex(address),flags=flags,budget=budget,status=result['status']))
            if source.startswith('str'):
                runtime.reset();runtime.protect(0x4ff000,4096,7);runtime.put(168,0x4ff000)
                ctypes.memmove(ctypes.addressof(runtime.buffer)+288,packing.record(1)[288:800],512)
                before=runtime.invalidations
                expected=elf_checks.reference(runtime,8,image_runner);result=runtime.run(8)
                if elf_checks.snapshot(runtime,result)!=expected or runtime.invalidations<=before:raise RuntimeError('adaptive executable-write retirement mismatch')
                rows.append(dict(access=source,mode=mode,check='executable-write-retirement',new_invalidations=runtime.invalidations-before))
    report['additional_paged_cases']=rows;report['additional_paged_records']=len(rows)
    return report


def published(root):
    # Freeze both the published emitter and its planner. The current planner is
    # never used to silently rewrite the fixed-pair or old-policy controls.
    modules={}
    for name in ('simd_packing','state_codegen'):
        path=root/(name+'-5973e88.py')
        path.write_bytes(subprocess.check_output(['git','show','5973e88:x8TA/tools/'+name+'.py'],cwd=ROOT.parent))
        spec=importlib.util.spec_from_file_location('published_'+name,path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);modules[name]=module
    modules['state_codegen'].simd_packing=modules['simd_packing']
    return modules['state_codegen']


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--iterations',type=int,default=20000000);parser.add_argument('--repeats',type=int,default=7)
    parser.add_argument('--build-dir',type=Path,default=ROOT/'build/adaptive');parser.add_argument('--output',type=Path,default=ROOT/'results/adaptive.json');parser.add_argument('--qualification',type=Path)
    args=parser.parse_args()
    if args.iterations<=0 or args.repeats<3:parser.error('positive iterations and at least three repeats required')
    root=args.build_dir.resolve();root.mkdir(parents=True,exist_ok=True)
    clang=baseline.tool('clang');linker=baseline.tool('ld.lld');qemu=baseline.tool('qemu-aarch64')
    probe=root/'avx2-probe';oracle.invoke([clang,str(ROOT/'bench/codegen/avx2_probe.c'),'-o',str(probe)]);oracle.invoke([str(probe)])
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    files=('tools/adaptive_suite.py','tools/adaptive_packing.py','tools/packing_suite.py','tools/simd_packing.py','tools/state_codegen.py','tools/a64_extensions.py','tools/simd_atomic_checks.py','tools/execution_suite.py','tools/instruction_oracle.py','tools/tune_codegen.py','tools/elf_checks.py','tools/elf_image.py','tools/elf_runtime.py','tools/profile_codegen.py','tools/baseline.py','bench/codegen/avx2_probe.c','bench/codegen/perf_probe.c','crates/core/src/lib.rs','crates/oracle-runner/src/main.rs','crates/oracle-runner/src/bin/image.rs')
    sources={name:baseline.digest(ROOT/name) for name in files};runners={str(p.relative_to(ROOT)):baseline.digest(p) for p in (ROOT/'target/debug/x8ta-oracle-runner',ROOT/'target/debug/image')}
    tools={n:dict(sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]}
    if args.qualification:
        previous=json.loads(args.qualification.read_text())
        if previous['sources']!=sources or previous['runners']!=runners or previous['tools']!=tools or previous['skipped'] or previous['mismatches']:raise RuntimeError('qualification identity changed')
        qualification=previous['qualification']
    else:qualification=qualify(root,clang,linker,qemu,ROOT/'target/debug/x8ta-oracle-runner')
    checkpoint=dict(sources=sources,runners=runners,tools=tools,qualification=qualification,skipped=0,mismatches=0)
    (root/'qualification.json').write_text(json.dumps(checkpoint,indent=2)+'\n')
    helper=root/'perf_probe.so';oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2',str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    library=ctypes.CDLL(str(helper));profile=library.profile_native;profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)];profile.restype=ctypes.c_int
    frozen=published(root);original_build=packing.build;original_workloads=packing.workloads;guest_workloads=workloads()
    def verified_build(words,label,root,clang,linker,options):
        result=original_build(words,label,root,clang,linker,options)
        if options['simd_mode']!='adaptive':
            expected=hashlib.sha256(frozen.emit(words,**packing.COMMON,**options).encode()).hexdigest()
            if result[2]['assembly_sha256']!=expected:raise RuntimeError('published control changed: '+label)
        return result
    packing.build=verified_build;packing.MODES=MODES;packing.workloads=lambda:guest_workloads
    try:benchmarks=packing.benchmark(root,clang,linker,qemu,args.iterations,args.repeats,frozen,profile)
    finally:packing.build=original_build;packing.workloads=original_workloads
    if sources!={name:baseline.digest(ROOT/name) for name in files}:raise RuntimeError('sources changed during run')
    host=dict(cpu=cpu,model=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),governor=Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').read_text().strip())
    report=dict(schema=1,date='2026-12-14',scope='Operand-driven static mixed SIMD allocation, adjacent register-only fusion; no guest memory reordering or general application claim',qemu_cpu='max,sve=off',host=host,iterations=args.iterations,repeats=args.repeats,modes=MODES,qualification_modes=QUAL_MODES,qualification=qualification,benchmarks=benchmarks,sources=sources,runners=runners,tools=tools,published_control_revision='5973e88',qualification_reused_from_sha256=baseline.digest(args.qualification) if args.qualification else None,probe_sha256=baseline.digest(probe),pmu_helper_sha256=baseline.digest(helper),skipped=0,mismatches=0)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    for name,b in benchmarks.items():
        m=b['medians_ns'];print(name+': fixed/adaptive '+str(round(m['packed']/m['adaptive'],3))+'; old-policy/adaptive '+str(round(m['auto']/m['adaptive'],3)),flush=True)
    print('Saved '+str(args.output),flush=True)
if __name__=='__main__':main()
