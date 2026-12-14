#!/usr/bin/env python3
"""Full-record generated-code differential checks and bounded overhead timings."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import struct
import subprocess
import time
import baseline
import codegen_bench
import instruction_oracle as oracle
import state_codegen

ROOT=baseline.ROOT


def compile_program(label, words, clang, linker, root):
    source=root/(label+'.S'); binary=root/(label+'.elf'); library=root/(label+'.so')
    begin=time.perf_counter_ns();source.write_text(state_codegen.emit(words));emission=time.perf_counter_ns()-begin
    begin=time.perf_counter_ns()
    oracle.invoke([clang,'--ld-path='+linker,'-O2','-Wall','-Wextra','-Werror',str(ROOT/'bench/codegen/state_driver.c'),str(source),'-o',str(binary)])
    oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',str(ROOT/'bench/codegen/state_driver.c'),str(source),'-o',str(library)])
    build=time.perf_counter_ns()-begin
    symbols=subprocess.check_output(['nm','-S',str(binary)],text=True)
    size=int(next(line.split()[1] for line in symbols.splitlines() if line.endswith(' execute')),16)
    return binary,library,dict(emission_ns=emission,build_ns_two_adapters=build,code_bytes=size,binary_sha256=baseline.digest(binary),library_sha256=baseline.digest(library))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--clang');p.add_argument('--qemu');p.add_argument('--linker')
    p.add_argument('--iterations',type=int,default=20000000)
    p.add_argument('--repeats',type=int,default=7)
    args=p.parse_args()
    if args.iterations<=0 or args.repeats<3:p.error('positive iterations and at least three repeats required')
    clang=baseline.tool('clang',args.clang);qemu=baseline.tool('qemu-aarch64',args.qemu);linker=baseline.tool('ld.lld',args.linker)
    root=ROOT/'build/state-codegen';root.mkdir(parents=True,exist_ok=True)
    report=dict(schema=1,seed=78385441,cases=[],scope='Full-state AOT subset, checked RAM, retained registers/deferred flags, exact budget exits; no interpreter calls')
    inputs=b''.join(oracle.state(random.Random(1000+n),n) for n in range(16))
    (root/'input.bin').write_bytes(inputs)
    runner=str(ROOT/'target/debug/x8ta-oracle-runner')
    for label,words in oracle.programs(report['seed']):
        binary,library,entry=compile_program(label,words,clang,linker,root)
        raw=root/(label+'.bin');raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        source=root/(label+'-arm.S');source.write_text(oracle.assembly(words))
        (root/'layout.ld').write_text(oracle.LINKER)
        arm=root/(label+'-arm.elf')
        oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(source),'-o',str(root/'arm.o')])
        oracle.invoke([linker,'-static','-T',str(root/'layout.ld'),str(root/'arm.o'),'-o',str(arm)])
        expected=oracle.invoke([qemu,'-cpu','max',str(arm)],inputs)
        reference=oracle.invoke([runner,str(raw)],inputs)
        actual=oracle.invoke([str(binary)],inputs)
        try:
            oracle.validate_outputs(expected,reference,16)
            oracle.validate_outputs(expected,actual,16)
        except RuntimeError:
            for name,data in [('expected.bin',expected),('actual.bin',actual),('reference.bin',reference)]: (root/name).write_bytes(data)
            raise RuntimeError(f'{label}: differential mismatch; artifacts in {root}')
        report['cases'].append(dict(name=label,states=16,instructions=[f'{w:08x}' for w in words],output_sha256=hashlib.sha256(actual).hexdigest(),**entry))
    # Direct API checks: invalid accesses preserve the complete input record,
    # except PC, which identifies the faulting instruction.
    faults=[]
    checks=[
        ('load-fault',[0xf9400020],{8:0},{},1,2),
        ('store-fault',[0xf9000020],{8:0},{},1,2),
        ('discarded-load-fault',[0xf940003f],{8:0},{},1,2),
        ('crossing-load',[0xf9400020],{8:oracle.DATA+252},{},1,2),
        ('crossing-store',[0xf9000020],{8:oracle.DATA+252},{},1,2),
        ('wrapping-address',[0xf9400420],{8:(1<<64)-4},{},1,2),
        ('committed-prefix',[0xd2800020,0xf9400022],{8:0},{0:1,256:oracle.CODE+4},2,2),
        ('zero-budget',[0x14000000],{},{},0,3),
        ('budget-after-prefix',[0xd2800020,0xd503201f],{},{0:1,256:oracle.CODE+4},1,3),
        ('budget-loop',[0x14000000],{},{},4,3),
        ('invalid-pc',[0xd503201f],{256:oracle.CODE+2},{},1,4),
        ('middle-entry',[0xd2800020,0x91001c00],{0:5,256:oracle.CODE+4},{0:12,256:oracle.CODE+8},1,0),
        ('end-entry',[0xd503201f],{256:oracle.CODE+4},{},0,0),
    ]
    for label,words,initial,changes,budget,wanted in checks:
        _,library,_=compile_program(label,words,clang,linker,root)
        module=ctypes.CDLL(str(library));fn=module.execute;fn.argtypes=[ctypes.c_void_p,ctypes.c_uint64];fn.restype=ctypes.c_int
        data=bytearray(oracle.state(random.Random(42),0))
        for offset,value in initial.items():struct.pack_into('<Q',data,offset,value)
        expected=bytearray(data)
        for offset,value in changes.items():struct.pack_into('<Q',expected,offset,value)
        state=ctypes.create_string_buffer(bytes(data),len(data));status=fn(state,budget)
        if status!=wanted or state.raw!=bytes(expected):raise RuntimeError(f'{label}: precise state mismatch')
        faults.append(dict(name=label,status=status))
    report['failure_checks']=faults
    # Measure two existing loop streams through the full record ABI. Pin all
    # generated-code timing to the same CPU used by the earlier kernel trial.
    cpu=min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    report['benchmarks']={}
    for memory in [False,True]:
        label='memory-cell' if memory else 'integer-branch';words=codegen_bench.words(memory)
        _,library,entry=compile_program(label,words,clang,linker,root)
        module=ctypes.CDLL(str(library));fn=module.execute;fn.argtypes=[ctypes.c_void_p,ctypes.c_uint64];fn.restype=ctypes.c_int
        data=bytearray(oracle.state(random.Random(42),0))
        for offset,value in [(0,0x123456789abcdef0),(8,args.iterations),(16,0xa5a55a5a12345678),(24,oracle.DATA),(800,0x1234)]:struct.pack_into('<Q',data,offset,value)
        state=ctypes.create_string_buffer(bytes(data),len(data));budget=args.iterations*len(words)
        dispatch=module.dispatch
        dispatch.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.c_uint64];dispatch.restype=ctypes.c_int
        binaries={}
        for backend in ['native','specialized','qemu']:
            binary=root/(label+'-'+backend);binaries[backend]=binary
            arm=backend=='qemu'
            source=root/(label+'-kernel.S')
            if arm:
                source.write_text('.text\n.global run\n.type run,%function\nrun:\n'+''.join(f'.inst 0x{w:08x}\n' for w in words)+'mrs x5,nzcv\nstp x1,x2,[x4]\nstr x5,[x4,#16]\nret\n.section .note.GNU-stack,"",%progbits\n')
            else:source.write_text(codegen_bench.translate(words))
            command=[clang,'--ld-path='+linker,'--target='+('aarch64-linux-gnu' if arm else 'x86_64-linux-gnu'),
                '-O2','-fno-vectorize','-fno-slp-vectorize','-fno-unroll-loops','-ffreestanding','-fno-builtin','-fno-stack-protector',
                '-nostdlib','-static','-fno-pie','-no-pie',str(ROOT/'bench/codegen/driver.c'),
                str(ROOT/'bench'/('start_aarch64.S' if arm else 'start_x86_64.S')),'-o',str(binary)]
            command+=['-DNATIVE']+(['-DMEMORY'] if memory else []) if backend=='native' else [str(source)]
            oracle.invoke(command)
        values=(0x123456789abcdef0,args.iterations,0xa5a55a5a12345678,0x1234)
        comparison=codegen_bench.execute(binaries['qemu'],values,qemu)
        samples={name:[] for name in ['native','specialized','qemu','full-state','dispatch-32','dispatch-1']}
        names=list(samples)
        for repeat in range(args.repeats+1):
            for name in names[repeat%len(names):]+names[:repeat%len(names)]:
                if name in binaries:
                    result=codegen_bench.execute(binaries[name],values,qemu if name=='qemu' else None)
                    if (result[:2],result[3:])!=(comparison[:2],comparison[3:]):raise RuntimeError('matched kernel state mismatch')
                    elapsed=result[2]
                else:
                    ctypes.memmove(state,bytes(data),len(data))
                    begin=time.perf_counter_ns()
                    status=fn(state,budget) if name=='full-state' else dispatch(state,budget,32 if name=='dispatch-32' else 1)
                    elapsed=time.perf_counter_ns()-begin
                    if status:raise RuntimeError('benchmark native fault')
                    result=(struct.unpack_from('<Q',state.raw)[0],struct.unpack_from('<Q',state.raw,800)[0])
                    tail=tuple(struct.unpack_from('<Q',state.raw,offset)[0] for offset in [8,16,264])
                    if (result,tail)!=(comparison[:2],comparison[3:]):raise RuntimeError('long-run native/QEMU mismatch')
                    if struct.unpack_from('<Q',state.raw,256)[0]!=oracle.CODE+4*len(words):raise RuntimeError('terminal PC mismatch')
                if repeat:samples[name].append(elapsed)
        report['benchmarks'][label]=dict(**entry,samples_ns=samples,medians_ns={n:statistics.median(v) for n,v in samples.items()},iterations=args.iterations,cpu=cpu,
            comparator_sha256={n:baseline.digest(v) for n,v in binaries.items()},
            timing_scope='Matched kernels: internal monotonic clock; state/dispatch: Python perf_counter around one ctypes call; reset excluded; six modes rotated; warmup each mode; includes the default emitter budget handling and state settlement; dispatch quantum is an instruction count, not basic blocks')
    report.update(programs=len(report['cases']),comparisons=16*len(report['cases']),skipped=0,mismatches=0,
        governor=(Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').read_text().strip() if Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').exists() else 'unknown'),
        cpu_model=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),
        python_version=__import__('sys').version,runner_sha256=baseline.digest(runner),
        timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),input_sha256=hashlib.sha256(inputs).hexdigest(),
        sources={str(f.relative_to(ROOT)):baseline.digest(f) for f in [Path(__file__),ROOT/'tools/state_codegen.py',ROOT/'bench/codegen/state_driver.c',ROOT/'crates/core/src/lib.rs',ROOT/'tools/instruction_oracle.py',ROOT/'tools/codegen_bench.py',ROOT/'bench/codegen/driver.c']},
        tools={n:dict(version=oracle.invoke([v,'--version']).decode().splitlines()[0],sha256=baseline.digest(v)) for n,v in [('clang',clang),('qemu',qemu),('linker',linker)]})
    output=ROOT/'results/state-codegen.json';output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2)+'\n')
    print(f"{report['comparisons']} full-record comparisons passed, zero skipped; precise failure checks passed")
    print(json.dumps(report['benchmarks'],indent=2))


if __name__=='__main__':main()
