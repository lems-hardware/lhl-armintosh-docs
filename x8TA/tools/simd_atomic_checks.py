#!/usr/bin/env python3
"""Qualify bounded integer NEON / ordinary-RAM ordering and LSE semantics.

Full-state QEMU and independently decoded Rust comparisons, exact budget exits,
paged permissions and code-write invalidation. This is not multicore validation.
"""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import random
import struct
import time
import baseline
import instruction_oracle as oracle
import state_codegen
import elf_checks
import elf_image
from elf_runtime import Runtime
from tune_codegen import bind,invoke_state

ROOT=baseline.ROOT

def text_words(source,root,clang):
    path=root/'encoding.S';obj=root/'encoding.o'
    path.write_text('.text\n.arch armv8.1-a\n'+source+'\n')
    oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(path),'-o',str(obj)])
    b=obj.read_bytes();shoff=struct.unpack_from('<Q',b,40)[0];entry,count,index=struct.unpack_from('<3H',b,58)
    def section(i):return struct.unpack_from('<IIQQQQIIQQ',b,shoff+i*entry)
    names=section(index);strings=b[names[4]:names[4]+names[5]]
    for i in range(count):
        row=section(i);name=strings[row[0]:].split(b'\0',1)[0]
        if name==b'.text':
            raw=b[row[4]:row[4]+row[5]]
            return list(struct.unpack('<'+'I'*(len(raw)//4),raw))
    raise RuntimeError('assembler produced no .text')

def programs():
    rows=[]
    for q in (0,1):
        for lane in (1,2,4,8):
            if not q and lane==8:continue
            shape=f'{(16 if q else 8)//lane}'+{1:'b',2:'h',4:'s',8:'d'}[lane]
            for op in ('add','sub'):
                for rd,rn,rm in [(0,1,2),(1,1,2),(2,1,2),(31,31,31)]:
                    rows.append((f'{op}-{shape}-{rd}-{rn}-{rm}',f'{op} v{rd}.{shape},v{rn}.{shape},v{rm}.{shape}'))
        for op in ('and','orr','eor'):
            shape='16b' if q else '8b'
            for rd,rn,rm in [(0,1,2),(1,1,2),(2,1,2),(31,31,31)]:
                rows.append((f'{op}-{shape}-{rd}-{rn}-{rm}',f'{op} v{rd}.{shape},v{rn}.{shape},v{rm}.{shape}'))
    for reg in (0,31):
        for kind in ('d','q'):
            rows.append((f'vector-memory-{kind}{reg}',f'ldr {kind}{reg},[x20,#16]\nstr {kind}{reg},[x20,#64]'))
    for size in (1,2,4,8):
        suffix={1:'b',2:'h',4:'',8:''}[size];reg='x' if size==8 else 'w'
        for rt in (0,31):
            rows.append((f'ordered-{size}-{rt}',f'stlr{suffix} {reg}{rt},[x20]\nldar{suffix} {reg}{rt},[x20]'))
    for width in ('w','x'):
        for order in ('','a','l','al'):
            for op in ('ldadd','swp','cas'):
                for rs,rt in [(1,0),(0,0),(31,0),(1,31),(31,31),(20,0),(1,20)]:
                    rows.append((f'{op}{order}-{width}-{rs}-{rt}',f'{op}{order} {width}{rs},{width}{rt},[x20]'))
    rows += [('barriers','dmb ish\ndmb ishld\ndmb ishst'),
       ('mixed-vector','ldr q0,[x20]\nldr q1,[x20,#16]\nadd v0.4s,v0.4s,v1.4s\neor v31.16b,v0.16b,v1.16b\nstr q31,[x20,#32]'),
       ('forwarding-atomic','ldr x15,[x20]\nldaddal x1,x0,[x20]\nldr x15,[x20]'),
       ('flags-atomic','adds x3,x1,x2\ncasal x1,x0,[x20]\ncsel x4,x1,x2,vs'),
       ('flags-vector','subs x3,x1,x2\nadd v0.4s,v1.4s,v2.4s\ncsel x4,x1,x2,hi')]
    return rows

def records(words):
    rows=[]
    for n in range(16):
        r=bytearray(oracle.state(random.Random(0x53494d44+n),n))
        # Initial RAM alternates exact CAS matches, mismatches, zero and wrap.
        expected=struct.unpack_from('<Q',r,8)[0]
        struct.pack_into('<Q',r,800,[expected,expected^1,0,oracle.MASK][n%4])
        if n<4:
            r[288:800]=bytes([0,255,128,127][n] for _ in range(512))
        rows.append(bytes(r))
    return rows

def build_native(words,label,root,clang,linker,**options):
    path=root/(label+'.S');library=root/(label+'.so')
    path.write_text(state_codegen.emit(words,**options))
    oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC',str(path),'-o',str(library)])
    return bind(library)

def paged_image(words):
    code=struct.pack('<'+'I'*len(words),*words);base=0x4ff000;top=0x514000
    return elf_image.Image(base,base,top-base,[elf_image.Segment(base,code,4096,5),elf_image.Segment(0x500000,bytes(3*4096),3*4096,3)],top,base,base+len(code),65536)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build-dir',type=Path,default=ROOT/'build/simd-atomic')
    parser.add_argument('--output',type=Path,default=ROOT/'results/simd-atomic.json')
    args=parser.parse_args()
    root=args.build_dir.resolve();root.mkdir(parents=True,exist_ok=True)
    clang=baseline.tool('clang');linker=baseline.tool('ld.lld');qemu=baseline.tool('qemu-aarch64')
    runner=ROOT/'target/debug/x8ta-oracle-runner';image_runner=ROOT/'target/debug/image'
    layout=root/'layout.ld';layout.write_text(oracle.LINKER)
    source_paths=[Path(__file__),ROOT/'tools/a64_extensions.py',ROOT/'tools/state_codegen.py',ROOT/'tools/elf_runtime.py',ROOT/'crates/core/src/lib.rs',ROOT/'crates/oracle-runner/src/main.rs',ROOT/'crates/oracle-runner/src/bin/image.rs',ROOT/'bench/codegen/simd_atomic_stress.c']
    source_identity={str(p.relative_to(ROOT)):baseline.digest(p) for p in source_paths}
    modes={'checked':dict(cache=False,lazy=False,batch_budget=False,fast_addr=False),
           'research':dict(native_flags=True,select_ops=True,extra_gpr=True,fuse_reg_flags=True,forward_loads=True,dispatch='table'),
           'conservative-fences':dict(barrier_elision=False)}
    cases=[];budget_count=0
    for label,source in programs():
        words=text_words(source,root,clang)
        arm_source=root/'arm.S';arm=root/'arm.elf';raw=root/'code.bin'
        raw.write_bytes(struct.pack('<'+'I'*len(words),*words));arm_source.write_text(oracle.assembly(words))
        oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(arm_source),'-o',str(root/'arm.o')])
        oracle.invoke([linker,'-static','-T',str(layout),str(root/'arm.o'),'-o',str(arm)])
        rows=records(words);inputs=b''.join(rows)
        expected=oracle.invoke([qemu,'-cpu','max',str(arm)],inputs)
        oracle.validate_outputs(expected,oracle.invoke([str(runner),str(raw)],inputs),16)
        for mode,options in modes.items():
            module,fn=build_native(words,label+'-'+mode,root,clang,linker,**options)
            actual=b''.join(invoke_state(fn,row,64) for row in rows)
            wanted=b''.join(struct.pack('<I',0)+expected[n*1056:(n+1)*1056] for n in range(16))
            if actual!=wanted:
                failure=root/'failure';failure.mkdir(exist_ok=True)
                for name,data in [('input.bin',inputs),('expected.bin',wanted),('actual.bin',actual),('code.bin',raw.read_bytes())]:(failure/name).write_bytes(data)
                raise RuntimeError(f'{label}/{mode}: mismatch at {oracle.first_difference(wanted,actual)}; artifacts in {failure}')
            # Every prefix is a separate reference execution, not a slice of a
            # final snapshot; includes zero budget and terminal entry.
            for budget in sorted({0,1,len(words)-1,len(words)}):
                wanted=oracle.invoke([str(runner),str(raw),'--budget',str(budget)],inputs)
                actual=b''.join(invoke_state(fn,row,budget) for row in rows)
                if actual!=wanted:raise RuntimeError(f'{label}/{mode}/budget-{budget}: mismatch')
                budget_count+=len(rows)
        cases.append(dict(name=label,assembly=source,words=[f'{w:08x}' for w in words],states=16,output_sha256=hashlib.sha256(expected).hexdigest()))
        if len(cases)%40==0:print(f'{len(cases)} instruction programs qualified',flush=True)
    # Boundaries, natural atomic alignment and separate read/write permissions.
    fault_cases=[]
    for source in ['ldr q0,[x20]','str q31,[x20]','ldr d0,[x20]','str d31,[x20]',
                   'ldar x0,[x20]','stlr x0,[x20]','ldaddal x1,x0,[x20]','swpal x1,x0,[x20]','casal x1,x0,[x20]']:
        words=text_words(source+'\nret',root,clang)
        for linked in (False,True):
            for specialized in (False,True):
                runtime=Runtime(paged_image(words),root/'cache',clang,linker,native_links=linked,rw_specialization=specialized,block_words=2)
                for address in (0x4fefff,0x500000,0x500001,0x500ff8,0x500ffc,0x501000,0x500fff,0xffffffffffffffff):
                    for flags in (0,elf_image.R,elf_image.W,elf_image.R|elf_image.W):
                        for budget in (0,1,2):
                            runtime.reset();runtime.protect(0x501000,4096,flags);runtime.put(160,address)
                            runtime.put(0,0x11223344);runtime.put(8,0);runtime.put(264,0xf0000000)
                            expected=elf_checks.reference(runtime,budget,image_runner)
                            result=runtime.run(budget)
                            actual=elf_checks.snapshot(runtime,result)
                            if actual!=expected:raise RuntimeError(f'{source}/{linked}/{specialized}/{address:x}/{flags}/{budget}: paged mismatch at {oracle.first_difference(expected,actual)}')
                            fault_cases.append(dict(instruction=source,linked=linked,rw_specialization=specialized,address=hex(address),permissions=flags,budget=budget,status=result['status']))
                print(f'{source}: paged mode linked={linked} specialized={specialized} qualified',flush=True)
                # A successful write into executable RAM must retire its native
                # translations before continuation (even for failed CAS).
                if source.startswith(('str','stlr','ldadd','swp','cas')):
                    runtime.reset();runtime.protect(0x4ff000,4096,7);runtime.put(160,0x4ff000);runtime.put(8,1)
                    expected=elf_checks.reference(runtime,1,image_runner);result=runtime.run(1)
                    if elf_checks.snapshot(runtime,result)!=expected:raise RuntimeError(source+': code-write snapshot mismatch')
                    if not runtime.invalidations:raise RuntimeError(source+': code-write did not retire entries')
    stress=root/'atomic-stress'
    oracle.invoke([clang,'--ld-path='+linker,'-O2','-Wall','-Wextra','-Werror','-pthread',str(ROOT/'bench/codegen/simd_atomic_stress.c'),'-ldl','-o',str(stress)])
    stress_cases=[]
    for mode,assembly in [('rcsc','stlr x0,[x20]\nldar x1,[x21]'),('rmw','ldaddal x1,x0,[x20]')]:
        words=text_words(assembly,root,clang)
        module,fn=build_native(words,'stress-'+mode,root,clang,linker,memory_size=8192)
        library=root/('stress-'+mode+'.so')
        result=json.loads(oracle.invoke([str(stress),mode,str(library),'100000']))
        stress_cases.append(dict(**result,library_sha256=baseline.digest(library)))
    if source_identity!={str(p.relative_to(ROOT)):baseline.digest(p) for p in source_paths}:raise RuntimeError('sources changed during qualification')
    report=dict(schema=1,date='2026-12-14',scope='Integer NEON, aligned LDAR/STLR and 32/64-bit LSE on ordinary RAM; serialized oracle, no multicore or MMIO qualification',
        native_shared_ram_smoke=stress_cases,stress_driver_sha256=baseline.digest(stress),modes=modes,programs=len(cases),qemu_reference_comparisons=16*len(cases),native_qemu_comparisons=16*len(cases)*len(modes),
        budget_comparisons=budget_count,paged_comparisons=len(fault_cases),skipped=0,mismatches=0,cases=cases,paged_cases=fault_cases,
        tools={n:dict(sha256=baseline.digest(v),version=oracle.invoke([v,'--version']).decode().splitlines()[0]) for n,v in [('clang',clang),('linker',linker),('qemu',qemu)]},
        runners={str(p.relative_to(ROOT)):baseline.digest(p) for p in [runner,image_runner]},
        sources=source_identity)
    output=args.output;output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:v for k,v in report.items() if k in ['programs','qemu_reference_comparisons','native_qemu_comparisons','budget_comparisons','paged_comparisons','skipped','mismatches']},indent=2))
if __name__=='__main__':main()
