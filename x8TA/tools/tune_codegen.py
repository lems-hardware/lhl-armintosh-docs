#!/usr/bin/env python3
"""Local optimization experiments; retain evidence under ignored results/build."""
import argparse
import ctypes
import functools
import hashlib
import importlib.util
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

ROOT = baseline.ROOT
MODES = {
    'published-eager': None,
    'exit-pc': dict(exit_pc=True),
    'lazy': dict(exit_pc=True, lazy=True),
    'retained': dict(exit_pc=True, lazy=True, cache=True),
    'in-place': dict(exit_pc=True, lazy=True, cache=True, direct_alu=True),
    'batched': dict(exit_pc=True, lazy=True, cache=True, direct_alu=True, batch_budget=True),
    'addressed': dict(exit_pc=True, lazy=True, cache=True, direct_alu=True, batch_budget=True, fast_addr=True),
    'fused': dict(exit_pc=True, lazy=True, cache=True, direct_alu=True, batch_budget=True, fast_addr=True, fuse_flags=True),
    'lahf': dict(exit_pc=True, lazy=True, cache=True, direct_alu=True, batch_budget=True, fast_addr=True, fuse_flags=True, lahf=True),
}

BASE_OPTIONS = dict(cache=False, lazy=False, exit_pc=False, direct_alu=False,
                    batch_budget=False, fast_addr=False, fuse_flags=False, lahf=False)
MODES = {name: None if options is None else {**BASE_OPTIONS, **options}
         for name,options in MODES.items()}


def bind(library):
    module = ctypes.CDLL(str(library))
    fn = module.execute
    fn.argtypes = [ctypes.c_void_p, ctypes.c_uint64]
    fn.restype = ctypes.c_int
    return module, fn


def invoke_state(fn, record, budget):
    buf = ctypes.create_string_buffer(record, len(record))
    status = fn(buf, budget)
    return struct.pack('<I', status) + buf.raw


def compile_mode(words, label, mode, emit, clang, linker, root):
    source = root / f'{label}-{mode}.S'
    library = root / f'{label}-{mode}.so'
    source.write_text(emit(words))
    oracle.invoke([clang, '--ld-path='+linker, '-shared', '-fPIC', '-O2',
                   '-Wall', '-Wextra', '-Werror', str(ROOT/'bench/codegen/state_driver.c'),
                   str(source), '-o', str(library)])
    return library


