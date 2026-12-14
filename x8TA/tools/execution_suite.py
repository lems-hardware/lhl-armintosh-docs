#!/usr/bin/env python3
"""Reproducible full-state control-flow qualification, cache costs and timings.

AOT only: four dispatch/link configurations of a bounded 64-word program image.
No JIT, ELF loader, syscall ABI emulation, FP/NEON/atomic execution or guest MMU.
"""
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
import instruction_oracle as oracle
import state_codegen
import tune_codegen
import execution_workloads as workloads

ROOT=baseline.ROOT
MODES={
 'linked-linear':dict(link=True,dispatch='linear'),
 'linked-table':dict(link=True,dispatch='table'),
 'dispatch-linear':dict(link=False,dispatch='linear'),
 'dispatch-table':dict(link=False,dispatch='table'),
}

def assemble(label,text,root,clang,linker):
    source=root/(label+'.guest.S');obj=root/(label+'.guest.o');elf=root/(label+'.guest.elf')
    source.write_text('.text\n.global guest\nguest:\n'+text+'\n.section .note.GNU-stack,"",%progbits\n')
    oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(source),'-o',str(obj)])
    oracle.invoke([linker,'-static','-Ttext='+hex(oracle.CODE),'-e','guest',str(obj),'-o',str(elf)])
    # Read .text through ELF section metadata, not architecture-specific objcopy.
    data=elf.read_bytes();shoff=struct.unpack_from('<Q',data,40)[0]
    shsize,shnum,shstr=struct.unpack_from('<HHH',data,58)
    headers=[struct.unpack_from('<IIQQQQIIQQ',data,shoff+i*shsize) for i in range(shnum)]
    names=headers[shstr];strings=data[names[4]:names[4]+names[5]]
    section=next(h for h in headers if strings[h[0]:].split(b'\0',1)[0]==b'.text')
    raw=data[section[4]:section[4]+section[5]]
    words=list(struct.unpack('<'+'I'*(len(raw)//4),raw))
    if label=='indirect-call':
        symbols={line.split()[-1]:int(line.split()[0],16) for line in oracle.invoke(['nm',str(elf)]).decode().splitlines() if len(line.split())==3}
        places=[i for i,w in enumerate(words) if w==0xd2800005]
        assert len(places)==2
        for i,name in zip(places,['function_a','function_b']):
            address=symbols[name]
            words[i]=0xd2800005|((address&65535)<<5)
            words[i+1]=0xf2a00005|(((address>>16)&65535)<<5)
    (root/(label+'.words.bin')).write_bytes(struct.pack('<'+'I'*len(words),*words))
    return words


def cached_compile(words,mode,clang,linker,root,tool_hashes):
    begin=time.perf_counter_ns();asm=state_codegen.emit(words,**MODES[mode]);emit_ns=time.perf_counter_ns()-begin
    identity=dict(assembly_sha256=hashlib.sha256(asm.encode()).hexdigest(),tools=tool_hashes,
                  driver_sha256=baseline.digest(ROOT/'bench/codegen/suite_driver.c'),flags=['-shared','-fPIC','-O2'])
    key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    cache=root/'cache'/key;cache.mkdir(parents=True,exist_ok=True)
    library=cache/'code.so';binary=cache/'code.elf';manifest=cache/'manifest.json'
    start=time.perf_counter_ns();hit=manifest.exists()
    build_ns=None
    if hit:
        saved=json.loads(manifest.read_text())
        if saved['identity']!=identity:raise RuntimeError('cache identity mismatch')
        for name in ('code.so','code.elf'):
            if baseline.digest(cache/name)!=saved['hashes'][name]:raise RuntimeError('cache artifact changed: '+str(cache/name))
    else:
        (cache/'code.S').write_text(asm)
        start_build=time.perf_counter_ns()
        for target,flags in [(library,['-shared','-fPIC']),(binary,[])]:
            oracle.invoke([clang,'--ld-path='+linker,'-O2','-Wall','-Wextra','-Werror',*flags,
                           str(ROOT/'bench/codegen/suite_driver.c'),str(cache/'code.S'),'-o',str(target)])
        build_ns=time.perf_counter_ns()-start_build
        manifest.write_text(json.dumps(dict(identity=identity,hashes={n:baseline.digest(cache/n) for n in ('code.so','code.elf')}),indent=2)+'\n')
    lookup_ns=time.perf_counter_ns()-start
    begin=time.perf_counter_ns();module,fn=tune_codegen.bind(library);load_ns=time.perf_counter_ns()-begin
    sizes={line.split()[-1]:int(line.split()[1],16) for line in oracle.invoke(['nm','-S',str(library)]).decode().splitlines() if line.split()[-1] in ('execute','execute_precise')}
    return module,fn,binary,dict(key=key,cache_hit=hit,emission_ns=emit_ns,cache_lookup_or_build_ns=lookup_ns,
                              build_two_adapters_ns=build_ns,dlopen_bind_ns=load_ns,code_bytes=sizes,
                              artifacts={n:baseline.digest(cache/n) for n in ('code.so','code.elf')})


def arm_binary(label,words,root,clang,linker,timed=False):
    text=oracle.assembly(words)
    if timed:
        clock=lambda name:f'mov x0,#1\n  adr x1,{name}\n  mov x8,#113\n  svc #0\n  cbnz x0,bad\n  '
        text=text.replace('  adr x30, input\n', '  '+clock('timer_begin')+'adr x30, input\n',1)
        save_vec='\n'.join(f'stp q{i}, q{i+1}, [sp, #{288+i*16}]' for i in range(0,32,2))
        text=text.replace(save_vec,save_vec+'\n  '+clock('timer_end'))
        text=text.replace('  bl write_all\n  b _start','  bl write_all\n  adr x19,timer_begin\n  mov x20,#32\n  bl write_all\n  b _start',1)
        text=text.replace(f'input: .skip {oracle.RECORD_BYTES}',f'input: .skip {oracle.RECORD_BYTES}\ntimer_begin: .skip 16\ntimer_end: .skip 16')
    source=root/(label+'-qemu.S');obj=root/(label+'-qemu.o');binary=root/(label+'-qemu.elf')
    source.write_text(text);(root/'layout.ld').write_text(oracle.LINKER)
    oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(source),'-o',str(obj)])
    oracle.invoke([linker,'-static','-T',str(root/'layout.ld'),str(obj),'-o',str(binary)])
    return binary


def random_programs(seed,count):
    rng=random.Random(seed)
    registers=[n for n in range(31) if n!=20]
    for n in range(count):
        words=[]
        for _ in range(24):
            choice=rng.randrange(5);rd=rng.choice(registers);rn=rng.choice(registers)
            if choice==0:
                words.append(0xb1000000|rng.randrange(4096)<<10|rn<<5|rd)
            elif choice==1:
                words.append(0xca000000|rng.choice(registers)<<16|rng.randrange(64)<<10|rn<<5|rd)
            elif choice==2:
                size=rng.randrange(4)
                words.append((size<<30)|0x39000000|rng.randrange(2)<<22|rng.randrange(256>>size)<<10|20<<5|rd)
            elif choice==3:
                words.append(0x54000040|rng.randrange(16))
            else:words.append(0xd2800000|rng.randrange(65536)<<5|rd)
        # The final forward branch may target one past the end: append a NOP.
        words.append(0xd503201f)
        yield f'random-flow-{n}',words


def qualification(root,clang,linker,qemu,hashes,seed,count):
    runner=str(ROOT/'target/debug/x8ta-oracle-runner')
    fixtures=tune_codegen.fixtures(seed)+list(random_programs(seed,count))
    # Valid arbitrary branch targets, direct calls, indirect calls, LR aliasing.
    def mov(n,address):return [0xd2800000|((address&65535)<<5)|n,0xf2a00000|(((address>>16)&65535)<<5)|n]
    fixtures += [
        ('br-valid',mov(5,oracle.CODE+16)+[0xd61f00a0,0xd2800020,0xd503201f]),
        ('blr-ret',mov(5,oracle.CODE+20)+[0xd63f00a0,0x14000004,0xd503201f,0x91000400,0xd65f03c0]),
        ('blr-lr-alias',mov(30,oracle.CODE+20)+[0xd63f03c0,0x14000004,0xd503201f,0x91000400,0xd65f03c0]),
        ('direct-call',[0x94000003,0x14000004,0xd503201f,0x91000400,0xd65f03c0]),
    ]
    records=[oracle.state(random.Random(seed+n),n) for n in range(16)]
    result=dict(programs=0,qemu_records_per_mode=0,entry_budget_records_per_mode=0,modes=list(MODES),cases=[])
    for label,words in fixtures:
        rows=[]
        for n,record in enumerate(records):
            data=bytearray(record)
            if label.startswith('alias-'):struct.pack_into('<Q',data,24,oracle.DATA)
            if label.startswith('pending-'):struct.pack_into('<Q',data,8,[0,1,oracle.MASK,1<<63,(1<<63)-1,0xffffffff,1<<31,0x7fffffff][n%8])
            rows.append(bytes(data))
        raw=root/'qualified.bin';raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        arm=arm_binary('qualified',words,root,clang,linker)
        expected=oracle.invoke([qemu,'-cpu','max',str(arm)],b''.join(rows))
        oracle.validate_outputs(expected,oracle.invoke([runner,str(raw)],b''.join(rows)),16)
        entries=[]
        for entry in range(len(words)+1):
            for record in rows[:4]:
                data=bytearray(record);struct.pack_into('<Q',data,256,oracle.CODE+4*entry);entries.append(bytes(data))
        # Include misaligned / outside PCs as well as arbitrary valid entries.
        for pc in (oracle.CODE-4,oracle.CODE+2,oracle.CODE+4*len(words)+4,oracle.MASK):
            data=bytearray(rows[0]);struct.pack_into('<Q',data,256,pc);entries.append(bytes(data))
        wanted={b:oracle.invoke([runner,str(raw),'--budget',str(b)],b''.join(entries)) for b in (0,1,2,7,64)}
        for mode in MODES:
            module,fn,_,_=cached_compile(words,mode,clang,linker,root,hashes)
            actual=b''.join(tune_codegen.invoke_state(fn,d,4096)[4:] for d in rows)
            # Check statuses separately; stripping them must not conceal a fault.
            for d in rows:
                if struct.unpack_from('<I',tune_codegen.invoke_state(fn,d,4096))[0]:raise RuntimeError(label+' failed exit '+mode)
            oracle.validate_outputs(expected,actual,16)
            for budget,expected_exit in wanted.items():
                actual_exit=b''.join(tune_codegen.invoke_state(fn,d,budget) for d in entries)
                if expected_exit!=actual_exit:
                    (root/'failure.json').write_text(json.dumps(dict(label=label,mode=mode,budget=budget,words=words)))
                    (root/'failure-expected.bin').write_bytes(expected_exit);(root/'failure-actual.bin').write_bytes(actual_exit)
                    raise RuntimeError(f'{label}/{mode}: budget {budget}, byte {oracle.first_difference(expected_exit,actual_exit)}')
        result['programs']+=1;result['qemu_records_per_mode']+=16;result['entry_budget_records_per_mode']+=len(entries)*len(wanted)
        result['cases'].append(dict(name=label,words=[f'{w:08x}' for w in words],qemu_output_sha256=hashlib.sha256(expected).hexdigest()))
        if result['programs']%25==0:print('qualified',result['programs'],'programs',flush=True)
    # Invalid indirect targets must commit the branch/LR and preserve precise PC.
    result['indirect_fault_records_per_mode']=0
    for op in (0xd61f00a0,0xd63f00a0,0xd65f00a0):
        words=[0xb1000400,op];raw=root/'fault.bin';raw.write_bytes(struct.pack('<II',*words))
        rows=[]
        for target in (0,oracle.CODE-4,oracle.CODE+2,oracle.CODE+12,oracle.MASK):
            data=bytearray(records[0]);struct.pack_into('<Q',data,40,target);rows.append(bytes(data))
        for mode in MODES:
            module,fn,_,_=cached_compile(words,mode,clang,linker,root,hashes)
            for budget in (0,1,2,3):
                want=oracle.invoke([runner,str(raw),'--budget',str(budget)],b''.join(rows))
                got=b''.join(tune_codegen.invoke_state(fn,d,budget) for d in rows)
                if want!=got:raise RuntimeError('invalid indirect target state mismatch '+mode)
        result['indirect_fault_records_per_mode']+=len(rows)*4
    result['memory_fault_records_per_mode']=0
    checks=[
        ('bad-load',[0xf9400020],{8:0}),
        ('bad-store',[0xf9000020],{8:0}),
        ('discard-load',[0xf940003f],{8:0}),
        ('cross-load',[0xf9400020],{8:oracle.DATA+252}),
        ('cross-store',[0xf9000020],{8:oracle.DATA+252}),
        ('wrap-load',[0xf9400420],{8:oracle.MASK-3}),
        ('prefix-add-fault',[0xb1000420,0xf9400062],{8:(1<<63)-1,24:0}),
        ('prefix-sub-fault',[0xf1000420,0xf9400062],{8:0,24:0}),
        ('store-flag-fault',[0xf9000280,0xb1000420,0xf9400062],{8:(1<<63)-1,24:0}),
        ('changed-base-fault',[0xf9400283,0xf9400060],{800:0}),
        ('sp-access',[0xf94003e0],{248:oracle.DATA}),
        ('sp-update',[0x910023ff,0xf94003e0],{248:oracle.DATA-8}),
        ('wsp-update',[0x110023ff,0xf94003e0],{248:(1<<32)+oracle.DATA-8}),
    ]
    for label,words,overrides in checks:
        raw=root/'fault.bin';raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        rows=[]
        for record in records:
            data=bytearray(record)
            for offset,value in overrides.items():struct.pack_into('<Q',data,offset,value)
            rows.append(bytes(data))
        expected={budget:oracle.invoke([runner,str(raw),'--budget',str(budget)],b''.join(rows)) for budget in (0,1,2,3,7)}
        for mode in MODES:
            module,fn,_,_=cached_compile(words,mode,clang,linker,root,hashes)
            for budget,want in expected.items():
                got=b''.join(tune_codegen.invoke_state(fn,d,budget) for d in rows)
                if got!=want:raise RuntimeError(label+'/'+mode+': precise memory fault state mismatch')
        result['memory_fault_records_per_mode']+=len(rows)*len(expected)
    return result


def run_qemu(binary,data,qemu,warm=True):
    begin=time.perf_counter_ns();out=oracle.invoke([qemu,'-cpu','max',str(binary)],data*(2 if warm else 1));wall=time.perf_counter_ns()-begin
    if len(out)!=1088*(2 if warm else 1):raise RuntimeError('bad timed QEMU record length')
    if warm:
        if out[:1056]!=out[1088:2144]:raise RuntimeError('warmup changed QEMU output')
        out=out[1088:]
    a,b,c,d=struct.unpack_from('<4Q',out,1056);elapsed=(c-a)*1000000000+d-b
    if elapsed<=0:raise RuntimeError('invalid QEMU timing')
    return out[:1056],elapsed,wall


def benchmark(root,clang,linker,qemu,hashes,iterations,repeats):
    source=root/'native.c';source.write_text(workloads.NATIVE);lib=root/'native.so'
    oracle.invoke([clang,'-shared','-fPIC','-O2','-fno-vectorize','-fno-slp-vectorize','-fno-unroll-loops','-Wall','-Wextra','-Werror',str(source),'-o',str(lib)])
    native=ctypes.CDLL(str(lib));native.run_native.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.c_int]
    result={}
    for kind,(label,text) in enumerate(workloads.PROGRAMS.items()):
        words=assemble(label,text,root,clang,linker)
        arm=arm_binary(label,words,root,clang,linker,timed=True)
        data=bytearray(oracle.state(random.Random(42),0));struct.pack_into('<Q',data,8,iterations)
        if label=='freestanding-checksum':
            wanted=0
            for i in range(32):wanted^=struct.unpack_from('<Q',data,800+8*i)[0]
        expected,qtime,qwall=run_qemu(arm,bytes(data),qemu,warm=False)
        qemu_cold=dict(execution_ns=qtime,process_wall_ns=qwall)
        if label=='freestanding-checksum' and struct.unpack_from('<Q',expected)[0]!=wanted:raise RuntimeError('independent checksum mismatch')
        modules={};functions={};builds={};cold={}
        budget=4096 if label=='freestanding-checksum' else iterations*len(words)*2
        for mode in MODES:
            module,fn,binary,build=cached_compile(words,mode,clang,linker,root,hashes)
            modules[mode]=module;functions[mode]=fn;builds[mode]=build
            # Fresh executable measures startup separately from internal execution.
            start=time.perf_counter_ns();out=oracle.invoke([str(binary),str(budget)],bytes(data));wall=time.perf_counter_ns()-start
            if len(out)!=1068 or struct.unpack_from('<I',out)[0] or out[4:1060]!=expected:raise RuntimeError('cold full-state mismatch '+label+'/'+mode)
            cold[mode]=dict(process_wall_ns=wall,execution_ns=struct.unpack_from('<Q',out,1060)[0])
            # Reopen the exact persistent entry: validate both binary hashes.
            _,_,_,hit=cached_compile(words,mode,clang,linker,root,hashes)
            if not hit['cache_hit']:raise RuntimeError('persistent cache did not hit')
            builds[mode]['verified_hit_lookup_ns']=hit['cache_lookup_or_build_ns']
        samples={n:[] for n in [*MODES,'qemu']+(['native-c'] if kind<4 else [])}
        walls=[];buf=ctypes.create_string_buffer(bytes(data),len(data));names=list(samples)
        for repeat in range(repeats+1):
            order=names[repeat%len(names):]+names[:repeat%len(names)]
            for name in order:
                if name=='qemu':
                    got,elapsed,wall=run_qemu(arm,bytes(data),qemu);walls.append(wall)
                    if got!=expected:raise RuntimeError('QEMU nondeterministic state')
                else:
                    ctypes.memmove(buf,bytes(data),len(data));start=time.perf_counter_ns()
                    status=0
                    if name=='native-c':native.run_native(buf,iterations,kind)
                    else:status=functions[name](buf,budget)
                    elapsed=time.perf_counter_ns()-start
                    if status:raise RuntimeError('native generated fault '+label+'/'+name)
                    if name=='native-c':
                        if buf.raw[:8]!=expected[:8] or buf.raw[800:]!=expected[800:]:raise RuntimeError('independent C workload mismatch '+label)
                    elif buf.raw!=expected:raise RuntimeError('warm full-state mismatch '+label+'/'+name)
                if repeat:samples[name].append(elapsed)
        medians={n:statistics.median(v) for n,v in samples.items()}
        result[label]=dict(words=[f'{w:08x}' for w in words],instructions=len(words),iterations=32 if kind==4 else iterations,
             samples_ns=samples,medians_ns=medians,mad_ns={n:statistics.median(abs(v-medians[n]) for v in vs) for n,vs in samples.items()},
             qemu_wall_two_executions_ns=walls,qemu_cold=qemu_cold,cold=cold,compilation=builds,qemu_sha256=baseline.digest(arm),native_c_sha256=baseline.digest(lib),
             output_sha256=hashlib.sha256(expected).hexdigest(),qemu_over_linked_table=None if kind==4 else medians['qemu']/medians['linked-table'])
        print(label, 'QEMU / linked-table',round(result[label]['qemu_over_linked_table'],3) if kind<4 else 'correctness only; too short for throughput',flush=True)
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--clang');p.add_argument('--qemu');p.add_argument('--linker')
    p.add_argument('--iterations',type=int,default=2000000);p.add_argument('--repeats',type=int,default=7)
    p.add_argument('--random-programs',type=int,default=64);p.add_argument('--seed',type=int,default=78385441)
    p.add_argument('--cpu',type=int);p.add_argument('--output',type=Path,default=ROOT/'results/execution-suite.json')
    args=p.parse_args()
    if args.iterations<1 or args.repeats<3 or args.random_programs<1:p.error('positive work and at least three repeats required')
    cpu=args.cpu if args.cpu is not None else min(os.sched_getaffinity(0));os.sched_setaffinity(0,{cpu})
    clang=baseline.tool('clang',args.clang);linker=baseline.tool('ld.lld',args.linker);qemu=baseline.tool('qemu-aarch64',args.qemu)
    hashes={name:baseline.digest(path) for name,path in [('clang',clang),('linker',linker)]}
    root=ROOT/'build/execution-suite';root.mkdir(parents=True,exist_ok=True)
    report=dict(schema=1,seed=args.seed,random_programs=args.random_programs,modes=MODES,
      timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),host=baseline.metadata(),iterations=args.iterations,repeats=args.repeats,
      scope='Bounded AOT integer/control/256-byte RAM execution; QEMU full records, native C output/RAM equivalence only; internal QEMU syscall clock vs host perf_counter around ctypes; QEMU warms the full workload once in the same process before each timed run, wall time includes both executions; cold process separately measured; no full-system or general executable support',
      tools={n:dict(sha256=baseline.digest(path),version=oracle.invoke([path,'--version']).decode().splitlines()[0]) for n,path in [('clang',clang),('linker',linker),('qemu',qemu)]})
    report['qualification']=qualification(root,clang,linker,qemu,hashes,args.seed,args.random_programs)
    report['benchmarks']=benchmark(root,clang,linker,qemu,hashes,args.iterations,args.repeats)
    sources=['tools/execution_suite.py','tools/execution_workloads.py','tools/state_codegen.py','tools/instruction_oracle.py','tools/tune_codegen.py','tools/baseline.py','crates/core/src/lib.rs','crates/oracle-runner/src/main.rs','bench/codegen/suite_driver.c']
    report.update(sources={n:baseline.digest(ROOT/n) for n in sources},runner_sha256=baseline.digest(ROOT/'target/debug/x8ta-oracle-runner'),skipped=0,mismatches=0)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print('Wrote',args.output,flush=True)

if __name__=='__main__':main()
