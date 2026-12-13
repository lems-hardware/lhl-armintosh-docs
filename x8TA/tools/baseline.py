#!/usr/bin/env python3
"""Linux-only harness around OS-independent workloads; Python stdlib only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import shutil
import statistics
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
MASK = (1 << 64) - 1
KINDS = ('integer', 'control', 'memory64k')
FLAGS = ['-O2', '-ffreestanding', '-fno-builtin', '-fno-stack-protector',
         '-fno-vectorize', '-fno-slp-vectorize', '-fno-unroll-loops',
         '-Wall', '-Wextra', '-Werror']


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def environment():
    env = os.environ.copy()
    lib = ROOT / '.tools/root/usr/lib'
    env['LD_LIBRARY_PATH'] = str(lib) + ':' + env.get('LD_LIBRARY_PATH', '')
    return env


def tool(name, override=None):
    candidate = override or shutil.which(name)
    if candidate:
        # Multi-call tools such as LLD select their driver from argv[0].
        # Keep the symlink name (ld.lld), rather than resolving it to lld.
        return str(Path(candidate).absolute())
    local = ROOT / '.tools/root/usr/bin' / name
    if local.exists():
        return str(local)
    raise RuntimeError(f'Missing {name}; install it or supply its path')


def run(cmd, **kwargs):
    return subprocess.run(cmd, env=environment(), check=True, capture_output=True,
                          timeout=120, **kwargs)


def reference(iterations, seed, kind):
    x, total = seed, 0
    memory = [seed ^ j for j in range(8192)] if kind == 2 else None
    for _ in range(iterations):
        x ^= (x << 13) & MASK
        x ^= x >> 7
        x ^= (x << 17) & MASK
        if kind == 0:
            total = (total + x * 0x2545f4914f6cdd1d) & MASK
        elif kind == 1:
            total = ((total + x) & MASK) if x & 1 else total ^ (x >> 1)
        else:
            index = x & 8191
            total = (total + memory[index]) & MASK
            memory[index] = total ^ x
    return total ^ x


def decode(data, iterations):
    if len(data) != 24:
        raise ValueError(f'expected 24 output bytes, received {len(data)}')
    checksum, elapsed, retired = struct.unpack('<QQQ', data)
    if retired != iterations:
        raise ValueError('iteration echo mismatch')
    return checksum, elapsed


def execute(command, iterations, seed, kind):
    start = time.perf_counter_ns()
    p = run(command, input=struct.pack('<QQQ', iterations, seed, kind))
    wall = time.perf_counter_ns() - start
    checksum, elapsed = decode(p.stdout, iterations)
    return dict(checksum=f'{checksum:016x}', elapsed_ns=elapsed, process_wall_ns=wall)


def build(clang, linker):
    out = ROOT / 'build'
    out.mkdir(exist_ok=True)
    commands = []
    for arch, target, march in [('x86_64', 'x86_64-linux-gnu', 'x86-64-v2'),
                                ('aarch64', 'aarch64-linux-gnu', 'armv8-a')]:
        objects = []
        for source in ['kernel.c', 'linux.c', f'start_{arch}.S']:
            obj = out / f'{arch}-{Path(source).stem}.o'
            cmd = [clang, '--target=' + target, '-march=' + march]
            if source.endswith('.c'):
                cmd += FLAGS
            cmd += ['-c', str(ROOT / 'bench' / source), '-o', str(obj)]
            run(cmd)
            commands.append(cmd)
            objects.append(str(obj))
        cmd = [linker, '-static', '-e', '_start', '--build-id=none',
               '-o', str(out / arch), *objects]
        run(cmd)
        commands.append(cmd)
    return commands


def metadata():
    cpu = Path('/proc/cpuinfo').read_text()
    model = next((line.split(':', 1)[1].strip() for line in cpu.splitlines()
                  if line.startswith('model name')), 'unknown')
    flags = next((line.split(':', 1)[1].strip() for line in cpu.splitlines()
                  if line.startswith('flags')), '')
    governors = sorted({p.read_text().strip() for p in
                        Path('/sys/devices/system/cpu').glob('cpu*/cpufreq/scaling_governor')})
    return dict(kernel=platform.release(), architecture=platform.machine(), cpu_model=model,
                cpu_flags=flags, governors=governors,
                affinity=sorted(os.sched_getaffinity(0)), logical_cpus=os.cpu_count())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--clang')
    ap.add_argument('--linker')
    ap.add_argument('--qemu')
    ap.add_argument('--iterations', type=int, default=20_000_000)
    ap.add_argument('--repeats', type=int, default=5)
    ap.add_argument('--cpu', type=int, help='pin both processes to one allowed logical CPU')
    ap.add_argument('--output', type=Path, default=ROOT / 'results/latest.json')
    args = ap.parse_args()
    if platform.machine() != 'x86_64' or sys.platform != 'linux':
        ap.error('this baseline runner requires Linux x86-64')
    if not 1 <= args.iterations <= 1_000_000_000 or not 3 <= args.repeats <= 100:
        ap.error('iterations must be 1..1e9 and repeats 3..100')
    if args.cpu is not None:
        os.sched_setaffinity(0, {args.cpu})
    clang, linker, qemu = tool('clang', args.clang), tool('ld.lld', args.linker), tool('qemu-aarch64', args.qemu)
    commands = build(clang, linker)
    backends = {'native': [str(ROOT / 'build/x86_64')],
                'qemu_tcg_user': [qemu, '-cpu', 'max', str(ROOT / 'build/aarch64')]}
    # This verifies benchmark results, not the correctness of arbitrary ARM instructions.
    checks = 0
    for seed in [0, 1, MASK, 0x123456789abcdef0]:
        for count in [0, 1, 17, 257]:
            for kind in range(3):
                expected = f'{reference(count, seed, kind):016x}'
                for name, command in backends.items():
                    actual = execute(command, count, seed, kind)
                    if actual['checksum'] != expected:
                        raise RuntimeError(f'checksum mismatch: {name} kind={kind} count={count} seed={seed}')
                    checks += 1
    rng = random.Random(0x78385441)
    samples = {kind: {name: [] for name in backends} for kind in KINDS}
    seed = 0x123456789abcdef0
    for kind, label in enumerate(KINDS):
        expected = None
        for _ in range(args.repeats):
            order = list(backends)
            rng.shuffle(order)
            for name in order:
                sample = execute(backends[name], args.iterations, seed, kind)
                if expected is None:
                    expected = sample['checksum']
                if sample['checksum'] != expected or sample['elapsed_ns'] <= 0:
                    raise RuntimeError('timed checksum mismatch or invalid clock')
                samples[label][name].append(sample)
    summaries = {}
    for label, values in samples.items():
        row = {}
        for name, runs in values.items():
            times = [r['elapsed_ns'] for r in runs]
            median = statistics.median(times)
            row[name] = dict(median_ns=median, min_ns=min(times), max_ns=max(times),
                             mad_ns=statistics.median(abs(t - median) for t in times),
                             iterations_per_second=args.iterations * 1e9 / median)
        row['qemu_slowdown_vs_native'] = row['qemu_tcg_user']['median_ns'] / row['native']['median_ns']
        summaries[label] = row
    files = sorted((ROOT / 'bench').glob('*')) + [Path(__file__).resolve()]
    result = dict(schema=1, scope='Linux user-mode TCG, scalar C workload equivalence; no full-system MMU',
                  timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                  host=metadata(), iterations=args.iterations, repeats=args.repeats,
                  seed=seed, warmup_iterations=4096, correctness_checks=checks,
                  tools={n: dict(path=p, sha256=digest(p), version=run([p, '--version']).stdout.decode().splitlines()[0])
                         for n, p in [('clang', clang), ('linker', linker), ('qemu', qemu)]},
                  sources={str(p.relative_to(ROOT)): digest(p) for p in files},
                  binaries={a: digest(ROOT / 'build' / a) for a in ['x86_64', 'aarch64']},
                  build_commands=commands, execution_commands=backends, samples=samples, summary=summaries)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n')
    print(f'{checks} correctness comparisons passed; wrote {args.output}')
    for label, row in summaries.items():
        print(f'{label}: QEMU/native elapsed ratio {row["qemu_slowdown_vs_native"]:.3f}x')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
