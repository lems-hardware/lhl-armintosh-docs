# ELF execution and compiler evidence

**Platform:** Framework Laptop 13 Pro, Intel Core Ultra X7 358H, Linux x86-64; Clang 23.1.5, LLD 23.1.4 and QEMU user-mode TCG 11.1.4. Measurements are pinned to logical CPU 0 with the powersave governor. Core class, frequency, temperature and background load are not controlled.

**Coverage:** December 14, 2026. Fixed-address ARM64 ELF loading, larger guest RAM, demand translation regions, native cache-slot chaining, precise budgets, code invalidation and paper-guided compiler adaptations. Two complete qualification/timing rounds, user-mode hardware counters and fresh-process startup checks are recorded together.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Loader and execution architecture](#loader-and-execution-architecture)
- [Paper-to-experiment mapping](#paper-to-experiment-mapping)
- [Correctness coverage](#correctness-coverage)
- [Repeated native execution](#repeated-native-execution)
- [Compiler and region ablations](#compiler-and-region-ablations)
- [Hardware counter evidence](#hardware-counter-evidence)
- [Cold execution and persistent startup](#cold-execution-and-persistent-startup)
- [Translation cache footprint](#translation-cache-footprint)
- [Corrections and unsuccessful approaches](#corrections-and-unsuccessful-approaches)
- [Qualification limits](#qualification-limits)
- [Reproduction](#reproduction)
- [Evidence records](#evidence-records)

## Current result and limits

The [guarded RW span experiments](rw-span-evidence.md) extend this snapshot and use its selected configuration as the matched checked control.

I can load and execute Clang-built ARM64 checksum and insertion-sort ELF functions. The checksum fixtures use 256-byte, 64 KiB and 2 MiB working sets. The loader supplies segment permissions, zero-filled data and a guarded stack; the runtime discovers and compiles regions on demand, chains cached native entries and preserves exact exit state and instruction budgets.

The combined region/compiler configuration improves on the conservative basic-block prototype, but it does not establish a general lead over QEMU. Sorting is modestly ahead in the recorded native-entry comparison, while the three long checksum workloads remain behind. The earlier [bounded-loop results](optimization-evidence.md) and [control-flow kernels](execution-evidence.md) retain their own scope. Their speedups did not establish the performance of these compiled ELF workloads.

This remains a freestanding-function ABI and an admitted integer instruction slice. It does not implement Linux process startup/syscalls, dynamic linking, FP/NEON arithmetic, ARM64e, a guest MMU, multicore execution, bare-metal launch or macOS.

## Loader and execution architecture

`elf_image.py` validates little-endian AArch64 ELF64 ET_EXEC headers, load ranges, alignment, entry permissions and non-overlapping load pages. File tails and BSS are zero-filled. A configurable RW stack follows a guard page. The flat image span is limited to 64 MiB, with low-address constraints in the emitter. Dynamic/interpreter images are rejected.

The fixture ABI passes count/seed in X0/X1 and uses X30 as a reserved monitor return address. The QEMU file changes its ELF entry to a capture adapter; guest text and load segments are otherwise identical. The adapter restores the same CPU state before branching into the compiled C function. It is not translated by x8TA.

A translation region contains at most 32 instructions by default and may include conditional exits. Unconditional transfers, returns and the size bound terminate discovery. Cached entry PCs resolve through a checked native slot table. Resident code can settle state and tail-jump into another region without a Python dispatch round trip. Register assignments still differ between regions, so this is not cross-region register residency.

Ordinary RAM accesses check bounds and R/W permissions at both ends before touching memory. Guest stores to executable pages exit after committing the store, then invalidate overlapping translations before execution continues. Host permission/write APIs carry the same invalidation obligations. A W^X permission premise can omit separate executable-write tests; changing that premise clears all dependent regions. Bounds and R/W checks remain active.

See the [architecture decision](../x8TA/docs/adr/0006-elf-regions-and-guarded-specialization.md) for the ABI, refund rules, cache dependencies and maintenance boundaries.

## Paper-to-experiment mapping

| Source | Recorded adaptation | Boundary |
| --- | --- | --- |
| [Captive 2016, section 3.2.1](https://doi.org/10.1145/2996798) | Conditional-region growth, cached chaining and specialization of known operands. | Hosted flat-image experiments, not its virtual bare-metal environment. |
| [Captive 2020, section 2.3.2, Figures 9-10](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) | Zero-operand folding, commutative arithmetic, eligible LEA selection and register-compare/branch fusion. | Direct lowering experiments rather than a reproduction of its DAG compiler. |
| Captive 2020, section 2.3.3 | Five/six-host-GPR pressure ablation. | The allocator remains usage-ranked, not its live-range algorithm. |
| [AArch64 translation paper, 2019, introductory optimization discussion](https://doi.org/10.1145/3339186.3339192) | Guarded redundant-load forwarding, motivated by its repeated-access/alias-analysis optimization. | One selected 64-bit load destination, ordinary single-threaded RAM only; no FP translation claim. |
| [EXAMINER, sections 3-4](https://doi.org/10.1145/3503222.3507736) | Independent state/memory checks and explicit treatment of oracle failures. | Compiler and manually generated fixtures rather than a complete ASL-derived generator. |

I also tested an x86-shaped incoming-NZCV image. Lazy branches can consume that representation before the first guest flag writer, while a dirty tag preserves the untouched architectural record. ADD/SUB carry polarity remains explicit. This is my representation experiment; I do not attribute that exact encoding to a paper.

The forwarding experiment retains a successful load's address only while its destination still holds the value. Stores, destination writes and region exits kill it. An identical address can then reuse that value. Bounds checks precede the tag comparison, including the invalid-address sentinel case. Concurrent writers and MMIO would invalidate this proof and are outside the contract.

## Correctness coverage

Each complete run passes the following checks, with zero skipped cases or mismatches:

| Check | Coverage | Independent comparison |
| --- | ---: | --- |
| Added instruction programs | 208 programs × 16 states × 8 configurations = 26,624 generated-code records | Full QEMU record; Rust also agrees with QEMU on the 3,328 distinct inputs. |
| Compiled ELF inputs | Four fixtures × four counts × four seeds × thirteen configurations = 832 records | QEMU CPU/arena and Rust CPU/all RAM/remaining budget. |
| ELF budget prefixes | 364 | Rust full state, all RAM and remaining budget. |
| Permissions, faults, stack and invalidation | 147 | Rust image reference plus explicit invalidation assertions. |
| Existing bounded suite | 4,336 QEMU records, 59,800 entry/budget and 1,100 memory/SP/indirect checks per configuration | Four existing configurations requalified separately. |

The added corpus covers shifted arithmetic/logical instructions, CSEL, ADR/ADRP, logical immediates, indexed loads/stores, signed indices, all initial NZCV combinations and compare/branch conditions. Forwarding tests include destination changes, intervening aliasing stores, width changes and invalid addresses. Fault cases include a misaligned indirect target reached after consuming the final budget unit.

The ELF comparison checks every CPU field, including preserved FPCR/FPSR and vector state. QEMU captures arena bytes separately. Its capture code modifies its own stack, so that stack is excluded from the QEMU memory comparison; the Rust comparison includes the entire guest stack and RAM image. Independent Python models and native C check the algorithm result and full arena contents. Twenty-two Python tests and six Rust tests passed separately.

The [legacy regression record](evidence/2026-12-14-elf-legacy-regression.json) uses only 1,000 timing iterations to keep that regression bounded. Its timing fields are not performance evidence for this stage.

## Repeated native execution

The checksum rows use 20 million iterations; sorting initializes and sorts 256 elements once per sample. Each round retains seven rotated samples per backend after warmup. QEMU performs a full in-process warmup before timing. Native-linked throughput measures one resident native entry call; Python adapter time is recorded separately. Host-dispatch ablations include their monitor loop. All resets and output comparisons are outside these execution intervals.

QEMU uses internal monotonic timing around state restoration, guest execution and capture. Native C uses the same workload source and O1/scalar optimization settings, but its output contract is the C result/arena rather than the complete guest state. The short sorting result is specific to this snapshot protocol and host.

Repeat-round medians, in milliseconds:

| Workload | Native C | Basic-block prototype | Selected regions/compiler | Warm QEMU | QEMU / selected |
| --- | ---: | ---: | ---: | ---: | ---: |
| checksum-256b | 26.8123 | 60.7158 | 46.4324 | 41.6258 | 0.896x |
| checksum-64k | 28.7372 | 62.5797 | 48.3258 | 44.0772 | 0.912x |
| checksum-2m | 29.9997 | 69.8327 | 54.0124 | 45.6305 | 0.845x |
| sort-256 | 0.0089 | 0.1141 | 0.0374 | 0.0474 | 1.268x |

The native and QEMU baselines have different compiler lowering. No general 75%-native throughput result is established. The same-build comparison checks source, tool, binary, host, qualification and output identities before reporting repeat changes. No timing threshold is imposed on this powersave host. Raw medians moved by roughly 25-30% between these final rounds across native C, QEMU and x8TA. The relative sorting lead remained positive, but its size varied. This host-speed variation prevents treating either absolute timing as a controlled performance guarantee.

## Compiler and region ablations

Elapsed time divided by the selected configuration in the repeat round; lower is better:

| Configuration | 256-byte checksum | 64 KiB checksum | 2 MiB checksum | Sort |
| --- | ---: | ---: | ---: | ---: |
| Combined compiler adaptations | 1.000 | 1.000 | 1.000 | 1.000 |
| Without compiler adaptations | 1.021 | 0.988 | 1.011 | 1.287 |
| Without native-shaped flags | 1.049 | 1.049 | 1.008 | 1.013 |
| Without specialized selection | 0.992 | 0.975 | 0.989 | 1.051 |
| Five retained GPRs | 1.001 | 0.999 | 1.045 | 0.954 |
| Without load forwarding | 0.995 | 0.992 | 0.998 | 1.124 |
| Without register-compare fusion | 0.992 | 0.996 | 0.994 | 1.086 |
| Always test for executable writes | 1.143 | 1.148 | 1.154 | 1.135 |
| Per-instruction budget | 1.093 | 1.112 | 1.097 | 1.146 |
| 32-instruction regions, host monitor | 0.994 | 1.008 | 1.007 | 1.307 |
| 8-instruction regions, native links | 2.893 | 2.822 | 2.553 | 2.661 |
| Basic blocks, precise budget | 1.308 | 1.295 | 1.293 | 3.054 |

Compiler adaptations are not uniformly beneficial. In particular, fewer retired checksum instructions did not always mean fewer cycles. Disabling forwarding generates identical code for the checksum fixtures, which have no eligible repeated static load destination; differences between those timing rows are measurement variation. Sorting does generate different forwarding code.

The eight-instruction Python monitor case is measured separately at at most 100,000 checksum iterations, rather than interleaving long CPU measurements with millions of Python dispatches. Its raw samples, instruction count and host-resolution count are retained as `host_dispatch_microbenchmark`; they must not be divided by the 20-million-iteration rows. Resident native chaining reduces its need to return to Python to one call on the recorded paths.

## Hardware counter evidence

The optional Linux probe counts current-thread user cycles, instructions, branches and branch misses around the qualified native entry, including native chaining. Python, compilation, reset and kernel/hypervisor execution are excluded. Five samples per configuration preserve output hashes and exact remaining budgets. The recorded events were not multiplexed.

Median counts in millions, comparing regions without compiler adaptations against the combined compiler configuration:

| Workload | Base instructions | Selected instructions | Base cycles | Selected cycles |
| --- | ---: | ---: | ---: | ---: |
| checksum-256b | 1420.001 | 1340.001 | 200.535 | 208.414 |
| checksum-64k | 1420.262 | 1340.262 | 206.681 | 213.079 |
| checksum-2m | 1428.389 | 1328.389 | 234.118 | 241.545 |
| sort-256 | 1.445 | 1.121 | 0.221 | 0.172 |

On sorting, the combined compiler configuration reduced retired instructions by 22.4% and native cycles by 21.9% relative to the region baseline. Disabling load forwarding increased the work: forwarding reduced instructions by 5.3% and cycles by 8.5% in these samples. The checksum results retain their mixed cycle outcomes.

These counters support the effects of particular compiler paths rather than a general architectural speedup. Raw events include enabled/running times, branch counts and branch misses in the [counter record](evidence/2026-12-14-elf-counters.json).

## Cold execution and persistent startup

Fresh-process observations below pair an empty translation cache with a second process using the verified cache. Both must match the qualified CPU/arena hash. Cold means no saved translations, not a cold OS filesystem cache. These are single paired observations, not seven-sample startup distributions.

Process wall time in milliseconds, including Python startup/imports, loading, execution and JSON reporting:

| Workload | Selected cold | Selected cached | Basic blocks cold | Basic blocks cached |
| --- | ---: | ---: | ---: | ---: |
| checksum-256b | 137.62 | 98.77 | 230.19 | 108.85 |
| checksum-64k | 125.73 | 92.33 | 230.48 | 110.57 |
| checksum-2m | 143.16 | 112.22 | 262.95 | 122.26 |
| sort-256 | 203.73 | 45.73 | 472.10 | 49.53 |

The raw records also separate child load/reset/run from interpreter startup/output. The main execution report retains same-process fresh-adapter timings and compilation/loading components. Those same-process observations are not substituted for fresh-process persistent startup.

QEMU's process protocol writes a much larger verification snapshot. Its recorded process wall time therefore does not support a comparative application-startup speedup claim. Clang process construction and interpreter/adapter startup can dominate these small programs even when native execution is competitive.

## Translation cache footprint

Selected / basic-block configuration, for the recorded paths:

| Workload | Compiled regions | Native function bytes | Shared-library bytes |
| --- | ---: | ---: | ---: |
| checksum-256b | 1 / 4 | 6,111 / 3,780 | 11,096 / 22,848 |
| checksum-64k | 1 / 4 | 6,115 / 3,782 | 11,096 / 22,856 |
| checksum-2m | 1 / 4 | 6,109 / 3,780 | 11,096 / 22,856 |
| sort-256 | 5 / 13 | 23,763 / 10,578 | 48,392 / 72,496 |

Native function bytes include the optimized and precise entry paths but exclude other ELF sections. Shared-library bytes are disk footprint. Region growth reduces the number of library wrappers, while larger regions and the precise fallback increase native code size. The report separately records the guest buffer and native slot-table sizes. Resident cache RSS, eviction, concurrent reclamation and long-running code churn remain unqualified.

## Corrections and unsuccessful approaches

- The basic-block/per-instruction prototype was correct but slower. Its source-equivalent configuration remains in both final rounds rather than presenting only the winning paths.
- Short exploratory checksum timings were replaced by 20-million-iteration runs. An apparent near-parity large-memory result was not accepted as a broad QEMU win.
- Python monitor overhead affected the short sorting measurement. The final reports preserve both native-entry timing and adapter timing, with cold/fresh-process measurements kept separate.
- A zero-budget misaligned indirect target initially reported budget exhaustion. Fetch alignment now precedes that decision; dedicated cases check the committed target PC and remaining budget.
- Fewer instructions did not uniformly improve cycles or elapsed time. Register-count, flag representation, selection, forwarding and comparison-fusion ablations remain recorded.
- None of the full-system MMU papers' speedups is applied to this flat-image user-mode experiment. It does not exercise ARM guest page-table walks or hardware-assisted shadow mappings.

## Qualification limits

The loader accepts a bounded fixed-address image with a freestanding-function ABI. Only the recorded instruction slice and algorithms are qualified; arbitrary Linux ELF processes, dynamic/TLS startup, guest syscalls and general compiler output remain unsupported. CPU/RAM recovery is checked, but ARM exception syndromes, exception delivery and privilege transitions are not implemented.

The permission model uses 4 KiB units in a flat arena; it does not qualify ARM 16 KiB page tables. Load forwarding and permission specialization depend on single-threaded ordinary RAM and host changes through the adapter APIs. Multicore, MMIO, asynchronous mutation, FP/NEON arithmetic, atomics, ARM64e, full-system Linux, bare metal and XNU remain separate qualification work.

## Reproduction

From `x8TA`, with Rust/Cargo, Clang, LLD and QEMU available:

```sh
cargo build --locked
cargo test --locked
python3 -m unittest discover -s tests -v
python3 tools/elf_suite.py --iterations 20000000 --repeats 7 --output results/elf-suite-qualified.json
python3 tools/elf_suite.py --iterations 20000000 --repeats 7 --output results/elf-suite-repeat.json
python3 tools/compare_elf.py results/elf-suite-qualified.json results/elf-suite-repeat.json
python3 tools/profile_elf.py --qualification results/elf-suite-qualified.json
python3 tools/elf_startup.py --qualification results/elf-suite-qualified.json
python3 tools/execution_suite.py --iterations 1000 --repeats 3 --output results/elf-legacy-regression.json
```

Tool overrides and an allowed `--cpu` can be supplied. PMU denial is explicitly recorded if counters are unavailable. The comparator optionally accepts `--max-regression-percent` for controlled-host gating and refuses changed evidence identities. The CI template includes a reduced-work ELF run; it remains a template, not an observed GitHub Actions result. Compiler changes can expose unsupported instructions and must be requalified.

## Evidence records

- [ELF qualification and timing round](evidence/2026-12-14-elf-execution.json).
- [Complete repeat](evidence/2026-12-14-elf-execution-repeat.json).
- [Qualified hardware counters](evidence/2026-12-14-elf-counters.json).
- [Fresh-process cold and persistent startup](evidence/2026-12-14-elf-startup.json).
- [Bounded-engine regression](evidence/2026-12-14-elf-legacy-regression.json).

Reports retain source/tool/guest-binary identities, ELF build commands, generated instruction words and cache keys, raw samples, output hashes and qualification counts. Private build directories retain generated assembly, library manifests and verified library hashes. Source papers are linked rather than redistributed.
