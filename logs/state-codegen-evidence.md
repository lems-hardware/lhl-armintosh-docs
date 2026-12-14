# State-aware native execution evidence

**Platform:** Linux x86-64; eager AOT backend at `f7fb34a`.

**Coverage:** Full-record comparisons, local exits and host-dispatch measurements, December 13, 2026.

## Contents

- [Recorded result and limits](#recorded-result-and-limits)
- [Correctness evidence](#correctness-evidence)
- [Matched execution trial](#matched-execution-trial)
- [Reproduction](#reproduction)

## Recorded result and limits

The optimized default is covered by [optimization experiments](optimization-evidence.md).

I extended native code generation from two fixed loop shapes to instruction-by-instruction lowering of bounded ARM64 programs. Generated code uses the existing 1,056-byte architectural record and a checked 256-byte guest RAM window. It contains no calls to the reference interpreter. Clang assembles the output; LLD links a stream runner and a shared library for direct execution.

## Correctness evidence

All **136 programs × 16 states = 2,176 full-record comparisons** pass against QEMU and the Rust architectural reference, with zero skipped cases. Compared state includes X0–X30, SP, terminal PC, NZCV, preserved FPCR/FPSR, preserved vectors and RAM. This repeats the earlier oracle program collection with initial states generated from seeds 1000–1015, crossed with all 16 initial NZCV values.

The admitted families are NOP, MOVN/Z/K, ADD/SUB immediate with optional flags, EOR shifted register, unsigned-offset integer LDR/STR, B, B.cond and CBZ/CBNZ. Programs contain 1–64 words; direct branches must stay inside the program or reach its end. Unknown/reserved encodings and out-of-range branches are rejected at compilation. This is not an arbitrary ELF loader or complete ARM64 decoder.

Thirteen local execution checks also pass: invalid loads/stores, discarded loads that still fault, accesses crossing the RAM boundary, wrapped addresses, a fault after a committed prefix, zero/exhausted budgets, a bounded self-loop, invalid PC, middle entry and end entry. Full records are checked after these exits. These are local access-failure and execution-budget checks, not QEMU signal or ARM exception-syndrome comparisons. Twelve Python harness tests pass separately.

[Raw evidence](evidence/2026-12-13-state-codegen.json) records words, output, source and binary hashes, tools, library identities, build costs and timings. Generated assembly, ELF files, shared libraries and inputs remain under `x8TA/build/state-codegen/`; upstream code and binaries are not redistributed.

## Matched execution trial

Twenty million iterations, seven samples per mode, CPU 0 affinity, powersave governor. Each mode has a warmup invocation; the order of all six modes rotates between samples. Native C, the earlier specialized emitter and QEMU are rebuilt for the same kernels. Every measured result, final counter/key and NZCV agrees with the QEMU kernel; generated execution also checks terminal PC.

Medians below are milliseconds:

| Kernel | Native C | Specialized | QEMU | Full state | Dispatch 32 | Dispatch 1 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| integer-branch | 5.617 | 5.685 | 28.871 | 44.953 | 45.974 | 191.265 |
| memory-cell | 10.379 | 14.281 | 38.719 | 80.059 | 89.764 | 356.952 |

The full-state functions are 323 and 482 bytes, including entry selection, budget checks, bounds checks, state updates and exits. Every completed guest instruction writes its result to the architectural record; PC is materialized at each instruction boundary. Flag-setting operations eagerly reconstruct NZCV. Within one invocation, internal guest branches use direct native labels.

`Dispatch 32` and `Dispatch 1` return to an O2-compiled C host loop after at most 32 or one guest instructions. Each re-entry selects the guest PC from the record. These quanta are **instruction counts**, not architectural basic blocks. There is no block cache, indirect-branch prediction or inter-block linker. The direct full-state call also includes initial PC selection.

Full-state native execution is about 1.6× and 2.1× slower than QEMU in this trial. The earlier near-native figures describe the specialized kernel ABI, which omits this state/budget machinery. The difference measures the combined cost of these implementations; it does not isolate the contribution of each flag store, register access or check. Frequent host re-entry adds substantial overhead.

Native/specialized/QEMU use the driver's internal CLOCK_MONOTONIC timing. Full-state/dispatch timings use Python perf_counter around one ctypes call into native code; state reset is excluded. Process startup and compilation are excluded. The Python call boundary is included for those three modes. Each QEMU sample is a fresh process and includes the kernel's initial TCG translation. Frequency, temperature and background load are uncontrolled. The memory case still accesses one 8-byte cell, not a representative memory working set.

Build timings cover both adapters and linker/process overhead. `emission_ns` includes generating and writing assembly text. Neither is an in-memory JIT compilation latency measurement. The results do not establish full-system, application-level, power or 75%-native throughput qualification.

## Reproduction

From `x8TA/`, with Rust, Python, Clang, LLD and qemu-aarch64 available:

```sh
cargo build --locked
python3 -m unittest discover -s tests -v
python3 tools/state_codegen_check.py --iterations 20000000 --repeats 7
```

`--clang`, `--linker` and `--qemu` select explicit tools. The script builds its own comparison binaries, performs differential and local failure checks, pins timing to the lowest allowed CPU, and writes `results/state-codegen.json`. The build directory is a single-run workspace, so concurrent runs need separate checkouts. Infrastructure errors, unexpected statuses and record mismatches fail execution; there is no fallback or skipped oracle coverage.

The generated execution contract and its limits are recorded in [ADR 0003](../x8TA/docs/adr/0003-state-aware-native-execution.md).
