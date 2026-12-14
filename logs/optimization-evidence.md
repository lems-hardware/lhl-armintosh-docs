# Native optimization evidence

**Platform:** Framework Laptop 13 Pro, Linux-hosted ARM64-to-x86-64 AOT execution on Intel Core Ultra X7 358H.

**Coverage:** Expanded correctness checks, native optimization variants, repeated timings and PMU measurements, December 13, 2026.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Repeated execution results](#repeated-execution-results)
- [Research basis and implementation](#research-basis-and-implementation)
- [Correctness coverage](#correctness-coverage)
- [Intermediate results and rejected approach](#intermediate-results-and-rejected-approach)
- [Costs and limits](#costs-and-limits)
- [Reproduction](#reproduction)

## Current result and limits

I changed the state-aware backend to keep selected guest registers in host registers, defer NZCV reconstruction and settle architectural state at API exits. The optimized default repeatedly outperforms QEMU on the two recorded kernels. I kept the intermediate variants and the correct-but-slower flag-capture experiment in the evidence.

## Repeated execution results

The longer repeat uses **200 million iterations**, seven samples per mode, one warmup per mode and rotating measurement order on logical CPU 0. Every optimized result record agrees with the expected accumulator, RAM, counter, key, flags, terminal PC and preserved fields. QEMU supplies the long-run kernel results; fields the instruction stream cannot modify are checked for preservation.

Medians in milliseconds:

| Kernel | Earlier eager backend | Optimized default | QEMU user-mode TCG | QEMU/optimized elapsed ratio |
| --- | ---: | ---: | ---: | ---: |
| integer-branch | 475.102 | 144.457 | 293.620 | 2.03× |
| memory-cell | 695.829 | 176.629 | 350.859 | 1.99× |

The optimized mode is named `fused` in the raw reports. It beats QEMU in every paired sample of this repeat. An earlier 20-million-iteration trial also shows the improvement. These are **steady-state execution measurements of two small kernels**, not general application or macOS performance. QEMU is version 11.1.4 with `-cpu max`; instruction streams and scalar work match across translations.

[Qualification and ablations](evidence/2026-12-13-optimization-qualification.json), [longer repeat](evidence/2026-12-13-optimization-repeat.json), and [hardware counters](evidence/2026-12-13-optimization-counters.json) retain the raw data and identities. The repeat checks that the tested libraries and comparison binaries are byte-identical to those in the qualification run.

## Research basis and implementation

[Captive 2016, §3.2.1 and Figure 4](https://doi.org/10.1145/2996798) describes avoiding guest-PC memory updates, direct chaining, partial evaluation, liveness, register allocation and native condition-code handling. Its interrupt discussion also places polling at block boundaries. I used those mechanisms as guidance for reducing state traffic and checks in the generated path; the exact-budget API requires additional handling for short budgets.

[Captive 2020, §2.3.2–2.3.3](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) describes DAG specialization and live-range-based register allocation with dead instruction elimination. My current register selection is a simpler usage-ranked retention scheme, not that allocator or a reproduction of Captive's compiler. The MMU papers' guest page-table mechanisms are outside this user-mode RAM trial.

Implemented mechanisms:

- Up to five guest GPRs are selected from instruction usage and retained in
  callee-saved host registers. Every exit settles their values to the wire record.
- Flag-setting operations save native flags and operation kind. Conditional
  branches consume this representation; complete ARM NZCV is reconstructed at
  exits, with SUB carry inversion handled explicitly.
- PC is written at completion, budget exits and failed accesses. The guest PC
  of each generated instruction is known at compilation time.
- Straight-line runs reserve sufficient instruction budget once. A short budget
  settles state and tail-enters a generated precise native path that checks each
  instruction. There is no interpreter fallback.
- A memory base is reused only if no admitted instruction writes that guest
  register. Relative offset and host pointer are computed once per invocation.
  Each load/store still checks the complete access at its original instruction.
- Adjacent flag-setting arithmetic and conditional branches reuse native Jcc
  conditions on normal fallthrough. Arbitrary entry uses a generic condition
  path; it does not assume that the preceding guest instruction executed.

The address proof assumes the current fixed ordinary-RAM mapping, with exclusive access to the record during a native call. Page-table changes, devices and concurrent guest memory modification are not modeled. State may be stale in the record during execution; it is complete at the callable API's synchronous exits. There is no asynchronous host-signal recovery implementation.

## Correctness coverage

All nine variants pass, without skips or mismatches:

| Check | Per-variant comparisons |
| --- | ---: |
| Full-record execution against QEMU and Rust reference | 3,248 |
| Every instruction entry/end and six budgets against Rust | 98,592 |
| Fault, alias, wrapping and SP cases across five budgets against Rust | 1,040 |

The positive set contains 203 programs: the original 136, 64 arithmetic/condition combinations exercising pending flags, and three memory-alias/base-write cases. Every initial NZCV combination is covered. Exit checks compare status plus all 1,056 state/RAM bytes. Fault cases include earlier committed stores, deferred flags before a failed access, discarded loads, complete-store bounds checking, base-register writes and 32-bit SP zero extension. Fault checks use the Rust reference; they do not compare ARM exception syndromes or QEMU signals.

## Intermediate results and rejected approach

The qualification run measures 20 million iterations with seven samples. These variants build cumulatively; source differences and code layout also affect measurements. In particular, `exit-pc` includes revised per-step budget checks and layout relative to the historical eager emitter. The table is not a claim that each isolated instruction change caused its entire elapsed-time difference.

Medians in milliseconds:

| Configuration | Integer/branch | Memory cell |
| --- | ---: | ---: |
| published-eager | 44.564 | 66.960 |
| exit-pc | 35.987 | 45.376 |
| lazy | 22.397 | 45.645 |
| retained | 22.074 | 42.926 |
| in-place | 22.410 | 42.361 |
| batched | 13.874 | 41.960 |
| addressed | 13.739 | 16.792 |
| fused | 13.786 | 16.522 |
| lahf | 26.769 | 27.617 |

`exit-pc` was insufficient to beat QEMU. Register retention and in-place ALU updates alone did not close the remaining memory gap in this sequence. Budget reservation helped integer execution considerably but barely changed memory execution. Reusing the invariant host address closed that memory gap.

Native branch reuse reduced retired instructions; its elapsed-time difference from the address-reuse variant was small. The LAHF/SETO alternative passed all correctness tests, but was slower than the selected PUSHFQ-based path in both trials, so it is disabled by default. This is an implementation/host result, not a claim that the paper's condition-code approach is inherently slow.

User-mode PMU measurements use five samples per mode and 20 million iterations. Kernel/hypervisor execution is excluded. All event running times equal their enabled times in this run; there was no multiplexing. Median retired instructions, in millions:

| Kernel | Eager | Address reuse | Selected default | LAHF variant |
| --- | ---: | ---: | ---: | ---: |
| integer-branch | 1100.0 | 280.0 | 220.0 | 260.0 |
| memory-cell | 1540.0 | 440.0 | 380.0 | 420.0 |

Cycles and branches are included in the raw report. Branch mispredictions were rare in these loops; reducing the amount of generated work mattered. The exact microarchitectural cause of the LAHF regression has not been isolated.

## Costs and limits

The selected fast and precise function bodies total 979 bytes for integer and 1,429 bytes for memory, excluding alignment and shared-library overhead, versus 323 and 482 bytes for the historical eager functions. That code growth is a cost of the duplicated precise path and entry handling. Instruction budgets and checked RAM are preserved, but there is still no guest MMU, device model, FP arithmetic, PAC or multicore execution.

The integer kernel has a predictable loop backedge. The memory kernel touches one 8-byte cell. Native C is a constrained comparison, not a hardware performance ceiling. Frequency, temperature and background load are uncontrolled; the governor remains powersave. Native/specialized/QEMU use internal monotonic timing; generated modes use one timed ctypes call with reset excluded. Each QEMU sample is a fresh process and includes initial translation. External assembly/linking is excluded, so this does not establish JIT startup or end-to-end compilation performance. Captive's published full-system benchmark speedups have not been reproduced here.

## Reproduction

From `x8TA/`, with the recorded compiler/emulator tools available:

```sh
cargo build --locked
python3 tools/state_codegen_check.py --iterations 1000 --repeats 3
python3 tools/tune_codegen.py
python3 tools/repeat_codegen_bench.py --qualification results/tuning.json
python3 tools/profile_codegen.py --qualification results/tuning.json
```

The tuning run loads the historical eager emitter from commit `f7fb34a`, so that commit must exist in the checkout's history. Comparison kernel binaries must match the recorded baseline hashes; changed toolchains require a separately identified baseline. Tool-path overrides are accepted. Hardware profiling is optional and records an availability error if user-mode PMU access is denied.

`--quick` is an exploratory loop-only check, not full qualification. Default execution performs the full suite. Intermediate files and local JSON results remain ignored; the three linked reports form this consolidated evidence set.
