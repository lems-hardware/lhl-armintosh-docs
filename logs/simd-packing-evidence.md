# Integer SIMD packing evidence

**Platform:** Intel(R) Core(TM) Ultra X7 358H; Linux x86-64, logical CPU 0, powersave governor. Core class, frequency, temperature and background load remain uncontrolled.

**Coverage:** December 14, 2026; fixed-pair AVX2 integer SIMD, retained-register controls, complete-state qualification and two timing rounds.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Implementation and paper boundary](#implementation-and-paper-boundary)
- [Correctness coverage](#correctness-coverage)
- [Repeated benchmark results](#repeated-benchmark-results)
- [Counters and code size](#counters-and-code-size)
- [Failures and maintenance costs](#failures-and-maintenance-costs)
- [Reproduction and evidence](#reproduction-and-evidence)

## Current result and limits

I added opt-in register retention, two guest vectors per host YMM register, and fusion of compatible adjacent register-only operations. The published SSE2 state path remains the default. The results below compare fixed synthetic guest instruction streams; they do not establish a general application speedup, peak native throughput or performance on another CPU.

The clearest result is the 28-vector pressure kernel: packed execution reaches **2.95–4.05x the throughput of the faster retained 128-bit control**, with **70.9% fewer retired instructions than retained SSE2**. Forced packing loses on unpaired and streamed-memory work; the static selector chooses SSE2 for those cases. Smaller paired/32-vector timing gains remain uncertain because dispersion is material.

A later [operand-driven experiment](adaptive-simd-evidence.md) extends partner selection and mixed residency. The fixed-pair results below remain their own qualification and timing record.

## Implementation and paper boundary

[Liu et al., sections 3.2 and 3.4](https://doi.org/10.1145/3301488) motivate combining compatible operations and charging packing/unpacking against register-capacity savings. My adaptation fixes pairs to adjacent architectural registers, ranks them by static use count and retains up to 28 guest vectors in 14 YMM registers. It does not implement the paper's combining graph, general register pairing, interference-based spill model, memory reordering/versioning, gather synthesis or FP arithmetic.

Each individual-half update preserves its partner. A successful fused operation executes both precharged guest instructions; the second label remains available for arbitrary entry. Short budgets use an unfused precise path. Every fault and exit settles retained vectors before VZEROUPPER. The Linux runtime requires a caller-verified AVX2/OS-YMM capability; the harness verifies it before executing generated AVX. [ADR 0009](../x8TA/docs/adr/0009-fixed-pair-integer-simd-packing.md) records the contract.

| Mode | Purpose |
| --- | --- |
| State SSE2 | Published per-operation state-buffer control; assembly identity checked against commit `1da7606` |
| Retained SSE2 | Up to 14 guest vectors in XMM registers; in-place and memory-operand lowering |
| Retained AVX128 | Same 14-vector capacity with VEX three-operand operations |
| Packed, no fusion | Up to 28 guest vectors; individual-half operations expose insertion/extraction costs |
| Packed, fusion | Same capacity plus adjacent compatible 256-bit operations |
| Static selector | Chooses retained SSE2 or packing using estimated body instruction counts |

The selector omits entry/exit cost, dynamic path weights and host latency. It is a tested experimental heuristic, not a calibrated implementation of the paper's cost model. No mode is enabled globally by these timings. The [QEMU baseline diagnostic](evidence/2026-12-14-simd-packing-qemu-baseline.json) shows native SIMD arithmetic in both CPU configurations, but 60 YMM-related trace lines with `max` and none with SVE disabled for the one-iteration pressure fixture. Full CPU/vector/RAM outputs agree. Wider SVE clearing is absent from the x8TA state contract, so `max` timing ratios are excluded.

## Correctness coverage

| Check | Complete run |
| --- | ---: |
| Guest programs | 278 |
| Rust/QEMU full records | 4,448 |
| Native/QEMU full records across six modes | 26,688 |
| Entry/budget records against Rust | 246,528 |
| Paged state/RAM/budget records | 3,456 |

The corpus includes the prior NEON/atomic programs, packed dependency chains, every admitted arithmetic lane width, upper guest registers, 64-bit upper clearing, operand overlap, branch entry into a second fused instruction and aliased vector memory. Every instruction entry and multiple budgets are compared with independent Rust executions. Paged tests vary permissions, wrapping addresses and linking, exercising both two-word regions and same-region faults after packed arithmetic. No record is skipped.

Each timing workload also receives Rust/QEMU/native loop-state checks at counts 1, 3 and 17. Every long timing and counter sample must match QEMU's complete final CPU/vector/RAM record. Timing validation is not inferred from a checksum alone.

## Repeated benchmark results

Fifty million guest loop iterations, seven samples per mode per round, one warmup, rotated mode order and CPU affinity. Native timings cover one generated entry including dispatch, budget handling and state settlement; construction/reset are excluded. QEMU uses `-cpu max,sve=off` to match the NEON128 state contract with an in-process warmup and a guest clock interval including state restoration/capture. Process startup is excluded from the throughput ratio. These long kernels amortize the differing entry/timer overheads.

Workloads cover paired arithmetic, 28/32 live guest-vector pressure, unpaired half-width operations, and sequential aliased vector loads/stores. Canonical register pairing intentionally favors this prototype on the paired cases.

| Workload | State SSE2 ms | Retained SSE2 ms | AVX128 ms | Packed without fusion ms | Packed ms | Selector ms | QEMU ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| paired | 287.866 | 46.187 | 44.917 | 352.470 | 41.809 | 42.229 | 211.460 |
| pressure28 | 258.228 | 202.864 | 202.802 | 525.777 | 50.048 | 46.178 | 457.633 |
| pressure32 | 320.288 | 220.677 | 223.573 | 612.941 | 176.374 | 170.866 | 544.825 |
| singletons | 186.836 | 55.449 | 54.672 | 329.553 | 329.435 | 55.119 | 142.167 |
| streamed | 322.283 | 109.877 | 109.342 | 328.482 | 191.066 | 109.105 | 465.809 |

Ratios above one indicate higher packed throughput. The retained control is the faster of retained SSE2 and AVX128 in each round.

| Workload | Retained/packed round 1 | Retained/packed round 2 | QEMU/packed round 1 | QEMU/packed round 2 | Selector choice |
| --- | ---: | ---: | ---: | ---: | --- |
| paired | 1.047x | 1.074x | 4.906x | 5.058x | packed |
| pressure28 | 2.945x | 4.052x | 6.755x | 9.144x | packed |
| pressure32 | 1.068x | 1.251x | 3.147x | 3.089x | packed |
| singletons | 0.185x | 0.166x | 0.432x | 0.432x | sse2 |
| streamed | 0.556x | 0.572x | 2.356x | 2.438x | sse2 |

Packed timing MAD reaches 23.3% in the first 32-vector trial and 13.4% in the repeated small paired trial. The 4.7–7.4% paired medians do not establish a resolved speedup, and the 32-vector result is less consistent than the 28-vector gain. Instruction reductions alone do not establish elapsed-time gains.

All raw samples, MADs, input/output hashes, generated-code identities and construction times are retained. The full first round establishes the saved qualification checkpoint; the second reuses the first round's exact qualification identities and repeats the small independent workload checks.

## Counters and code size

Counters cover the current native thread in user mode, excluding kernel/hypervisor work. Three samples per mode are retained in each round. All events were available without multiplexing in both rounds. Counts below are second-round medians.

| Workload | Retained SSE2 instructions | Packed instructions | Retained SSE2 cycles | Packed cycles | SSE2 code bytes | Packed code bytes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| paired | 750,000,145 | 600,000,134 | 107,952,444 | 100,097,428 | 1745 | 1818 |
| pressure28 | 3,950,000,406 | 1,150,000,186 | 727,711,690 | 181,878,702 | 5667 | 5720 |
| pressure32 | 4,750,000,349 | 2,300,000,301 | 753,441,919 | 582,632,088 | 6397 | 6465 |
| singletons | 1,350,000,170 | 1,800,000,452 | 201,303,945 | 1,207,334,047 | 1848 | 1887 |
| streamed | 1,650,000,221 | 1,750,000,309 | 400,416,731 | 700,110,622 | 1969 | 2002 |

Code size includes both batched and precise functions. Retention adds entry/exit synchronization, and packing adds individual-half manipulation in the precise fallback. This code-size/construction tradeoff remains relevant even when a long loop improves.

## Failures and maintenance costs

An initial fused layout jumped over the independent-entry body of the second instruction on every pair. Moving that body out of the hot path removes the extra executed branch. The [development diagnostic](evidence/2026-12-14-simd-packing-rejected-layout.json) retains the discarded layout with short, unpinned preflight samples and source snapshots; it is excluded from accepted throughput claims. A benchmark mnemonic typo was also corrected before the delivered qualification.

An initial persistent-cache identity used a Python tuple for the AVX2 requirement. JSON decoded it as a list, so a verified cache hit was rejected. The requirement is now serialized as a list, and repeated paged compilation qualifies reuse. An early development trial using the old identity was discarded; only the stable-source qualification is published.

Forced packing is deliberately retained even where it loses to an unpacked control. Individual-half operations incur insertion/extraction overhead; larger capacity alone does not ensure a win. The no-fusion mode isolates this cost. The static selector can avoid some such cases, but its omitted latency/path/entry costs prevent treating its choice as universally optimal.

The scalar-only compiler path and the default SIMD state path remain unchanged for the benchmark controls: each state-mode assembly hash must equal the pinned published emitter. Optimized modes remain opt-in, with required-feature identity included in their persistent cache keys. Concurrent runtime/cache mutation is not qualified.

## Reproduction and evidence

From the x8TA directory, after building the Rust adapters and checking host AVX2 support:

```sh
cargo build --locked
python3 -m unittest discover -s tests -q
python3 tools/packing_suite.py --iterations 50000000 --repeats 7 --build-dir build/packing-qualified --output results/packing-qualified.json
python3 tools/packing_suite.py --iterations 50000000 --repeats 7 --qualification results/packing-qualified.json --build-dir build/packing-repeat --output results/packing-repeat.json
```

The harness requires Linux, Clang/LLD, qemu-aarch64, libc and an x86-64 host whose CPU dispatcher confirms usable AVX2/YMM state. Optional PMU errors are recorded rather than silently dropping counter samples. Use distinct build/output paths for concurrent runs.

[Qualification checkpoint](evidence/2026-12-14-simd-packing-qualification.json), [first round](evidence/2026-12-14-simd-packing.json) and [repeat](evidence/2026-12-14-simd-packing-repeat.json) contain the source/tool/runner identities, complete qualification cases, native code sizes, plans and raw measurements.
