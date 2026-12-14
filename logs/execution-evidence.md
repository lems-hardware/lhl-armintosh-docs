# Control-flow execution evidence

**Platform:** Framework Laptop 13 Pro, Intel Core Ultra X7 358H, Linux x86-64; Clang 23.1.5, LLD 23.1.4 and QEMU user-mode TCG 11.1.4. Timings are pinned to logical CPU 0; the governor remains powersave.

**Coverage:** December 14, 2026. Expanded integer/control-flow qualification, four dispatch/link configurations, repeated workload measurements, persistent AOT artifact costs and a freestanding checksum program. Larger-memory, floating-point, SIMD and atomic workloads establish separate native/QEMU baselines.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Correctness coverage](#correctness-coverage)
- [Repeated workload performance](#repeated-workload-performance)
- [Dispatch and linking ablations](#dispatch-and-linking-ablations)
- [Construction and persistent cache costs](#construction-and-persistent-cache-costs)
- [Freestanding ARM64 program](#freestanding-arm64-program)
- [Broader native and QEMU baselines](#broader-native-and-qemu-baselines)
- [Measurement corrections and rejected assumptions](#measurement-corrections-and-rejected-assumptions)
- [Reproduction and regression checks](#reproduction-and-regression-checks)
- [Evidence records](#evidence-records)

## Current result and limits

I added BL, BR, BLR and RET to the reference and state-aware AOT emitter. Direct branches already linked native labels within an admitted image. I added explicit linking ablations and a checked relative jump-table dispatcher, then measured all four combinations. The linked-table configuration beat warmed QEMU on four broader workloads in two seven-sample rounds, by about 1.15–2.68x. The existing linear dispatcher remains the emitter default; table dispatch is an explicit configuration.

This remains a 64-instruction image and 256-byte RAM protocol. It does not execute arbitrary ELF applications, Linux userspace, privileged ARM64 code or macOS. FP/NEON/atomic instruction translation, a guest MMU, inter-image linking, indirect-target prediction and self-modifying code remain unimplemented. The freestanding program is a bounded code-image milestone.

## Correctness coverage

Each of four configurations passed the following checks in both complete runs, with zero mismatches or skipped cases:

| Check | Count per configuration and run | Oracle |
| --- | ---: | --- |
| Complete architectural records | 4,336 across 271 programs | QEMU and Rust reference |
| Entry PC and instruction budget | 59,800 | Rust reference |
| Invalid indirect targets | 60 | Rust reference |
| Memory faults and SP cases | 1,040 | Rust reference |

The corpus includes 64 seeded randomized forward-control-flow programs alongside the existing arithmetic, flags, RAM and alias fixtures. It crosses initial NZCV values, tests pending flags at conditional branches and checks arbitrary instruction entries. Call fixtures include BLR X30, where the target must be read before writing LR. Invalid indirect targets commit their target PC and any link-register write before reporting an invalid-PC exit.

Complete records compare X0–X30, SP, PC, NZCV, preserved FPCR/FPSR, preserved V0–V31 and all 256 RAM bytes. Preserving FP/vector state does not qualify arithmetic on that state. Memory-fault and invalid-PC records are checked against the reference, not independently reconstructed from QEMU signals. Six Rust tests and sixteen Python tests also passed.

## Repeated workload performance

Both rounds use 20 million loop iterations, seven retained samples per backend and a separate warmup. Backend order rotates. QEMU executes a full warmup workload in the same process before the timed workload; its recorded process wall time includes both executions. x8TA and native C are timed around one hosted function call with input reset excluded. QEMU uses internal monotonic syscall timing around guest state restoration, execution and capture. Host frequency, temperature and background load are not controlled.

The repeat-round medians are:

| Workload | Native C | x8TA linked-linear | x8TA linked-table | Warm QEMU | QEMU / linked-table |
| --- | ---: | ---: | ---: | ---: | ---: |
| branch-mix | 111.230 ms | 122.635 ms | 126.974 ms | 146.099 ms | 1.151x |
| indirect-call | 113.490 ms | 220.461 ms | 169.844 ms | 454.254 ms | 2.675x |
| memory-window | 13.322 ms | 25.113 ms | 25.067 ms | 64.307 ms | 2.565x |
| register-pressure | 57.369 ms | 66.243 ms | 66.831 ms | 82.680 ms | 1.237x |

Native C checks workload output and RAM rather than the complete guest ABI. Compiler lowering differs, and the C register-pressure chain is explicitly expanded to match the guest's fixed chain. The native C elapsed / linked-table elapsed ratios span roughly 53–88% in this round. Those workload ratios do not establish a general 75%-native throughput result.

The first round's linked-table QEMU ratios were 1.182x, 2.610x, 2.467x and 1.246x respectively. Raw medians moved by as much as 13.9% between rounds, although each configuration still passed all state checks. The [same-build comparison](../x8TA/tools/compare_execution.py) reports those changes without imposing a threshold on this uncontrolled host.

## Dispatch and linking ablations

| Workload | Linked, linear | Linked, table | Shared dispatch, linear | Shared dispatch, table |
| --- | ---: | ---: | ---: | ---: |
| branch-mix | 122.635 ms | 126.974 ms | 152.165 ms | 158.927 ms |
| indirect-call | 220.461 ms | 169.844 ms | 276.544 ms | 236.423 ms |
| memory-window | 25.113 ms | 25.067 ms | 28.157 ms | 31.956 ms |
| register-pressure | 66.243 ms | 66.831 ms | 66.948 ms | 71.700 ms |

On the indirect-call workload, table lookup reduced elapsed time by about 22–23% relative to linked-linear across the two rounds. Direct linking generally beat routing direct branches through shared dispatch. Table dispatch was not a universal improvement: it slightly lost on the branch-heavy workload, and the register-pressure ordering varied between rounds. I retained these outcomes rather than selecting one dispatcher as universally fastest.

Both dispatchers validate the target against the admitted image. The table uses relative native offsets and read-only storage. It is not an inline cache, dynamic target predictor or cross-image linker. Guest registers and deferred flags stay resident across these internal transfers and settle on API exits, as in the earlier [optimization experiments](optimization-evidence.md).

## Construction and persistent cache costs

A separate fresh-cache run reproduced the exact qualified shared-library and executable hashes for every workload/configuration pair. Python assembly emission took about 0.22–0.40 ms. Clang assembly/linking of both adapters took about 123–154 ms. These measurements include two build invocations, not the cost of a custom JIT backend.

Verified persistent lookup took about 72–107 microseconds for manifest parsing and hashing both artifacts. Assembly generation and library loading are measured separately and must be added when estimating complete cache-hit latency. A cache entry contains generated assembly, a manifest, a shared library and an executable; the two binaries together occupy about 17.9–21.9 KB for these images. This is disk footprint, not measured resident translation-cache memory.

The key includes assembly, compiler/linker hashes, adapter source and flags. Hits verify both artifact hashes. Corrupted copies of each binary and a mismatching manifest identity were separately rejected before loading. The cache has no eviction, portable format or complete toolchain-dependency tracking. Compilation can dominate short jobs even when warm execution beats QEMU. See the [decision record](../x8TA/docs/adr/0005-bounded-control-flow-and-cache.md).

## Freestanding ARM64 program

The assembled checksum image initializes its own registers, calls a subroutine with BL, reads 32 eight-byte RAM words, accumulates an XOR checksum, loops and returns with RET. I extracted its instruction words from the linked ARM64 ELF text section and compiled that bounded image. A Python XOR calculation independently verifies the output, while QEMU and all four x8TA configurations agree on the full record.

This program makes no guest syscalls and uses supplied RAM. There is no general ELF loader, relocation engine, process ABI or Linux compatibility layer. Its execution is too short for a meaningful throughput claim, so the harness records timings but deliberately omits a speedup ratio.

## Broader native and QEMU baselines

The extended baseline compiles equivalent C for x86-64-v3 and ARMv8-A. Explicit 128-bit vectors exercise SIMD without requiring identical instruction selection. Floating-point contraction is disabled, and FP inputs remain finite. The atomic workload uses one thread and sequentially consistent fetch-add; it does not measure contention or multicore memory ordering. The 2 MiB workload includes deterministic memory initialization in its timing.

Every run checks four seeds and four small iteration counts against independent Python models on both backends: 80 combinations and 160 backend checks. Timed runs also require matching checksums. Generated assembly is checked for indirect calls, SIMD and atomic instructions. These workloads do not run through x8TA; their results are recorded separately below.

Repeat-round medians at 20 million iterations:

| Workload | Native x86-64-v3 | ARM64 under QEMU | QEMU / native | x8TA coverage |
| --- | ---: | ---: | ---: | --- |
| memory2m | 41.212 ms | 78.958 ms | 1.916x | Baseline only |
| indirect-c | 118.212 ms | 471.788 ms | 3.991x | Baseline only |
| scalar-fp | 34.033 ms | 152.467 ms | 4.480x | Baseline only |
| simd128 | 28.568 ms | 67.569 ms | 2.365x | Baseline only |
| atomic-uncontended | 169.180 ms | 117.917 ms | 0.697x | Baseline only |

The QEMU/native atomic ratio below one is retained. Different host and emulated atomic paths in a single-thread workload do not establish equivalent multicore costs. FP checksums cover these inputs only; they do not cover rounding modes, NaNs, subnormals, cumulative exceptions or general ARM/x86 FP equivalence.

## Measurement corrections and rejected assumptions

- The exploratory timer initially measured a cold QEMU guest against resident AOT code. I replaced that comparison with a full in-process QEMU warmup and recorded cold process costs separately. The early tiny-program speedup is not used as throughput evidence.
- The C register-pressure baseline initially used an inner loop. I expanded its fixed dependency chain before the recorded rounds to avoid comparing loop-control overhead against straight-line guest instructions.
- Routing every direct branch through a shared dispatcher generally lost to existing native label links. A jump table alone did not outperform linear dispatch on every workload.
- A faster warm kernel did not eliminate the roughly 0.12–0.15-second cost of building both AOT adapters. Persistent reuse helps repeated execution but does not turn the current compiler path into a low-latency JIT.
- No passing baseline is counted as x8TA support for floating-point, SIMD or atomics. No generalized native-throughput or macOS performance result follows from these bounded images.

## Reproduction and regression checks

From the `x8TA` directory, with Rust/Cargo, Clang, LLD and QEMU available:

```sh
cargo build --locked
cargo test --locked
python3 -m unittest discover -s tests -v
python3 tools/execution_suite.py --iterations 20000000 --repeats 7 --output results/execution-suite-qualified.json
python3 tools/execution_suite.py --iterations 20000000 --repeats 7 --output results/execution-suite-repeat.json
python3 tools/compare_execution.py results/execution-suite-qualified.json results/execution-suite-repeat.json
python3 tools/cache_costs.py --qualification results/execution-suite-qualified.json
python3 tools/extended_baseline.py --iterations 20000000 --repeats 7
```

The suite accepts `--cpu`, `--seed`, `--random-programs` and tool overrides. Cache-cost measurement verifies qualified source/tool identities and fresh-build artifact equality. The repeat comparison refuses changed source, tools, host metadata, workloads, output hashes, binaries or qualification. `--max-regression-percent` enables an optional controlled-host gate; tests verify rejection of deliberately slower timings and incompatible evidence. The short checksum image is excluded from throughput gating.

The CI template includes the expanded suite with reduced timing work and sixteen randomized programs, plus the extended baseline. It remains a template, not an enabled or observed GitHub Actions run. Build directories are single-run workspaces; concurrent runs should use separate checkouts.

## Evidence records

- [Qualified execution round](evidence/2026-12-14-execution-suite.json): words, seeds, full-state checks, samples, cold costs and source/tool/artifact hashes.
- [Execution repeat](evidence/2026-12-14-execution-suite-repeat.json): independent repeated samples and complete requalification.
- [Fresh construction and persistent cache hits](evidence/2026-12-14-execution-cache-costs.json): exact qualified binary reproduction, component timings and file sizes.
- [Extended native/QEMU baseline](evidence/2026-12-14-extended-baseline.json): independent model checks, disassembly-family checks, build commands and measurements.
- [Extended baseline repeat](evidence/2026-12-14-extended-baseline-repeat.json): repeated checks and samples.

The [research bibliography](../research/papers.md) retains the academic context. The [earlier optimization report](optimization-evidence.md) preserves the LAHF regression and other ablations rather than folding historical results into this broader corpus.
