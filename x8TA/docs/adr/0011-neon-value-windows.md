# NEON value windows and bounded dependency-chain packing

**Status:** Experimental opt-in implementation, December 14, 2026.

**Evidence:** [Value-window qualification and benchmarks](../../../logs/neon-values-evidence.md).

## Context

Architectural-register pairing assigns one layout to a guest register throughout a region. Computed values can have shorter lifetimes and different useful partners. The prior [operand-driven experiment](../../../logs/adaptive-simd-evidence.md) improves register-name independence but still lacks value lifetimes and nonadjacent scheduling.

[Liu et al.](https://doi.org/10.1145/3301488) motivate use-definition grouping and spill-aware costs. [Wimmer and Franz](https://doi.org/10.1145/1772954.1772979) describe SSA-based linear-scan allocation. [Look-Ahead SLP](https://doi.org/10.1145/3168807) motivates bounded commutative operand alignment. These are design references; my allocator is a small next-use cache, not the papers' complete algorithms.

## Decision

Add `simd_mode='values'` and `simd_mode='values-packed'`, requiring caller-verified AVX2 and OS YMM support. Keep all existing modes and defaults. Lift consecutive runs of at least two admitted pure integer NEON instructions into unique value definitions, explicit input values and architectural live-outs. Do not include guest memory, scalar instructions, barriers or control flow in a window.

Allocate computed values and repeated inputs lazily to 14 XMM/YMM units. Release a unit when both members are dead. Evict the unit with the furthest nearest remaining use; store live computed values in immutable per-value stack slots and reload inputs from the unchanged state record. Single-use inputs may remain memory operands. Clear the upper 64 bits after every D-width result. Materialize written architectural registers at the window boundary. Temporary stack frames use LEA to preserve host flags and are removed before leaving the window.

The packed mode considers compatible ready instructions within an eight-instruction distance and searches at most eight ready candidates. True dependencies use SSA identities, so an architectural overwrite cannot hide a dependency. ADD and bitwise operations admit operand swaps; SUB does not. Favor reusable result chains, reuse matching packed operands, and retain repeated immutable input pairs or broadcasts. Keep unrelated values as individual XMM values. Generate both packed and individual alternatives, accepting the packed body only when its complete instruction count, including spills and materialization, is smaller. This is a static estimate, not measured latency.

Place each optimized body out of line behind its original run-start label. The existing segment check prepays its instruction budget. Every interior instruction entry retains generic code, and short budgets use the instruction-precise fallback. Windows settle state before any guest access, fault-capable operation, branch, native transfer or code-write retirement. Disable value-window specialization when instruction-by-instruction PC publication is requested or batch budgets are disabled.

## Consequences

Value lifetimes and nonadjacent dependency chains are represented explicitly. Pair/splat construction can be amortized within a run. This is neither full saSLP nor general region optimization: there is no loop-carried host-register mapping, cross-window allocation, memory reordering, alias versioning, interval splitting, rematerialization of computed expressions, FP transformation or asynchronous guest-interrupt recovery.

Conservative window-boundary materialization can lose badly against a whole-region retained mapping, especially in short loops. Stack spills and packed shuffles can also lose despite fewer instructions. Both alternatives remain opt-in and need complete-state qualification and repeated timing. Maintaining a generic body increases code size; the new SSA analysis and lowering are additional code to qualify when instruction admission changes.
