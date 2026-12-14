#!/usr/bin/env python3
"""Repeat only already-qualified binaries, preserving their recorded hashes."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import struct
import time
import baseline
import codegen_bench
import instruction_oracle as oracle
import tune_codegen

ROOT=baseline.ROOT


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qualification',type=Path,default=ROOT/'results/tuning.json')
    p.add_argument('--qemu');p.add_argument('--iterations',type=int,default=200000000)
    p.add_argument('--repeats',type=int,default=7)
    args=p.parse_args()
    if args.iterations<=0 or args.repeats<3:p.error('positive iterations and at least three repeats required')
    q=json.loads(args.qualification.read_text())
    if q['quick'] or q['skipped']:raise RuntimeError('full qualification required')
    for name,digest in q['sources'].items():
        if baseline.digest(ROOT/name)!=digest:raise RuntimeError('source changed after qualification: '+name)
    qemu=baseline.tool('qemu-aarch64',args.qemu)
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    result=dict(schema=1,qualification_sha256=baseline.digest(args.qualification),iterations=args.iterations,
                repeats=args.repeats,cpu=cpu,benchmarks={})
    for memory in (False,True):
        label='memory-cell' if memory else 'integer-branch';words=codegen_bench.words(memory)
        modules={};functions={}
        for name in ['published-eager','fused','lahf']:
            library=ROOT/'build/tuning'/f'{label}-{name}.so'
            if baseline.digest(library)!=q['benchmarks'][label]['library_sha256'][name]:raise RuntimeError('library changed')
            modules[name],functions[name]=tune_codegen.bind(library)
        binaries={name:ROOT/'build/state-codegen'/f'{label}-{name}' for name in ['native','qemu']}
        for name,path in binaries.items():
            if baseline.digest(path)!=q['benchmarks'][label]['comparators'][name]:raise RuntimeError('comparator changed')
        values=(0x123456789abcdef0,args.iterations,0xa5a55a5a12345678,0x1234)
        data=bytearray(oracle.state(random.Random(1000),0))
        for offset,value in [(0,values[0]),(8,values[1]),(16,values[2]),(24,oracle.DATA),(800,values[3])]:struct.pack_into('<Q',data,offset,value)
        check=codegen_bench.execute(binaries['qemu'],values,qemu)
        expected=bytearray(data)
        for offset,value in [(0,check[0]),(8,check[3]),(16,check[4]),(256,oracle.CODE+4*len(words)),(264,check[5]),(800,check[1])]:struct.pack_into('<Q',expected,offset,value)
        buf=ctypes.create_string_buffer(bytes(data),len(data));samples={name:[] for name in [*functions,*binaries]}
        names=list(samples)
        for repeat in range(args.repeats+1):
            for name in names[repeat%len(names):]+names[:repeat%len(names)]:
                if name in functions:
                    ctypes.memmove(buf,bytes(data),len(data));start=time.perf_counter_ns()
                    status=functions[name](buf,args.iterations*len(words));elapsed=time.perf_counter_ns()-start
                    if status or buf.raw!=bytes(expected):raise RuntimeError('long-run full-state mismatch: '+name)
                else:
                    out=codegen_bench.execute(binaries[name],values,qemu if name=='qemu' else None)
                    if (out[:2],out[3:])!=(check[:2],check[3:]):raise RuntimeError('comparison mismatch')
                    elapsed=out[2]
                if repeat:samples[name].append(elapsed)
        result['benchmarks'][label]=dict(samples_ns=samples,medians_ns={n:statistics.median(v) for n,v in samples.items()},
            full_state_sha256=hashlib.sha256(expected).hexdigest())
    result.update(timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
                  qemu_sha256=baseline.digest(qemu),harness_sha256=baseline.digest(__file__))
    out=ROOT/'results/tuning-repeat.json';out.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result['benchmarks'],indent=2))

if __name__=='__main__':main()
