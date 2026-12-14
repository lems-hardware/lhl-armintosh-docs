# lhl-armintosh-docs

Research into running **ARM64 software, eventually ARM64 macOS, on x86-64 hardware**, using the Framework Laptop 13 Pro as the target platform.

**x8TA is the translation subsystem within this repository.** Its initial work covers source audits, execution architecture and a Linux-hosted correctness/performance harness. The wider Armintosh project will also need a boot environment, platform devices and hardware backends. I thought I'd just fork a project and go from there, but apparently I'm researching from actual academic papers...

**Platform:** Framework Laptop 13 Pro, Intel Core Ultra X7 358H, Linux x86-64 development host.

**Coverage:** Stage 1 source audits, execution experiments and research through December 14, 2026.

## Contents

- [Platform](#platform)
- [Current result and limits](#current-result-and-limits)
- [Research milestones](#research-milestones)
- [Initial performance evidence](#initial-performance-evidence)
- [Documentation and evidence](#documentation-and-evidence)
- [Research priorities](#research-priorities)
- [Project scope](#project-scope)
- [License](#license)
- [Related repositories](#related-repositories)
- [Credits](#credits)

## Platform

| Component | Hardware / tested environment |
| --- | --- |
| Laptop | Framework Laptop 13 Pro |
| Processor | Intel Core Ultra X7 358H, Panther Lake |
| Integrated graphics | Intel Arc B390 (Xe3), `8086:B082` |
| Wireless | Intel BE211 Wi-Fi 7 (CNVio3) |
| Development host | EndeavourOS, Linux `7.3.6-arch1-1`, x86-64 |
| Initial baseline compiler / linker | Clang 23.1.4 / LLD 23.1.4 |
| Optimized backend compiler / linker | Clang 23.1.5 / LLD 23.1.4 |
| Baseline emulator | QEMU user-mode TCG 11.1.4 |

The translation direction is **ARM64 to x86-64**. The goal is to retain ARM macOS components instead of depending on discontinued Intel macOS components. No macOS release has been booted by x8TA.

## Current result and limits

**Research status: Stage 1, December 14, 2026. Clang-built ARM64 checksum and insertion-sort ELF functions execute with larger RAM, demand regions, exact budgets and code invalidation. Guarded RW permission spans improve on the checked backend and exceed warmed QEMU throughput across four recorded fixtures in two complete rounds. These are single-threaded freestanding-function results; Linux process compatibility, full-system execution and macOS remain unimplemented.**

| Component | Status | Notes |
| --- | --- | --- |
| Anathema source audit | Source review and isolated tests recorded | 22 decoder/emitter tests pass; a known ignored emitter defect and PACGA mismatch were reproduced. |
| Stambha source audit | Source review and compiler tests recorded | 1,602 passed, 21 ignored; separate SM3/SM4 QEMU checks passed. Engine, shadow MMU and boot host remain unexecuted. |
| Linux baseline harness | Working in recorded run | Builds static x86-64 and ARM64 ELF workloads from the same C source. |
| Workload correctness | Verified for bounded fixtures | 96 backend comparisons against an independent Python model. This does not qualify arbitrary ARM instructions. |
| Baseline performance | Initial measurements recorded | Three workloads, seven samples per backend, 20 million iterations each, logical CPU 0. |
| Harness regression checks | Working in local tests | Twenty-four Python and six Rust tests cover acceptance, deliberate mutations, bounds and fault-state preservation. |
| CI workflow | Template prepared, not enabled | Covers harness tests, instruction comparisons and bounded native/QEMU workloads; no timing threshold on shared runners. |
| Host-independent design | Initial boundary established | Allocation-free `no_std` reference core; hosted I/O and RAM adapter are separate. Bare-metal portability is untested. |
| x8TA instruction reference / oracle | Expanded integer/address slice verified | 26,624 added-instruction comparisons; the earlier 271-program bounded suite is requalified separately. |
| Native optimization | Guarded permission specialization verified | Matched published control, independent state/RAM checks, two repeated timing rounds, PMU counts and permission-dependency regressions. |
| ELF loader and demand translation | Recorded checksum/sort functions execute | Fixed-address ELF64, guarded stack, larger RAM, native cache slots and invalidation; custom freestanding ABI. |
| Freestanding ARM64 execution | Compiled functions verified | Checksum and insertion-sort ELF entry functions match QEMU; Linux process startup and guest syscalls remain absent. |
| Broader workload baselines | Native/QEMU only | 2 MiB memory, indirect C calls, scalar FP, SIMD and uncontended atomics; 160 model comparisons per run. |
| FP, NEON, atomics and ARM64e | Not qualified | Preservation checks only for FP/vector state; no FP/NEON arithmetic or physical-hardware differential results. |
| Full-system ARM Linux / multicore | Not attempted | User-mode TCG measurements do not exercise guest page tables or system devices. |
| Bare-metal runtime / ARM XNU | Not attempted | No standalone runtime, macOS boot or release compatibility result. |
| B390 / BE211 integration | Future investigation | Prior Intel macOS hardware research is context, not ARM guest compatibility evidence. |

These results are specific to the recorded host and workloads. Source inspection, successful compilation, runtime checks and hardware qualification are recorded separately.

## Research milestones

- **Architecture exploration:** Compared full-system translation, application compatibility layers and a bootable execution monitor. The intended direction preserves ARM software and translates its execution on x86.
- **Early UEFI demonstration:** A separate three-instruction AOT prototype returned 42 in local x86 tests. Firmware launch was untested. That prototype is not the x8TA engine or evidence of macOS compatibility.
- **Research collection:** Gathered MMU, system-level DBT, floating-point, hybrid compilation and differential-testing papers. Their results are treated as experiment guidance rather than predicted x8TA speedups.
- **Source audits, December 13:** Pinned Anathema and Stambha; recovered Anathema's removed ARM implementation; identified reuse boundaries and limitations.
- **Baseline harness, December 13:** Built both ELF targets, passed 96 checksum comparisons and six initial harness tests, and recorded native/QEMU measurements with identities and raw samples.
- **Instruction reference, December 13:** Implemented the bounded host-independent semantic core and QEMU state oracle. Passed 2,176 comparisons, nine Python tests and six Rust tests; recorded historical Anathema runtime failures.
- **Control flow and broader workloads, December 14:** Qualified calls/returns and four dispatch/link configurations, measured construction/cache costs and executed a freestanding checksum image. See [execution evidence](logs/execution-evidence.md).
- **ELF execution and compiler experiments, December 14:** Executed compiled checksum and sorting functions, qualified permission/code invalidation, and measured paper-guided compiler adaptations with counters and fresh-process startup.
- **Guarded RW spans, December 14:** Specialized verified data permissions, tracked cross-page cache dependencies and repeated the published ELF/control comparison.

The [research log](logs/research-log.md) records the sequence and unresolved questions. Its entries are separate from the Intel Hackintosh project's attempt numbers.

## Initial performance evidence

| Workload | Native x86-64 median | ARM64 under QEMU median | QEMU/native elapsed ratio |
| --- | ---: | ---: | ---: |
| Integer arithmetic | 46.735 ms | 87.304 ms | 1.868x |
| Data-dependent control | 96.541 ms | 65.177 ms | 0.675x |
| 64 KiB memory working set | 36.267 ms | 81.089 ms | 2.236x |

These are **baseline workload measurements, not x8TA performance**. The ARM control path uses conditional selection while the x86 build uses a data-dependent branch. The difference prevents interpreting its ratio as pure translation overhead. A 75%-native throughput target remains an untested research question.

The [baseline evidence](logs/baseline-evidence.md) records timing scope, hashes, raw samples and limitations. QEMU is running in user mode; full-system MMU overhead is absent.

## Documentation and evidence

- [Technical findings](TECHNICAL-FINDINGS.md) - architecture, reuse decisions, research implications and open questions.
- [Source audits](SOURCE-AUDITS.md) - pinned implementation evidence and qualification limits.
- [Research log](logs/research-log.md) - dated milestones and unsuccessful or superseded approaches.
- [Baseline evidence](logs/baseline-evidence.md) - actual measurements and validation scope.
- [Guarded RW span evidence](logs/rw-span-evidence.md) - matched-control speedups, permission proof lifetimes, boundary regressions and code-size costs.
- [ELF execution and compiler evidence](logs/elf-execution-evidence.md) - compiled C functions, paper-guided adaptations, larger RAM, startup costs and failures.
- [Control-flow execution evidence](logs/execution-evidence.md) - broader repeated workloads, dispatch ablations, cache costs, freestanding execution and baseline-only instruction families.
- [Native optimization experiments](logs/optimization-evidence.md) - repeated improvements, hardware counters and rejected variants.
- [State-aware native execution](logs/state-codegen-evidence.md) - full-record correctness, checked memory and host-dispatch costs.
- [Code-generation benchmarks](logs/codegen-evidence.md) - specialized loop results, compilation costs and limits.
- [Instruction evidence](logs/instruction-evidence.md) - x8TA state comparisons and isolated upstream test results.
- [NEON value-window evidence](logs/neon-values-evidence.md) - value lifetimes, nonadjacent packing, input reuse and measured tradeoffs.
- [Adaptive SIMD evidence](logs/adaptive-simd-evidence.md) - operand-driven partners, mixed residency, matched controls and repeated benchmarks.
- [SIMD packing evidence](logs/simd-packing-evidence.md) - retained SSE2/AVX controls, fixed-pair AVX2, precision checks and repeated benchmarks.
- [Integer NEON and atomic evidence](logs/simd-atomic-evidence.md) - admitted SIMD/LSE functionality, ordering, faults and native shared-RAM smoke checks.
- [Research papers](research/papers.md) - bibliography and applicability notes.
- [x8TA subsystem](x8TA/README.md) - harness source, commands, architecture decision and development boundaries.

## Research priorities

1. **Correctness:** Expand the bounded instruction-state oracle to exception comparison and physical Apple Silicon. Record accepted cases and oracle failures explicitly.
2. **Execution design:** Choose a reusable decoder boundary, intermediate representation and host-service interface before selecting a permanent execution ABI.
3. **Measured optimization:** Compare custom code generation and LLVM, state retention across regions, linking, tiering and persistent caching with isolated experiments.
4. **Memory:** Qualify direct mappings, 16 KiB guest pages, permissions, invalidation and precise faults. Assess shadow paging and VMX/EPT without assuming either is a free speedup.
5. **Later integration:** Gate full-system Linux and multicore before bare-metal and macOS work. Investigate B390 graphics and networking after execution correctness and performance are established.

## Project scope

This repository holds Armintosh research documentation, evidence and the initial x8TA development harness. It is not a working ARM macOS distribution or installation guide.

Linux is the first development host. Host independence and eventual bare-metal execution are design goals. No Intel macOS components are used by the baseline, and no third-party translator implementation has been incorporated into x8TA.

The existing [lhl-hackintosh-docs](https://github.com/lems-hardware/lhl-hackintosh-docs) project concerns Intel macOS on this laptop. Its driver and compositor results do not transfer automatically to ARM macOS or this subsystem.

## License

Original material in this repository is covered by the [Creative Commons Attribution 4.0 International License](LICENSE), unless otherwise stated.

Third-party papers, source code and other materials retain their respective licenses. Anathema and Stambha code has been inspected but is not redistributed here. Any future code reuse must preserve the applicable notices and license terms.

## Related repositories

- [lhl-hackintosh-docs](https://github.com/lems-hardware/lhl-hackintosh-docs) - Panther Lake Intel macOS bring-up and hardware evidence.
- [lhl-be211-wireless](https://github.com/lems-hardware/lhl-be211-wireless) - experimental BE211 wireless research.
- [lhl-srcu-patch](https://github.com/lems-hardware/lhl-srcu-patch) - sleepable SRCU compatibility work.
- [lhl-userptr-patch](https://github.com/lems-hardware/lhl-userptr-patch) - host-import and userptr ownership research.

## Credits

- Anathema's contributors for the historical ARM translator, decoder/emitter and differential-testing reference.
- Tyler Smith's Stela and Garvit Surana's Stambha, with their contributors, for the translation, platform and graphics implementations examined here.
- The cited researchers for Captive, hardware-assisted MMU work, BTMMU, ARM floating-point translation, EXAMINER, Lasagne and Arancini.
- QEMU, LLVM/Clang, LLD and Python contributors for the baseline tools.