def fixtures(seed):
    result = oracle.programs(seed)
    # Exercise pending ADD/SUB flags, not just branches using initial NZCV.
    for sf in (0, 1):
        for sub in (0, 1):
            for cond in range(16):
                setter = sf << 31 | sub << 30 | 0x31000000 | 1 << 10 | 1 << 5
                result.append((f'pending-{sf}-{sub}-{cond}',
                    [setter, 0x54000000 | 2 << 5 | cond, 0xd297dde2, 0xd503201f]))
    result += [
        ('alias-store-base',[0xf9000063,0xf9400062]),
        ('alias-load-base',[0xf9400063]),
        ('alias-changing-base',[0xd2a00a03,0xf9400062,0x91002063,0xf9000060]),
    ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu'); parser.add_argument('--clang'); parser.add_argument('--linker')
    parser.add_argument('--iterations', type=int, default=20000000)
    parser.add_argument('--repeats', type=int, default=7)
    parser.add_argument('--modes', nargs='+', choices=list(MODES), help='Restrict configurations; default tests all ablations')
    parser.add_argument('--quick', action='store_true', help='Only loop fixtures; exploratory, not qualification')
    args = parser.parse_args()
    if args.iterations <= 0 or args.repeats < 3: parser.error('positive work and at least three repeats required')
    clang = baseline.tool('clang', args.clang)
    linker = baseline.tool('ld.lld', args.linker)
    qemu = baseline.tool('qemu-aarch64', args.qemu)
    root = ROOT/'build/tuning'; root.mkdir(parents=True, exist_ok=True)
    old_source = subprocess.check_output(['git', 'show', 'f7fb34a:x8TA/tools/state_codegen.py'], cwd=ROOT.parent)
    pinned = root/'published_eager.py'; pinned.write_bytes(old_source)
    spec = importlib.util.spec_from_file_location('published_eager', pinned)
    old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
    emitters = {name: old.emit if options is None else functools.partial(state_codegen.emit, **options)
                for name, options in MODES.items() if args.modes is None or name in args.modes}
    runner = str(ROOT/'target/debug/x8ta-oracle-runner')
    report = dict(schema=1, quick=args.quick, seed=78385441, skipped=0, mismatches=0, comparisons={}, exits={}, benchmarks={})
    selected = [('integer-branch', codegen_bench.words(False)), ('memory-cell', codegen_bench.words(True))] if args.quick else fixtures(report['seed'])
    inputs = [oracle.state(random.Random(1000+n), n) for n in range(16)]
    edges = [0, 1, oracle.MASK, 1<<63, (1<<63)-1, 0xffffffff, 1<<31, 0x7fffffff]
    for label, words in selected:
        records = []
        for n, data in enumerate(inputs):
            data = bytearray(data)
            if label.startswith('pending-'): struct.pack_into('<Q', data, 8, edges[n%len(edges)])
            if label.startswith('alias-'): struct.pack_into('<Q',data,24,oracle.DATA)
            records.append(bytes(data))
        # The standalone loop fixtures use X3 as RAM, not the original suite's X20.
        if args.quick:
            records = [record[:24]+struct.pack('<Q', oracle.DATA)+record[32:] for record in records]
            records = [record[:8]+struct.pack('<Q', 17)+record[16:] for record in records]
        raw = root/(label+'.bin'); raw.write_bytes(struct.pack('<'+'I'*len(words), *words))
        source = root/(label+'-arm.S'); source.write_text(oracle.assembly(words))
        (root/'layout.ld').write_text(oracle.LINKER)
        oracle.invoke([clang,'--target=aarch64-linux-gnu','-c',str(source),'-o',str(root/'arm.o')])
        arm = root/(label+'-arm.elf')
        oracle.invoke([linker,'-static','-T',str(root/'layout.ld'),str(root/'arm.o'),'-o',str(arm)])
        expected = oracle.invoke([qemu,'-cpu','max',str(arm)],b''.join(records))
        actual = oracle.invoke([runner,str(raw)],b''.join(records))
        oracle.validate_outputs(expected,actual,16)
        # Compare multiple entry PCs and exact budget exits with the Rust core.
        exit_records = []
        for entry in range(len(words)+1):
            for n in range(16):
                data = bytearray(records[n]); struct.pack_into('<Q',data,256,oracle.CODE+4*entry)
                exit_records.append(bytes(data))
        exit_expected = {budget: oracle.invoke([runner,str(raw),'--budget',str(budget)],b''.join(exit_records))
                         for budget in (0,1,2,3,7,4096)}
        for mode, emitter in emitters.items():
            library = compile_mode(words,label,mode,emitter,clang,linker,root)
            module, fn = bind(library)
            got = b''.join(invoke_state(fn,data,4096) for data in records)
            wanted = b''.join(struct.pack('<I',0)+expected[n*1056:(n+1)*1056] for n in range(16))
            if got != wanted: raise RuntimeError(f'{label}/{mode}: full-state mismatch at {oracle.first_difference(wanted,got)}')
            report['comparisons'][mode] = report['comparisons'].get(mode,0)+16
            for budget, wanted in exit_expected.items():
                got = b''.join(invoke_state(fn,data,budget) for data in exit_records)
                if got != wanted: raise RuntimeError(f'{label}/{mode}: entry/budget {budget} mismatch at {oracle.first_difference(wanted,got)}')
                report['exits'][mode] = report['exits'].get(mode,0)+len(exit_records)
        print(f'qualified {label}', flush=True)
    # Fault snapshots exercise deferred flags, retained registers, address
    # specialization and the precise short-budget path together.
    report['faults'] = {}
    checks = [
        ('bad-load',[0xf9400020],{8:0}),
        ('bad-store',[0xf9000020],{8:0}),
        ('discard-load',[0xf940003f],{8:0}),
        ('cross-load',[0xf9400020],{8:oracle.DATA+252}),
        ('cross-store',[0xf9000020],{8:oracle.DATA+252}),
        ('wrap-load',[0xf9400420],{8:(1<<64)-4}),
        ('prefix-add-fault',[0xb1000420,0xf9400062],{8:(1<<63)-1,24:0}),
        ('prefix-sub-fault',[0xf1000420,0xf9400062],{8:0,24:0}),
        ('store-flag-fault',[0xf9000280,0xb1000420,0xf9400062],{8:(1<<63)-1,24:0}),
        ('changed-base-fault',[0xf9400283,0xf9400060],{800:0}),
        ('sp-access',[0xf94003e0],{248:oracle.DATA}),
        ('sp-update',[0x910023ff,0xf94003e0],{248:oracle.DATA-8}),
        ('wsp-update',[0x110023ff,0xf94003e0],{248:(1<<32)+oracle.DATA-8}),
    ]
    for label,words,overrides in checks:
        raw=root/(label+'.bin');raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        records=[]
        for n in range(16):
            record=bytearray(inputs[n])
            for offset,value in overrides.items():struct.pack_into('<Q',record,offset,value)
            records.append(bytes(record))
        expected={budget:oracle.invoke([runner,str(raw),'--budget',str(budget)],b''.join(records)) for budget in (0,1,2,3,7)}
        for mode,emitter in emitters.items():
            library=compile_mode(words,label,mode,emitter,clang,linker,root)
            module,fn=bind(library)
            for budget,wanted in expected.items():
                got=b''.join(invoke_state(fn,data,budget) for data in records)
                if got!=wanted:raise RuntimeError(f'{label}/{mode}: fault state differs, budget={budget}, byte={oracle.first_difference(wanted,got)}')
                report['faults'][mode]=report['faults'].get(mode,0)+len(records)
        print(f'qualified exit {label}',flush=True)
    cpu = min(os.sched_getaffinity(0)); os.sched_setaffinity(0,{cpu})
    for memory in (False,True):
        label = 'memory-cell' if memory else 'integer-branch'; words = codegen_bench.words(memory)
        modules = {}; functions = {}; libraries = {}
        for mode,emitter in emitters.items():
            libraries[mode] = compile_mode(words,label,mode,emitter,clang,linker,root)
            modules[mode], functions[mode] = bind(libraries[mode])
        data = bytearray(inputs[0])
        values = (0x123456789abcdef0,args.iterations,0xa5a55a5a12345678,0x1234)
        for offset,value in [(0,values[0]),(8,values[1]),(16,values[2]),(24,oracle.DATA),(800,values[3])]:struct.pack_into('<Q',data,offset,value)
        # Reuse only binary-identical comparator kernels from the recorded trial.
        recorded = json.loads((ROOT.parent/'logs/evidence/2026-12-13-state-codegen.json').read_text())
        binaries = {name:ROOT/'build/state-codegen'/f'{label}-{name}' for name in ('native','specialized','qemu')}
        for name,path in binaries.items():
            if baseline.digest(path) != recorded['benchmarks'][label]['comparator_sha256'][name]:
                raise RuntimeError('comparator changed; rebuild the recorded baseline before tuning')
        check = codegen_bench.execute(binaries['qemu'],values,qemu)
        samples = {name:[] for name in [*functions,*binaries]}
        names = list(samples); buf = ctypes.create_string_buffer(bytes(data),len(data))
        for repeat in range(args.repeats+1):
            for name in names[repeat%len(names):]+names[:repeat%len(names)]:
                if name in functions:
                    ctypes.memmove(buf,bytes(data),len(data)); begin=time.perf_counter_ns()
                    status=functions[name](buf,args.iterations*len(words));elapsed=time.perf_counter_ns()-begin
                    result=(struct.unpack_from('<Q',buf.raw)[0],struct.unpack_from('<Q',buf.raw,800)[0])
                    tail=tuple(struct.unpack_from('<Q',buf.raw,o)[0] for o in (8,16,264))
                    if status or (result,tail)!=(check[:2],check[3:]):raise RuntimeError(f'{name}: long-run state mismatch')
                else:
                    result=codegen_bench.execute(binaries[name],values,qemu if name=='qemu' else None)
                    elapsed=result[2]
                    if (result[:2],result[3:])!=(check[:2],check[3:]):raise RuntimeError('comparator result mismatch')
                if repeat:samples[name].append(elapsed)
        report['benchmarks'][label] = dict(samples_ns=samples,medians_ns={n:statistics.median(v) for n,v in samples.items()},
            iterations=args.iterations,cpu=cpu,library_sha256={n:baseline.digest(v) for n,v in libraries.items()},
            comparators={n:baseline.digest(v) for n,v in binaries.items()},
            code_sizes={n:{line.split()[-1]:int(line.split()[1],16) for line in subprocess.check_output(['nm','-S',str(path)],text=True).splitlines() if line.split()[-1] in ['execute','execute_precise']} for n,path in libraries.items()})
    report.update(timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),options=MODES,
        sources={str(p.relative_to(ROOT)):baseline.digest(p) for p in [Path(__file__),ROOT/'tools/state_codegen.py',ROOT/'crates/oracle-runner/src/main.rs']},
        original_emitter_sha256=hashlib.sha256(old_source).hexdigest(),
        cpu_model=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')),
        governor=(Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').read_text().strip() if Path(f'/sys/devices/system/cpu/cpu{cpu}/cpufreq/scaling_governor').exists() else 'unknown'),
        runner_sha256=baseline.digest(runner),
        tools={name:dict(version=oracle.invoke([path,'--version']).decode().splitlines()[0],sha256=baseline.digest(path)) for name,path in [('clang',clang),('linker',linker),('qemu',qemu)]})
    output=ROOT/'results/tuning.json';output.parent.mkdir(exist_ok=True);output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report['benchmarks'],indent=2))

if __name__=='__main__':main()
