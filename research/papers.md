# Research papers and applicability

**Scope:** System-level DBT, memory virtualization, compiler optimization, exception recovery, floating-point translation and differential testing for x8TA.

**Coverage:** Research reviewed through December 14, 2026; applicability, full-text findings and linked implementation experiments.

## Contents

- [Review scope](#review-scope)
- [Paper collection](#paper-collection)
- [Experiments suggested by the collection](#experiments-suggested-by-the-collection)
- [Full-text findings](#full-text-findings)
- [Local source identity and access](#local-source-identity-and-access)
- [Recorded compiler adaptations](#recorded-compiler-adaptations)

## Review scope

My initial review used accessible author manuscripts and institutional abstracts. I subsequently accessed the full PDFs of BTMMU, Captive (2016), the AArch64 floating-point paper and EXAMINER. The notes distinguish implementation details from applicability to x8TA; none of the papers' experimental results has been reproduced here.

## Paper collection

| Paper | Link | Relevance / boundary |
| --- | --- | --- |
| Hardware acceleration of QEMU MMU for AArch64 on x86-64 full-system emulation, Poletaev et al., 2025 | [Original PDF](https://www.mathnet.ru/links/9231afd55920219bfc1d31381cf39acf/tisp1089.pdf), [record](https://www.mathnet.ru/eng/tisp1089) | Full text reviewed from the local PDF. Direct mappings, fault-driven fills and retained contexts; reduced address-space assumptions and workload-dependent regressions. |
| A Retargetable System-Level DBT Hypervisor, Spink et al., 2020 | [DOI 10.1145/3386161](https://doi.org/10.1145/3386161), [author manuscript](https://pure.st-andrews.ac.uk/ws/portalfiles/portal/276634237/Spink_2020_ACM_Trans._Comput._Syst_Retargetable_System_Level_AAM.pdf) | Captive, generated translation and host page-table control; execution engine uses a host VM. |
| BTMMU: An Efficient and Versatile Cross-ISA Memory Virtualization, Huang et al., 2021 | [DOI 10.1145/3453933.3454015](https://dl.acm.org/doi/epdf/10.1145/3453933.3454015) | Evaluated on real Loongson 3A4000 hardware with Dual-TLB support, MID-tagged address spaces and dedicated MMU exception entrances. Its hardware-specific mechanism is unavailable directly on Panther Lake. |
| Hardware-Accelerated Cross-Architecture Full-System Virtualization, 2016 | [DOI 10.1145/2996798](https://dl.acm.org/doi/epdf/10.1145/2996798) | Captive's ARMv7-A implementation: 32-bit guest on x86-64 through KVM/Intel VT. Its address-space assumptions differ from ARM64 macOS; the 2020 paper is the closer ARM64 reference. |
| Translating AArch64 Floating-Point Instruction Set to the x86-64 Platform, 2019 | [DOI 10.1145/3339186.3339192](https://dl.acm.org/doi/epdf/10.1145/3339186.3339192) | LLVM translation with software handling for FP rounding, NaNs, flush-to-zero and exceptions, plus block chaining, direct returns and alias analysis. LLVM limitations describe its 2019 toolchain. |
| EXAMINER: Automatically Locating Inconsistent Instructions between Real Devices and CPU Emulators for ARM, 2022 | [DOI 10.1145/3503222.3507736](https://dl.acm.org/doi/epdf/10.1145/3503222.3507736) | ASL-constraint-driven test generation covering A64, A32 and Thumb, with register, memory, status and signal comparisons. Distinguishes emulator bugs from permitted architectural variation. |
| Lasagne: A Static Binary Translator for Weak Memory Model Architectures, 2022 | [DOI 10.1145/3519939.3523719](https://dl.acm.org/doi/epdf/10.1145/3519939.3523719) | Static translation and concurrency semantics; direction differs from ARM-to-x86. |
| Arancini: A Hybrid Binary Translator for Weak Memory Model Architectures, 2026 | [DOI 10.1145/3779212.3790127](https://dl.acm.org/doi/epdf/10.1145/3779212.3790127), [preprint](https://dse.in.tum.de/wp-content/uploads/2026/03/Arancini_asplos_preprint.pdf) | Shared static/dynamic IR and fallback model. Its x86-to-ARM/RISC-V userspace implementation is not a drop-in system-level ARM-to-x86 engine. |
| CrossMapping: Harmonizing Memory Consistency in Cross-ISA Binary Translation, Gao et al., 2024 | [https://www.usenix.org/conference/atc24/presentation/gao-chen](https://www.usenix.org/conference/atc24/presentation/gao-chen) | Memory-model specification tables and guest-to-IR / IR-to-host mappings. Relevant to ARM64 barriers and atomics; the current single-threaded RAM benchmarks cannot validate concurrency. |
| Precise Exception Semantics in Dynamic Compilation, Gschwind and Altman, 2002 | [DOI 10.1007/3-540-45937-5_9](https://doi.org/10.1007/3-540-45937-5_9) | Repair notes and reconstruction of state removed by optimization. Relevant before eliminating more state stores or moving instructions across faulting accesses. |
| A General Persistent Code Caching Framework for Dynamic Binary Translation (DBT), Wang et al., 2016 | [https://www.usenix.org/conference/atc16/technical-sessions/presentation/wang](https://www.usenix.org/conference/atc16/technical-sessions/presentation/wang) | Persistent translation reuse, relocatable host code and guest-code identification, including dynamically generated code. Addresses cold-start cost rather than only warm execution. |
| Optimizing Indirect Branches in Dynamic Binary Translators, d’Antras et al., 2016 | [DOI 10.1145/2866573](https://doi.org/10.1145/2866573) | Software return prediction combined with host return prediction, branch-table inference and a shared atomic lookup table. Evaluated in MAMBO-X64, AArch32-to-AArch64, rather than ARM64-to-x86. |
| Exploiting SIMD Asymmetry in ARM-to-x86 Dynamic Binary Translation, Liu et al., 2019 | [DOI 10.1145/3301488](https://doi.org/10.1145/3301488) | Spill-aware SLP combines short guest SIMD operations/registers into wider host SIMD, with alias guards and a packing cost model. Directly relevant direction; x8TA now qualifies an integer NEON slice, with fixed-pair and operand-driven mixed-residency experiments; the full spill-aware SLP algorithm remains unimplemented. |
| Efficient Code Generation in a Region-based Dynamic Binary Translator, Spink et al., 2014 | [DOI 10.1145/2597809.2597810](https://doi.org/10.1145/2597809.2597810) | Controlled region entry points, branch-type information, chaining and alias analysis. ARMv5T/LLVM study; useful for evaluating broader regions without exposing every internal label. |
| Global register allocation during dynamic binary translation, Batuzov, 2016 | [DOI 10.15514/ISPRAS-2016-28(5)-12](https://doi.org/10.15514/ISPRAS-2016-28(5)-12) | Compatible register mappings at block boundaries plus local allocation. QEMU 1.0 experiment includes a synthetic gain and regressions on most SPEC CINT2000 tests. |
| Copy-and-Patch Compilation: A fast compilation algorithm for high-level languages and bytecode, Xu and Kjolstad, 2021 | [DOI 10.1145/3485513](https://doi.org/10.1145/3485513), [arXiv:2011.13127v3](https://arxiv.org/abs/2011.13127v3) | Precompiled binary stencils, patching and supernodes as a possible low-latency baseline compiler. Evaluated for WebAssembly and a high-level language, not an ARM64 system translator. |

| Linear Scan Register Allocation on SSA Form, Wimmer and Franz, 2010 | [DOI 10.1145/1772954.1772979](https://doi.org/10.1145/1772954.1772979), [author manuscript](https://c9x.me/compile/bib/Wimmer10a.pdf) | SSA lifetimes, interval splitting and resolution for a JIT allocator. My value-window experiment uses a smaller next-use allocator, not the complete linear-scan algorithm. |
| Look-Ahead SLP: Auto-vectorization in the Presence of Commutative Operations, Porpodas et al., 2018 | [DOI 10.1145/3168807](https://doi.org/10.1145/3168807), [author manuscript](https://web.eecs.umich.edu/~mahlke/courses/583f22/lectures/Nov30/group14_paper.pdf) | Bounded lookahead aligns commutative dependency trees. Relevant to integer operand alignment; subtraction and FP reassociation need different proofs. |
| goSLP: Globally Optimized Superword Level Parallelism Framework, Mendis and Amarasinghe, 2018 | [DOI 10.1145/3276480](https://doi.org/10.1145/3276480), [author manuscript](https://commit.csail.mit.edu/papers/2018/oopsla-goslp.pdf) | ILP pair selection and dynamic-programming lane permutation. An offline comparison or hot-tier reference; compilation can take minutes. |
| VeGen: A Vectorizer Generator for SIMD and Beyond, Chen et al., 2021 | [DOI 10.1145/3445814.3446692](https://doi.org/10.1145/3445814.3446692), [author manuscript](https://commit.csail.mit.edu/papers/2021/vegen.pdf) | Semantic lane-pattern matching and bounded search beyond ordinary SIMD. Larger search can worsen measured results when costs are inaccurate. |

## Experiments suggested by the collection

1. Measure demand-fill and invalidation costs separately from ordinary load/store throughput.
2. Compare retained contexts against rebuilding, including boot and application switching.
3. Define exact architectural state and exception recovery before cross-block optimization.
4. Compare a fast custom backend with a more expensive optimizing tier using identical inputs.
5. Add persistent optimized translations only with source, target, ABI and memory-regime identity checks.
6. Use independent references for instruction semantics, floating-point corner cases and atomics; shared implementation paths are not independent oracles.

Each experiment needs its own acceptance criteria and maintenance assessment. Published speedups cannot be multiplied together or assumed to apply to macOS.

## Full-text findings

The December 14 additions received targeted full-text review of their mechanisms and applicability. The findings below distinguish research references from reproduced experiments and implemented x8TA features.

### BTMMU - VEE 2021, sections 3.1 and 4

BTMMU uses Dual-TLB support present in the Loongson 3A4000, rather than only a simulated hardware proposal. It uses MID tags to distinguish host, guest non-privileged and guest privileged mappings, with dedicated exception entrances. Its evaluation translates IA32 and x86-64 guests on MIPS64. Multiple shadow page tables and memory-mapped I/O retranslation are useful software design references, but the measured results depend on hardware facilities that are not directly available on Panther Lake.

### Captive - TACO 2016, section 3

The implementation explicitly assumes a 32-bit ARMv7-A guest and a 64-bit x86 host. KVM creates a native x86 VM containing the translation execution engine. The guest's smaller address space leaves room for the engine and its state. It uses page-bounded compilation, direct block chaining, a host register for the guest PC, partial evaluation and linear-scan register allocation. These mechanisms are relevant references, while ARM64 address layout requires separate treatment. Captive's 2020 system-level paper is the closer reference for my ARM64 target.

### AArch64 floating-point translation - ICPP 2019, section 3

The implementation supplements LLVM-generated arithmetic with software handling for rounding modes, NaN behavior, flush-to-zero and floating-point exceptions. It does not demonstrate that native x86 floating-point arithmetic alone reproduces ARM semantics. Its statements about LLVM support concern the toolchain used in 2019 and are not an assessment of current LLVM. My correctness contract needs explicit FPCR/FPSR state and coverage of result bits, rounding and exceptions before comparing fast paths.

### EXAMINER - ASPLOS 2022, sections 3 and 4

The test generator derives representative encodings from constraints in ARM's ASL specification, including A64 as well as A32/Thumb. The execution harness compares architectural state, memory effects and signals under controlled initial conditions. Reported discrepancies include emulator bugs and behavior for which the architecture permits different outcomes. My differential-testing design therefore needs to classify these cases rather than count every difference as an implementation defect. This is the most immediately applicable methodology for Stage 1; full-system memory techniques become relevant at the system-execution gate.

The four source PDFs were reviewed locally and are not redistributed in this repository. Their SHA-256 identities are recorded in [paper-sources.json](paper-sources.json). Those December 13 full-text notes were a documentation review; the compiler experiments are recorded separately.

### Captive - TOCS 2020, sections 2.3.2–2.3.3

The [Edinburgh author manuscript](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) describes DAG specialization and a live-range allocator related to simplified graph coloring, with dead-instruction elimination. This differs from the 2016 linear-scan description. My current usage-ranked retention scheme is simpler; its [measured optimizations](../logs/optimization-evidence.md) are independent experiments, not a reproduction of Captive's compiler or SPEC results.

### Precise exception semantics - CC 2002

Gschwind and Altman describe repair notes that retain enough information to reconstruct architectural state removed by optimizations, including dead-code elimination. Exception visibility affects liveness: a value dead on the ordinary execution path can still be needed by an exception handler. My bounded precise-budget path does not establish that arbitrary reordered instructions are recoverable. Before moving or deleting more state updates, I need a mapping from each faulting host location to the guest PC and recoverable register, flag and memory state. Guest-visible stores require particular care because reconstructing registers alone cannot undo a committed memory effect.

### Region-based code generation - LCTES 2014

Spink et al. restrict externally visible region entries and indirect targets rather than exposing every direct-branch label to the dispatcher. Their design combines profiling, chaining and alias analysis to preserve optimization opportunities inside a region. This is relevant to a comparison of bounded trace regions against a true control-flow graph; my existing regions do not reproduce their LLVM-based compiler.

### Global register allocation - ISP RAS 2016, section 4

Batuzov separates cross-block register boundary conditions from local allocation, selecting compatible mappings at synchronization points. This gives a concrete alternative to my usage-ranked register retention. Section 4 reports a 29.6% synthetic elapsed-time reduction but small slowdowns on most SPEC CINT2000 tests, with an improvement on bzip2. I need to measure allocation cost, spills, boundary moves and end-to-end execution separately; the synthetic result alone does not qualify the method.

### Indirect branch optimization - TACO 2016

The MAMBO-X64 paper separates function returns, inferred branch tables and general indirect branches. Its software return stack also exploits host hardware return prediction; the remaining lookups use an atomic shared hash table. My current native dispatch table is a different mechanism. A comparable experiment needs call-heavy, recursion, mismatched-return and indirect-target workloads, plus invalidation of predicted targets. The shared-table concurrency result does not establish correctness for my single-threaded cache or its future reclamation scheme.

### Persistent code caching - USENIX ATC 2016

Wang et al. distinguish identification of reusable guest code from relocation of the generated host code. Their framework includes dynamically generated guest code. My content-addressed shared-object cache already reuses a particular generated assembly artifact, but does not establish reuse across guest layouts, arbitrary processes or memory regimes. A cache experiment needs cold and warm process timings, relocation tests and explicit identities for source bytes, host features, compiler ABI and specialization assumptions.

### Copy-and-patch compilation - arXiv v3, 2021

Xu and Kjolstad generate binary stencil libraries ahead of time, then copy and patch selected variants at runtime. Supernodes combine operations across node boundaries. This is a candidate for avoiding the current external assembler/linker path during cold translation. It is not evidence of faster steady-state ARM64 execution. A comparison needs construction latency, hot throughput, library size, relocation validation and precise fault metadata; stencil generation still has an offline toolchain cost.

### SIMD asymmetry - TACO 2019

Liu et al. combine short ARMv8 SIMD operations and live values into wider AVX2/AVX-512 operations using spill-aware SLP. Runtime alias checks protect some reordered memory accesses, while a cost model accounts for packing and unpacking. This closely matches the translation direction I am investigating, but packing is not a free register-capacity increase. My [integer NEON slice](../logs/simd-atomic-evidence.md) qualifies direct arithmetic/logic and vector memory. The [fixed-pair packing experiment](../logs/simd-packing-evidence.md) separately compares retention, AVX128 and AVX2 pair fusion; it does not implement the paper's combining graph or FP arithmetic. The [operand-driven experiment](../logs/adaptive-simd-evidence.md) separately qualifies arbitrary register partners and mixed residency with a conservative spill rule. Further transformations need their own instruction, exception and boundary-state qualification.

### CrossMapping - USENIX ATC 2024, section 5.3

CrossMapping represents guest, IR and host ordering requirements explicitly and derives mappings between them, including concurrent primitives. Section 5.3 covers ARMv8/RISC-V-to-x86, making it more than an x86-to-ARM reference. For ordinary shared RAM, stronger host hardware ordering does not by itself constrain compiler transformations or supply correct exclusive-monitor and atomic semantics. My current single-threaded timings cannot measure fence savings or establish multicore correctness. A concurrency implementation needs litmus tests and independently checked atomic mappings; device memory and full-system barriers require a separate contract.


### SSA register allocation - CGO 2010

Wimmer and Franz construct and allocate SSA lifetime intervals, including splitting and resolution. This motivates explicit value versions rather than a fixed architectural-register mapping. My [value-window experiment](../logs/neon-values-evidence.md) instead uses reference counts and next-use eviction; it does not implement the full linear-scan allocator. Architectural live-outs remain observable even after their final arithmetic use, so genuine output pressure cannot be discarded.

### Commutative operand alignment - CGO 2018

Look-Ahead SLP uses shallow lookahead to align compatible commutative dependency subtrees. My experiment considers direct operand swaps during bounded ready-node pairing, without the paper's full tree scoring. Pure integer ADD/AND/OR/XOR permit this interchange; SUB keeps operand order. Reordering guest memory or reassociating floating-point expressions is outside this proof.

### Global packing and lane permutations - OOPSLA 2018

goSLP separates pairwise statement packing, solved with integer programming, from lane-permutation selection using dynamic programming. Its compilation budget can reach minutes, making it more useful as an offline oracle or hot-tier reference than a first-translation algorithm. The optimality claims concern its formulated problems, not measured performance of arbitrary translated ARM64 programs. My bounded implementation does not use ILP or global lane optimization.

### Semantic vector patterns and search costs - ASPLOS 2021

VeGen derives target-specific lane-pattern matching from instruction semantics and coordinates it with target-independent selection. This is relevant when extending NEON coverage beyond simple arithmetic, such as widening or horizontal patterns. Its evaluation also shows that a larger search beam can perform worse when the cost model misranks candidates. More search alone cannot repair x8TA's uncalibrated shuffle, spill or dependency costs. Integer saturation, status bits and exact lane behavior need explicit semantics before adopting such patterns.

## Local source identity and access

The eight December 14 additions are indexed with their original filenames, SHA-256 hashes, byte lengths, page counts and source links in [paper-sources.json](paper-sources.json). This identifies the exact supplied versions, including the Edinburgh manuscript cover and arXiv v3. The PDFs remain local and are not committed. Open access is recorded separately from permission to redistribute: the ACM copies restrict reposting, the Edinburgh cover retains copyright, and the arXiv record uses its non-exclusive distribution license. No general redistribution grant was identified for the other supplied copies. Repository licensing does not replace the papers' notices.

The four SSA/SLP/vectorizer manuscripts are recorded separately under `online_manuscripts` in that index. Their targeted full-text reviews used the linked author copies; I did not record local byte identities or redistribute those files.

## Recorded compiler adaptations

The [value-window experiment](../logs/neon-values-evidence.md) adds explicit value definitions, bounded nonadjacent integer scheduling, lifetime-based allocation and input pair/broadcast reuse. It preserves generic interior entries and exact-budget fallback; measured losses remain part of the evidence.

My [ELF execution experiments](../logs/elf-execution-evidence.md) and [decision record](../x8TA/docs/adr/0006-elf-regions-and-guarded-specialization.md) map selected paper mechanisms to code and ablations. The [guarded RW span experiment](../logs/rw-span-evidence.md) separately records permission specialization and its invalidation dependencies. The records distinguish adaptation from reproduction, include independent correctness checks and retain cases where fewer instructions did not improve elapsed time. The experiments do not reproduce the papers' full-system environments or benchmark speedups.
