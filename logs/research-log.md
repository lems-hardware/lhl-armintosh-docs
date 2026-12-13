# Armintosh research log

This log is independent of the Intel Hackintosh attempt journal. Entries record local observations, static findings and decisions without treating upstream claims as local hardware verification.

## Initial exploration - before December 13, 2026

Considered ARM macOS on x86 through a dedicated translation monitor, optionally launched by OpenCore. A separate three-instruction AOT UEFI prototype was compiled and its generated x86 arithmetic tested locally. Firmware boot was not tested. It cannot execute arbitrary ARM software and is not the x8TA implementation.

Collected system-level DBT, memory virtualization, FP and correctness papers. The initial idea of adopting Stambha wholesale was kept open; an independent execution core with selected reusable components became a separate option. No final compiler or reuse decision was made.

## December 13, 2026 - source identity and architecture audit

Downloaded source for Anathema and Stambha into isolated research checkouts and pinned revisions. Current Anathema had removed its original translator and adopted an Intel-kernel pipeline. Recovered the last pre-removal tree and compared the original translator introduction.

Recorded decoder/emitter reuse candidates, exit-per-access memory handling, PAC limitations and the oracle's skip-coverage acceptance concern. Stambha review confirmed shadow tables, tiering, register retention and selective invalidation. Neither upstream Rust suite was run; Rust/Cargo were unavailable.

Outcome: retain both as pinned references. Do not import either execution ABI or claim an optimization is missing without examining its actual path. See [source audits](../SOURCE-AUDITS.md).

## December 13, 2026 - hosted baseline

Created the x8TA subsystem's freestanding workload core and Linux entry/timing adapter. Used project-local QEMU and linker tools without changing the system package installation. Both static ELF targets compiled. All 96 checksum comparisons and six harness tests passed.

Recorded the three-workload, seven-sample CPU-0 run. The QEMU control workload was faster than native in this run; disassembly showed ARM conditional selection versus an x86 data-dependent branch. We recorded the lowering difference as a limitation of the comparison.

Outcome: baseline plumbing is working. Full-system MMU and an instruction-level oracle are still absent. The CI workflow is included as an inactive template under `x8TA/ci/`; it has not been qualified by a remote run. See [baseline evidence](baseline-evidence.md).

## December 13, 2026 - full-text paper review

Reviewed the locally supplied PDFs of BTMMU, Captive (2016), AArch64 floating-point translation and EXAMINER. Corrected our description of BTMMU: its hardware support was evaluated on a real Loongson 3A4000. Recorded Captive's 32-bit ARMv7-A guest assumption, the floating-point paper's software semantics handling and historical LLVM context, and EXAMINER's A64 coverage and classification of architectural variation.

Outcome: clarified the applicability of each technique to x8TA. No implementation or baseline measurements changed. See [paper findings](../research/papers.md#full-text-findings).

## Decisions and rejected assumptions

- Current Anathema's Intel component reuse does not meet the ARM-only objective; the historical translator is audited separately.
- The initial UEFI arithmetic demonstration is insufficient as an execution-engine foundation or macOS compatibility claim.
- Stambha implements shadow paging and register retention; our audit focuses on the costs and boundaries of those implementations.
- Bare-metal execution is not automatically faster than hosted execution. Faults, mappings and generated-code costs require measurements.
- Paper speedups and successful workload checks do not establish 75%-native throughput or complete architectural correctness.
