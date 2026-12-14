#!/usr/bin/env python3
"""Compare admitted x8TA reference instructions with QEMU A64 execution.

QEMU executes baked instruction words, not a Python model. Infrastructure errors
are fatal. Each fixture has controlled RAM/SP, full GPR/NZCV/FP/vector snapshots.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import struct
import subprocess
import time
import baseline

ROOT = Path(__file__).resolve().parents[1]
CODE, DATA, STACK = 0x420000, 0x500000, 0x610000
STATE_BYTES, RECORD_BYTES = 800, 1056
MASK = (1 << 64) - 1


def invoke(command, data=None, timeout=60):
    p = subprocess.run(command, input=data, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, env=baseline.environment(), timeout=timeout)
    if p.returncode:
        raise RuntimeError(f'{command[0]} failed ({p.returncode}): {p.stderr.decode(errors="replace")[:1500]}')
    return p.stdout


def state(rng, variant):
    edges = [0, 1, MASK, 1 << 63, (1 << 63) - 1, 0xffffffff, 0x80000000]
    regs = [rng.choice(edges) if rng.randrange(2) else rng.getrandbits(64) for _ in range(31)]
    # x20 is a guest RAM base. Test generation reserves it from writes.
    regs[20] = DATA
    flags = (variant & 15) << 28
    fpcr = (variant & 3) << 22
    fpsr = 0x0800001f if variant & 1 else 0
    vector = bytes(rng.randrange(256) for _ in range(512))
    memory = bytes(rng.randrange(256) for _ in range(256))
    return struct.pack('<36Q', *regs, STACK, CODE, flags, fpcr, fpsr) + vector + memory


def assembly(words):
    load_gprs = '\n'.join(f'ldp x{i}, x{i+1}, [x30, #{i*8}]' for i in range(0, 30, 2))
    save_gprs = '\n'.join(f'stp x{i}, x{i+1}, [sp, #{i*8}]' for i in range(0, 30, 2))
    load_vec = '\n'.join(f'ldp q{i}, q{i+1}, [x30, #{288+i*16}]' for i in range(0, 32, 2))
    save_vec = '\n'.join(f'stp q{i}, q{i+1}, [sp, #{288+i*16}]' for i in range(0, 32, 2))
    instructions = '\n'.join(f'.inst 0x{word:08x}' for word in words)
    return f'''
.text
.global _start
_start:
  adr x19, input
  mov x20, #0
read_record:
  mov x0, #0
  add x1, x19, x20
  mov x2, #{RECORD_BYTES}
  sub x2, x2, x20
  mov x8, #63
  svc #0
  cmn x0, #4
  b.eq read_record
  cmp x0, #0
  b.lt bad
  b.eq eof
  add x20, x20, x0
  cmp x20, #{RECORD_BYTES}
  b.ne read_record
  adr x1, input
  add x1, x1, #{STATE_BYTES}
  adr x2, guest_data
  mov x3, #16
copy_memory:
  ldp x4, x5, [x1], #16
  stp x4, x5, [x2], #16
  subs x3, x3, #1
  b.ne copy_memory
  adr x30, input
  ldr x0, [x30, #248]
  mov sp, x0
  ldr x0, [x30, #264]
  msr nzcv, x0
  ldr x0, [x30, #272]
  msr fpcr, x0
  ldr x0, [x30, #280]
  msr fpsr, x0
  {load_vec}
  {load_gprs}
  ldr x30, [x30, #240]
  b guest_code
capture:
  sub sp, sp, #{STATE_BYTES}
  {save_gprs}
  str x30, [sp, #240]
  add x0, sp, #{STATE_BYTES}
  str x0, [sp, #248]
  adr x0, guest_end
  str x0, [sp, #256]
  mrs x0, nzcv
  str x0, [sp, #264]
  mrs x0, fpcr
  str x0, [sp, #272]
  mrs x0, fpsr
  str x0, [sp, #280]
  {save_vec}
  mov x19, sp
  mov x20, #{STATE_BYTES}
  bl write_all
  adr x19, guest_data
  mov x20, #256
  bl write_all
  b _start
write_all:
  mov x0, #1
  mov x1, x19
  mov x2, x20
  mov x8, #64
  svc #0
  cmn x0, #4
  b.eq write_all
  cmp x0, #0
  b.le bad
  add x19, x19, x0
  subs x20, x20, x0
  b.ne write_all
  ret
eof:
  cbnz x20, bad
  mov x0, #0
  b exit
bad:
  mov x0, #2
exit:
  mov x8, #93
  svc #0
.section .guest,"ax"
guest_code:
  {instructions}
guest_end:
  b capture
.section .input,"aw",%nobits
.balign 16
input: .skip {RECORD_BYTES}
.section .guest_data,"aw",%nobits
guest_data: .skip 256
.section .stack,"aw",%nobits
.skip 65536
.section .note.GNU-stack,"",%progbits
'''


LINKER = '''ENTRY(_start)
SECTIONS {
 . = 0x400000; .text : { *(.text) }
 . = 0x420000; .guest : { *(.guest) }
 . = 0x430000; .input (NOLOAD) : { *(.input) }
 . = 0x500000; .guest_data (NOLOAD) : { *(.guest_data) }
 . = 0x600000; .stack (NOLOAD) : { *(.stack) }
}
'''


def programs(seed):
    rng = random.Random(seed)
    result = []
    # All condition encodings and all initial NZCV values are crossed later.
    for cond in range(16):
        result.append((f'condition-{cond}', [0x54000000 | 2 << 5 | cond, 0xd2800020, 0xd503201f]))
    for sf in (0, 1):
        for sub in (0, 1):
            for flags in (0, 1):
                for imm in (0, 1, 4095):
                    result.append((f'addsub-{sf}-{sub}-{flags}-{imm}',
                                   [sf << 31 | sub << 30 | flags << 29 | 0x11000000 | imm << 10 | 1 << 5]))
        for shift in range(4):
            result.append((f'eor-{sf}-{shift}', [sf << 31 | 0x4a000000 | shift << 22 | 2 << 16 | 1 << 5 | ((31 if sf == 0 else 63) << 10)]))
        for opc in (0, 2, 3):
            for half in range(4 if sf else 2):
                result.append((f'move-{sf}-{opc}-{half}', [sf << 31 | opc << 29 | 0x12800000 | half << 21 | 0xabcd << 5]))
    for size in range(4):
        for rt in (0, 31):
            # Includes stores from zero register and loads discarding results.
            for offset in (0, 1, 7, (256 >> size) - 1):
                store = size << 30 | 0x39000000 | offset << 10 | 20 << 5 | rt
                load = size << 30 | 0x39400000 | offset << 10 | 20 << 5 | (31 if rt == 31 else 3)
                result.append((f'memory-{size}-{rt}-{offset}', [store, load]))
    result += [('backward-loop', [0xd28000a0, 0xf1000400, 0x54ffffe1]),
               ('unconditional-skip', [0x14000002, 0xd2800020, 0xd503201f]),
               ('sp-roundtrip', [0xd10043ff, 0x910043ff]),
               ('compare-sp', [0xf10003ff]),
               ('cbz', [0xb4000040, 0xd2800021, 0xd503201f]),
               ('cbnz32', [0x35000040, 0xd2800021, 0xd503201f])]
    destinations = [i for i in range(31) if i != 20] + [31]
    for index in range(32):
        words = []
        for _ in range(12):
            sf, rd, rn = rng.randrange(2), rng.choice(destinations), rng.randrange(32)
            # Register 31 in ADD immediate means SP. Keep random destinations
            # away from SP; the dedicated fixture covers controlled SP changes.
            if rd == 31: rd = 0
            if rng.randrange(2):
                words.append(sf << 31 | rng.choice([0, 2, 3]) << 29 | 0x12800000
                             | rng.randrange(4 if sf else 2) << 21 | rng.randrange(65536) << 5 | rd)
            else:
                words.append(sf << 31 | rng.randrange(2) << 30 | rng.randrange(2) << 29
                             | 0x11000000 | rng.randrange(4096) << 10 | rn << 5 | rd)
        result.append((f'mixed-{index}', words))
    return result


def first_difference(expected, actual):
    for i, (a, b) in enumerate(zip(expected, actual)):
        if a != b: return i
    return min(len(expected), len(actual))


def validate_outputs(expected, actual, records):
    wanted = records * RECORD_BYTES
    if records <= 0 or len(expected) != wanted or len(actual) != wanted:
        raise RuntimeError(f'expected {wanted} bytes per backend; got QEMU={len(expected)}, reference={len(actual)}')
    if expected != actual:
        offset = first_difference(expected, actual)
        raise RuntimeError(f'state mismatch at byte {offset} (record {offset // RECORD_BYTES}, offset {offset % RECORD_BYTES})')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qemu')
    p.add_argument('--linker')
    p.add_argument('--clang')
    p.add_argument('--runner', type=Path, default=ROOT / 'target/debug/x8ta-oracle-runner')
    p.add_argument('--seed', type=int, default=78385441)
    p.add_argument('--output', type=Path, default=ROOT / 'results/instruction-oracle.json')
    args = p.parse_args()
    qemu = baseline.tool('qemu-aarch64', args.qemu)
    clang = baseline.tool('clang', args.clang)
    linker = baseline.tool('ld.lld', args.linker)
    runner = str(args.runner.resolve())
    root = ROOT / 'build/instruction-oracle'
    root.mkdir(parents=True, exist_ok=True)
    (root / 'layout.ld').write_text(LINKER)
    rng = random.Random(args.seed)
    inputs = b''.join(state(rng, variant) for variant in range(16))
    (root / 'input.bin').write_bytes(inputs)
    (root / 'fixture.json').write_text(json.dumps(dict(seed=args.seed, records=16, record_bytes=RECORD_BYTES))+'\n')
    cases = []
    for label, words in programs(args.seed):
        source, binary, raw = root / f'{label}.S', root / f'{label}.elf', root / f'{label}.bin'
        source.write_text(assembly(words))
        raw.write_bytes(struct.pack('<' + 'I' * len(words), *words))
        invoke([clang, '--target=aarch64-linux-gnu', '-c', str(source), '-o', str(root / 'case.o')])
        invoke([linker, '-static', '-T', str(root / 'layout.ld'), str(root / 'case.o'), '-o', str(binary)])
        expected = invoke([qemu, '-cpu', 'max', str(binary)], inputs)
        actual = invoke([runner, str(raw)], inputs)
        try:
            validate_outputs(expected, actual, 16)
        except RuntimeError as error:
            failure = root / 'failure'
            failure.mkdir(exist_ok=True)
            for name, data in [('input.bin', inputs), ('qemu.bin', expected), ('reference.bin', actual), ('code.bin', raw.read_bytes())]:
                (failure / name).write_bytes(data)
            raise RuntimeError(f'{label}: {error}; artifacts in {failure}') from error
        cases.append(dict(name=label, instructions=[f'{w:08x}' for w in words], states=16,
                          qemu_sha256=baseline.digest(binary), output_sha256=hashlib.sha256(expected).hexdigest()))
    report = dict(schema=1, scope='Reference interpreter vs QEMU user-mode; admitted integer/control/RAM subset only',
                  timestamp_utc=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), seed=args.seed,
                  programs=len(cases), comparisons=len(cases)*16, skipped=0, mismatches=0,
                  compared=['X0-X30','SP','terminal PC','NZCV','FPCR preserved','FPSR preserved','V0-V31 preserved','256 RAM bytes'],
                  tools={name: dict(sha256=baseline.digest(path), version=invoke([path,'--version']).decode().splitlines()[0])
                         for name,path in [('qemu',qemu),('clang',clang),('linker',linker)]},
                  runner_sha256=baseline.digest(runner), input_sha256=hashlib.sha256(inputs).hexdigest(),
                  sources={str(f.relative_to(ROOT)):baseline.digest(f) for f in [Path(__file__),ROOT/'crates/core/src/lib.rs',ROOT/'crates/oracle-runner/src/main.rs']},
                  cases=cases)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(f'{len(cases)} programs / {len(cases)*16} state comparisons passed; zero skipped.')


if __name__ == '__main__':
    try: main()
    except (RuntimeError, OSError, subprocess.SubprocessError) as e: raise SystemExit(str(e))
