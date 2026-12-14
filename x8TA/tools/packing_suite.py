#!/usr/bin/env python3
"""Qualify and benchmark retained SIMD, AVX2 paired registers and pair fusion."""
import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import statistics
import struct
import subprocess
import time
import baseline
import instruction_oracle as oracle
import state_codegen
import simd_packing
import simd_atomic_checks as checks
import execution_suite
import elf_checks
from elf_runtime import Runtime
from tune_codegen import bind,invoke_state
from profile_codegen import Measurement
ROOT=baseline.ROOT
MODES={'state':dict(simd_mode='state'),'sse2':dict(simd_mode='sse2'),'avx2':dict(simd_mode='avx2'),
       'packed-single':dict(simd_mode='packed',pack_fusion=False),'packed':dict(simd_mode='packed'),'auto':dict(simd_mode='auto')}
COMMON=dict(native_flags=True,select_ops=True,extra_gpr=True,fuse_reg_flags=True,forward_loads=True,dispatch='table')

def workloads():
    paired='\n'.join(f'{op} v{r}.{"16b" if op=="eor" else "4s"},v{r}.{"16b" if op=="eor" else "4s"},v{s}.{"16b" if op=="eor" else "4s"}' for op,r,s in [('add',0,2),('add',1,3),('eor',2,4),('eor',3,5),('sub',4,0),('sub',5,1)])
    pressure=lambda n:'\n'.join(f'add v{r}.4s,v{r}.4s,v{(r+2)%n}.4s' for r in range(n))
    singles='\n'.join(f'{op} v{r}.{shape},v{r}.{shape},v{s}.{shape}' for op,r,s,shape in [('add',1,3,'4s'),('eor',3,5,'16b'),('sub',5,1,'4s'),('add',0,4,'8b'),('eor',4,2,'8b'),('sub',2,0,'4h')])
    streamed='ldr q0,[x20]\nldr q1,[x20,#16]\nadd v2.4s,v2.4s,v0.4s\nadd v3.4s,v3.4s,v1.4s\nstr q2,[x20]\nstr q3,[x20,#16]'
    return {name:'loop:\n'+body+'\nsubs x0,x0,#1\nb.ne loop' for name,body in [('paired',paired),('pressure28',pressure(28)),('pressure32',pressure(32)),('singletons',singles),('streamed',streamed)]}

def record(count,n=0):
    r=bytearray(oracle.state(random.Random(0x5041434b+n),n));struct.pack_into('<Q',r,0,count);return bytes(r)

def build(words,label,root,clang,linker,options):
    source=root/(label+'.S');library=root/(label+'.so');begin=time.perf_counter_ns()
    asm=state_codegen.emit(words,**COMMON,**options);source.write_text(asm);emission=time.perf_counter_ns()-begin
    begin=time.perf_counter_ns();oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC',str(source),'-o',str(library)]);construction=time.perf_counter_ns()-begin
    module,fn=bind(library)
    sizes={row.split()[-1]:int(row.split()[1],16) for row in oracle.invoke(['nm','-S',str(library)]).decode().splitlines() if row.split()[-1] in ('execute','execute_precise')}
    plan=simd_packing.plan(words,options['simd_mode'],options.get('pack_fusion',True))
    return module,fn,dict(assembly_sha256=hashlib.sha256(asm.encode()).hexdigest(),library_sha256=baseline.digest(library),emission_ns=emission,construction_ns=construction,code_bytes=sizes,plan=plan)

