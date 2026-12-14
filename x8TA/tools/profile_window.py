#!/usr/bin/env python3
"""Profile qualified checked/window native entries with user-only PMU events."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import time
import baseline
import elf_suite
import instruction_oracle as oracle
from profile_codegen import Measurement
import window_suite

ROOT=baseline.ROOT

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qualification',type=Path,default=ROOT/'results/window-qualified.json')
    p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--output',type=Path,default=ROOT/'results/window-counters.json');args=p.parse_args()
    if args.repeats<3:p.error('at least three repeats required')
    q=json.loads(args.qualification.read_text())
    if q['skipped'] or q['mismatches']:raise RuntimeError('passing complete qualification required')
    for name,digest in q['sources'].items():
        if baseline.digest(ROOT/name)!=digest:raise RuntimeError('qualified source changed: '+name)
    os.sched_setaffinity(0,set(q['host']['affinity']))
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker)
    for name,path in [('clang',clang),('linker',linker)]:
        if baseline.digest(path)!=q['tools'][name]['sha256']:raise RuntimeError('qualified tool changed')
    root=ROOT/'build/window-profile';root.mkdir(parents=True,exist_ok=True);helper=root/'perf.so'
    oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    module=ctypes.CDLL(str(helper));profile=module.profile_native
    profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)];profile.restype=ctypes.c_int
    report=dict(schema=1,qualification_sha256=baseline.digest(args.qualification),host=baseline.metadata(),repeats=args.repeats,
       scope='Current-thread user cycles/instructions/branches/misses around qualified resident native entries and native chaining; reset, Python, compilation, kernel and hypervisor excluded',cases={})
    for label,w in q['workloads'].items():
        build=dict(elf=ROOT/'build/window-suite'/(label+'.elf'));b=w['benchmark']
        if baseline.digest(build['elf'])!=w['binaries']['elf']:raise RuntimeError('qualified ELF changed')
        report['cases'][label]={}
        for mode in window_suite.MODES:
            engine=window_suite.runtime(build,root/'cache'/mode,mode,clang,linker,b['count'],b['seed']);warm=engine.run(b['budget'])
            if warm['status']:raise RuntimeError('profile warmup failed')
            fn=engine.blocks[engine.image.entry]['fn'];samples=[]
            for _ in range(args.repeats):
                engine.reset(b['count'],b['seed']);out=(Measurement*4)();status=ctypes.c_int(-1)
                error=profile(ctypes.cast(fn,ctypes.c_void_p),engine.buffer,b['budget'],out,ctypes.byref(status))
                if error:report['unavailable']=dict(errno=error,message=os.strerror(error));break
                got=engine.buffer.raw[:800]+engine.read(0x500000,w['words']*8)
                if status.value not in (0,5) or engine.get(256)!=elf_suite.STOP or engine.get(engine.meta)!=warm['budget_remaining'] or hashlib.sha256(got).hexdigest()!=b['output_sha256']:raise RuntimeError('profiled state mismatch')
                samples.append({event:dict(count=v.count,enabled_ns=v.enabled,running_ns=v.running) for event,v in zip(('cycles','instructions','branches','branch_misses'),out)})
            report['cases'][label][mode]=samples
            if 'unavailable' in report:break
        if 'unavailable' in report:break
    report.update(timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),helper_sha256=baseline.digest(helper),
       sources={n:baseline.digest(ROOT/n) for n in ('tools/profile_window.py','tools/profile_codegen.py','bench/codegen/perf_probe.c')})
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print('PMU unavailable: '+report['unavailable']['message'] if 'unavailable' in report else 'Qualified checked/window counters saved')

if __name__=='__main__':main()
