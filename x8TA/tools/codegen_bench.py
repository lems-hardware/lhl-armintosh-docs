#!/usr/bin/env python3
"""Bounded AOT x86 assembly backend and matched freestanding benchmarks."""
import argparse
import json
import os
from pathlib import Path
import statistics
import struct
import subprocess
import time
import baseline
import instruction_oracle as oracle

ROOT = baseline.ROOT


def words(memory):
    body = ([0xf9400062] if memory else []) + [0x91001c00, 0xca020000]
    if memory: body += [0xf9000060]
    body += [0xf1000421]
    return body + [0x54000001 | ((-len(body)) & 0x7ffff) << 5]


def translate(program):
    # Deliberate admission gate: only the two qualified loop shapes. No fallback.
    if program not in [words(False), words(True)]:
        raise ValueError('unsupported program shape')
    lines = ['.text', '.global run', '.type run,@function', 'run:',
             'mov %rdi,%rax', 'mov %rsi,%r9', '.Lloop:']
    for word in program[:-1]:
        lines += [{0xf9400062: 'mov (%rcx),%rdx', 0x91001c00: 'add $7,%rax',
                   0xca020000: 'xor %rdx,%rax', 0xf9000060: 'mov %rax,(%rcx)',
                   0xf1000421: 'sub $1,%r9'}[word]]
    lines += ['jnz .Lloop', 'pushfq', 'pop %r10', 'mov %r9,(%r8)', 'mov %rdx,8(%r8)',
              'xor %r11d,%r11d']
    # Reconstruct guest NZCV from the final native SUB flags; carry is inverted.
    for source, destination, invert in [(7,31,False),(6,30,False),(0,29,True),(11,28,False)]:
        lines += ['mov %r10,%rsi', f'shr ${source},%rsi', 'and $1,%esi']
        if invert: lines += ['xor $1,%esi']
        lines += [f'shl ${destination},%rsi', 'or %rsi,%r11']
    lines += ['mov %r11,16(%r8)', 'ret', '.size run,.-run', '.section .note.GNU-stack,"",@progbits']
    return '\n'.join(lines)+'\n'


def execute(binary, values, qemu=None):
    command = ([qemu, '-cpu', 'max'] if qemu else []) + [str(binary)]
    data = oracle.invoke(command, struct.pack('<4Q', *values))
    if len(data) != 48: raise RuntimeError('bad benchmark record')
    return struct.unpack('<6Q', data)


