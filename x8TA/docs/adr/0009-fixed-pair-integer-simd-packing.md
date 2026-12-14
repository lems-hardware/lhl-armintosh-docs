# Fixed-pair integer SIMD packing

**Status:** Experimental opt-in implementation, December 14, 2026.

**Evidence:** [Packing qualification and benchmarks](../../../logs/simd-packing-evidence.md).

## Context

ARM64 exposes 32 128-bit vector registers. The current x86-64 emitter reserves two of the 16 SIMD registers for scratch work. One guest vector per host XMM register leaves 14 retained guest vectors; AVX2 can hold two guest vectors per retained YMM register. Packing also adds extraction and insertion work when an operation uses only one half.

[Liu et al., sections 3.2 and 3.4](https://doi.org/10.1145/3301488) describe combining compatible instructions and weighing data movement against register-capacity savings. Their implementation uses a combining graph, dependency analysis and a spill-aware cost model. This experiment implements a narrower adaptation and measures the parts independently.

## Decision

Keep the published state-based SSE2 output as the default. Add opt-in retained SSE2, retained 128-bit AVX, packed AVX2, and a static selector. Select up to 14 hot guest vectors for the unpacked controls. For packing, rank canonical guest pairs V0/V1 through V30/V31 by static use count and retain up to 14 pairs in YMM2–YMM15.

Combine adjacent 128-bit register-only instructions only when opcode/lane shape agrees, corresponding operands occupy the same ordered canonical pairs, all pairs are retained, and there is no forward data dependence. Do not combine or move memory operations. Keep the second instruction's label independently executable. The batched path prepays both instructions; a short budget settles state and enters an unfused precise path.

Use extraction/insertion to access individual halves without clobbering the partner vector. Preserve upper-half clearing for 64-bit guest operations. Load retained state on entry and settle it on every return, fault, code-write exit and precise fallback. Execute VZEROUPPER after settling AVX state and before returning or chaining.

Require an explicit caller-verified AVX2/OS-YMM capability for the Linux runtime's AVX modes, and include that requirement in persistent cache identity. The benchmark checks the capability using Clang's CPU dispatcher before executing AVX instructions. The emitter remains independent of OS feature detection.

## Consequences

The static selector compares estimated body instruction counts for retained SSE2 and packed output. It includes single-half operations and paired arithmetic, but does not model path frequencies, entry/exit cost, dependency latency, live-range interference or host-specific execution cost. It is an experimental heuristic, not the paper's allocator or a generally qualified policy.

The benchmark must separate retention, AVX encoding, wider capacity and pair fusion. Unpaired and memory-heavy cases remain in the record even if slower. A synthetic favorable layout does not establish an application speedup. General pair selection, memory versioning, gathers, FP arithmetic, cross-region vector allocation and multicore runtime qualification remain outside this decision.
