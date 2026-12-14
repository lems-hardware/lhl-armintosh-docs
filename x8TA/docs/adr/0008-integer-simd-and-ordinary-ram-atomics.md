# Integer SIMD and ordinary-RAM atomics

**Status:** Accepted for the bounded Linux-hosted execution slice, December 14, 2026.

**Evidence:** [Qualification and limitations](../../../logs/simd-atomic-evidence.md).

## Context

The scalar reference and emitter preserved vector state without executing vector arithmetic. More aggressive SIMD allocation needs a checked architectural contract. Atomic instructions also need indivisible host operations and explicit ordering; separate scalar loads/stores cannot supply their native semantics.

## Decision

Admit integer NEON ADD/SUB and bitwise logic, D/Q unsigned-immediate memory access, naturally aligned LDAR/STLR, 32/64-bit LSE LDADD/SWP/CAS and DMB ISH/ISHLD/ISHST. Decode independently in the Rust reference. Use SSE2 and locked x86 operations in native output. Keep complete state settlement, exact budgets, bounds and permissions, including both permissions for read-modify-write and whole-range checks before a vector store.

Apply [CrossMapping's ordinary-memory partial-barrier mapping](https://www.usenix.org/conference/atc24/presentation/gao-chen), retaining MFENCE for full DMB. Also preserve [Arm RCsc ordering](https://support.arm.com/documentation/102336/0101/Load-Acquire-and-Store-Release-instructions) with a conservative trailing fence after STLR. Keep locked operations for every admitted LSE order variant. Elision of partial DMB is an emitter choice with a conservative-fence comparison mode.

Disable scalar forwarding and invariant-base analysis for extended blocks until those analyses model all new effects. Extend permission-span dependencies and executable-write retirement to the new stores. Reference memory backends may reject optional vector/atomic operations before modifying state; the current Rust adapters are serialized models.

## Consequences

This supplies a correctness foundation for the packing and spilling ideas in [Liu et al.](https://doi.org/10.1145/3301488), rather than implementing that allocator or claiming its performance. SSE2 is sufficient for the admitted operations and does not require an AVX2 host. Current vector values are loaded/stored through the state record without a retained SIMD allocation policy.

Exclusive monitors, byte/halfword and pair LSE, FP/saturating arithmetic, MMIO, architectural fault syndromes and concurrent runtime mutation remain unqualified. The two-thread native-entry smoke test does not qualify the runtime's cache or memory-management APIs. Further mappings must preserve fault reconstruction, RCsc ordering and permission-dependency lifetimes; changes need independent state and concurrency evidence.
