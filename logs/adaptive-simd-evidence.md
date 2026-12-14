# Operand-driven SIMD packing evidence

**Platform:** Intel(R) Core(TM) Ultra X7 358H; Linux x86-64, logical CPU 0, powersave governor. Core class, frequency, temperature and background load remain uncontrolled.

**Coverage:** December 14, 2026; mixed individual/paired SIMD allocation, operand-driven partner discovery, complete-state qualification and two benchmark rounds.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Pair selection and lowering](#pair-selection-and-lowering)
- [Correctness coverage](#correctness-coverage)
- [Repeated benchmark results](#repeated-benchmark-results)
- [Counters and construction costs](#counters-and-construction-costs)
- [Rejected approach and limitations](#rejected-approach-and-limitations)
- [Reproduction and evidence](#reproduction-and-evidence)

## Current result and limits

I replaced the neighbor-only restriction in an opt-in mode with operand-driven partners and mixed XMM/YMM residency. The existing defaults, fixed-pair mode and old selector remain available as controls. The ten synthetic workloads include the five published fixtures, renamed pressure/memory fixtures, mixed-width work and a shared-source fallback case. Results below concern these streams, not general applications or macOS.

Across two matched rounds, adaptive allocation reaches **3.66–3.68x the old policy's throughput on renamed 28-vector pressure**, **1.47–1.56x on renamed 32-vector pressure**, **1.68–1.70x on mixed-width work** and **1.20–1.22x on the unpaired fixture**. Streaming is unchanged. Canonical paired/pressure cases show little additional gain over the existing policy.

The pressure-fixture emission observations are roughly **60–100 ms**, including planning and both generated functions. These warm-loop wins do not establish faster startup or a benefit for short-lived regions. The mode remains opt-in.

## Pair selection and lowering

[Liu et al., sections 3.2 and 3.4](https://doi.org/10.1145/3301488) motivate grouping compatible operations and accounting for packing/unpacking. My bounded search builds consistent partner/orientation constraints from adjacent compatible operations, considers individual and connected-component proposals, and compares a weighted body-cost estimate. It does not implement the full saSLP use-definition graph, live-range allocator, runtime memory versioning or gathers over guest RAM.

A region can retain individual XMM values alongside two-vector YMM groups. Partners can have arbitrary guest register numbers; the renamed 28-vector fixture, for example, retains V0/V21 as a pair. Ordinary half-width operations on retained single values use direct three-operand lowering with explicit upper clearing. All paired units remain resident. Components can be trimmed so excess values use individual lowering instead of wide state-buffer spills. Guest memory operations are not reordered or fused.

The precise path remains unfused and every second instruction retains its own entry. Mixed state settles on fault, code-write exit, native transfer and return. [ADR 0010](../x8TA/docs/adr/0010-operand-driven-simd-packing.md) describes the admission, feature and cost-model boundaries.

| Mode | Purpose |
| --- | --- |
| SSE2 / AVX128 | Published retained 128-bit controls |
| Fixed pairs | Published forced packing |
| Old policy | Published static selector between SSE2 and fixed pairs |
| Adaptive, no pairing | Improved individual-register lowering, including half-width operations |
| Adaptive | Operand-driven mixed allocation, pairing and selective fusion |

The benchmark loads both the emitter and planner from commit `5973e88`. Every published control must retain its exact generated assembly for the current guest words. Register renaming changes vector operands only; GPRs, memory layout and loop structure are preserved. QEMU uses `max,sve=off`, retaining the corrected NEON128 contract from the [earlier experiment](simd-packing-evidence.md).

## Correctness coverage

| Check | Coverage |
| --- | ---: |
| Guest programs | 312 |
| Rust/QEMU full records | 4,992 |
| Native/QEMU records across the two adaptive modes | 9,984 |
| Every-entry/budget records against Rust | 115,264 |
| Inherited paged records | 1,152 |
| Additional mixed-state fault/retirement records | 674 |

The new modes receive the full qualification matrix. Added cases cover arbitrary partner order, every admitted arithmetic lane width, twenty seeded register permutations, overlapping instruction candidates, forward dependencies, half-width overwrites, aliased vector RAM and direct branch entry into a fused pair's second instruction. Additional paged checks exercise paired and individual values in the same region before a later fault, permission failures and executable vector-store retirement. No case is skipped.

Each benchmark also receives independent Rust/QEMU/native loop-state comparisons at counts 1, 3 and 17 for every mode. Every long native timing and counter sample must match QEMU's full architectural record and RAM. The frozen controls receive those workload checks in addition to assembly-identity validation; they are not described as newly passing the adaptive every-entry matrix.

## Repeated benchmark results

Twenty million iterations, seven samples per mode, one warmup, rotated order, two rounds. Native timing includes one generated entry, budget handling and full state settlement; construction and buffer reset are excluded. QEMU uses an in-process warmup and guest clock interval including restoration/capture, excluding process startup. The long loops amortize the different entry/timer overheads.

Second-round medians:

| Workload | SSE2 ms | AVX128 ms | Fixed ms | Old policy ms | Adaptive without pairing ms | Adaptive ms | QEMU ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| paired | 12.458 | 12.347 | 11.531 | 11.240 | 12.243 | 11.382 | 56.878 |
| pressure28 | 80.883 | 80.477 | 20.307 | 20.278 | 80.815 | 20.315 | 178.843 |
| pressure32 | 83.549 | 83.313 | 64.057 | 64.296 | 83.796 | 62.810 | 199.518 |
| singletons | 22.646 | 22.666 | 135.703 | 23.255 | 19.639 | 19.014 | 58.530 |
| streamed | 44.984 | 44.229 | 77.445 | 44.213 | 44.356 | 44.181 | 188.508 |
| permuted-pressure28 | 74.751 | 74.230 | 198.421 | 74.290 | 74.343 | 20.299 | 178.174 |
| permuted-pressure32 | 99.953 | 101.429 | 219.866 | 99.837 | 100.084 | 64.170 | 200.521 |
| permuted-streamed | 44.577 | 44.367 | 110.906 | 44.436 | 44.318 | 44.251 | 188.382 |
| mixed | 50.386 | 49.992 | 31.985 | 31.888 | 50.190 | 19.002 | 105.167 |
| shared-operand | 12.122 | 11.924 | 39.026 | 12.006 | 11.961 | 12.084 | 48.610 |

Ratios above one indicate higher adaptive throughput. The old policy is the previously published selector, not forced packing. The full timing table also retains both 128-bit controls; a policy improvement is not automatically an improvement over the best individual control.

| Workload | Old policy/adaptive round 1 | Old policy/adaptive round 2 | Fixed/adaptive round 1 | Fixed/adaptive round 2 | Retained paired groups | Retained single values |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| paired | 0.979x | 0.988x | 0.979x | 1.013x | 3 | 0 |
| pressure28 | 1.004x | 0.998x | 1.008x | 1.000x | 14 | 0 |
| pressure32 | 1.036x | 1.024x | 1.040x | 1.020x | 14 | 0 |
| singletons | 1.202x | 1.223x | 7.028x | 7.137x | 0 | 6 |
| streamed | 1.011x | 1.001x | 1.842x | 1.753x | 0 | 4 |
| permuted-pressure28 | 3.682x | 3.660x | 9.826x | 9.775x | 14 | 0 |
| permuted-pressure32 | 1.473x | 1.556x | 3.424x | 3.426x | 14 | 0 |
| permuted-streamed | 0.998x | 1.004x | 2.484x | 2.506x | 0 | 4 |
| mixed | 1.701x | 1.678x | 1.706x | 1.683x | 6 | 4 |
| shared-operand | 1.008x | 0.994x | 3.268x | 3.230x | 0 | 3 |

Canonical and renamed fixtures are synthetic tests of pairing sensitivity, not different compiled applications. The original five streams are retained unchanged. All raw samples and MADs are published; small differences should be assessed against that dispersion. The small paired case measured about 1–2% below the old policy in these rounds. Streaming, renamed streaming and shared-source fallback emit exactly the retained AVX128 control assembly, so their small timing differences are not evidence of a new optimization. This experiment does not apply an automatic timing gate to an uncontrolled host.

## Counters and construction costs

Counters cover the current native thread in user mode, excluding kernel/hypervisor execution. Three samples per mode per round are retained. All counter events were available without multiplexing in both rounds; enabled/running times are retained with every event. The table uses second-round medians and compares the old policy with adaptive allocation.

| Workload | Old-policy instructions | Adaptive instructions | Old-policy cycles | Adaptive cycles | Old-policy text bytes | Adaptive text bytes | Adaptive emission ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| paired | 240,000,117 | 240,000,117 | 40,049,961 | 40,051,981 | 1763 | 1766 | 1.110 |
| pressure28 | 460,000,148 | 460,000,148 | 72,635,948 | 72,701,731 | 5631 | 5558 | 63.191 |
| pressure32 | 920,000,196 | 800,000,192 | 233,150,522 | 225,421,873 | 6376 | 6263 | 97.691 |
| singletons | 540,000,133 | 360,000,130 | 80,728,379 | 68,415,941 | 1848 | 1779 | 0.366 |
| streamed | 660,000,153 | 660,000,154 | 160,095,420 | 160,097,276 | 1969 | 1975 | 0.530 |
| permuted-pressure28 | 1,580,000,204 | 460,000,177 | 266,272,644 | 72,648,638 | 5679 | 5662 | 62.981 |
| permuted-pressure32 | 1,900,000,231 | 900,000,222 | 360,439,326 | 230,940,495 | 6409 | 6534 | 95.342 |
| permuted-streamed | 660,000,153 | 660,000,153 | 160,268,944 | 160,084,411 | 1969 | 1975 | 0.534 |
| mixed | 600,000,152 | 420,000,138 | 115,118,383 | 67,372,853 | 3435 | 3350 | 6.988 |
| shared-operand | 220,000,117 | 220,000,119 | 43,133,324 | 43,129,451 | 1109 | 1115 | 0.349 |

Text includes batched and precise functions. Emission measurements are individual construction observations, not a separate latency benchmark. The proposal search and arbitrary-pair entry/exit sequences cost more work than a fixed mapping; long warm loops do not qualify startup performance. A reduction in retired instructions does not by itself establish a speedup.

## Rejected approach and limitations

The first operand-driven preflight allowed split gathers/scatters for unretained arbitrary pairs. The renamed 32-vector case became slower than the old policy despite a favorable instruction-count estimate. I retained the [diagnostic record and source snapshots](evidence/2026-12-14-adaptive-simd-rejected-gathers.json) and excluded its short unpinned timings from accepted claims. A [complete first run with contiguous wide state operands](evidence/2026-12-14-adaptive-simd-rejected-wide-spills.json) then regressed the canonical 32-vector case despite correct results and fewer instructions. The delivered rule requires every pair to stay resident and includes trimmed alternatives. Both failed variants remain documented; neither is used to claim an improvement.

The cost estimate weights high-half shuffles but is not calibrated to this CPU. It omits dynamic path frequencies, true live-range interference, entry/exit amortization and some memory/latency effects. Shared-source operands currently fall back to individual lowering rather than synthesized broadcasts. Pair discovery still requires adjacent guest instructions. No guest memory operation is moved, and no full saSLP or general no-regression guarantee is claimed.

## Reproduction and evidence

From the x8TA directory, after building the Rust adapters:

```sh
cargo build --locked
python3 -m unittest discover -s tests -q
python3 tools/adaptive_suite.py --iterations 20000000 --repeats 7 --build-dir build/adaptive-qualified --output results/adaptive-qualified.json
python3 tools/adaptive_suite.py --iterations 20000000 --repeats 7 --qualification results/adaptive-qualified.json --build-dir build/adaptive-repeat --output results/adaptive-repeat.json
```

The harness verifies usable AVX2/YMM support before execution. The ELF adapter accepts `compiler_options={"simd_mode": "adaptive"}` with the existing caller-verified `host_features=("avx2",)` capability. `pack_fusion=False` selects individual-register lowering without pairing. Host-independent planning/emission does not inspect Linux CPU state. Defaults remain unchanged and the full suite has been run locally, not on GitHub CI.

[First round](evidence/2026-12-14-adaptive-simd.json) and [repeat](evidence/2026-12-14-adaptive-simd-repeat.json) retain exact source/tool/runner identities, guest instructions, plans, code sizes, all qualification cases and raw measurements.
