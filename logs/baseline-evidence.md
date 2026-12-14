# Baseline evidence

**Platform:** Intel Core Ultra X7 358H, Linux 7.3.6-arch1-1; powersave governor.

**Coverage:** Initial native x86-64 and QEMU scalar-workload baseline, December 13, 2026.

**Recorded run:** 2026-12-13T21:23:12Z

## Contents

- [Executed checks](#executed-checks)
- [Initial measurements](#initial-measurements)
- [Qualification limits](#qualification-limits)
- [Evidence provenance](#evidence-provenance)

## Executed checks

- Built both static ELF targets with Clang 23.1.4 and LLD 23.1.4.
- Ran native x86-64 and QEMU user-mode TCG 11.1.4.
- All 96 deterministic checks passed against the Python model.
- Timed 20,000,000 iterations per workload, seven samples per backend, fixed
  seed, shuffled backend order, logical CPU 0 affinity, 4096 warmup iterations.
- Six harness/protocol/comparison tests passed, including deliberate slowdown
  detection and incompatible-host refusal.
- Source pins and file digests verified; Python syntax checks passed.
- Self-comparison at a zero-percent regression threshold passed (plumbing check,
  not an independent timing repeat).

No governor, firmware, power, disk, USB EFI or installed system changes were made. QEMU and capstone were extracted into project-local tools; their downloaded archives matched the installed repository database SHA256SUM entries. The LLD archive came from the existing package cache; its digest is recorded without a fresh signature/repository-version verification. Runtime libraries also come from this host; this is not a hermetic environment.

## Initial measurements

| Workload | Native median ms | QEMU median ms | QEMU/native elapsed ratio |
| --- | ---: | ---: | ---: |
| integer | 46.735 | 87.304 | 1.868x |
| control | 96.541 | 65.177 | 0.675x |
| memory64k | 36.267 | 81.089 | 2.236x |

Raw samples, dispersion, hashes and commands: [baseline evidence](evidence/2026-12-13-baseline-cpu0.json). These numbers describe this invocation, not x8TA performance (no engine exists).

The control workload is faster under QEMU in this run. Disassembly confirms that Clang emitted a data-dependent `jne` in the x86 control path, but a `csel` in the ARM path. This lowering difference is a plausible contributor, not a profiled attribution of all runtime differences. It prevents interpreting the ratio as pure translation overhead or evidence for a 75%-native general target. The workload kind is checked inside the timed loop. These measurements include that selection overhead.

## Qualification limits

Upstream Cargo tests/builds, full-system QEMU, an x8TA instruction oracle, Apple Silicon runs, translator performance, FP/NEON/atomic tests, PMU/energy measurements, thermal control, bare-metal boot and macOS. A CI template is prepared but is not enabled or executed on GitHub. Instruction-level correctness requires state, memory and fault coverage beyond these checksum workloads.

## Evidence provenance

The public JSON substitutes `${X8TA_ROOT}` for absolute workspace paths and records the original record's SHA-256. Measurements are unchanged. The harness source is included under [`x8TA/`](../x8TA/README.md), with an inactive CI template in `x8TA/ci/`. Install the listed tools to reproduce the commands; local tool archives are not redistributed. The six passing tests cover the harness, not instruction-level differential testing or an x8TA compiler.
