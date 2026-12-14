#!/usr/bin/env python3
"""User-only PMU counts around qualified resident ELF translation execution."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import time
import baseline
import elf_fixtures
import elf_suite
from elf_runtime import STOP
import instruction_oracle as oracle
from profile_codegen import Measurement

ROOT=baseline.ROOT

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--qualification',type=Path,default=ROOT/'results/elf-suite-qualified.json')
    p.add_argument('--clang');p.add_argument('--linker');p.add_argument('--repeats',type=int,default=5)
    p.add_argument('--output',type=Path,default=ROOT/'results/elf-counters.json');args=p.parse_args()
    if args.repeats<3:p.error('at least three repeats required')
    q=json.loads(args.qualification.read_text())
    if q['skipped'] or q['mismatches']:raise RuntimeError('passing complete qualification required')
    for name,digest in q['sources'].items():
        if baseline.digest(ROOT/name)!=digest:raise RuntimeError('qualified source changed: '+name)
    os.sched_setaffinity(0,set(q['host']['affinity']))
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker)
    for name,path in [('clang',clang),('linker',linker)]:
        if baseline.digest(path)!=q['tools'][name]['sha256']:raise RuntimeError('qualified tool changed')
    root=ROOT/'build/elf-profile';root.mkdir(parents=True,exist_ok=True);helper=root/'perf.so'
    oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    module=ctypes.CDLL(str(helper));profile=module.profile_native
    profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)];profile.restype=ctypes.c_int
    report=dict(schema=1,scope='Current thread, user-only native translation and native cache-slot chaining; host kernel/hypervisor, Python, compilation and reset excluded',qualification_sha256=baseline.digest(args.qualification),repeats=args.repeats,cases={})
    modes=['region32-base','region32-linked','region32-no-native-flags','region32-no-forwarding','region32-five-gprs','block32-linked']
    for label,w in q['workloads'].items():
        build=dict(elf=ROOT/'build/elf-suite'/(label+'.elf'));b=w['benchmark']
        if baseline.digest(build['elf'])!=w['binaries']['elf']:raise RuntimeError('qualified ELF changed')
        report['cases'][label]={}
        for mode in modes:
            runtime=elf_suite.new_runtime(build,root/'cache',mode,clang,linker,b['count'],b['seed']);result=runtime.run(b['budget'])
            if result['status']:raise RuntimeError('profile warmup failed')
            remaining=result['budget_remaining'];entry=runtime.blocks[runtime.image.entry]['fn'];samples=[]
            for _ in range(args.repeats):
                runtime.reset(b['count'],b['seed']);out=(Measurement*4)();status=ctypes.c_int(-1)
                error=profile(ctypes.cast(entry,ctypes.c_void_p),runtime.buffer,b['budget'],out,ctypes.byref(status))
                if error:
                    report['unavailable']=dict(errno=error,message=os.strerror(error));break
                state=runtime.buffer.raw[:800]+runtime.read(elf_fixtures.DATA,w['words']*8)
                if status.value not in (0,5) or runtime.get(256)!=STOP or runtime.get(runtime.meta)!=remaining or hashlib.sha256(state).hexdigest()!=b['output_sha256']:raise RuntimeError('profiled output differs from qualification')
                samples.append({name:dict(count=v.count,enabled_ns=v.enabled,running_ns=v.running) for name,v in zip(('cycles','instructions','branches','branch_misses'),out)})
            report['cases'][label][mode]=samples
            if 'unavailable' in report:break
        if 'unavailable' in report:break
    report.update(timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),helper_sha256=baseline.digest(helper),
      sources={name:baseline.digest(ROOT/name) for name in ('tools/profile_elf.py','tools/profile_codegen.py','bench/codegen/perf_probe.c')})
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print('PMU unavailable: '+report['unavailable']['message'] if 'unavailable' in report else 'Qualified native PMU measurements saved')

if __name__=='__main__':main()
