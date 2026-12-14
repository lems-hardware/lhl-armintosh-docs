# ADR 0005: Bounded control flow and persistent AOT artifacts

**Date:** December 14, 2026.

**Status:** Accepted for the Linux-hosted experimental execution suite.

## Contents

- [Decision](#decision)
- [Dispatch and linking](#dispatch-and-linking)
- [Cache identity](#cache-identity)
- [Qualification](#qualification)
- [Limits and maintenance](#limits-and-maintenance)
- [Research context](#research-context)

## Decision

I extended the allocation-free architectural reference and state-aware AOT emitter with B/BL, BR/BLR and RET. The reference reads a BLR target before changing LR, including BLR X30. The emitter keeps the same architectural record, checked RAM and exact instruction-budget exit contract.

The executable unit remains a fixed image of at most 64 ARM64 instructions with 256 bytes of modeled RAM. Host compilation, file caching, clocks and library loading belong to the Linux adapter. This decision adds no host dependency to the semantic core.

## Dispatch and linking

Direct branches already targeted native labels within an admitted image. I retained that path and added an ablation that routes those branches through a shared PC dispatcher. An independent option selects linear PC comparisons or a range-checked relative-offset jump table. BR, BLR and RET always resolve their runtime guest target through that dispatcher.

The dispatcher accepts aligned addresses within the admitted image, including its terminal PC. An invalid target returns the committed target PC and architectural state, including the completed BLR link-register write. Target validation precedes the following instruction's budget check, matching the reference runner. No mutable host pointer comes from guest memory.

The jump table is read-only, position independent and local to the compiled image. It is a dispatch implementation, not an indirect-target predictor, inline cache or return-address predictor. Linking is within one image; there is no inter-image patching, invalidation or code discovery.

## Cache identity

The development cache keys generated assembly, compiler/linker binary hashes, adapter source hash and compilation settings. A cache hit verifies both generated artifact hashes before loading. Fresh builds are checked against the qualified artifacts when measuring construction costs.

The report separates Python emission, compilation of the shared-library and executable adapters, hash-verified cache lookup, library loading, fresh-process execution and warm execution. This is persistent AOT artifact reuse, not persistent JIT state. Cache entries remain local build products.

## Qualification

All four combinations of linking and dispatch are compared against QEMU's complete architectural record and the Rust reference. Randomized forward control flow, conditional flags, arbitrary entry PCs, exact budgets, invalid indirect targets, memory faults and SP cases are included. A small freestanding ARM64 checksum program exercises a direct subroutine call, a loop, RAM reads and RET.

Repeated measurements rotate backend order, pin one allowed CPU, warm QEMU inside the same process and retain raw samples and hashes. A same-build comparison tool refuses changed code, tools, outputs, qualification or host metadata before applying an optional timing threshold. Shared CI runners have no timing threshold.

See [execution evidence](../../../logs/execution-evidence.md) for recorded counts, measurements and rejected approaches.

## Limits and maintenance

The cache has no eviction policy, portable artifact format, dependency-complete toolchain fingerprint or production trust model. Range checks cover the bounded protocol; they are not a guest MMU or architectural instruction-fetch exception implementation. ARM64e authenticated branches, arbitrary ELF loading, Linux syscalls and self-modifying code remain unsupported.

The SIMD, floating-point, atomic and larger-memory workloads establish native/QEMU baselines only. They do not extend x8TA's instruction admission. Native C comparisons check workload output and RAM, while QEMU comparisons check the complete guest record. Compiler lowering differs, so workload ratios do not establish a general native-throughput percentage.

## Research context

The [paper collection](../../../research/papers.md) and [earlier optimization evidence](../../../logs/optimization-evidence.md) retain the Captive and system-level translation research informing the separation of semantics, code generation and execution environment. The measured changes here are bounded execution experiments. No hardware-assisted MMU or full-system result is inferred from them.
