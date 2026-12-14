#!/usr/bin/env python3
"""A/B qualification and timings for guarded RW permission specialization."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import statistics
import time
import baseline
import elf_checks
import elf_fixtures as fixtures
import elf_suite
import instruction_oracle as oracle
import window_checks

ROOT=baseline.ROOT
MODES={'checked':False,'window':True}


def runtime(build,root,mode,clang,linker,count,seed):
    return elf_suite.new_runtime(build,root,'region32-linked',clang,linker,count,seed,rw_specialization=MODES[mode])


def qualify(build,label,root,clang,linker,qemu):
    engines={m:runtime(build,root/m,m,clang,linker,0,0) for m in MODES}
    module,fn,arena=elf_suite.native(build);records=[];runner=ROOT/'target/debug/image'
    for count in (0,1,17,257):
        for seed in (0,1,oracle.MASK,0x123456789abcdef0):
            model=fixtures.reference(count,seed,build['words'],build['function']=='guest_sort')
            control=engines['checked'];control.reset(count,seed)
            qexpected,_=elf_suite.qemu_run(build,control.buffer.raw[:800],qemu)
            expected=elf_checks.reference(control,100000000,runner)
            ctypes.memset(arena,0,ctypes.sizeof(arena));value=fn(count,seed)
            if value!=model[0] or bytes(arena)!=model[1]:raise RuntimeError(label+': native C/model mismatch')
            for name,engine in engines.items():
                engine.reset(count,seed);result=engine.run(100000000);elf_suite.validate(engine,result,qexpected,model)
                actual=elf_checks.snapshot(engine,result)
                if actual!=expected:raise RuntimeError(f'{label}/{name}: full image mismatch at {oracle.first_difference(expected,actual)}')
            records.append(dict(count=count,seed=seed,output_sha256=hashlib.sha256(qexpected).hexdigest()))
    exits=[]
    for budget in (0,1,2,7,64,257,5000):
        control=engines['checked'];control.reset(33,oracle.MASK);expected=elf_checks.reference(control,budget,runner)
        for name,engine in engines.items():
            engine.reset(33,oracle.MASK);result=engine.run(budget)
            if elf_checks.snapshot(engine,result)!=expected:raise RuntimeError(f'{label}/{name}: budget mismatch {budget}')
            exits.append(dict(mode=name,budget=budget,status=result['status']))
    return dict(records=records,full_image_comparisons=len(records)*2,budget_comparisons=len(exits),exits=exits)


def benchmark(build,label,published,root,clang,linker,qemu,count,repeats):
    seed=0x123456789abcdef0;count=256 if build['function']=='guest_sort' else count
    budget=max(100000000,count*32+build['words']*16+100000)
    engines={m:runtime(build,root/m,m,clang,linker,count,seed) for m in MODES}
    events={}
    for name,engine in engines.items():
        result=engine.run(budget);elf_suite.validate(engine,result)
        events[name]=list(engine.events)
        if name=='checked':
            old={v['key'] for v in published['benchmark']['translation_events']['region32-linked']}
            if {v['key'] for v in engine.events}!=old:raise RuntimeError('checked control differs from published native code')
    model=fixtures.reference(count,seed,build['words'],build['function']=='guest_sort')
    control=engines['checked'];control.reset(count,seed);expected,_=elf_suite.qemu_run(build,control.buffer.raw[:800],qemu,warm=True)
    module,fn,arena=elf_suite.native(build)
    samples={m:[] for m in ['checked','window','native-c','qemu']};names=list(samples);walls=[]
    for repeat in range(repeats+1):
        for name in names[repeat%len(names):]+names[:repeat%len(names)]:
            if name=='qemu':
                control.reset(count,seed);got,timing=elf_suite.qemu_run(build,control.buffer.raw[:800],qemu,warm=True)
                if got!=expected:raise RuntimeError('QEMU repeat changed state')
                elapsed=timing['execution_ns'];walls.append(timing['process_wall_ns'])
            elif name=='native-c':
                ctypes.memset(arena,0,ctypes.sizeof(arena));start=time.perf_counter_ns();got=fn(count,seed);elapsed=time.perf_counter_ns()-start
                if got!=model[0] or bytes(arena)!=model[1]:raise RuntimeError('native C repeat mismatch')
            else:
                engine=engines[name];engine.reset(count,seed);before=len(engine.events);entry=engine.blocks[engine.image.entry]['fn']
                start=time.perf_counter_ns();status=entry(engine.buffer,budget);elapsed=time.perf_counter_ns()-start
                if status not in (0,5) or engine.get(256)!=elf_suite.STOP:raise RuntimeError(name+': resident execution failed')
                elf_suite.validate(engine,dict(status=0),expected,model)
                if len(engine.events)!=before:raise RuntimeError('resident timing compiled new code')
            if repeat:samples[name].append(elapsed)
    medians={m:statistics.median(v) for m,v in samples.items()}
    return dict(count=count,seed=seed,budget=budget,samples_ns=samples,medians_ns=medians,
       mad_ns={m:statistics.median(abs(v-medians[m]) for v in values) for m,values in samples.items()},
       window_speedup_over_checked=medians['checked']/medians['window'],qemu_over_window=medians['qemu']/medians['window'],
       output_sha256=hashlib.sha256(expected).hexdigest(),qemu_wall_two_executions_ns=walls,translation_events=events,
       code_bytes={m:sum(v['code_bytes'] for v in engine.blocks.values()) for m,engine in engines.items()},
       library_bytes={m:sum(v['library_bytes'] for v in engine.events) for m,engine in engines.items()})


def compare(a,b,threshold=None):
    for field in ('schema','host','iterations','repeats','scope','modes','tools','sources','runners','published_control_sha256','memory_checks','window_checks'):
        if a[field]!=b[field]:raise ValueError('incompatible '+field)
    if any(d['skipped'] or d['mismatches'] for d in (a,b)):raise ValueError('passing complete runs required')
    if set(a['workloads'])!=set(b['workloads']):raise ValueError('workload set changed')
    changes={};failures=[]
    for label,old in a['workloads'].items():
        new=b['workloads'][label]
        for field in ('binaries','qualification'):
            if old[field]!=new[field]:raise ValueError(label+': changed '+field)
        x=old['benchmark'];y=new['benchmark']
        for field in ('count','seed','budget','output_sha256'):
            if x[field]!=y[field]:raise ValueError(label+': changed '+field)
        changes[label]={}
        for mode,value in x['medians_ns'].items():
            other=y['medians_ns'][mode]
            if value<=0 or other<=0:raise ValueError('invalid timing')
            delta=(other/value-1)*100;changes[label][mode]=delta
            if threshold is not None and delta>threshold:failures.append(f'{label}/{mode}: {delta:+.2f}%')
    return changes,failures


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--qemu');p.add_argument('--cpu',type=int)
    p.add_argument('--iterations',type=int,default=20000000);p.add_argument('--repeats',type=int,default=7)
    p.add_argument('--compare',nargs=2,type=Path);p.add_argument('--max-regression-percent',type=float)
    p.add_argument('--output',type=Path,default=ROOT/'results/window-suite.json');args=p.parse_args()
    if args.max_regression_percent is not None and args.max_regression_percent<0:p.error('nonnegative threshold required')
    if args.compare:
        changes,failures=compare(*(json.loads(f.read_text()) for f in args.compare),args.max_regression_percent)
        print(json.dumps(changes,indent=2))
        if failures:raise SystemExit('Regressions: '+', '.join(failures))
        return
    if not 1<=args.iterations<=20000000 or args.repeats<3:p.error('iterations 1..2e7 and at least three repeats required')
    os.sched_setaffinity(0,{args.cpu if args.cpu is not None else min(os.sched_getaffinity(0))})
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker);qemu=baseline.tool('qemu-aarch64',args.qemu)
    published_path=ROOT.parent/'logs/evidence/2026-12-14-elf-execution-repeat.json';published=json.loads(published_path.read_text())
    for name,path in [('clang',clang),('linker',linker),('qemu',qemu)]:
        if baseline.digest(path)!=published['tools'][name]['sha256']:raise RuntimeError('published control tool differs: '+name)
    root=ROOT/'build/window-suite';root.mkdir(parents=True,exist_ok=True)
    report=dict(schema=1,host=baseline.metadata(),timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),iterations=args.iterations,repeats=args.repeats,modes=MODES,
       scope='Same published ELF/control native-code identities; guarded RW permission specialization vs checked paths; full-state/RAM qualification, native resident entry and in-process-warmed QEMU; ordinary single-threaded RAM with host-API permission dependencies',
       published_control_sha256=baseline.digest(published_path),
       tools={n:dict(sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]},memory_checks={},workloads={})
    for mode,fast in MODES.items():
        report['memory_checks'][mode]=elf_checks.memory_checks(root/'faults'/mode,clang,linker,ROOT/'target/debug/image',rw_specialization=fast)
    report['window_checks']=window_checks.check(root/'dependencies',clang,linker,ROOT/'target/debug/image')
    print('qualified permission and boundary checks',flush=True)
    builds={}
    for label,w in published['workloads'].items():
        build=fixtures.build(label,w['function'],w['words'],root,clang,linker);builds[label]=build
        binaries={name:baseline.digest(build[name]) for name in ('elf','qemu','native')}
        if binaries!=w['binaries']:raise RuntimeError('published guest/comparator binaries changed')
        report['workloads'][label]=dict(binaries=binaries,words=w['words'],function=w['function'],
           build_commands=build['commands'],qualification=qualify(build,label,root/'qualification'/label,clang,linker,qemu))
        print('qualified',label,flush=True)
    for label,build in builds.items():
        bench=benchmark(build,label,published['workloads'][label],root/'bench'/label,clang,linker,qemu,args.iterations,args.repeats)
        report['workloads'][label]['benchmark']=bench
        print(label,'checked/window',round(bench['window_speedup_over_checked'],3),'QEMU/window',round(bench['qemu_over_window'],3),flush=True)
    names=['tools/state_codegen.py','tools/elf_runtime.py','tools/window_checks.py','tools/window_suite.py','tools/elf_checks.py','tools/elf_suite.py','tools/elf_image.py','tools/elf_fixtures.py','tools/a64_decode.py','tools/baseline.py','tools/instruction_oracle.py','crates/core/src/lib.rs','crates/oracle-runner/src/bin/image.rs','bench/elf/workloads.c']
    report.update(sources={n:baseline.digest(ROOT/n) for n in names},runners={n:baseline.digest(ROOT/'target/debug'/n) for n in ('image','x8ta-oracle-runner')},skipped=0,mismatches=0)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n');print('Wrote',args.output,flush=True)

if __name__=='__main__':main()
