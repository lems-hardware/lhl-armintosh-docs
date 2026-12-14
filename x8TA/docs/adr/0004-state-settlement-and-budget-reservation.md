# ADR 0004: Deferred state settlement and budget reservation

**Date:** December 13, 2026.

**Status:** accepted for the bounded hosted backend.

Amends the eager implementation described in ADR 0003; its callable record ABI and exit statuses are unchanged.

## Contents

- [Decision](#decision)
- [Evidence and cost](#evidence-and-cost)
- [Academic context](#academic-context)

## Decision

The default emitter retains up to five usage-ranked guest GPRs in callee-saved host registers. NZCV is held as native flag bits plus the originating operation kind. Guest PC is known at each emitted instruction and is written at exits. Cached values and NZCV are settled before every return or precise-path tail call. The record may contain stale values during a native call; exclusive access is required. There is no asynchronous recovery or concurrent record observation.

Each straight-line run ending in a control-transfer instruction reserves its instruction budget once. If insufficient budget remains, the backend settles state and enters a generated native path with per-instruction checks. Thus short budgets retain the exact entry/exit behavior of the reference interpreter. Consumed instruction count is not an ABI output. An access failure exposes only the committed prefix, the faulting PC and status 2, even when a run had reserved more budget than the prefix consumed. There are no per-instruction callbacks.

An address calculation may be reused only when the guest base register is not written anywhere in the admitted program. Every access still performs its bounds check at the original instruction. The proof assumes the fixed ordinary-RAM window; it does not cover page-table changes, devices or concurrent memory writes.

Adjacent arithmetic/condition pairs may use live native flags on fallthrough. An alternate entry path evaluates the saved guest condition, so entering directly at the branch does not assume that its predecessor executed. ADD/SUB carry mapping differs and is handled separately. A LAHF capture option remains available for experiments but is disabled by default after its measured regression.

## Evidence and cost

The [optimization evidence](../../../logs/optimization-evidence.md) records 3,248 QEMU full-record comparisons, 98,592 reference entry/budget comparisons and 1,040 reference fault/SP comparisons per variant. All nine variants passed. Repeated timings demonstrate the optimized default beating QEMU on both tested kernels; the result is limited to those workloads and the admitted ISA subset.

The fast/precise function-body sizes total 979 and 1,429 bytes for these kernels, excluding alignment and shared-library overhead. The previous eager functions were 323 and 482 bytes. This duplicates code to preserve a precise cold path. Clang/LLD still assemble and link AOT; this is not an in-memory code encoder or a complete full-system execution engine.

## Academic context

- [Captive 2016, section 3.2.1 and Figure 4](https://doi.org/10.1145/2996798):
  register retention, avoiding guest-PC memory traffic, partial evaluation,
  native condition handling and direct block chaining.
- [Captive 2020, sections 2.3.2–2.3.3](https://doi.org/10.1145/3386161):
  specialization and live-range allocation. This implementation uses usage-ranked
  retention rather than that allocator; its speedups are measured independently.
