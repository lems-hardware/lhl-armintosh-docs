#!/usr/bin/env python3
"""User-only PMU measurements for already-qualified generated functions."""
import argparse
import ctypes
import json
import os
import random
import struct
import time
from pathlib import Path

import baseline
import codegen_bench
import instruction_oracle as oracle
import tune_codegen

ROOT=baseline.ROOT


class Measurement(ctypes.Structure):
    _fields_=[('count',ctypes.c_uint64),('enabled',ctypes.c_uint64),('running',ctypes.c_uint64)]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qualification',type=Path,default=ROOT/'results/tuning.json')
    p.add_argument('--clang');p.add_argument('--linker')
    p.add_argument('--iterations',type=int,default=20000000)
    p.add_argument('--repeats',type=int,default=5)
    args=p.parse_args()
    if args.iterations<=0 or args.repeats<3:p.error('positive iterations and at least three repeats required')
    qualification=json.loads(args.qualification.read_text())
    if qualification['quick'] or qualification['skipped']:raise RuntimeError('full qualification required')
    for source,digest in qualification['sources'].items():
        if baseline.digest(ROOT/source)!=digest:raise RuntimeError('qualified source changed: '+source)
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker)
    helper=ROOT/'build/tuning/perf_probe.so'
    oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
                   str(ROOT/'bench/codegen/perf_probe.c'),'-o',str(helper)])
    module=ctypes.CDLL(str(helper));profile=module.profile_native
    profile.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Measurement),ctypes.POINTER(ctypes.c_int)]
    profile.restype=ctypes.c_int
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    report=dict(schema=1,scope='Current thread, user-mode events; kernel/hypervisor excluded; no process-startup counts',
                cpu=cpu,iterations=args.iterations,repeats=args.repeats,
                qualification_sha256=baseline.digest(args.qualification),cases={})
    for memory in (False,True):
        label='memory-cell' if memory else 'integer-branch';words=codegen_bench.words(memory)
        data=bytearray(oracle.state(random.Random(1000),0))
        for offset,value in [(0,0x123456789abcdef0),(8,args.iterations),(16,0xa5a55a5a12345678),(24,oracle.DATA),(800,0x1234)]:struct.pack_into('<Q',data,offset,value)
        buf=ctypes.create_string_buffer(bytes(data),len(data));budget=args.iterations*len(words)
        modules={};functions={};names=['published-eager','addressed','fused','lahf']
        expected=None
        for name in names:
            path=ROOT/'build/tuning'/f'{label}-{name}.so'
            if baseline.digest(path)!=qualification['benchmarks'][label]['library_sha256'][name]:raise RuntimeError('qualified library changed')
            modules[name],functions[name]=tune_codegen.bind(path)
            ctypes.memmove(buf,bytes(data),len(data))
            if functions[name](buf,budget):raise RuntimeError('warmup fault')
            if expected is None:expected=buf.raw
            if buf.raw!=expected:raise RuntimeError('warmup state mismatch')
        cases={name:[] for name in names}
        for repeat in range(args.repeats):
            for name in names[repeat%len(names):]+names[:repeat%len(names)]:
                ctypes.memmove(buf,bytes(data),len(data));out=(Measurement*4)();status=ctypes.c_int(-1)
                error=profile(ctypes.cast(functions[name],ctypes.c_void_p),buf,budget,out,ctypes.byref(status))
                if error:
                    report['unavailable']=dict(errno=error,message=os.strerror(error))
                    break
                if status.value or buf.raw!=expected:raise RuntimeError('profiled state mismatch')
                cases[name].append({event:dict(count=m.count,enabled_ns=m.enabled,running_ns=m.running)
                    for event,m in zip(['cycles','instructions','branches','branch_misses'],out)})
            if 'unavailable' in report:break
        report['cases'][label]=cases
        if 'unavailable' in report:break
    report.update(timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
        sources={str(p.relative_to(ROOT)):baseline.digest(p) for p in [Path(__file__),ROOT/'bench/codegen/perf_probe.c']},
        helper_sha256=baseline.digest(helper))
    output=ROOT/'results/codegen-counters.json';output.write_text(json.dumps(report,indent=2)+'\n')
    print('Counters unavailable: '+report['unavailable']['message'] if 'unavailable' in report else 'Profiled full-state outputs match; saved '+str(output))


if __name__=='__main__':main()
