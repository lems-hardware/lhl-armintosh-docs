# NEON value-window evidence

**Platform:** Intel(R) Core(TM) Ultra X7 358H; Linux x86-64, logical CPU 0, powersave governor. Core class, frequency, temperature and background load remain uncontrolled.

**Coverage:** December 14, 2026; integer NEON value definitions, lifetime-based allocation, bounded nonadjacent packing, independent qualification and two benchmark rounds.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Value representation and allocation](#value-representation-and-allocation)
- [Dependency-chain packing](#dependency-chain-packing)
- [Correctness coverage](#correctness-coverage)
- [Repeated benchmark results](#repeated-benchmark-results)
- [Counters and construction costs](#counters-and-construction-costs)
- [Rejected assumptions and maintenance](#rejected-assumptions-and-maintenance)
- [Reproduction and evidence](#reproduction-and-evidence)

## Current result and limits

I added two opt-in modes: `values` for value-lifetime allocation and `values-packed` for the same allocator with bounded packing. Neither replaces the existing defaults or retained-register modes. Every timing below uses five million guest loop iterations, seven measured samples after warm-up, rotated measurement order and a repeated round. These are thirteen synthetic streams, not applications or macOS.

**This does not establish a generally faster SIMD backend.** Unpacked allocation improves the interleaved-chain fixture by **1.054–1.127x** over the existing adaptive mode. Packed allocation is **0.968–0.997x** that control on the same fixture. Most other fixtures lose substantially against whole-region retention, including approximately 7.4x longer execution on renamed 28-vector pressure. The packed broadcast chain is about **15.6% slower than unpacked value allocation** in both rounds even though fewer instructions retire.

Packing improves the mixed-width fixture by **1.104–1.106x over unpacked value allocation**, but reaches only about **0.240x the existing adaptive mode's throughput**. That is a local improvement inside an inferior baseline, not an overall win. Pressure-fixture emission is much cheaper than the old search in these build observations; startup and warm throughput must be assessed separately.

## Value representation and allocation

Each pure integer NEON run has unique computed value IDs, explicit input identities and architectural live-outs. Sources refer to the version they actually read, including reads before a later architectural overwrite. Guest memory, scalar instructions, barriers and control flow end a run. Runs shorter than two instructions use generic lowering.

The allocator retains computed values and repeated inputs lazily in fourteen host units. Units can hold an XMM value or a two-value YMM group. A unit is released when all its members are dead. Under pressure, nearest remaining uses choose a victim. Live computed values spill into immutable per-value temporary stack slots; original inputs can reload from the unchanged state record. The stack frame is balanced before leaving the optimized body. D-width writes explicitly clear the upper 64 bits.

This follows the value-lifetime motivation of [SSA linear-scan allocation](https://doi.org/10.1145/1772954.1772979), but it is a next-use cache, not that paper's complete interval construction, splitting or resolution algorithm. Final architectural values remain live until window materialization, even when no later arithmetic reads them.

## Dependency-chain packing

The scheduler selects ready operations from a bounded dependency graph. It considers at most eight ready candidates within an eight-instruction distance, with compatible operation/width semantics and no unresolved data dependencies. ADD and bitwise operations can swap operands; SUB preserves order. It can pair instructions separated by unrelated NEON work and reuse paired results along a dependency chain. Repeated immutable input pairs and shared-source broadcasts can remain packed within the run.

[Liu et al.](https://doi.org/10.1145/3301488) motivate dependency grouping and charging packing against savings. [Look-Ahead SLP](https://doi.org/10.1145/3168807) motivates bounded commutative alignment. My implementation uses simpler direct alignment and ready-node hints, without their complete graph or lookahead algorithms. It emits both individual and packed alternatives and selects packing only when the full body has fewer instructions. It does not implement goSLP's ILP or lane-permutation optimizer.

The interleaved fixture combines ten nonadjacent ADD pairs around an unrelated XOR chain. Its optimized body falls from 39 to 30 instructions. The broadcast fixture combines twelve ADD pairs and constructs the input pair and splat once, reducing 29 body instructions to 19. These static reductions do not establish a timing benefit. Packing is rejected for the small paired, pressure, singleton, streaming and single shared-source fixtures. Rejected alternatives produce byte-identical assembly to the unpacked value mode on those fixtures.

## Correctness coverage

| Check | Coverage | Result |
| --- | ---: | --- |
| Python unit checks | 58 | Passed |
| Rust checks | 8 | Passed |
| Guest programs | 351 | Passed |
| Independent Rust/QEMU reference records | 5,616 | Zero mismatches |
| Native/QEMU records across both new modes | 11,232 | Zero mismatches |
| Every instruction entry and selected budgets | 364,384 | Zero mismatches |
| Inherited paged/fault comparisons | 1,152 | Zero mismatches |
| Additional mixed/fault/retirement comparisons | 674 | Zero mismatches |

The corpus includes twenty-four seeded random 50-instruction streams, overwritten values, duplicate sources, Q64/Q128 mixtures, genuine live-output pressure, ordinary atomics and all thirteen loop fixtures. The 674 additional comparisons include fresh executable-write retirement; both modes invalidate the translated region. All original labels remain independently enterable. Short budgets use the generic precise path; no optimized window executes partially. The existing segment budget is prepaid, and window results settle before a fault-capable operation, branch or transfer. Instruction-by-instruction PC publication disables window specialization.

The first complete qualification ran for the final source/tool identities. The second round reused its hash-checked checkpoint, repeated small Rust/QEMU loop comparisons and checked complete timed outputs. Qualification exposed an unused SSA result without a future-use entry in the initial eviction metadata; the fix and a random-pressure unit regression are included. There were no skipped architectural comparisons in the accepted runs.

## Repeated benchmark results

All cells are throughput ratios across the two rounds: **control elapsed time / candidate elapsed time**. Above 1 favors the candidate. QEMU uses `max,sve=off` to match the modeled NEON128 state, and its timer excludes process startup. Existing SSE2, AVX128, fixed-pair and adaptive controls must emit exactly their `50f8386` assembly, with both planners frozen in an isolated module directory.

| Workload | Adaptive / values | Adaptive / values-packed | Values / values-packed | QEMU / values-packed | Selected body |
| --- | ---: | ---: | ---: | ---: | --- |
| paired | 0.218–0.219x | 0.218–0.218x | 0.998–0.999x | 1.091–1.091x | single |
| pressure28 | 0.138–0.138x | 0.138–0.138x | 0.999–1.001x | 1.217–1.218x | single |
| pressure32 | 0.405–0.406x | 0.406–0.406x | 1.000–1.001x | 1.296–1.300x | single |
| singletons | 0.275–0.324x | 0.275–0.324x | 0.998–1.000x | 0.831–0.977x | single |
| streamed | 0.340–0.341x | 0.340–0.340x | 0.999–0.999x | 1.441–1.446x | single |
| permuted-pressure28 | 0.134–0.134x | 0.134–0.134x | 1.000–1.001x | 1.162–1.164x | single |
| permuted-pressure32 | 0.325–0.364x | 0.325–0.364x | 1.001–1.001x | 1.011–1.134x | single |
| permuted-streamed | 0.342–0.343x | 0.343–0.343x | 1.001–1.001x | 1.451–1.452x | single |
| mixed | 0.217–0.217x | 0.240–0.240x | 1.104–1.106x | 1.348–1.353x | packed |
| shared-operand | 0.257–0.258x | 0.257–0.258x | 1.000–1.000x | 1.019–1.027x | single |
| value-chain | 0.846–0.851x | 0.849–0.849x | 0.998–1.003x | 1.025–1.032x | single |
| interleaved-chains | 1.054–1.127x | 0.968–0.997x | 0.885–0.919x | 1.570–1.620x | packed |
| broadcast-chains | 0.653–0.653x | 0.565–0.565x | 0.865–0.865x | 1.213–1.213x | packed |

`values` and `values-packed` use the same generic precise body. When packing is rejected, their complete assembly hashes also match; small timing differences between those modes are measurement variation. Singleton and renamed 32-vector timings move noticeably between rounds, so the ranges are retained. This host does not support a strong automatic timing gate without additional environmental control.

## Counters and construction costs

The following are second-round medians of three user-thread PMU samples at five million iterations. All events were available without multiplexing in both rounds; raw enabled/running times are retained. Text bytes include `execute` and `execute_precise`. Emission includes planning and both functions, but excludes the external assembler/linker. Emission and construction observations are recorded per build, not qualified repeated startup benchmarks.

| Workload | Mode | Instructions | Cycles | Text bytes | Emission ms |
| --- | --- | ---: | ---: | ---: | ---: |
| mixed | adaptive | 105,000,124 | 16,844,601 | 3350 | 6.895 |
| mixed | values | 320,000,121 | 77,719,199 | 3872 | 0.706 |
| mixed | values-packed | 315,000,120 | 70,540,441 | 3876 | 0.969 |
| interleaved-chains | adaptive | 170,000,136 | 101,764,108 | 5056 | 1.811 |
| interleaved-chains | values | 250,000,126 | 96,362,585 | 6415 | 1.101 |
| interleaved-chains | values-packed | 205,000,128 | 105,021,345 | 6385 | 1.549 |
| broadcast-chains | adaptive | 165,000,123 | 65,400,342 | 4065 | 0.716 |
| broadcast-chains | values | 200,000,127 | 99,996,260 | 5267 | 0.909 |
| broadcast-chains | values-packed | 150,000,132 | 115,534,990 | 5233 | 1.097 |
| permuted-pressure28 | adaptive | 115,000,160 | 18,200,185 | 5662 | 62.139 |
| permuted-pressure28 | values | 695,000,141 | 143,986,030 | 6751 | 1.327 |
| permuted-pressure28 | values-packed | 695,000,140 | 143,982,818 | 6751 | 2.160 |

The broadcast case retires fewer instructions while consuming more cycles. It therefore rejects instruction count as a sufficient acceptance criterion. Window materialization also adds store/reload dependencies across loop iterations and additional output/spill traffic. The measurements do not isolate each dependency's exact latency, port pressure or forwarding behavior. They do not establish that AVX2 itself is inherently slower.

## Rejected assumptions and maintenance

- **A value IR automatically beats architectural retention:** rejected for most measured streams. Materializing all outputs at every run boundary is costly; a loop-carried host mapping is absent.
- **Fewer instructions guarantee a faster pack:** rejected by both chain fixtures. The cost model needs dependency, shuffle and spill evidence in addition to counts.
- **Pressure disappears after versioning:** rejected. Architectural live-outs create real pressure; the 28/32-vector streams spill 14/18 computed values in the selected individual bodies.
- **Broader search fixes inaccurate costs:** unsupported. [VeGen](https://doi.org/10.1145/3445814.3446692) reports that expanding its search can worsen results when its model misranks alternatives. My implementation does not reproduce VeGen.
- **An optimized run can replace every guest-PC entry:** rejected. Generic side entries and the precise fallback remain necessary for this execution contract.

[ADR 0011](../x8TA/docs/adr/0011-neon-value-windows.md) records the boundaries. Adding instructions requires auditing lifting, source widths, output clearing, ordering and recovery. The generic body, SSA lowering and packed lowering all need qualification. FP, saturation/QC updates, memory reordering, cross-window allocation, interval splitting, asynchronous guest interrupts and full-system execution remain outside this experiment. The pure lifting/scheduling code has no Linux dependency; the development adapter and generated function ABI retain their existing host assumptions.

## Reproduction and evidence

From `x8TA`, with Python, Rust, Clang, LLD and QEMU available:

```sh
python3 -m unittest discover -s tests -q
cargo test --quiet
python3 tools/value_suite.py --iterations 5000000 --repeats 7 --output results/values.json
python3 tools/value_suite.py --iterations 5000000 --repeats 7 --qualification build/values/qualification.json --build-dir build/values-repeat --output results/values-repeat.json
```

The suite checks usable AVX2 before executing native vector code. Qualification reuse requires identical source, tool and Rust-runner hashes and zero recorded mismatches/skips. The retained `50f8386` control commit is required locally. Both rounds check emitted assembly against the frozen controls and reject source changes during measurement.

- [First round](evidence/2026-12-14-neon-values.json)
- [Repeated round](evidence/2026-12-14-neon-values-repeat.json)
- [Selected window bodies and static plans](evidence/2026-12-14-neon-value-plans.json)
- [Implementation](../x8TA/tools/neon_values.py)
- [Qualification and benchmark harness](../x8TA/tools/value_suite.py)
- [Related full-text findings](../research/papers.md#full-text-findings)
