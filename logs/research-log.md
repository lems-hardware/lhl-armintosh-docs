# Armintosh research log

**Platform:** Framework Laptop 13 Pro; Linux-hosted ARM64-to-x86-64 research.

**Coverage:** Initial exploration and recorded Stage 1 experiments through December 14, 2026.

This log is independent of the Intel Hackintosh attempt journal. Entries record local observations, static findings and decisions without treating upstream claims as local hardware verification.

## Contents

- [Initial exploration - before December 13, 2026](#initial-exploration---before-december-13-2026)
- [December 13, 2026 - source identity and architecture audit](#december-13-2026---source-identity-and-architecture-audit)
- [December 13, 2026 - hosted baseline](#december-13-2026---hosted-baseline)
- [December 13, 2026 - full-text paper review](#december-13-2026---full-text-paper-review)
- [December 13, 2026 - instruction reference and execution audit](#december-13-2026---instruction-reference-and-execution-audit)
- [December 13, 2026 - bounded AOT code-generation benchmarks](#december-13-2026---bounded-aot-code-generation-benchmarks)
- [December 13, 2026 - state-aware AOT execution](#december-13-2026---state-aware-aot-execution)
- [December 13, 2026 - native optimization and research experiments](#december-13-2026---native-optimization-and-research-experiments)
- [December 14, 2026 - control flow, cache costs and broader workloads](#december-14-2026---control-flow-cache-costs-and-broader-workloads)
- [December 14, 2026 - ELF execution and paper-guided compiler experiments](#december-14-2026---elf-execution-and-paper-guided-compiler-experiments)
- [December 14, 2026 - guarded permission specialization](#december-14-2026---guarded-permission-specialization)
- [December 14, 2026 - compiler research collection](#december-14-2026---compiler-research-collection)
- [December 14, 2026 - integer NEON and atomic execution](#december-14-2026---integer-neon-and-atomic-execution)
- [December 14, 2026 - SIMD retention and AVX2 packing](#december-14-2026---simd-retention-and-avx2-packing)
- [December 14, 2026 - operand-driven mixed SIMD allocation](#december-14-2026---operand-driven-mixed-simd-allocation)
- [Decisions and rejected assumptions](#decisions-and-rejected-assumptions)

## Initial exploration - before December 13, 2026

Considered ARM macOS on x86 through a dedicated translation monitor, optionally launched by OpenCore. A separate three-instruction AOT UEFI prototype was compiled and its generated x86 arithmetic tested locally. Firmware boot was not tested. It cannot execute arbitrary ARM software and is not the x8TA implementation.

Collected system-level DBT, memory virtualization, FP and correctness papers. The initial idea of adopting Stambha wholesale was kept open; an independent execution core with selected reusable components became a separate option. No final compiler or reuse decision was made.

## December 13, 2026 - source identity and architecture audit

Downloaded source for Anathema and Stambha into isolated research checkouts and pinned revisions. Current Anathema had removed its original translator and adopted an Intel-kernel pipeline. Recovered the last pre-removal tree and compared the original translator introduction.

Recorded decoder/emitter reuse candidates, exit-per-access memory handling, PAC limitations and the oracle's skip-coverage acceptance concern. Stambha review confirmed shadow tables, tiering, register retention and selective invalidation. Neither upstream Rust suite was run; Rust/Cargo were unavailable.

Outcome: retain both as pinned references. Do not import either execution ABI or claim an optimization is missing without examining its actual path. See [source audits](../SOURCE-AUDITS.md).

## December 13, 2026 - hosted baseline

Created the x8TA subsystem's freestanding workload core and Linux entry/timing adapter. Used project-local QEMU and linker tools without changing the system package installation. Both static ELF targets compiled. All 96 checksum comparisons and six harness tests passed.

Recorded the three-workload, seven-sample CPU-0 run. The QEMU control workload was faster than native in this run; disassembly showed ARM conditional selection versus an x86 data-dependent branch. I recorded the lowering difference as a limitation of the comparison.

Outcome: baseline plumbing is working. Full-system MMU and an instruction-level oracle are still absent. The CI workflow is included as an inactive template under `x8TA/ci/`; it has not been qualified by a remote run. See [baseline evidence](baseline-evidence.md).

## December 13, 2026 - full-text paper review

Reviewed the locally supplied PDFs of BTMMU, Captive (2016), AArch64 floating-point translation and EXAMINER. Corrected my description of BTMMU: its hardware support was evaluated on a real Loongson 3A4000. Recorded Captive's 32-bit ARMv7-A guest assumption, the floating-point paper's software semantics handling and historical LLVM context, and EXAMINER's A64 coverage and classification of architectural variation.

Outcome: clarified the applicability of each technique to x8TA. No implementation or baseline measurements changed. See [paper findings](../research/papers.md#full-text-findings).

## December 13, 2026 - instruction reference and execution audit

Established a project-local Rust/Cargo 1.99.1 toolchain without changing system packages. Ran the historical Anathema decoder/emitter and differential tests in an isolated crate copy. The ordinary decoder/emitter run passed 22 tests and ignored one; explicitly executing that known ignored emitter test reproduced its absolute-address SIB failure. The differential suite reported five failing tests and skipped oracle cases. Reduced a single-instruction mismatch to PACGA returning zero in the translator while QEMU supplies a signature. Excluding only PACGA still exposed PACDB, reduced separately to a one-instruction no-op mismatch. Excluding all programs decoded as PAC yielded 12,814 matching comparisons, with 26 explicit exclusions and 160 unclassified oracle errors. The translator implementation was unchanged.

Implemented the initial x8TA allocation-free `no_std` architectural reference, bounded Linux RAM adapter and QEMU instruction-state protocol. All 136 programs × 16 states passed: 2,176 comparisons, zero skipped. Nine Python and six Rust tests passed, including deliberate invalid-output cases and load/store failure preservation. FP/vector state is checked for preservation; no FP arithmetic or system-level semantics are admitted.

Stambha's isolated compiler library suite completed with 1,602 passed, zero failed and 21 ignored. Executed two ignored independent QEMU SM3/SM4 checks separately: 7,296 and 576 destination-vector cases passed. The compiler/fingerprint crate sources and selected dependency versions match the pinned upstream inputs.

Outcome: the instruction correctness path is working for the bounded slice. Native code generation, precise guest exceptions, physical Apple Silicon and bare-metal qualification remain open. See [instruction evidence](instruction-evidence.md) and [ADR 0002](../x8TA/docs/adr/0002-reference-state-and-oracle.md).

## December 13, 2026 - bounded AOT code-generation benchmarks

Implemented a two-shape ARM64-to-x86 assembly backend and matched freestanding benchmark driver. Corrected an initial native-baseline inlining mismatch before retaining two seven-sample trials. Thirty-two fixtures agree on results, RAM, counter, key and NZCV against native C, QEMU and the architectural reference; ten Python tests pass. Recorded build time, emission samples and code size. The generated loops use a temporary kernel ABI and direct RAM pointer; general translation, full-state native execution, dispatch and MMU costs remain open. See [code-generation evidence](codegen-evidence.md).

## December 13, 2026 - state-aware AOT execution

Extended assembly generation to individual admitted instructions, with the full architectural record, checked RAM, terminal PC, instruction budgets and direct internal branch labels. All 2,176 full-record comparisons pass against QEMU and the reference. Thirteen local failure/entry checks and twelve Python tests pass.

Measured full-state execution and compiled host re-entry at one- and 32-instruction quanta alongside native C, specialized loops and QEMU. Eager state and flag materialization plus checks make this path slower than QEMU in the recorded trial. The specialized loop results omit these costs. See [state-codegen evidence](state-codegen-evidence.md).

## December 13, 2026 - native optimization and research experiments

I used Captive's code-production and specialization discussions to guide retained guest registers, deferred flags/PC, straight-line budget reservation and invariant address reuse. The optimized default preserves full records and exact budget/ fault exits. Each of nine variants passed 3,248 QEMU/reference full-state checks, 98,592 reference entry/budget checks and 1,040 reference fault/SP checks.

Repeated matched timings beat QEMU on both bounded kernels. Hardware counters confirm fewer retired instructions. The LAHF/SETO variant was correct but slower than the selected capture path. Other partial changes did not close the memory performance gap alone. I recorded all variants together with code growth and measurement limits in [optimization evidence](optimization-evidence.md).

## December 14, 2026 - control flow, cache costs and broader workloads

I added direct calls, register branches, indirect calls and returns to the reference and AOT emitter, retaining existing intra-image native label linking and comparing it with shared dispatch. All four linear/table and linked/dispatch configurations passed 4,336 QEMU/reference records, 59,800 entry/budget records and 1,100 memory/SP/indirect-target records per run. Both complete runs passed, including 64 randomized control-flow programs.

The linked-table configuration beat warmed QEMU on four broader workloads by about 1.15–2.68x. Shared dispatch generally lost to direct links, and table lookup was not a universal improvement. I corrected cold-QEMU timing and an inner-loop native baseline before the recorded rounds. Fresh AOT artifact construction remained far more expensive than hash-verified reuse. The freestanding checksum image agreed with QEMU and an independent model. Extended native/QEMU baselines do not establish x8TA FP/SIMD/atomic support. Measurements, limits and unsuccessful approaches are in [execution evidence](execution-evidence.md).

## December 14, 2026 - ELF execution and paper-guided compiler experiments

I extended the loader/reference/emitter path to Clang-built checksum and insertion-sort ELF functions, larger RAM, demand regions, native cache slots and code invalidation. The additional integer/address slice passed 26,624 instruction-record comparisons. Thirteen configurations passed 832 ELF CPU/RAM records and 364 exact budget prefixes per run, alongside 147 memory/invalidation checks. The earlier bounded corpus still passes separately.

I used specific Captive and AArch64 translation-paper mechanisms to guide specialization, register-pressure experiments, compare/branch fusion and guarded load forwarding. Hardware counters verify less sorting work, but checksum cycle outcomes are mixed. Long repeated timings put sorting modestly ahead of QEMU in the native-entry protocol and the checksums behind it. I retained the conservative prototype and all ablations, separated monitor overhead from CPU execution, and measured fresh-process cache reuse. A zero-budget misaligned-target bug was corrected and regression-tested. The [ELF evidence](elf-execution-evidence.md) records the full results and limits.

## December 14, 2026 - guarded permission specialization

I adapted compile-time specialization to a verified RW/non-executable data span. The native fast path uses a range guard and retains full checks outside the span. Data-permission changes retire proof-dependent regions even when code pages and the global W^X premise are unchanged. I qualified both paths with 128 ELF CPU/RAM records, 56 budget prefixes, 294 existing memory cases and 681 additional boundary/dependency comparisons per round. The bounded engine also remains correct.

Two matched-control timing rounds beat the prior checked backend and warmed QEMU across the four recorded ELF fixtures. Hardware counters corroborate fewer instructions and cycles. The costs are more generated code, a guard on misses and coarse invalidation. The [RW span evidence](rw-span-evidence.md) preserves the exact control, tradeoffs, raw samples and limited execution contract.

## December 14, 2026 - compiler research collection

Added eight supplied references to the [paper collection](../research/papers.md#full-text-findings): CrossMapping, precise exception semantics, persistent caching, MAMBO-X64 indirect branches, SIMD asymmetry, region code generation, global register allocation and copy-and-patch compilation. Recorded the exact local file identities and source links without redistributing the PDFs.

Outcome: mapped candidate mechanisms to x8TA's existing paths and missing correctness contracts. Preserved Batuzov's larger-workload regressions alongside its synthetic improvement. This was a targeted literature review; no compiler implementation, correctness result or performance measurement changed.

## December 14, 2026 - integer NEON and atomic execution

Extended the independent Rust reference and native emitter with integer NEON arithmetic/logic, D/Q memory, aligned acquire/release, selected LSE operations and DMB mappings. Retained a conservative STLR fence for RCsc ordering, disabled unaware scalar forwarding for extended blocks and fixed a differential CAS W-register zero-extension failure.

Outcome: recorded full-state QEMU/reference checks, paged fault/invalidation coverage and native shared-RAM smoke tests in [SIMD/atomic evidence](simd-atomic-evidence.md). This establishes bounded functionality, not full SIMD, exclusive monitors, a multicore runtime or a throughput improvement.

## December 14, 2026 - SIMD retention and AVX2 packing

Implemented opt-in SIMD retention and fixed-pair AVX2 packing, preserving independent second-instruction entry and unfused precise-budget fallback. Compared retained SSE2/AVX128, packed capacity without fusion, pair fusion and a static selector against unchanged state-mode output and warmed QEMU.

Outcome: [packing evidence](simd-packing-evidence.md) records full CPU/vector/RAM qualification, same-region faults, repeated timings, counters, code-size costs and slower forced-packing cases. Fixed an AVX feature-identity JSON mismatch exposed by persistent cache reuse. This is a bounded adaptation of the SIMD asymmetry paper, not its complete SLP/allocator or general application performance.

## December 14, 2026 - operand-driven mixed SIMD allocation

Added operand-driven partner constraints, connected-component proposals, mixed XMM/YMM residency and direct half-width lowering. Compared exact `5973e88` retained/fixed/selector assembly with adaptive modes across canonical and renamed workloads. Rejected both split-state gathers and contiguous wide state operands after preflight and long-run regressions, retaining resident-only pairs and trimmed alternatives.

Outcome: [adaptive SIMD evidence](adaptive-simd-evidence.md) records complete-state and fault/retirement qualification, two matched timing rounds, counters and startup/code-size costs. The mode remains opt-in and does not implement full saSLP, broadcasts or guest memory reordering.

## December 14, 2026 - NEON value lifetimes and dependency-chain packing

Added explicit NEON value definitions, lazy input retention, next-use allocation, immutable temporary spills and bounded ready-node pairing. Reused input pairs and shared-source broadcasts within pure runs while preserving generic interior entries, prepaid budgets and complete state materialization at boundaries. Added targeted full-text findings for SSA allocation, Look-Ahead SLP, goSLP and VeGen.

Outcome: [value-window evidence](neon-values-evidence.md) records 351 programs, exact-budget/fault qualification and two timing rounds against byte-identical published controls. Unpacked allocation improves one interleaved fixture; most streams lose against whole-region retention. Packed broadcast chains retire fewer instructions but run slower in both rounds. Both modes remain opt-in. The record rejects instruction count as a sufficient performance criterion and preserves the materialization/spill costs.

## Decisions and rejected assumptions

- Current Anathema's Intel component reuse does not meet the ARM-only objective; the historical translator is audited separately.
- The initial UEFI arithmetic demonstration is insufficient as an execution-engine foundation or macOS compatibility claim.
- Stambha implements shadow paging and register retention; my audit focuses on the costs and boundaries of those implementations.
- Bare-metal execution is not automatically faster than hosted execution. Faults, mappings and generated-code costs require measurements.
- Paper speedups and successful workload checks do not establish 75%-native throughput or complete architectural correctness.
