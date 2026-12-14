#!/usr/bin/env python3
"""Qualify ordinary Clang-built ARM64 ELF functions and measure demand AOT.

Fixed-address freestanding ELF images only; no guest Linux syscall/process ABI.
QEMU captures all CPU state and arena bytes. Rust compares the entire guest RAM.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import statistics
import struct
import time
import baseline
import elf_checks
import elf_fixtures as fixtures
import elf_image
from elf_runtime import Runtime,STOP
import instruction_oracle as oracle

ROOT=baseline.ROOT
BASE_COMPILER=dict(native_flags=False,select_ops=False,extra_gpr=False,fuse_reg_flags=False,forward_loads=False)
MODES={
 'region32-linked':(32,True,True,True,True,{}),
 'region32-base':(32,True,True,True,True,BASE_COMPILER),
 'region32-no-native-flags':(32,True,True,True,True,dict(native_flags=False)),
 'region32-no-selection':(32,True,True,True,True,dict(select_ops=False)),
 'region32-five-gprs':(32,True,True,True,True,dict(extra_gpr=False)),
 'region32-no-forwarding':(32,True,True,True,True,dict(forward_loads=False)),
 'region32-no-reg-fusion':(32,True,True,True,True,dict(fuse_reg_flags=False)),
 'block32-linked':(32,True,False,False,False,BASE_COMPILER),
 'region32-checked':(32,True,True,True,False,{}),
 'region32-precise':(32,True,True,False,True,{}),
 'region32-host':(32,False,True,True,True,{}),
 'region8-linked':(8,True,True,True,True,{}),
 'region8-host':(8,False,True,True,True,{}),
}


def qemu_run(build,record,qemu,warm=False):
    start=time.perf_counter_ns();out=oracle.invoke([qemu,'-cpu','max',str(build['qemu'])],record*(2 if warm else 1));wall=time.perf_counter_ns()-start
    size=800+build['words']*8+32
    if len(out)!=size*(2 if warm else 1):raise RuntimeError('truncated QEMU snapshot')
    if warm:
        if out[:size-32]!=out[size:2*size-32]:raise RuntimeError('QEMU warmup changed output')
        out=out[size:]
    a,b,c,d=struct.unpack_from('<4Q',out,len(out)-32);elapsed=(c-a)*1000000000+d-b
    if elapsed<=0:raise RuntimeError('invalid QEMU clock')
    return out[:-32],dict(execution_ns=elapsed,process_wall_ns=wall,executions_in_process=2 if warm else 1)


def validate(runtime,result,qemu_expected=None,model=None):
    if result['status']:raise RuntimeError('image exit: '+str(result))
    if qemu_expected is not None:
        actual=runtime.buffer.raw[:800]+runtime.read(fixtures.DATA,len(qemu_expected)-800)
        if actual!=qemu_expected:raise RuntimeError('QEMU CPU/arena mismatch at '+str(oracle.first_difference(qemu_expected,actual)))
    if model is not None:
        value,memory=model
        if runtime.get(0)!=value or runtime.read(fixtures.DATA,len(memory))!=memory:raise RuntimeError('independent Python checksum/arena mismatch')


def new_runtime(build,root,mode,clang,linker,count,seed,*,rw_specialization=False):
    length,links,traces,batching,wx,options=MODES[mode]
    image=elf_image.Image.load(build['elf'].read_bytes())
    runtime=Runtime(image,root,clang,linker,native_links=links,block_words=length,trace_regions=traces,batch_budget=batching,wx_proof=wx,compiler_options=options,rw_specialization=rw_specialization);runtime.reset(count,seed)
    return runtime


def native(build):
    module=ctypes.CDLL(str(build['native'].resolve()));fn=getattr(module,build['function'])
    fn.argtypes=[ctypes.c_uint64,ctypes.c_uint64];fn.restype=ctypes.c_uint64
    arena=(ctypes.c_uint64*build['words']).in_dll(module,'arena')
    return module,fn,arena


def qualify(build,label,root,clang,linker,qemu):
    runtimes={mode:new_runtime(build,root/'qualified',mode,clang,linker,0,0) for mode in MODES}
    module,fn,arena=native(build);runner=ROOT/'target/debug/image';records=[]
    for count in (0,1,17,257):
        for seed in (0,1,oracle.MASK,0x123456789abcdef0):
            model=fixtures.reference(count,seed,build['words'],build['function']=='guest_sort')
            first=next(iter(runtimes.values()));first.reset(count,seed)
            expected,qt=qemu_run(build,first.buffer.raw[:800],qemu)
            reference=elf_checks.reference(first,100000000,runner)
            ctypes.memset(arena,0,ctypes.sizeof(arena));value=fn(count,seed)
            if value!=model[0] or bytes(arena)!=model[1]:raise RuntimeError('native C/model mismatch')
            for mode,runtime in runtimes.items():
                runtime.reset(count,seed);result=runtime.run(100000000);validate(runtime,result,expected,model)
                if elf_checks.snapshot(runtime,result)!=reference:raise RuntimeError(label+'/'+mode+': full RAM/reference mismatch')
            records.append(dict(count=count,seed=seed,output_sha256=hashlib.sha256(expected).hexdigest(),x0=f'{model[0]:016x}'))
    exits=[]
    for budget in (0,1,2,7,64,257,5000):
        first=next(iter(runtimes.values()));first.reset(33,oracle.MASK)
        expected=elf_checks.reference(first,budget,runner)
        for mode,runtime in runtimes.items():
            runtime.reset(33,oracle.MASK);result=runtime.run(budget)
            if elf_checks.snapshot(runtime,result)!=expected:raise RuntimeError(label+'/'+mode+': exact budget mismatch '+str(budget))
            exits.append(dict(mode=mode,budget=budget,status=result['status']))
    return dict(records=records,full_image_comparisons=len(records)*len(MODES),budget_comparisons=len(exits),exits=exits,
      regions={mode:len(r.blocks) for mode,r in runtimes.items()})


def benchmark(build,label,root,clang,linker,qemu,iterations,repeats):
    count=256 if build['function']=='guest_sort' else iterations;seed=0x123456789abcdef0;budget=max(100000000,count*32+build['words']*16+100000)
    module,fn,arena=native(build);runtimes={};cold={};events={}
    # Separate fresh translation directories from correctness qualification.
    for mode in MODES:
        cache=root/'bench-cold'/label/mode/str(time.time_ns())
        mode_count=min(count,100000) if mode=='region8-host' else count
        begin=time.perf_counter_ns();runtime=new_runtime(build,cache,mode,clang,linker,mode_count,seed)
        result=runtime.run(budget);end_to_end=time.perf_counter_ns()-begin;validate(runtime,result)
        record=runtime.buffer.raw[:800]
        events[mode]=list(runtime.events);cold[mode]=dict(count=mode_count,adapter_load_reset_run_ns=end_to_end,**result,
          regions=len(runtime.blocks),code_bytes=sum(b['code_bytes'] for b in runtime.blocks.values()),
          cache_library_bytes=sum(e['library_bytes'] for e in runtime.events),slot_table_bytes=ctypes.sizeof(runtime.slots),guest_state_and_memory_bytes=len(runtime.buffer))
        begin=time.perf_counter_ns();cached=new_runtime(build,cache,mode,clang,linker,mode_count,seed);cached_result=cached.run(budget)
        validate(cached,cached_result);cached_total=time.perf_counter_ns()-begin
        if any(not e['cache_hit'] for e in cached.events):raise RuntimeError('persistent block reuse missed')
        cold[mode]['persistent_adapter_load_reset_run_ns']=cached_total
        cold[mode]['persistent_run_ns']=cached_result['elapsed_ns']
        runtimes[mode]=runtime
    first=next(iter(runtimes.values()));first.reset(count,seed);expected,qcold=qemu_run(build,first.buffer.raw[:800],qemu)
    model=fixtures.reference(count,seed,build['words'],build['function']=='guest_sort')
    names=[m for m in MODES if m!='region8-host']+['native-c','qemu'];samples={n:[] for n in names};adapter_samples={m:[] for m in MODES if m!='region8-host'};walls=[];host_resolutions={m:[] for m in MODES if m!='region8-host'}
    for repeat in range(repeats+1):
        for name in names[repeat%len(names):]+names[:repeat%len(names)]:
            if name=='qemu':
                first.reset(count,seed);actual,timing=qemu_run(build,first.buffer.raw[:800],qemu,warm=True)
                if actual!=expected:raise RuntimeError('QEMU repeated output changed')
                elapsed=timing['execution_ns'];walls.append(timing['process_wall_ns'])
            elif name=='native-c':
                ctypes.memset(arena,0,ctypes.sizeof(arena));begin=time.perf_counter_ns();value=fn(count,seed);elapsed=time.perf_counter_ns()-begin
                if value!=model[0] or bytes(arena)!=model[1]:raise RuntimeError('native repeated output mismatch')
            else:
                runtime=runtimes[name];runtime.reset(count,seed);before=len(runtime.events);result=runtime.run(budget);elapsed=result['elapsed_ns']
                validate(runtime,result,expected,model)
                if len(runtime.events)!=before:raise RuntimeError('resident warm run compiled code')
                if repeat:
                    host_resolutions[name].append(result['host_resolutions']);adapter_samples[name].append(elapsed)
                # Separate native engine throughput from the Python monitor cost.
                # Host-dispatch ablations intentionally retain their monitor loop.
                if runtime.native_links and result['host_resolutions']==1:
                    runtime.reset(count,seed);entry=runtime.blocks[runtime.image.entry]['fn']
                    begin=time.perf_counter_ns();status=entry(runtime.buffer,budget);elapsed=time.perf_counter_ns()-begin
                    if status not in (0,5) or runtime.get(256)!=STOP:raise RuntimeError('resident native entry did not complete')
                    validate(runtime,dict(status=0),expected,model)
            if repeat:samples[name].append(elapsed)
    # Host-loop dispatch is measured at a bounded count so the long resident
    # kernels are not interleaved with minutes of Python dispatch work.
    micro=runtimes['region8-host'];micro_count=min(count,100000);micro.reset(micro_count,seed)
    micro_expected,_=qemu_run(build,micro.buffer.raw[:800],qemu,warm=True)
    micro_model=fixtures.reference(micro_count,seed,build['words'],build['function']=='guest_sort')
    micro_samples=[]
    for _ in range(repeats):
        micro.reset(micro_count,seed);value=micro.run(budget);validate(micro,value,micro_expected,micro_model);micro_samples.append(value['elapsed_ns'])
    medians={n:statistics.median(v) for n,v in samples.items()}
    return dict(count=count,seed=seed,budget=budget,
      host_dispatch_microbenchmark=dict(count=micro_count,samples_ns=micro_samples,median_ns=statistics.median(micro_samples),
         output_sha256=hashlib.sha256(micro_expected).hexdigest(),host_resolutions=value['host_resolutions']),samples_ns=samples,medians_ns=medians,adapter_samples_ns=adapter_samples,adapter_medians_ns={n:statistics.median(v) for n,v in adapter_samples.items()},
      mad_ns={n:statistics.median(abs(v-medians[n]) for v in values) for n,values in samples.items()},
      qemu_over_region32=medians['qemu']/medians['region32-linked'],qemu_cold=qcold,qemu_warm_wall_two_executions_ns=walls,
      cold=cold,translation_events=events,warm_host_resolutions=host_resolutions,
      output_sha256=hashlib.sha256(expected).hexdigest())


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--qemu')
    p.add_argument('--iterations',type=int,default=20000000);p.add_argument('--repeats',type=int,default=7);p.add_argument('--cpu',type=int)
    p.add_argument('--output',type=Path,default=ROOT/'results/elf-suite.json');args=p.parse_args()
    if not 1<=args.iterations<=20000000 or args.repeats<3:p.error('iterations 1..2e7 and at least three repeats required')
    os.sched_setaffinity(0,{args.cpu if args.cpu is not None else min(os.sched_getaffinity(0))})
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker);qemu=baseline.tool('qemu-aarch64',args.qemu)
    root=ROOT/'build/elf-suite';root.mkdir(parents=True,exist_ok=True)
    report=dict(schema=1,timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),host=baseline.metadata(),iterations=args.iterations,repeats=args.repeats,
      modes=MODES,scope='Clang O1 freestanding ELF64 AArch64 leaf functions; thirteen on-demand AOT region/link/budget configurations; QEMU full CPU and arena bytes, Rust full guest RAM and exact remaining budgets; warm QEMU in-process; linked resident times cover one native entry call, monitor-loop ablations include that loop, and Python adapter run times are separately retained; Python adapter load/reset/run is separate from QEMU process wall including snapshot I/O; no Linux guest process ABI or full-system MMU',
      tools={name:dict(sha256=baseline.digest(path),version=oracle.invoke([path,'--version']).decode().splitlines()[0]) for name,path in [('clang',clang),('linker',linker),('qemu',qemu)]},workloads={},qualification={})
    report['instruction_checks']=elf_checks.instruction_checks(root,clang,linker,qemu,ROOT/'target/debug/x8ta-oracle-runner')
    report['memory_checks']=elf_checks.memory_checks(root/'permission-cache',clang,linker,ROOT/'target/debug/image')
    builds={}
    for label,function,words in [('checksum-256b','guest_checksum',32),('checksum-64k','guest_checksum',8192),('checksum-2m','guest_checksum',262144),('sort-256','guest_sort',256)]:
        build=fixtures.build(label,function,words,root,clang,linker);builds[label]=build
        report['qualification'][label]=qualify(build,label,root,clang,linker,qemu)
        report['workloads'][label]=dict(words=words,function=function,entry=build['image'].entry,guest_memory_bytes=build['image'].size,
          build_commands=build['commands'],binaries={name:baseline.digest(build[name]) for name in ('elf','qemu','native')})
        print('qualified',label,flush=True)
    for label,build in builds.items():
        result=benchmark(build,label,root,clang,linker,qemu,args.iterations,args.repeats)
        report['workloads'][label]['benchmark']=result
        print(label,'QEMU / region32',round(result['qemu_over_region32'],3),flush=True)
    names=['tools/state_codegen.py','tools/a64_decode.py','tools/elf_image.py','tools/elf_runtime.py','tools/elf_fixtures.py','tools/elf_checks.py','tools/elf_suite.py','tools/baseline.py','tools/instruction_oracle.py','tools/execution_suite.py','tools/tune_codegen.py','crates/core/src/lib.rs','crates/oracle-runner/src/bin/image.rs','bench/elf/workloads.c']
    report.update(sources={n:baseline.digest(ROOT/n) for n in names},runners={n:baseline.digest(ROOT/'target/debug'/n) for n in ('image','x8ta-oracle-runner')},skipped=0,mismatches=0)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Wrote',args.output,flush=True)

if __name__=='__main__':main()
