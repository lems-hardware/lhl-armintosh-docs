# ADR 0003: Native execution through the architectural record

**Date:** December 13, 2026.

**Status:** callable ABI remains in use.

The eager implementation below is amended by [ADR 0004](0004-state-settlement-and-budget-reservation.md).

## Contents

- [Decision](#decision)
- [Status and control flow](#status-and-control-flow)
- [Limits](#limits)
- [Evidence](#evidence)

## Decision

The AOT emitter consumes instruction words and emits an x86-64 SysV function: `int execute(record*, uint64_t instruction_budget)`. The record layout is the explicit little-endian protocol from ADR 0002, not Rust structure layout. The Linux stream adapter supplies I/O; the shared-library adapter permits direct native calls. Clang/LLD assemble and link code outside timed execution.

Guest scalar registers, SP, PC and NZCV are read/written through the record. FP/vector state is preserved in place. Loads/stores translate the fixed guest RAM window at 0x500000 to the record's RAM bytes, checking the complete access before committing effects. Architectural state is materialized at instruction boundaries, including budget exits. A failed access preserves the instruction's register/memory effects and leaves PC identifying that instruction. Earlier completed instructions remain committed.

## Status and control flow

- 0: reached the end of the admitted program.
- 2: rejected RAM access.
- 3: instruction budget exhausted before the current instruction.
- 4: invalid initial PC; the host dispatch adapter also uses 4 for zero quantum.

Entry permits each instruction boundary and the terminal address. Internal branches link directly to native labels; branches outside the program are compile-time errors. The compiled C dispatch experiment repeatedly calls `execute` with bounded instruction quanta. It is a host re-entry baseline, not a basic-block engine or translation cache.

## Limits

This prototype does not define a permanent execution ABI. It has eager NZCV materialization, per-instruction state traffic and budget checks, linear entry selection and no native register allocation for live guest values. Assembly is compiled AOT through external tools; no in-memory machine-code emitter is present.

The access status is not an ARM ESR/FAR exception record. There are no guest page tables, permissions, alignment controls, devices, atomics, FP arithmetic, privilege levels, PAC, multicore or asynchronous exception recovery. No host fault-to-guest fault mapping or executable-code invalidation is implemented. Bounded full-record comparisons establish the supported fixture behavior only.

## Evidence

[State-codegen evidence](../../../logs/state-codegen-evidence.md) records the 2,176 successful full-record comparisons, 13 local boundary/exit checks and matched native/specialized/QEMU/full-state/dispatch measurements. The broader state path is slower than QEMU in the recorded trial. Kernel-only measurements and state-aware execution remain distinct results.
