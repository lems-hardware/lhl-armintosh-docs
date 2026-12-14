# ADR 0007: Guarded RW permission spans

**Date:** December 14, 2026.

**Status:** Accepted for the single-threaded flat-image runtime after paired qualification.

## Contents

- [Decision](#decision)
- [Guard and fallback](#guard-and-fallback)
- [Permission dependencies](#permission-dependencies)
- [Selection and cache identity](#selection-and-cache-identity)
- [Research basis](#research-basis)
- [Qualification and limits](#qualification-and-limits)

## Decision

I specialize ordinary loads/stores for a permission span verified by the hosted runtime. A successful span guard establishes both the arena bound and read/write permission for every accessed byte. Accesses outside the span use the existing complete checked path. This removes repeated page-permission lookups from the common data path without removing fault behavior.

The generic bounded emitter leaves `rw_window` disabled unless a caller supplies a valid proof span. The ELF runtime enables span selection by default. The prior ELF harness explicitly keeps the checked path as a control; `window_suite.py` compares the two configurations.

## Guard and fallback

The span is a page-aligned interval inside the allocated guest arena. For an access of `size` bytes, the generated code subtracts the span's beginning from the guest offset and compares the unsigned result with `span_size - size`. Success proves that the entire access is contained in the verified interval, including a possible page crossing.

The hot path falls through to the memory operation. A failed guard branches to out-of-line arena and endpoint-permission checks, then rejoins the same operation. The original fault PC, committed CPU/RAM state and budget refund rules apply. Read-only, executable, guarded, unaligned and invalid addresses remain supported by that checked path where the existing contract permits them.

Load forwarding composes with the span guard. A cached-load address still passes the arena bound before its tag comparison; a tag miss may then use the span guard. The invalid forwarding sentinel therefore cannot bypass a bound check. Stores to writable executable pages remain outside an RW/non-X span and retain their invalidation exit behavior.

## Permission dependencies

Each compiled region records the absolute guest span on which its permission specialization depends. `protect()` retires regions whose code or permission dependency overlaps the changed range, even if code lies on a different page and the global W^X condition stays unchanged. Native entry slots are cleared before those translations can be used again.

An ordinary data write does not change a permission premise. Host writes still invalidate overlapping translated code, and guest writes to executable pages still exit for code invalidation. Reset and changes to the global writable/executable premise retain the earlier conservative invalidation rules.

The runtime owns callable entries. A retired entry must not be invoked through a saved raw pointer. Direct-entry benchmark calls occur only while mappings and permissions are unchanged. Concurrent execution, asynchronous permission changes and guest MMU operations are outside this contract.

## Selection and cache identity

The runtime scans current permission bytes for contiguous pages with exactly R/W and no execute permission. It chooses the largest run intersecting a loaded writable ELF segment, preferring a lower address on ties. This favors loaded data rather than the separately allocated stack. Selection uses current flags rather than trusting the original ELF declaration.

No eligible span leaves the checked path unchanged. Different verified bounds produce different assembly/cache identities. A saved native artifact can be reused only after current compilation establishes the same premise. Existing content-hash verification still applies.

The selection heuristic does not guarantee that a workload uses the chosen span. Misses pay the range guard plus the full checks. A large span also creates coarse invalidation dependencies: changing one page may retire regions that did not access that page in the measured run. Profile-guided selection, multiple spans and narrower dependencies are not implemented.

## Research basis

[Captive 2016, section 3.2.1](https://doi.org/10.1145/2996798) describes partial evaluation of compile-time-known values. [Captive 2020, section 2.3.2](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) describes specialization during native lowering. My adaptation treats a verified permission regime as a known value with an explicit cache lifetime, then guards the dynamic address.

This is my software specialization and dependency mechanism, not a reproduction of Captive's full-system mappings or a hardware-assisted MMU. The proof is specific to the flat-image execution contract.

## Qualification and limits

Both paths run identical published guest/comparator binaries, and the checked path's generated-code cache keys must match the prior published configuration. Independent QEMU, Rust and Python checks verify program results and state. Additional cases test all access widths, range boundaries, invalid-address arithmetic, cross-page behavior, data-permission changes, ordinary writes and stack fallback faults.

The [RW span evidence](../../../logs/rw-span-evidence.md) retains both timing rounds, hardware counters, code-size costs and the checked control. These results cover four freestanding ELF fixtures, not arbitrary Linux programs, multicore memory semantics, ARM page tables or macOS.
