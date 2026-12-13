# Armintosh research log

This log is independent of the Intel Hackintosh attempt journal. Entries record local observations, static findings and decisions without treating upstream claims as local hardware verification.

## Initial exploration - before December 13, 2026

Considered ARM macOS on x86 through a dedicated translation monitor, optionally launched by OpenCore. A separate three-instruction AOT UEFI prototype was compiled and its generated x86 arithmetic tested locally. Firmware boot was not tested. It cannot execute arbitrary ARM software and is not the x8TA implementation.

Collected system-level DBT, memory virtualization, FP and correctness papers. The initial idea of adopting Stambha wholesale was kept open; a new execution core with selected reusable components became a separate option. No final compiler or reuse decision was made.

## December 13, 2026 - source identity and architecture audit

Downloaded source for Anathema and Stambha into isolated research checkouts and pinned revisions. Current Anathema had removed its original translator and adopted an Intel-kernel pipeline. Recovered the last pre-removal tree and compared the original translator introduction.

Recorded decoder/emitter reuse candidates, exit-per-access memory handling, PAC limitations and the oracle's skip-coverage acceptance concern. Stambha review confirmed shadow tables, tiering, register retention and selective invalidation. Neither upstream Rust suite was run; Rust/Cargo were unavailable.

Outcome: retain both as pinned references. Do not import either execution ABI or claim an optimization is missing without examining its actual path. See [source audits](../SOURCE-AUDITS.md).

## December 13, 2026 - hosted baseline

Created the x8TA subsystem's freestanding workload core and Linux entry/timing adapter. Used project-local QEMU and linker tools without changing the system package installation. Both static ELF targets compiled. All 96 checksum comparisons and six harness tests passed.

Recorded the three-workload, seven-sample CPU-0 run. The QEMU control workload was faster than native in this run; disassembly showed ARM conditional selection versus an x86 data-dependent branch. This was retained as a comparison limitation instead of being advertised as superior translation.

Outcome: baseline plumbing is working. Full-system MMU and an instruction-level oracle are still absent. The CI workflow is included as an inactive template under `x8TA/ci/`; it has not been qualified by a remote run. See [baseline evidence](baseline-evidence.md).

## Decisions and rejected assumptions

- Current Anathema's Intel component reuse does not meet the ARM-only objective; the historical translator is audited separately.
- The initial UEFI arithmetic demonstration is insufficient as an execution-engine foundation or macOS compatibility claim.
- Stambha already has shadow paging and register retention; adding those names to a roadmap does not identify a new optimization.
- Bare-metal execution is not automatically faster than hosted execution. Faults, mappings and generated-code costs require measurements.
- Paper speedups and successful workload checks do not establish 75%-native throughput or complete architectural correctness.

## Next work

Establish the instruction-state/memory/fault protocol, add independent oracle coverage, run isolated upstream tests with an explicitly provisioned Rust toolchain, and make the first decoder/IR reuse decision. Keep macOS integration behind the execution correctness and performance gates.