def qualify(root,clang,linker,qemu,runner):
    cases=checks.programs()
    # Cover a chain of paired results, odd destination writes, a half-width
    # overwrite, memory aliases, flags and all high guest register IDs.
    for lane,shape in enumerate(('16b','8h','4s','2d')):
        for op in ('add','sub'):
            cases.append((f'packing-{op}-{shape}',f'{op} v0.{shape},v0.{shape},v2.{shape}\n{op} v1.{shape},v1.{shape},v3.{shape}\n{op} v2.{shape},v2.{shape},v0.{shape}\n{op} v3.{shape},v3.{shape},v1.{shape}'))
    for op in ('and','orr','eor'):
        cases.append(('packing-'+op,f'{op} v30.16b,v30.16b,v0.16b\n{op} v31.16b,v31.16b,v1.16b\nadd v30.8b,v30.8b,v0.8b\nstr q31,[x20]'))
    cases += [('packing-branch-entry','b second\nadd v0.4s,v0.4s,v2.4s\nsecond: add v1.4s,v1.4s,v3.4s'),
       ('packing-alias-order','ldr q0,[x20]\nldr q1,[x20,#16]\nadd v0.4s,v0.4s,v2.4s\nadd v1.4s,v1.4s,v3.4s\nstr q0,[x20,#16]\nldr q1,[x20,#16]')]
    rows=[record(3,n) for n in range(16)];inputs=b''.join(rows);entries=0;count=0;results=[]
    for label,text in cases:
        words=checks.text_words(text,root,clang);raw=root/'qual.bin';raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        arm=execution_suite.arm_binary('qual',words,root,clang,linker)
        expected=oracle.invoke([qemu,'-cpu','max,sve=off',str(arm)],inputs)
        oracle.validate_outputs(expected,oracle.invoke([str(runner),str(raw)],inputs),16)
        # Compare every instruction entry and multiple budgets, including the
        # interior second label of a fused pair and end-of-program entry.
        prefixes=[]
        for entry in range(len(words)+1):
            for row in rows:
                r=bytearray(row);struct.pack_into('<Q',r,256,oracle.CODE+4*entry);prefixes.append(bytes(r))
        budgets=sorted({0,1,2,len(words),64})
        wanted={b:oracle.invoke([str(runner),str(raw),'--budget',str(b)],b''.join(prefixes)) for b in budgets}
        for mode,options in MODES.items():
            module,fn,metadata=build(words,label+'-'+mode,root,clang,linker,options)
            actual=b''.join(invoke_state(fn,row,4096) for row in rows)
            end=b''.join(struct.pack('<I',0)+expected[n*1056:(n+1)*1056] for n in range(16))
            if actual!=end:
                failure=root/'failure';failure.mkdir(exist_ok=True)
                for n,data in [('expected.bin',end),('actual.bin',actual),('input.bin',inputs),('code.bin',raw.read_bytes())]:(failure/n).write_bytes(data)
                raise RuntimeError(f'{label}/{mode}: QEMU mismatch at {oracle.first_difference(end,actual)}; artifacts in {failure}')
            count+=16
            for budget in budgets:
                actual=b''.join(invoke_state(fn,row,budget) for row in prefixes)
                if actual!=wanted[budget]:raise RuntimeError(f'{label}/{mode}: entry/budget mismatch {budget} at {oracle.first_difference(wanted[budget],actual)}')
                entries+=len(prefixes)
        results.append(dict(name=label,words=[f'{w:08x}' for w in words],output_sha256=hashlib.sha256(expected).hexdigest()))
        if len(results)%40==0:print(f'{len(results)} packing qualification programs passed',flush=True)
    # Mixed vector changes must settle even when a later access faults. Runtime
    # tests exercise linked entries, partial budgets and permission invalidation.
    paged=[];image_runner=ROOT/'target/debug/image'
    for access in ('ldr q5,[x21]','str q5,[x21]','ldaddal x1,x2,[x21]'):
        text='add v0.4s,v0.4s,v2.4s\nadd v1.4s,v1.4s,v3.4s\n'+access+'\nret'
        words=checks.text_words(text,root,clang)
        for mode,options in MODES.items():
            for linked in (False,True):
                runtime=Runtime(checks.paged_image(words),root/'paged-cache',clang,linker,compiler_options=options,host_features=('avx2',),native_links=linked,block_words=4 if linked else 2)
                for address in (0x500000,0x500ff8,0x501000,0xffffffffffffffff):
                    for flags in (0,1,2,3):
                        for budget in (0,1,2,3,4,8):
                            runtime.reset();runtime.protect(0x501000,4096,flags);runtime.put(160,0x500000);runtime.put(168,address)
                            ctypes.memmove(ctypes.addressof(runtime.buffer)+288,rows[0][288:800],512)
                            expected=elf_checks.reference(runtime,budget,image_runner);result=runtime.run(budget)
                            if elf_checks.snapshot(runtime,result)!=expected:raise RuntimeError(f'paged {access}/{mode}/{linked}/{address:x}/{flags}/{budget}')
                            paged.append(dict(access=access,mode=mode,linked=linked,address=hex(address),permissions=flags,budget=budget,status=result['status']))
    return dict(programs=len(cases),qemu_reference_records=len(cases)*16,native_qemu_records=count,entry_budget_records=entries,paged_records=len(paged),cases=results,paged_cases=paged)