def reference(values, memory):
    a,count,key,ram = values
    for _ in range(count):
        if memory: key=ram
        a=((a+7)&oracle.MASK)^key
        if memory: ram=a
    return a,ram


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu'); p.add_argument('--linker'); p.add_argument('--clang')
    p.add_argument('--iterations',type=int,default=20000000)
    p.add_argument('--repeats',type=int,default=7)
    p.add_argument('--cpu',type=int,default=min(os.sched_getaffinity(0)))
    args=p.parse_args()
    if args.iterations<=0 or args.repeats<3: p.error('positive iterations and at least three repeats required')
    os.sched_setaffinity(0,{args.cpu})
    clang=baseline.tool('clang',args.clang); linker=baseline.tool('ld.lld',args.linker)
    qemu=baseline.tool('qemu-aarch64',args.qemu)
    build=ROOT/'build/codegen';build.mkdir(parents=True,exist_ok=True)
    report={'schema':1,'timestamp_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),
            'scope':'Bounded AOT assembly backend; two loop shapes; internal CLOCK_MONOTONIC timings exclude process startup and compilation',
            'cpu':args.cpu,'iterations':args.iterations,'repeats':args.repeats,
            'cpu_model':next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),
            'governor':(Path(f'/sys/devices/system/cpu/cpu{args.cpu}/cpufreq/scaling_governor').read_text().strip() if Path(f'/sys/devices/system/cpu/cpu{args.cpu}/cpufreq/scaling_governor').exists() else 'unknown'),
            'host':subprocess.check_output(['uname','-a'],text=True).strip(),
            'tools':{n:{'version':oracle.invoke([v,'--version']).decode().splitlines()[0],'sha256':baseline.digest(v)} for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]},'workloads':{}}
    checked=0
    for memory in [False,True]:
        name='memory-cell' if memory else 'integer-branch'
        program=words(memory)
        raw=build/(name+'.bin');raw.write_bytes(struct.pack('<'+'I'*len(program),*program))
        source=build/(name+'.S');begin=time.perf_counter_ns(); assembly=translate(program); emission_ns=time.perf_counter_ns()-begin
        source.write_text(assembly)
        arm=build/(name+'-arm.S')
        arm.write_text('.text\n.global run\n.type run,%function\nrun:\n'+''.join(f'.inst 0x{w:08x}\n' for w in program)+'mrs x5,nzcv\nstp x1,x2,[x4]\nstr x5,[x4,#16]\nret\n.section .note.GNU-stack,"",%progbits\n')
        binaries={};compiles={}
        for backend in ['native','x8ta','qemu']:
            binary=build/(name+'-'+backend);binaries[backend]=binary
            target='aarch64-linux-gnu' if backend=='qemu' else 'x86_64-linux-gnu'
            start=ROOT/'bench'/('start_aarch64.S' if backend=='qemu' else 'start_x86_64.S')
            command=[clang,'--target='+target,'-O2','-fno-vectorize','-fno-slp-vectorize','-fno-unroll-loops','-ffreestanding','-fno-builtin','-fno-stack-protector','-nostdlib','-static','-fno-pie','-no-pie','--ld-path='+linker,str(ROOT/'bench/codegen/driver.c'),str(start),'-o',str(binary)]
            command += ['-DNATIVE'] + (['-DMEMORY'] if memory else []) if backend=='native' else [str(arm if backend=='qemu' else source)]
            begin=time.perf_counter_ns();oracle.invoke(command);compiles[backend]=time.perf_counter_ns()-begin
        for seed in [0,1,0xffffffffffffffff,0x123456789abcdef0]:
            for count in [1,2,17,127]:
                values=(seed,count,0xa5a55a5a12345678,0x1234)
                expected=reference(values,memory)
                for backend,binary in binaries.items():
                    result=execute(binary,values,qemu if backend=='qemu' else None)
                    if result[:2]!=expected or result[3]!=0 or result[5]!=0x60000000:raise RuntimeError(f'{name} {backend}: state mismatch')
                state=bytearray(oracle.state(__import__('random').Random(42),0))
                for offset,value in [(0,seed),(8,count),(16,values[2]),(24,oracle.DATA),(800,values[3])]:struct.pack_into('<Q',state,offset,value)
                result=oracle.invoke([str(ROOT/'target/debug/x8ta-oracle-runner'),str(raw)],bytes(state))
                if len(result)!=1056 or (struct.unpack_from('<Q',result)[0],struct.unpack_from('<Q',result,800)[0])!=expected:raise RuntimeError('core reference mismatch')
                expected_tail=(struct.unpack_from('<Q',result,8)[0],struct.unpack_from('<Q',result,16)[0],struct.unpack_from('<Q',result,264)[0])
                for backend,binary in binaries.items():
                    if execute(binary,values,qemu if backend=='qemu' else None)[3:]!=expected_tail:raise RuntimeError('counter/key/NZCV mismatch')
                checked+=1
        values=(0x123456789abcdef0,args.iterations,0xa5a55a5a12345678,0x1234)
        expected=None;samples={b:[] for b in binaries}
        # Warm up each complete workload. Rotate measurement order between samples.
        for backend,binary in binaries.items():
            result=execute(binary,values,qemu if backend=='qemu' else None)
            if expected is None:expected=result[:2]
            if result[:2]!=expected:raise RuntimeError('warmup mismatch')
        names=list(binaries)
        for repeat in range(args.repeats):
            for backend in names[repeat%3:]+names[:repeat%3]:
                result=execute(binaries[backend],values,qemu if backend=='qemu' else None)
                if result[:2]!=expected:raise RuntimeError('timed checksum mismatch')
                samples[backend].append(result[2])
        symbols=subprocess.check_output(['nm','-S',str(binaries['x8ta'])],text=True)
        size=int(next(line.split()[1] for line in symbols.splitlines() if line.endswith(' run')),16)
        report['workloads'][name]={'instructions':[f'{w:08x}' for w in program], 'x86_code_bytes':size,'python_emission_ns_single_sample':emission_ns,
            'build_ns_including_driver_and_assembler':compiles,'samples_ns':samples,
            'medians_ns':{b:statistics.median(v) for b,v in samples.items()},
            'binary_sha256':{b:baseline.digest(v) for b,v in binaries.items()}}
    report['correctness_fixtures']=checked
    report['sources']={str(f.relative_to(ROOT)):baseline.digest(f) for f in [Path(__file__),ROOT/'bench/codegen/driver.c', ROOT/'bench/start_x86_64.S', ROOT/'bench/start_aarch64.S', ROOT/'crates/core/src/lib.rs']}
    output=ROOT/'results/codegen.json';output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report['workloads'],indent=2));print(f'{checked} fixtures checked across native, x8TA, QEMU and reference; report: {output}')

if __name__=='__main__':main()
