# Guarded RW span evidence

**Platform:** Framework Laptop 13 Pro, Intel Core Ultra X7 358H, Linux x86-64; Clang 23.1.5, LLD 23.1.4 and QEMU user-mode TCG 11.1.4. Runs are pinned to logical CPU 0 with the powersave governor. Core class, frequency, temperature and background load remain uncontrolled.

**Coverage:** December 14, 2026. Paired qualification and repeated timing of permission-span specialization against the published checked ELF backend. Four existing guest/comparator binaries and the checked backend's generated-code identities are preserved.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Specialization and proof lifetime](#specialization-and-proof-lifetime)
- [Correctness coverage](#correctness-coverage)
- [Repeated execution](#repeated-execution)
- [Hardware counters](#hardware-counters)
- [Code size and rejected assumptions](#code-size-and-rejected-assumptions)
- [Reproduction](#reproduction)
- [Evidence records](#evidence-records)

## Current result and limits

I added a guarded fast path for an RW/non-executable span verified by the runtime. Two complete rounds improve on the checked backend across all four recorded ELF fixtures and exceed warmed QEMU throughput on those fixtures. This extends the [ELF execution experiments](elf-execution-evidence.md), where the checksum workloads still trailed QEMU.

The result is scoped to the existing single-threaded flat-RAM and freestanding-function contract. It does not establish a general QEMU lead, peak native throughput, Linux process compatibility or full-system/macOS performance.

## Specialization and proof lifetime

The runtime selects the largest currently RW/non-executable page run intersecting loaded writable ELF data. It records that span as a dependency of each compiled region that uses it. For a memory operation, a successful unsigned containment guard proves the complete access is inside that span. The fast path avoids repeated page-permission lookups; a miss uses the existing full checks.

Permission changes retire regions depending on the changed data pages, including translations whose code resides elsewhere. Ordinary data writes leave permission-only premises valid. Existing executable-write exits, native-slot invalidation and reset rules remain active. The proof requires exclusive runtime ownership of permission changes and entry lifetimes; concurrent mutation is unqualified.

[Captive 2016, section 3.2.1](https://doi.org/10.1145/2996798) and [Captive 2020, section 2.3.2](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) motivate specialization of known values during code generation. I adapted that principle to a verified permission regime with guarded addresses and explicit invalidation dependencies. This is not a hardware MMU or a reproduction of the papers' full-system environments. [ADR 0007](../x8TA/docs/adr/0007-guarded-rw-permission-spans.md) specifies the proof and its lifetime.

## Correctness coverage

Each complete round passes:

| Check | Coverage |
| --- | ---: |
| ELF CPU/arena and full-image comparisons | 128 across two configurations, four fixtures, four counts and four seeds |
| Exact ELF budget prefixes | 56 |
| Existing memory/fault/invalidation corpus | 147 per configuration, 294 total |
| Additional boundaries and dependency changes | 681 |

QEMU independently checks the CPU snapshot and arena contents. The Rust image adapter checks CPU state, every guest RAM byte and remaining budget. Python models and native C verify algorithm output and arena contents. The additional corpus covers 1/2/4/8-byte accesses, invalid and wrapping addresses, both sides of spans, unaligned page crossings, read-only/executable memory, data-permission revocation, ordinary writes and stack fallback faults.

The checked control must emit the same cache keys as the previously published configuration, and all guest/comparator binary hashes must match. The optimization therefore is not compared against a rewritten or degraded control. Both records fail on missing or mismatching evidence.

The existing bounded engine is also requalified separately: each of its four configurations passes 4,336 QEMU records, 59,800 entry/budget checks and 1,100 memory/SP/indirect-target checks. That regression uses only 1,000 timing iterations; its timing fields are not used here. Twenty-four Python tests and six Rust tests pass locally.

## Repeated execution

Both rounds use 20 million checksum iterations and a 256-element sorting run. Seven retained samples rotate checked, span-specialized, native C and QEMU backends after warmup. Native timing covers one resident native entry; reset and verification are excluded. QEMU performs a full in-process warmup before internal timing around restoration, execution and capture. Process wall time includes both guest executions and snapshot output and is recorded separately.

Repeat-round medians in milliseconds:

| Workload | Checked | RW span | QEMU | Native C | Checked / span | QEMU / span |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| checksum-256b | 63.7417 | 48.2505 | 55.2592 | 38.1055 | 1.321x | 1.145x |
| checksum-64k | 64.9888 | 48.6581 | 59.3266 | 39.1394 | 1.336x | 1.219x |
| checksum-2m | 73.4543 | 53.1150 | 63.6211 | 40.9270 | 1.383x | 1.198x |
| sort-256 | 0.0566 | 0.0434 | 0.0591 | 0.0117 | 1.303x | 1.362x |

The first round reports the same ordering. Raw samples and median absolute deviations remain in both records. The sorting control varies more than the long checksum runs, so its exact gain should not be treated as a hardware-independent constant. The native C comparison uses the same scalar workload source, not peak native code or an identical guest-state contract. These three checksums approach roughly 77-80% of that native C throughput in the repeat; the sorting ratio is much lower. No general 75%-native result is established.

The same-build comparator validates source, tool, binary, host, qualification and output identities before reporting timing changes. No performance threshold is imposed on this uncontrolled host.

## Hardware counters

Five user-only current-thread measurements per configuration preserve the qualified output hash and remaining budget. Native chaining is included; Python, reset, compilation and kernel/hypervisor execution are excluded. Recorded events are not multiplexed.

Instruction counts in millions, with reductions relative to the checked path:

| Workload | Checked instructions | Span instructions | Instruction reduction | Cycle reduction |
| --- | ---: | ---: | ---: | ---: |
| checksum-256b | 1340.001 | 1060.001 | 20.9% | 23.8% |
| checksum-64k | 1340.262 | 1060.205 | 20.9% | 25.0% |
| checksum-2m | 1328.389 | 1046.554 | 21.2% | 26.4% |
| sort-256 | 1.121 | 0.922 | 17.8% | 21.9% |

The counters support lower generated-code work rather than only a wall-clock difference. Branch counts and misses, enabled/running durations and the raw samples are retained in the [counter record](evidence/2026-12-14-rw-span-counters.json).

## Code size and rejected assumptions

Native function bytes, including the optimized and precise paths:

| Workload | Checked | RW span | Growth |
| --- | ---: | ---: | ---: |
| checksum-256b | 6,111 | 6,261 | 2.5% |
| checksum-64k | 6,115 | 6,265 | 2.5% |
| checksum-2m | 6,109 | 6,259 | 2.5% |
| sort-256 | 23,763 | 24,559 | 3.3% |

The fully checked path remains out of line, so faster common execution costs extra generated code. Accesses outside the chosen span also pay an additional guard before their existing checks. The stack fallback is qualified for correctness; no stack-heavy performance improvement is claimed.

Permission dependencies are deliberately coarse. A one-page change can retire code relying on a larger span even if that particular run did not touch the changed page. The native slot table must not dispatch a retired entry, and a saved raw host pointer must not be used after invalidation. Concurrent updates, MMIO, ARM guest page tables, multiple adaptive spans and cache eviction are not implemented.

Checking only code overlap would be incorrect: data R/W changes can invalidate a premise without altering any code page or the global W^X condition. The dependency cases explicitly test that failure mode. The range guard is valid only because the whole span was verified and mutations join the cache-invalidation protocol; it is not an unconditional permission-check removal.

The RW specialization is enabled by default for direct ELF runtime construction. The generic emitter keeps `rw_window=None`, and the earlier ELF harness explicitly selects the checked path to preserve its control. Both paths remain available.

## Reproduction

From `x8TA` with the published compiler/linker/QEMU binaries available:

```sh
cargo build --locked
cargo test --locked
python3 -m unittest discover -s tests -v
python3 tools/window_suite.py --iterations 20000000 --repeats 7 --output results/window-qualified.json
python3 tools/window_suite.py --iterations 20000000 --repeats 7 --output results/window-repeat.json
python3 tools/window_suite.py --compare results/window-qualified.json results/window-repeat.json
python3 tools/profile_window.py --qualification results/window-qualified.json
python3 tools/execution_suite.py --iterations 1000 --repeats 3 --output results/window-legacy-regression.json
```

Tool overrides and an allowed `--cpu` can be supplied. The matched-control experiment intentionally refuses a different toolset or changed guest/comparator binaries; a compiler upgrade requires a separately qualified control. `--max-regression-percent` optionally gates repeats on a controlled host. The existing CI template discovers the Python admission/comparison tests, but the full matched-tool experiment is recorded locally rather than claimed as an executed CI run.

## Evidence records

- [Complete qualification and first timing round](evidence/2026-12-14-rw-span.json).
- [Complete repeat](evidence/2026-12-14-rw-span-repeat.json).
- [Qualified hardware counters](evidence/2026-12-14-rw-span-counters.json).
- [Bounded-engine regression](evidence/2026-12-14-rw-span-legacy-regression.json).

Source/tool identities, exact matched-control lineage, guest binary hashes, generated instruction words, permission spans, cache keys, raw timings, output hashes and qualification cases are retained. Earlier negative ELF results remain in their historical records.
