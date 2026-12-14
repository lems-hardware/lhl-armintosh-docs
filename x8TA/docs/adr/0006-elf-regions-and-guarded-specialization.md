# ADR 0006: ELF execution regions and guarded specialization

**Date:** December 14, 2026.

**Status:** Accepted for the single-threaded Linux-hosted freestanding-function experiments.

## Contents

- [Decision](#decision)
- [Loader and execution contract](#loader-and-execution-contract)
- [Regions and native chaining](#regions-and-native-chaining)
- [Precise exits and invalidation](#precise-exits-and-invalidation)
- [Paper-guided compiler experiments](#paper-guided-compiler-experiments)
- [Qualification and maintenance](#qualification-and-maintenance)

## Decision

I extended the state-aware emitter to load fixed-address ARM64 ELF images, access a larger flat RAM image and translate regions on demand. The architectural reference remains an allocation-free Rust core. ELF parsing, RAM allocation, compilation, clocks and library loading are hosted services.

The admitted instruction slice includes shifted ADD/SUB, logical register/immediate operations, ADR/ADRP, CSEL and indexed integer loads/stores alongside the earlier instructions. This slice executes the recorded Clang-built checksum and insertion-sort functions. Other encodings fail admission rather than falling back to a shared semantic implementation.

## Loader and execution contract

The loader accepts little-endian ELF64 AArch64 ET_EXEC files and validates load extents, alignment, non-overlapping load pages, permissions and an executable aligned entry. Dynamic/interpreter images are rejected. File-backed bytes are loaded, remaining segment bytes are zero-filled, and a configurable RW stack follows an unmapped guard page. The image span, including stack, is limited to 64 MiB.

R/W/X permissions are represented at 4 KiB granularity. Guest addresses index a byte arena; they are never host pointers. Bounds and both endpoint permissions are checked before ordinary loads/stores, including unaligned cross-page stores. These are flat-image permissions, not an ARM page-table walker or hardware shadow MMU.

The fixture ABI enters a freestanding C function at ELF `e_entry`, passes count/seed in X0/X1, supplies SP, and uses a reserved monitor return PC in X30. The QEMU adapter independently restores the same state. This is not the Linux process-entry ABI: argc/argv, auxv, dynamic linking, TLS and guest syscalls are absent. The monitor return address is reserved by the hosted fixture contract.

## Regions and native chaining

A region contains at most 32 instructions by default. Conditional exits may stay within the region, while unconditional transfers, returns and the configured size bound terminate discovery. The eight-instruction and basic-block variants remain available as ablations. Unknown instructions stop admission; this is not speculative execution of arbitrary executable sections.

A miss returns the committed guest PC and remaining budget to the adapter. After compilation, native cache slots resolve translated entry PCs to host functions. Resident code settles guest state, restores host callee-saved registers and tail-jumps through a populated slot. A missing slot returns to the adapter. Guest addresses are range/alignment checked before selecting a slot.

Chaining avoids repeated Python dispatch. Register assignments can differ between regions, so architectural state still settles at region transfers. There is no cross-region live-register ABI or mutable native branch patching. Persistent entries key emitted assembly, compiler/linker hashes and build flags; hits verify the library hash.

## Precise exits and invalidation

The image adapter returns exact remaining budgets as well as full CPU/RAM state. Straight-line reservation charges a segment in advance. A fault refunds its unexecuted suffix, and a code-writing store refunds instructions after the completed store. Insufficient reservations use the precise instruction path. Arbitrary entry PCs and budget prefixes are checked against the independent reference.

Guest writes to executable pages complete the store and exit before subsequent translated instructions. The adapter invalidates overlapping regions and clears their native slots before resolving the next PC. Host writes and permission changes use explicit APIs with the same cache obligations. Retired libraries remain owned for the adapter lifetime. Concurrent execution, permission changes or code reclamation are not qualified.

When no page is simultaneously writable and executable, a successful write-permission check also proves that the store cannot modify executable code. That specialization omits the separate code-write test while retaining bounds and R/W checks. A transition into or out of that global permission condition invalidates all dependent regions, including code on pages other than the changed page. Writable executable mappings retain the code-write exit path.

## Paper-guided compiler experiments

[Captive 2016, section 3.2.1](https://doi.org/10.1145/2996798) describes trace extension, chaining and partial evaluation. [Captive 2020, sections 2.3.2–2.3.3 and Figures 9–10](https://www.pure.ed.ac.uk/ws/portalfiles/portal/138858871/A_Retargetable_System_Level_SPINK_DOA27022020_AFV.pdf) motivates specializing known operations and reducing register pressure. I adapted those principles as direct emitter experiments: zero-operand folding, commutative arithmetic selection, eligible native LEA forms, adjacent register-compare/branch fusion and a sixth available host GPR. The allocator remains usage-ranked rather than Captive's live-range algorithm.

I also tested an x86-shaped image of incoming NZCV. It lets lazy branches use one native flag representation even before a guest flag writer executes. A separate dirty tag preserves the original architectural record on clean exits; ADD/SUB carry polarity remains explicit. This is my representation experiment, not a claim that the paper specifies this exact encoding.

The [AArch64 translation paper, 2019, introductory optimization discussion](https://doi.org/10.1145/3339186.3339192) identifies repeated-access elimination through memory alias analysis. My guarded adaptation caches one successful 64-bit load into a selected guest register. An identical checked address can reuse that still-valid value. Stores, destination-register writes and region exits kill the cache. Bounds checks precede the tag comparison, so an invalid address cannot match the invalid-tag sentinel.

Load forwarding applies only to this single-threaded ordinary-RAM contract. MMIO, concurrent memory mutation, atomics and asynchronous host updates require a different analysis. The experiment is not general LLVM alias analysis. Each compiler option and the combined configuration are checked independently and retained as ablations in the evidence.

## Qualification and maintenance

QEMU compares the complete CPU snapshot and arena contents. The Rust image adapter compares all guest RAM, CPU state and remaining budgets. Independent Python models check algorithm output and array contents. Native C is a workload baseline rather than a guest-state oracle. The QEMU capture adapter changes its own capture stack, so that stack is excluded from the QEMU RAM comparison; the Rust comparison includes the entire guest stack.

Maintenance requires updating write/side-effect classification before admitting instructions that can alter cached values, memory ordering or execution context. Permission specialization requires invalidating dependencies when its premise changes. The cache has no eviction or portable artifact format, and Clang assembly/linking remains a hosted AOT construction cost. No bare-metal launch, full-system Linux or XNU result follows from this decision.

The [ELF execution evidence](../../../logs/elf-execution-evidence.md) records measurements, correctness coverage, hardware-counter availability and unsuccessful variants. The [paper collection](../../../research/papers.md) retains the wider research context.
