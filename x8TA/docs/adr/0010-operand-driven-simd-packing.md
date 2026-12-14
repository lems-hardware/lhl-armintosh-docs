# Operand-driven mixed SIMD packing

**Status:** Experimental opt-in implementation, December 14, 2026.

**Evidence:** [Adaptive packing qualification and benchmarks](../../../logs/adaptive-simd-evidence.md).

## Context

Fixed V0/V1-style pairing depends on architectural register naming. Packing every retained value also adds shuffle dependencies to unpaired operations and vector memory. The [fixed-pair experiment](../../../logs/simd-packing-evidence.md) measured these losses and left the mode opt-in.

[Liu et al., sections 3.2 and 3.4](https://doi.org/10.1145/3301488) motivate compatible-operation grouping and charging data movement against register-capacity savings. My implementation uses a bounded operand-constraint search, without the paper's complete use-definition graph, liveness allocator or memory versioning.

## Decision

Add `simd_mode='adaptive'`. Discover prospective partners from adjacent compatible register-only operations, reject forward data dependencies and duplicate destinations, and require consistent partner/orientation assignments across destination and source operands. Evaluate individual proposals and connected compatible components. Components let an entire profitable loop be considered when a single isolated pair would lose.

Allocate up to 14 retained units, each an individual XMM value or a two-value YMM group. Use non-adjacent guest-vector members when the operand constraints support them. Leave unrelated values independent. Score estimated body work with additional weight for high-half extraction and insertion. Directly lower half-width operations into retained single registers and clear their upper 64 bits.

Require every paired unit to remain resident. Split arbitrary gathers/scatters regressed in preflight, and contiguous wide state operands regressed the canonical 32-vector case in the first complete timing run. Include proposals trimmed to keep paired units resident; excess values use individual lowering. This is a conservative restriction, not a calibrated model of store forwarding or shuffle latency.

Keep every original instruction entry and the unfused precise-budget fallback. Settle all mixed single/paired state on faults, code-write exits and returns before VZEROUPPER. Guest memory operations retain their order and permission checks. The runtime requires the existing caller-verified AVX2/OS-YMM capability. Published fixed-pair, selector and retained controls must emit exactly their `5973e88` assembly in the benchmark.

## Consequences

This removes the architectural-neighbor requirement and supports mixed residency. It does not guarantee an improvement for every register naming or control-flow pattern. The model omits dynamic path weights, entry/exit cost, live-range interference and calibrated host latency. Shared-source broadcasts, non-adjacent instruction scheduling, guest memory fusion, FP arithmetic and concurrent runtime mutation remain outside this decision.

`pack_fusion=False` isolates the improved unpaired lowering without graph pairing. Defaults remain unchanged. Each accepted performance statement needs repeated matched-control timing and complete-state checks; instruction-count reductions alone are insufficient. Planner time and larger arbitrary-pair entry/exit sequences remain maintenance and startup costs.
