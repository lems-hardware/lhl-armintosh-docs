# Research papers and applicability

**Scope:** System-level DBT, memory virtualization, floating-point translation and differential testing for x8TA.

**Coverage:** Research reviewed through December 14, 2026; applicability, full-text findings and linked implementation experiments.

## Contents

- [Review scope](#review-scope)
- [Paper collection](#paper-collection)
- [Experiments suggested by the collection](#experiments-suggested-by-the-collection)
- [Full-text findings](#full-text-findings)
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

## Experiments suggested by the collection

1. Measure demand-fill and invalidation costs separately from ordinary load/store throughput.
2. Compare retained contexts against rebuilding, including boot and application switching.
3. Define exact architectural state and exception recovery before cross-block optimization.
4. Compare a fast custom backend with a more expensive optimizing tier using identical inputs.
5. Add persistent optimized translations only with source, target, ABI and memory-regime identity checks.
6. Use independent references for instruction semantics, floating-point corner cases and atomics; shared implementation paths are not independent oracles.

Each experiment needs its own acceptance criteria and maintenance assessment. Published speedups cannot be multiplied together or assumed to apply to macOS.

## Full-text findings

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

## Recorded compiler adaptations

My [ELF execution experiments](../logs/elf-execution-evidence.md) and [decision record](../x8TA/docs/adr/0006-elf-regions-and-guarded-specialization.md) map selected paper mechanisms to code and ablations. The records distinguish adaptation from reproduction, include independent correctness checks and retain cases where fewer instructions did not improve elapsed time. The experiments do not reproduce the papers' full-system environments or benchmark speedups.
