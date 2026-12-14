# Armintosh technical findings

**Platform:** Framework Laptop 13 Pro, ARM64 guest software on x86-64 hardware; Linux-hosted development.

**Coverage:** initial research and x8TA baseline work through December 14, 2026.

**Evidence:** [source audits](SOURCE-AUDITS.md), [research log](logs/research-log.md), and [baseline record](logs/baseline-evidence.md).

## Contents

- [Current result and limits](#current-result-and-limits)
- [Anathema's implementation changed direction](#anathemas-implementation-changed-direction)
- [Stambha already contains major optimization mechanisms](#stambha-already-contains-major-optimization-mechanisms)
- [Memory virtualization papers inform the design](#memory-virtualization-papers-inform-the-design)
- [Initial baseline and its limits](#initial-baseline-and-its-limits)
- [Initial architecture boundary](#initial-architecture-boundary)
- [Hardware research reuse](#hardware-research-reuse)
- [Qualification and maintenance requirements](#qualification-and-maintenance-requirements)

## Current result and limits

The project investigates ARM64-to-x86-64 translation as a path to running ARM macOS on PC hardware without Intel macOS dependencies. x8TA is the execution/translation subsystem; the surrounding project also needs a boot path, devices and graphics.

The [operand-driven SIMD experiment](logs/adaptive-simd-evidence.md) removes the architectural-neighbor pairing requirement, mixes individual and paired residency, and improves retained half-width lowering. It compares exact published controls across canonical, renamed, mixed-width and memory workloads, retaining rejected spill gathers and construction costs. Defaults remain unchanged.

The [SIMD packing experiment](logs/simd-packing-evidence.md) compares retained SSE2, retained AVX128, wider fixed-pair capacity, adjacent pair fusion and a static selector. Full-state qualification and two synthetic benchmark rounds retain both gains and unfavorable cases; the default remains unchanged.

The [integer NEON and atomic slice](logs/simd-atomic-evidence.md) adds SIMD arithmetic/logic, D/Q memory access, aligned acquire/release, selected LSE operations and inner-shareable DMB forms. Independent full-state and fault checks cover native SSE2/locked lowering; bounded shared-RAM smoke checks are separate from the still-unqualified multicore runtime. No new throughput claim is made.

The [guarded RW span experiments](logs/rw-span-evidence.md) specialize a verified permission regime and retire dependent code when data permissions change. A/B runs preserve the prior guest binaries and checked native-code identities. The specialized path improves on the checked backend and warmed QEMU across four recorded fixtures; the claim remains specific to this single-threaded flat-memory contract.

The [ELF execution experiments](logs/elf-execution-evidence.md) extend x8TA to fixed-address compiled checksum/sorting functions with larger RAM, on-demand regions, native chaining, exact budgets and code invalidation. Thirteen configurations pass independent CPU/RAM comparisons; compiler adaptations are traced to specific research sections. In that earlier configuration, native-entry sorting was ahead of QEMU while checksum workloads remained behind. The freestanding-function ABI does not implement Linux process startup or guest syscalls.

The Linux baseline compares equivalent C workloads compiled for x86 and ARM against a Python model and records native/QEMU user-mode performance. The optimized AOT backend passes 3,248 full-record comparisons against QEMU and the reference, plus exact entry/budget and fault-state checks. Repeated steady-state execution beats QEMU on both bounded kernels; the [optimization experiments](logs/optimization-evidence.md) include intermediate failures, hardware counters and code growth.

The [expanded execution suite](logs/execution-evidence.md) adds BL, BR, BLR and RET, direct-link ablations and checked table dispatch. Each configuration passes 4,336 full-record comparisons, 59,800 entry/budget checks and 1,100 memory/SP/indirect-target checks in two complete runs. Linked-table execution beats warmed QEMU by about 1.15–2.68x across four bounded workloads. Native-C workload ratios vary and do not establish general 75%-native throughput. A freestanding checksum image runs correctly; arbitrary ELF loading and guest syscalls remain absent. Separate larger-memory, FP, SIMD and atomic workloads establish native/QEMU baselines only.

The initial [eager-state measurements](logs/state-codegen-evidence.md) and earlier [specialized loop results](logs/codegen-evidence.md) remain separate evidence. Historical Anathema and Stambha tests are recorded in the [runtime audit](logs/instruction-evidence.md). None of these runs qualifies arbitrary ARM64 applications or macOS.

## Anathema's implementation changed direction

Current Anathema revision `ddc5a3d319944a8a7e81984ade7b32230666ba06` describes booting an Intel kernel and using Intel shared-cache components, with selected ARM userspace recompiled. That route does not meet this project's independence requirement.

The original ARM translator introduction (`5490dc2cb5aeb5dc941bea35d8f5f19a11c3bf19`) and the last tree before removal (`0a3efff6ce280c1095d91739d16e1de98e3af292`) were recovered separately. My ARM translator findings refer to those historical revisions.

The historical decoder, x86 emitter and oracle generator are candidate reusable components. Its runtime's exit-per-memory-access configuration is a useful reference but unsuitable as the intended fast path. Its PAC lowering and limited compared FP state do not establish complete ARM64e behavior. Reuse remains undecided.

The historical differential test continues after oracle errors and asserts only that mismatch count is zero. For x8TA, oracle infrastructure failures and minimum successful coverage are explicit correctness requirements. The isolated run reproduced skipped oracle cases, translation mismatches and an upstream-ignored absolute-address emitter defect. The smallest mismatch executes PACGA and agrees with the known zero-result lowering. These results support selective qualification rather than adopting the historical translator unchanged.

## Stambha already contains major optimization mechanisms

Revision `9ba551af1a8206571471a7ae3bd91ca6016eeed6` includes a custom compiler, guest execution engine and bare-metal host implementation. The host has shadow page-table views, demand fills, PCID/context retention and targeted invalidation. The compiler keeps values in registers within regions and has hot-superblock tiering.

My audit identified persistent optimized-tier translations, broader eligible regions and reduced state synchronization at compatible exits as areas to investigate. Stambha already implements shadow paging and register retention within regions. I have not benchmarked changes to these paths.

The optimizing tier's sampled comparison against tier 1 excludes memory-writing and faulting cases. Its isolated compiler library suite passed 1,602 tests with 21 ignored. The compiler also has opt-in independent QEMU checks: local SM3 and SM4 runs passed 7,296 and 576 destination-vector comparisons respectively. Broader independent instruction and exception tests remain necessary because models and emitter tiers can share semantic errors.

## Memory virtualization papers inform the design

Poletaev et al. move ordinary data address translation from QEMU's software lookup into host mappings populated on faults. Their implementation assumes a reduced guest address range and retains contexts to reduce mapping maintenance. In Table 1, numeric sort reaches 2.71x baseline performance, multithreaded compression 2.18x and overall Nbench 1.63x; boot throughput drops to 0.85x. These are Linux/QEMU results, not predictions for XNU.

Captive shows how control of the execution environment and page tables can improve full-system DBT. The 2016 implementation uses a 32-bit ARMv7-A guest on an x86-64 host through KVM/Intel VT; its address-space assumptions differ from ARM64 macOS. Its execution engine runs inside a host VM. The 2020 paper is the closer ARM64 reference.

BTMMU was evaluated on real Loongson 3A4000 hardware with Dual-TLB support. Its MID-tagged address spaces and dedicated exception entrances cannot be adopted wholesale as a software-only solution on Panther Lake. Lasagne and Arancini provide concurrency and hybrid-compilation ideas, but their strong-to-weak memory-model work differs from ARM-to-x86.

The AArch64 floating-point paper uses software handling alongside LLVM translation for important FP semantics; its LLVM limitations describe the 2019 toolchain. EXAMINER covers A64 as well as A32/Thumb and uses specification-driven test generation with register, memory, status and signal comparisons. It distinguishes emulator defects from architecturally permitted variation. See the [full-text notes and bibliography](research/papers.md).

## Initial baseline and its limits

The harness compiles the same source with Clang, scalar optimization settings, x86-64-v2 and ARMv8-A targets. Output checksums are checked against a Python model over four seeds, four iteration counts and three workloads, on each backend: 96 comparisons.

The recorded performance trial uses seven samples, 20 million iterations per workload, a 4096-iteration warmup and logical CPU 0 affinity. The host governor remains powersave, and temperature and background load are uncontrolled. Native and ARM compiler lowering differ; the control workload demonstrates why source equivalence alone does not isolate translation overhead.

These results establish measurement plumbing and bounded workload correctness. They do not establish instruction coverage, native peak performance, a full-system MMU baseline, x8TA throughput or the feasibility of 75% native performance.

## Initial architecture boundary

The workload implementation has fixed-width integer inputs and no Linux headers or syscalls. Linux entry, read/write and timing are separate. The instruction reference now extends that boundary: its `no_std` core has no allocation or OS APIs, and the hosted runner supplies bounded RAM and I/O. Bare-metal compilation and execution remain untested.

My execution design separates instruction semantics, architectural state, code identity and invalidation obligations from host services. Host adapters handle code mappings/protection, fault delivery, scheduling, clocks and I/O. Explicit FPCR/FPSR, memory access classes and precise recovery must precede a permanent CPU-state ABI.

The [initial decision record](x8TA/docs/adr/0001-host-independent-core.md) documents this direction. Full-system Linux, multicore, bare-metal standalone execution and XNU are later qualification gates. OpenCore may serve as a launcher, but does not supply the resident CPU/memory execution engine.

## Hardware research reuse

The sibling Intel Hackintosh project provides experience with B390 command submission, memory ownership, synchronization, display transport and BE211 firmware. Its December 12 status still distinguishes actual Metal compositor execution from correct, stable desktop qualification. Those observations belong to the Intel macOS stack.

For Armintosh, potential reuse must be evaluated at source and protocol boundaries: hardware knowledge and fixtures may transfer, while existing x86 kext binaries and Intel macOS frameworks do not satisfy the ARM-only objective. No GPU, network or storage backend is integrated with x8TA.

## Qualification and maintenance requirements

- Record source commits, tool identities, build commands, fixtures, seeds and raw samples.
- Separate parser/unit tests, instruction execution, full-system behavior and physical-machine observations.
- Require correct memory effects, flags and precise exceptions before accepting faster code.
- Test FP rounding, NaNs, subnormals and cumulative exceptions explicitly; arithmetic checksums cannot cover them.
- Test aliases, permission changes, 16 KiB guest pages, TLB invalidation and self-modifying code before trusting direct mappings.
- Measure compile time, cache memory and power costs alongside throughput.
- Keep unsuccessful experiments and rejected architectures in the log, with their evidence.

Initial host tests, workload baselines and instruction-state comparisons are recorded. Physical Apple Silicon oracles, arbitrary ARM64 program execution, full-system multicore operation and macOS compatibility remain unperformed.