def run_qemu(binary,data,qemu):
    # The modeled vector state is NEON128, not SVE. Avoid benchmarking wider
    # SVE zeroing obligations absent from this architectural contract.
    begin=time.perf_counter_ns()
    out=oracle.invoke([qemu,'-cpu','max,sve=off',str(binary)],data*2)
    wall=time.perf_counter_ns()-begin
    if len(out)!=2176 or out[:1056]!=out[1088:2144]:raise RuntimeError('invalid warmed QEMU records')
    out=out[1088:];a,b,c,d=struct.unpack_from('<4Q',out,1056);elapsed=(c-a)*1000000000+d-b
    if elapsed<=0:raise RuntimeError('invalid QEMU interval')
    return out[:1056],elapsed,wall

def benchmark(root,clang,linker,qemu,iterations,repeats,old,profile):
    results={}
    for label,text in workloads().items():
        words=checks.text_words(text,root,clang);arm=execution_suite.arm_binary(label,words,root,clang,linker,timed=True)
        data=record(iterations);expected,_,_=run_qemu(arm,data,qemu)
        functions={};modules={};builds={}
        budget=iterations*len(words)
        for mode,options in MODES.items():
            module,fn,metadata=build(words,'bench-'+label+'-'+mode,root,clang,linker,options)
            if mode=='state':
                control=old.emit(words,**COMMON)
                if hashlib.sha256(control.encode()).hexdigest()!=metadata['assembly_sha256']:raise RuntimeError('published SSE2 control changed')
            modules[mode]=module;functions[mode]=fn;builds[mode]=metadata
        # Small independent Rust executions qualify loop-carried vector state.
        raw=root/'loop.bin';raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        for n in (1,3,17):
            small=record(n);reference=oracle.invoke([str(ROOT/'target/debug/x8ta-oracle-runner'),str(raw)],small)
            q,_t,_w=run_qemu(arm,small,qemu)
            if q!=reference:raise RuntimeError(label+': independent loop mismatch')
            for mode,fn in functions.items():
                actual=invoke_state(fn,small,n*len(words))
                if actual!=struct.pack('<I',0)+reference:raise RuntimeError(label+'/'+mode+': small loop mismatch')
        samples={name:[] for name in [*MODES,'qemu']};buffer=ctypes.create_string_buffer(data,len(data));names=list(samples)
        for repeat in range(repeats+1):
            for mode in names[repeat%len(names):]+names[:repeat%len(names)]:
                if mode=='qemu':
                    got,elapsed,_=run_qemu(arm,data,qemu)
                    if got!=expected:raise RuntimeError('timed QEMU state changed')
                else:
                    ctypes.memmove(buffer,data,len(data));begin=time.perf_counter_ns();status=functions[mode](buffer,budget);elapsed=time.perf_counter_ns()-begin
                    if status or buffer.raw!=expected:raise RuntimeError(label+'/'+mode+': timed full-state mismatch')
                if repeat:samples[mode].append(elapsed)
        medians={n:statistics.median(v) for n,v in samples.items()}
        counters={};unavailable=None
        for mode,fn in functions.items():
            counter_samples=[]
            for _ in range(3):
                ctypes.memmove(buffer,data,len(data));measurements=(Measurement*4)();status=ctypes.c_int(-1)
                error=profile(ctypes.cast(fn,ctypes.c_void_p),buffer,budget,measurements,ctypes.byref(status))
                if error:unavailable=dict(errno=error,message=os.strerror(error));break
                if status.value or buffer.raw!=expected:raise RuntimeError('PMU changed vector state')
                counter_samples.append({name:dict(count=v.count,enabled_ns=v.enabled,running_ns=v.running) for name,v in zip(('cycles','instructions','branches','branch_misses'),measurements)})
            counters[mode]=counter_samples
            if unavailable:break
        results[label]=dict(words=[f'{w:08x}' for w in words],iterations=iterations,budget=budget,samples_ns=samples,medians_ns=medians,mad_ns={n:statistics.median(abs(x-medians[n]) for x in v) for n,v in samples.items()},builds=builds,counters=counters,pmu_unavailable=unavailable,qemu_sha256=baseline.digest(arm),input_sha256=hashlib.sha256(data).hexdigest(),output_sha256=hashlib.sha256(expected).hexdigest())
        print(label+': sse2/packed '+str(round(medians['sse2']/medians['packed'],3))+'; QEMU/packed '+str(round(medians['qemu']/medians['packed'],3)),flush=True)
    return results

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--iterations',type=int,default=5000000);parser.add_argument('--repeats',type=int,default=7)
    parser.add_argument('--build-dir',type=Path,default=ROOT/'build/packing');parser.add_argument('--output',type=Path,default=ROOT/'results/packing.json')
    parser.add_argument('--qualification',type=Path);args=parser.parse_args()
    if args.iterations<1 or args.repeats<3:parser.error('positive iterations and at least three repeats required')
    root=args.build_dir.resolve();root.mkdir(parents=True,exist_ok=True)
    clang=baseline.tool('clang');linker=baseline.tool('ld.lld');qemu=baseline.tool('qemu-aarch64')
    probe=root/'avx2-probe';oracle.invoke([clang,str(ROOT/'bench/codegen/avx2_probe.c'),'-o',str(probe)])
    oracle.invoke([str(probe)]) # Fails before executing AVX if CPU/OS lacks support.
    sources=[ROOT/p for p in ('tools/packing_suite.py','tools/simd_packing.py','tools/state_codegen.py','tools/a64_extensions.py','tools/instruction_oracle.py','tools/simd_atomic_checks.py','tools/execution_suite.py','tools/elf_checks.py','tools/elf_runtime.py','tools/elf_image.py','tools/tune_codegen.py','tools/baseline.py','tools/profile_codegen.py','crates/core/src/lib.rs','crates/oracle-runner/src/main.rs','crates/oracle-runner/src/bin/image.rs','bench/codegen/avx2_probe.c','bench/codegen/perf_probe.c')]
    identity={str(p.relative_to(ROOT)):baseline.digest(p) for p in sources}
    runners={str(p.relative_to(ROOT)):baseline.digest(p) for p in [ROOT/'target/debug/x8ta-oracle-runner',ROOT/'target/debug/image']}
    tools={n:dict(sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]}
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    old_source=subprocess.check_output(['git','show','1da7606:x8TA/tools/state_codegen.py'],cwd=ROOT.parent);(root/'published_sse2.py').write_bytes(old_source)
    spec=importlib.util.spec_from_file_location('published_sse2',root/'published_sse2.py');old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
    if args.qualification:
        previous=json.loads(args.qualification.read_text())
        if previous.get('skipped')!=0 or previous.get('mismatches')!=0:raise RuntimeError('unqualified input record')
        if previous['sources']!=identity or previous['runners']!=runners or previous['tools']!=tools:raise RuntimeError('qualification identity changed')
        qualification=previous['qualification']
    else:qualification=qualify(root,clang,linker,qemu,ROOT/'target/debug/x8ta-oracle-runner')
    checkpoint=dict(sources=identity,runners=runners,tools=tools,qualification=qualification,skipped=0,mismatches=0)
    (root/'qualification.json').write_text(json.dumps(checkpoint,indent=2)+'\n')
    helper=root/'perf_probe.so';oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2',str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    module=ctypes.CDLL(str(helper));profile=module.profile_native;profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)];profile.restype=ctypes.c_int
    results=benchmark(root,clang,linker,qemu,args.iterations,args.repeats,old,profile)
    if identity!={str(p.relative_to(ROOT)):baseline.digest(p) for p in sources}:raise RuntimeError('sources changed during run')
    host=dict(cpu=cpu,model=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),governor=Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').read_text().strip())
    report=dict(schema=1,date='2026-12-14',qemu_cpu='max,sve=off',scope='Adjacent register-only integer NEON pair fusion and fixed-pair retention, single-threaded WB RAM; no saSLP graph/memory reordering or general application claim',host=host,tools=tools,sources=identity,runners=runners,modes=MODES,qualification=qualification,benchmarks=results,iterations=args.iterations,repeats=args.repeats,skipped=0,mismatches=0,published_control_revision='1da7606',probe_sha256=baseline.digest(probe),pmu_helper_sha256=baseline.digest(helper),qualification_reused_from_sha256=baseline.digest(args.qualification) if args.qualification else None)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Saved '+str(args.output),flush=True)
if __name__=='__main__':main()
