# Research papers and applicability

Collected through December 13, 2026. Some publisher PDFs were inaccessible; the initial review used accessible author manuscripts and institutional abstracts. This is a research map, not a claim that every paper has been fully reproduced or audited.

| Paper | Link | Relevance / boundary |
|---|---|---|
| Hardware acceleration of QEMU MMU for AArch64 on x86-64 full-system emulation, Poletaev et al., 2025 | [Original PDF](https://www.mathnet.ru/links/9231afd55920219bfc1d31381cf39acf/tisp1089.pdf), [record](https://www.mathnet.ru/eng/tisp1089) | Full text reviewed from the local PDF. Direct mappings, fault-driven fills and retained contexts; reduced address-space assumptions and workload-dependent regressions. |
| A Retargetable System-Level DBT Hypervisor, Spink et al., 2020 | [DOI 10.1145/3386161](https://doi.org/10.1145/3386161), [author manuscript](https://pure.st-andrews.ac.uk/ws/portalfiles/portal/276634237/Spink_2020_ACM_Trans._Comput._Syst_Retargetable_System_Level_AAM.pdf) | Captive, generated translation and host page-table control; execution engine uses a host VM. |
| BTMMU: An Efficient and Versatile Cross-ISA Memory Virtualization, Huang et al., 2021 | [DOI 10.1145/3453933.3454015](https://dl.acm.org/doi/epdf/10.1145/3453933.3454015) | Cross-ISA mapping limitations; includes a proposed hardware MMU extension. |
| Hardware-Accelerated Cross-Architecture Full-System Virtualization, 2016 | [DOI 10.1145/2996798](https://dl.acm.org/doi/epdf/10.1145/2996798) | Hardware virtualization facilities for memory, execution, I/O and interrupt overhead. |
| Translating AArch64 Floating-Point Instruction Set to the x86-64 Platform, 2019 | [DOI 10.1145/3339186.3339192](https://dl.acm.org/doi/epdf/10.1145/3339186.3339192) | LLVM-based FP translation reference; not a complete full-system runtime. |
| EXAMINER: Automatically Locating Inconsistent Instructions between Real Devices and CPU Emulators for ARM, 2022 | [DOI 10.1145/3503222.3507736](https://dl.acm.org/doi/epdf/10.1145/3503222.3507736) | Independent test generation and real-hardware differential checking. |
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
