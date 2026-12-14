# ADR 0001: Host-independent execution core, Linux-hosted measurement first

**Date:** December 13, 2026.

**Status:** accepted for the initial harness; translator/IR choices remain open.

## Contents

- [Decision](#decision)
- [Host boundary](#host-boundary)
- [Academic context](#academic-context)

## Decision

The workload core exposes fixed-width values through `bench/kernel.h` and has no Linux headers, syscalls, allocation or host pointers in its interface. Linux entry, I/O and timing reside in `bench/linux.c` and architecture-specific startup files. Python orchestrates builds, checking and measurements. This is a boundary example, not a completed portable runtime.

## Host boundary

The eventual core should own decoded semantics, architectural state, translation IR, code identity, and invalidation requirements. Host adapters should own executable-memory mappings and protection, native fault delivery, scheduling, clocks, diagnostics, and I/O. A separate Linux guest syscall adapter must not become part of ARM instruction semantics. Guest addresses must not implicitly become unrestricted host pointers.

Do not select the historical Anathema CPU state ABI as x8TA's contract without adding explicit FPCR/FPSR, access classes and precise fault reconstruction. Keep direct-memory acceleration and software reference access behind the same architectural contract. Never infer full ARM64e or multicore correctness from a successful userspace arithmetic benchmark.

## Academic context

- Spink et al., Captive, TOCS 2020, DOI 10.1145/3386161: separation of architectural
  description and execution environment; control of host page tables. Its engine
  uses a host VM, so it does not prove physical bare metal is inherently faster.
- Poletaev et al., ISP RAS 2025, DOI 10.15514/ISPRAS-2025-37(6)-35: hardware-backed
  address mappings can improve steady-state workloads while making boot slower.
- Huang et al., BTMMU, VEE 2021, DOI 10.1145/3453933.3454015: its hardware extension
  cannot be assumed present on a commodity x86 host.

These motivate experiments; they provide no speedup prediction for x8TA. Stage 1 uses native and user-mode TCG only. Full-system Linux, multicore and macOS are later qualification gates. New abstractions must justify their maintenance cost.
