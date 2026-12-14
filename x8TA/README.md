# x8TA

**Platform:** Linux x86-64 development host; ARM64 guest instruction streams and x86-64 native output.

**Coverage:** Stage 1 source audits, architectural reference, correctness harnesses and native execution experiments, through December 14, 2026.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Baseline workloads](#baseline-workloads)
- [Instruction correctness](#instruction-correctness)
- [Research](#research)
- [Bounded code-generation benchmarks](#bounded-code-generation-benchmarks)
- [State-aware native execution](#state-aware-native-execution)
- [Optimization experiments](#optimization-experiments)
- [Control-flow execution and persistent cache](#control-flow-execution-and-persistent-cache)
- [ELF programs and compiler adaptations](#elf-programs-and-compiler-adaptations)
- [Guarded RW spans](#guarded-rw-spans)
- [Integer NEON and atomics](#integer-neon-and-atomics)
- [SIMD retention and AVX2 packing](#simd-retention-and-avx2-packing)
- [Operand-driven mixed SIMD allocation](#operand-driven-mixed-simd-allocation)
- [NEON value windows](#neon-value-windows)

## Current result and limits

The Linux-hosted architectural reference and AOT emitter execute recorded Clang-built ARM64 checksum and insertion-sort ELF functions. A fixed-address loader, larger flat RAM image, on-demand regions, native cache slots, exact budgets and code invalidation are implemented. Paper-guided compiler options have independent instruction/ELF checks and measured ablations. The [integer NEON and atomic slice](../logs/simd-atomic-evidence.md) also executes bounded SIMD, vector memory and ordinary-RAM synchronization instructions. This remains a freestanding-function ABI; Linux process compatibility, full-system execution and macOS remain unimplemented.

## Baseline workloads

On Linux x86-64 with Python 3, Clang, LLD and qemu-aarch64:

```sh
python3 -m unittest discover -s tests -v
python3 tools/baseline.py --cpu 0 --iterations 20000000 --repeats 7 --output results/baseline-cpu0.json
```

Choose a CPU in your allowed affinity mask. The harness also discovers local tools in `.tools/root/usr/bin`; `--clang`, `--linker`, `--qemu` override them. No root privileges are required to build or run. A CI workflow template is provided in `ci/baseline.yml`; it installs dependencies on a disposable runner and runs the same checksum suite. It has not been enabled or executed on GitHub.

The same freestanding C source is compiled into static ELF files for x86-64-v2 and ARMv8-A. Three scalar workloads exercise dependent integer arithmetic, data-dependent control, and a 64 KiB memory working set. Auto-vectorization and unrolling are disabled. This is an intentionally constrained baseline, not peak native performance or equivalent machine-instruction sequences.

Each backend is checked against an independent Python model over 48 combinations of workload, count and seed (96 backend comparisons). Timed runs compare output checksums between backends as well. The memory workload includes initialization. Each process warms its workload for 4096 iterations before internal monotonic timing; process wall time is separately recorded. QEMU is invoked with `-cpu max`. These are **user-mode TCG** measurements with host Linux syscalls, not full-system emulation, guest page-table walking, or shadow-MMU measurements.

Results retain raw samples, medians, median absolute deviations, commands, source and binary hashes, tool versions/hashes, CPU model/flags, affinity and governor. The command fails on missing QEMU, bad output, checksum mismatch or execution failure; it never silently drops the emulated backend.

```sh
python3 tools/compare.py results/baseline-cpu0.json results/repeat-cpu0.json
# Only on a controlled host, optionally fail on an elapsed-time regression:
python3 tools/compare.py results/baseline-cpu0.json results/repeat-cpu0.json --max-regression-percent 10
```

Comparison refuses changed source, binaries, tools, configuration or recorded host metadata. This intentionally supports same-build repeatability checks first; compiler/engine changes need a separately reviewed comparison policy. Shared CI runners have no automatic timing threshold. Frequency, temperature and background load are not controlled by this harness. Pinning a logical CPU does not prove its P/E core class or stabilize frequency. A QEMU/native ratio below one is allowed: compiler lowering and branch behavior can differ and require disassembly review.

## Instruction correctness

With Rust/Cargo 1.88 or later, Clang, LLD and qemu-aarch64 available:

```sh
cargo test --locked
cargo build --locked
python3 tools/instruction_oracle.py
```

`--clang`, `--linker`, `--qemu` and `--runner` select explicit tools. The initial run passed **136 programs × 16 states = 2,176 comparisons**, with zero skipped cases. Nine Python harness tests and six Rust tests passed separately.

`crates/core` is an allocation-free `no_std` reference interpreter. The hosted adapter supplies bounded RAM and file I/O. The original integer, branch and ordinary-RAM suite compares X0–X30, SP, terminal PC, NZCV, preserved FPCR/FPSR, all vector registers and 256 RAM bytes. The separate [NEON/atomic qualification](../logs/simd-atomic-evidence.md) adds integer vector semantics, vector memory, aligned acquire/release and selected LSE operations. FP arithmetic, PAC, exclusive monitors, general system instructions and a guest MMU remain unimplemented. This is correctness plumbing; interpreter throughput is not a prediction of eventual translated performance.

Each backend must return exactly the requested records. Oracle errors and length/state mismatches fail the run. Generated ELF/code files, input records and the seed manifest remain in `build/instruction-oracle/`; mismatching outputs are saved under its `failure/` directory. Reports contain source, tool and binary hashes. The output directory is a single-run workspace; use separate checkouts for concurrent runs.

See the [state protocol decision](docs/adr/0002-reference-state-and-oracle.md) and [instruction evidence](../logs/instruction-evidence.md) for admission and limits.

## Research

- [Source audits](../SOURCE-AUDITS.md): evidence, reuse decisions, limitations.
- [Pinned sources](research/sources.lock.json): revisions and audited file hashes.
- [Architecture decision](docs/adr/0001-host-independent-core.md): initial boundaries.
- [Recorded validation](../logs/baseline-evidence.md): actual runs and qualification limits.

Upstream checkouts are ignored research inputs. No third-party translator code has been copied into the x8TA implementation. Anathema's historical MIT code and Stambha's GPL/mixed components need their notices preserved if later incorporated.

## Bounded code-generation benchmarks

```sh
cargo build --locked
python3 tools/codegen_bench.py --iterations 200000000 --repeats 7 --cpu 0
```

This admits two specific loops, emits x86 assembly and uses Clang to assemble and link it. It compares native C, generated code and QEMU using internal kernel timing. The architectural interpreter and Python model check small fixtures. See [recorded results and limits](../logs/codegen-evidence.md). This backend has a temporary kernel ABI and direct access to a vetted RAM cell; it is separate from the full-state reference runner and has no general dispatch, MMU or exception machinery.

## State-aware native execution

```sh
cargo build --locked
python3 tools/state_codegen_check.py --iterations 20000000 --repeats 7
```

This builds the state-aware emitter's stream and shared-library adapters, compares full records against QEMU and the reference, checks local exits, and measures native C, specialized, full-state and host-dispatch modes. Results and qualification limits are in [state-codegen evidence](../logs/state-codegen-evidence.md). The generated code has checked ordinary RAM access and settles cached state at API exits; it does not implement a guest MMU, full exceptions or arbitrary ARM64 software.

## Optimization experiments

```sh
python3 tools/state_codegen_check.py --iterations 1000 --repeats 3
python3 tools/tune_codegen.py
python3 tools/repeat_codegen_bench.py --qualification results/tuning.json
python3 tools/profile_codegen.py --qualification results/tuning.json
```

The full tuning suite checks all nine variants against QEMU and the reference, including exact entry/budget and fault-state comparisons. The repeat verifies qualified library/comparator hashes before timing. User-mode PMU measurements are optional. The historical eager comparison requires commit `f7fb34a` in the checkout history and the recorded compiler baseline. Results and rejected variants are recorded in [optimization evidence](../logs/optimization-evidence.md).

## Control-flow execution and persistent cache

```sh
cargo build --locked
python3 tools/execution_suite.py --iterations 20000000 --repeats 7 --output results/execution-suite-qualified.json
python3 tools/execution_suite.py --iterations 20000000 --repeats 7 --output results/execution-suite-repeat.json
python3 tools/compare_execution.py results/execution-suite-qualified.json results/execution-suite-repeat.json
python3 tools/cache_costs.py --qualification results/execution-suite-qualified.json
python3 tools/extended_baseline.py --iterations 20000000 --repeats 7
```

The suite admits BL, BR, BLR and RET alongside the existing integer/control/RAM instructions. It compares direct linking against shared dispatch and linear lookup against a checked relative jump table. The emitter defaults to direct linking and linear dispatch; `state_codegen.emit(words, dispatch='table')` selects the table. Each of four configurations passes 4,336 complete QEMU/reference records, 59,800 entry/budget checks and 1,100 memory/SP/indirect-target checks in the recorded corpus. The suite also executes a freestanding checksum image extracted from assembled ARM64 ELF text; it is not a general ELF loader or Linux process runtime.

Persistent AOT entries key assembly, tool binaries, adapter source and flags, and verify both binary hashes on hits. The cache-cost harness independently rebuilds qualified artifacts and measures emission, construction and verified reuse. The comparison tool refuses changed identities and optionally gates same-build timing regressions with `--max-regression-percent`; the short checksum image is excluded from throughput gating. Larger memory, FP, SIMD and atomic workloads in `extended_baseline.py` run on native x86/QEMU only.

See [execution evidence](../logs/execution-evidence.md) and the [control-flow/cache decision](docs/adr/0005-bounded-control-flow-and-cache.md) for repeated timings, measurement corrections, rejected dispatch variants and qualification limits. CI remains a template and has not been run on GitHub.

## ELF programs and compiler adaptations

```sh
cargo build --locked
python3 tools/elf_suite.py --iterations 20000000 --repeats 7 --output results/elf-suite-qualified.json
python3 tools/elf_suite.py --iterations 20000000 --repeats 7 --output results/elf-suite-repeat.json
python3 tools/compare_elf.py results/elf-suite-qualified.json results/elf-suite-repeat.json
python3 tools/profile_elf.py --qualification results/elf-suite-qualified.json
python3 tools/elf_startup.py --qualification results/elf-suite-qualified.json
```

`elf_image.py` loads bounded little-endian AArch64 ET_EXEC files with page permissions, zero-filled data and a guarded stack. `elf_runtime.py` compiles instruction regions on demand, verifies persistent cache entries and chains resident entries through native slots. The fixture ABI passes count/seed in X0/X1 and reserves the monitor return address; it does not provide Linux process startup or syscalls.

The expanded integer/address slice covers shifted arithmetic, logical operations/immediates, ADR/ADRP, CSEL and indexed integer RAM accesses. Compiler options expose native-shaped incoming flags, specialized instruction selection, a sixth retained host GPR, register-compare fusion and guarded redundant-load forwarding. Their source-to-paper mapping and ablations are in [ELF evidence](../logs/elf-execution-evidence.md) and [ADR 0006](docs/adr/0006-elf-regions-and-guarded-specialization.md). The public bounded emitter keeps these experimental compiler options opt-in; the ELF runtime selects its recorded combined configuration.

Both full runs pass 26,624 added-instruction records, 832 ELF CPU/RAM records, 364 budget prefixes and 147 memory/invalidation checks. Warm native-entry and Python adapter timing are separate. The eight-instruction host-loop microbenchmark uses a capped count; fresh-process startup is measured independently. Shared CI timing has no regression threshold, and the updated workflow remains an unexecuted template.

## Guarded RW spans

```sh
python3 tools/window_suite.py --iterations 20000000 --repeats 7 --output results/window-qualified.json
python3 tools/window_suite.py --iterations 20000000 --repeats 7 --output results/window-repeat.json
python3 tools/window_suite.py --compare results/window-qualified.json results/window-repeat.json
python3 tools/profile_window.py --qualification results/window-qualified.json
```

Direct ELF runtime construction enables `rw_specialization=True`: a runtime-verified data span uses a containment guard and an out-of-line checked fallback. Permission changes invalidate both code and span dependencies before another entry can use the premise. The generic emitter leaves `rw_window` opt-in, while the earlier ELF harness explicitly keeps its checked configuration.

The matched-control suite requires the published tool and guest/comparator identities, then verifies independent CPU/RAM outputs before timing. Each run passes 128 ELF records, 56 budget prefixes, 294 existing memory cases and 681 boundary/dependency comparisons. See [RW span evidence](../logs/rw-span-evidence.md) and [ADR 0007](docs/adr/0007-guarded-rw-permission-spans.md) for results, invalidation obligations and code-size tradeoffs. The execution contract remains single-threaded ordinary RAM with a freestanding-function ABI.

## Integer NEON and atomics

```sh
cargo build --locked
python3 tools/simd_atomic_checks.py --build-dir build/simd-atomic-final --output results/simd-atomic-final.json
```

The native emitter uses SSE2 for integer vector operations and locked x86 instructions for selected LSE operations. LDAR/STLR require natural alignment; STLR retains an RCsc fence. Partial DMB elision is scoped to ordinary write-back RAM and has a conservative comparison mode. Full-state QEMU/Rust checks, paged faults and two-thread native-entry smoke checks are documented in [execution evidence](../logs/simd-atomic-evidence.md) and [ADR 0008](docs/adr/0008-integer-simd-and-ordinary-ram-atomics.md). The host runtime remains single-threaded. An opt-in [AVX2 packing experiment](../logs/simd-packing-evidence.md) extends the SIMD emitter; LDXR/STXR remain unimplemented. The shared-RAM smoke driver needs Linux memfd and pthreads. This suite has been run locally, not on GitHub CI.

## SIMD retention and AVX2 packing

`state_codegen.emit` accepts `simd_mode='state'`, `'sse2'`, `'avx2'`, `'packed'` or `'auto'`. The default remains state-based SSE2. `pack_fusion=False` isolates packed capacity without 256-bit pair arithmetic. The ELF runtime accepts these through `compiler_options`; AVX modes require `host_features=('avx2',)` from a caller that has verified CPU and OS YMM support. The benchmark performs that verification with a compiled CPU probe. The compiler core does not inspect the operating system.

The prototype retains fixed adjacent guest-vector pairs and combines compatible adjacent register-only operations. It preserves exact entry/budget/fault state and does not reorder memory. The static selector is an instruction-count heuristic, not the paper's full spill-aware allocator. [Benchmark evidence](../logs/simd-packing-evidence.md) retains six modes, unfavorable cases, warmed QEMU, counters and repeated samples. [ADR 0009](docs/adr/0009-fixed-pair-integer-simd-packing.md) records design limits.

```sh
python3 tools/packing_suite.py --iterations 50000000 --repeats 7 --output results/packing.json
```

The full packing suite has been qualified locally, not on GitHub CI. The unit tests include allocation/admission and feature-gating checks. Smaller timing counts are useful for harness checks but do not reproduce the recorded throughput trial.

## Operand-driven mixed SIMD allocation

`simd_mode='adaptive'` discovers partners from compatible adjacent operations and mixes individual XMM values with paired YMM values. It supports arbitrary guest register numbers and direct retained half-width lowering. Every paired unit remains resident; excess values use individual lowering rather than wide state operands. `pack_fusion=False` isolates the individual lowering. The existing caller-verified AVX2/OS-YMM capability is required by the ELF runtime.

```sh
python3 tools/adaptive_suite.py --iterations 20000000 --repeats 7 --output results/adaptive.json
```

[Qualification and repeated benchmarks](../logs/adaptive-simd-evidence.md) compare exact published controls and include renamed registers, mixed-width operations, unfavorable cases, counters and construction costs. [ADR 0010](docs/adr/0010-operand-driven-simd-packing.md) records the conservative spill rule and the limits of the cost estimate. This mode remains opt-in; no guest memory reordering, full saSLP allocator or shared-source broadcast synthesis is implemented.

## NEON value windows

`simd_mode='values'` lifts pure integer NEON runs into unique value definitions and architectural live-outs, with lazy input loading, lifetime-based release and next-use eviction. `simd_mode='values-packed'` additionally considers bounded nonadjacent ready operations, commutative source alignment and reusable input pairs/broadcasts. Its static instruction-count comparison can reject packing. Both require caller-verified AVX2/OS-YMM support and remain opt-in.

```sh
python3 tools/value_suite.py --iterations 5000000 --repeats 7 --output results/values.json
```

[Value-window evidence](../logs/neon-values-evidence.md) compares allocation with packing separately against unchanged retained/fixed/adaptive controls and warmed QEMU. [ADR 0011](docs/adr/0011-neon-value-windows.md) records the exact budget/entry contract, conservative state materialization and maintenance costs. Pure runs do not reorder memory or cross scalar/control boundaries. Whole-region retained modes remain important controls: per-window materialization can be substantially slower on short loops.
