# Instruction execution evidence

**Platform:** Linux x86-64 development host.

**Coverage:** Initial architectural-reference fixtures and isolated Anathema/Stambha execution tests, December 13, 2026.

No macOS components used.

## Contents

- [x8TA reference slice](#x8ta-reference-slice)
- [Historical Anathema](#historical-anathema)
- [Stambha compiler](#stambha-compiler)

## x8TA reference slice

| Check | Recorded result |
| --- | --- |
| Rust unit tests | 6 passed, 0 failed, 0 ignored |
| Python harness tests | 9 passed, 0 failed |
| Rust Clippy, all targets, warnings denied | Passed |
| Core without default features | `cargo check` passed; `#![no_std]`, no dependencies |
| QEMU instruction comparisons | 136 programs × 16 states = 2,176 passed |
| Skipped instruction comparisons | 0 |
| State mismatches | 0 |

The [machine-readable report](evidence/2026-12-13-instruction-oracle.json) includes instruction words, seed, per-program ELF and output hashes, source hashes and tool identities. Rust/Cargo 1.99.1 built the hosted reference runner; Clang 23.1.5, LLD 23.1.4 and QEMU user-mode 11.1.4 supplied the independent A64 path. The development toolchain was extracted into project-local directories; system packages were not changed. The x8TA Cargo workspace has no registry dependencies.

From `x8TA/`, with these tools on PATH:

```sh
python3 -m unittest discover -s tests -v
cargo test --locked
cargo check --locked -p x8ta-core --no-default-features
cargo build --locked
python3 tools/instruction_oracle.py --seed 78385441
```

Explicit tool flags are documented in the [subsystem README](../x8TA/README.md). The initial suite exercises admitted integer, branch and ordinary-RAM operations. It compares registers, flags, terminal PC, RAM and preservation of FP/vector state. It does not execute FP arithmetic or qualify PAC, system behavior, architectural exception delivery or full-system memory. Local tests check load/ store failure state preservation and all-or-nothing RAM writes separately.

The acceptance tests deliberately mutate bytes in every state region, provide equal empty/truncated outputs, and make the oracle exit unsuccessfully. Each must fail. The [protocol decision](../x8TA/docs/adr/0002-reference-state-and-oracle.md) records the complete contract and limitations.

This reference is an interpreter, not generated x86 code. No x8TA throughput claim follows from these results. The earlier native/QEMU workload timings are unchanged and remain separate in [baseline evidence](baseline-evidence.md).

## Historical Anathema

Input: `anathema-xlat` at `0a3efff6ce280c1095d91739d16e1de98e3af292`. Copied the crate into an isolated directory outside its original Cargo workspace. No translator implementation was changed. Cargo resolved its `hashbrown` dependency to 0.15.5.

| Test invocation after `cargo test --offline` | Result |
| --- | --- |
| `--test decode_emit` | 22 passed, 1 ignored |
| `--test decode_emit absolute_disp32_operand -- --ignored --exact` | Known ignored test fails |
| `--test diff -- --nocapture --test-threads=1` | 1 passed, 5 failed, 1 ignored |

Captured [tool identities and adjustments](evidence/2026-12-13-anathema-tools.json).

Captured outputs:

- [Decoder/emitter run](evidence/2026-12-13-anathema-decode-emit.txt)
- [Explicit ignored-test run](evidence/2026-12-13-anathema-known-ignored-emitter.txt)
- [Differential run](evidence/2026-12-13-anathema-differential.txt)

The ignored emitter test is already marked upstream as a known bug with no callers of that form. Encoding an absolute `[disp32]` address emits SIB byte `0x3d`, selecting RDI as an index, instead of `0x25`, selecting no index. This is a reproduced known defect, not evidence that a current boot path uses it.

| Differential configuration | Requested cases | Reported failures | Oracle skips |
| --- | ---: | ---: | ---: |
| biased | 500 | 2 | 11 |
| checked | 500 | 0 | 7 |
| identity_long | 3,000 | 4 | 59 |
| identity_short | 3,000 | 1 | 4 |
| kernel_pins_biased_offset | 2,000 | 2 | 19 |
| kernel_pins_sp_base | 4,000 | 6 | 28 |

The last test stops after its sixth mismatch at case 1,869. Its printed `cases 4000` value is the requested count, not completed coverage. Oracle skips were not classified, so these totals are not a correctness rate.

The shortest reproduction is `identity_short`, seed `0x123456789abc`, case 715: instruction `0x9ac132f6`, decoded independently by LLVM as `PACGA X22, X23, X1`. Initial X23 is `0x8000000000000000` and X1 is `1`. QEMU produces X22=`0xb3feab9400000000`; the translator produces zero. QEMU's signature depends on its emulated key; this is not an expected signature for Apple hardware. The translator's zero-result lowering explains this mismatch. The original sequence failures have not each been individually reduced.

### PAC admission experiment

Excluding only programs containing `PACGA` allowed the last configuration to reach case 2,913, where it still failed. Reduced that failure separately to `0xdac10d03`, independently decoded as `PACDB X3, X8`. With X3=1 and X8=0, QEMU returned `0xc000000000001` in the retained minimal run while the translator left X3=1. This matches the other PAC lowering, which performs no action.

- [PACGA-only exclusion run](evidence/2026-12-13-anathema-without-pacga.txt)
- [Minimal PACDB reproduction](evidence/2026-12-13-anathema-pacdb.txt)

A separate admission experiment excluded whole programs if any instruction was decoded by Anathema as `Insn::Pac { .. }`. The guard runs **after** program and initial-state generation, preserving the generator's progression. Instructions were not replaced with NOPs and the translator was not patched. The six tests then completed all 13,000 requested cases:

| Configuration | PAC programs excluded | Oracle errors | Successful comparisons | Mismatches |
| --- | ---: | ---: | ---: | ---: |
| biased | 2 | 11 | 487 | 0 |
| checked | 0 | 7 | 493 | 0 |
| identity_long | 6 | 58 | 2,936 | 0 |
| identity_short | 1 | 4 | 2,995 | 0 |
| kernel_pins_biased_offset | 4 | 19 | 1,977 | 0 |
| kernel_pins_sp_base | 13 | 61 | 3,926 | 0 |
| Total | 26 | 160 | 12,814 | 0 |

[Captured admission run](evidence/2026-12-13-anathema-without-pac.txt). The test-only guard uses `matches!(anathema_xlat::decode::decode(*w), anathema_xlat::decode::Insn::Pac { .. })` over each program's words. This is a qualification boundary defined by the upstream decoder, not independent proof of its PAC classification. The ignored 40,000-case `big` test remains unrun. Oracle errors remain unclassified and FP comparisons retain the upstream tolerances and state omissions. This experiment supports further component qualification; it does not qualify complete ARM64e, exceptions, arbitrary instruction encodings or unmodified upstream execution.

### Reproduction adjustments and limits

GNU cross-binutils were unavailable. Local assembler/linker wrappers used Clang `--target=aarch64-linux-gnu -c` and LLD instead. The diagnostic objdump wrapper did not accept GNU raw-binary flags, so the suite's disassembly fields are blank. This affects diagnostics; instruction words were printed by local test-only instrumentation and independently disassembled from an ELF object with LLVM. The instrumentation saved case 715 inputs; the upstream test already prints initial scalar state for mismatches. Implementation files remain identical to the pinned source. These are results under the recorded tool substitutions, not a claim about upstream CI.

Run sequentially: the upstream oracle/disassembler uses fixed temporary paths. No boot image, complete upstream workspace, full-system execution or performance benchmark was qualified by this test. The audited worktrees remain unchanged.

## Stambha compiler

Input: `9ba551af1a8206571471a7ae3bd91ca6016eeed6`. Created an isolated workspace containing `stela-compiler` and its `stela-fingerprint` build dependency. Kept the upstream workspace package/dependency settings, profiles and both lock inputs used by the compiler fingerprint; narrowed workspace membership to those two crates. Compiler/fingerprint Rust files and crate manifests are byte-identical to the pin. Every selected package version and registry checksum matches the upstream lock. Rust/Cargo 1.99.1 built the tests.

`cargo test -p stela-compiler --lib` completed: **1,602 passed, 0 failed, 21 ignored**, in 966.23 seconds. The [recorded summary and dependency identities](evidence/2026-12-13-stambha-compiler.json) and [ignored-test inventory](evidence/2026-12-13-stambha-ignored-tests.txt) separate the ordinary run from the two opt-in oracle runs below. The other 19 ignored tests were not executed. This is a compiler-library test result, not a complete workspace or boot qualification.

The native test helper creates, protects and unmaps executable memory per invocation. Large parallel numerical sweeps include that mapping work; the suite's elapsed time is not translation throughput.

### Independent SM3/SM4 comparisons

The compiler includes opt-in QEMU oracle tests for SM3 and SM4. Executed those ignored tests explicitly with LLVM MC 23.1.5, LLD 23.1.4 and QEMU 11.1.4:

| Test | Compared destination vectors | Result |
| --- | ---: | --- |
| SM3 baseline recipes | 7,296 | Passed |
| SM4 baseline and host-supported GFNI recipes | 576 | Passed |

Captured [SM3 output](evidence/2026-12-13-stambha-sm3-oracle.txt), [SM4 output](evidence/2026-12-13-stambha-sm4-oracle.txt), and [artifact hashes](evidence/2026-12-13-stambha-oracles.json). Inputs, generated A64 ELF, expected output and QEMU output remain local research artifacts. The record includes their sizes and digests; binaries and upstream implementation files are not redistributed in this repository.

With tools on PATH, from the isolated workspace:

```sh
STELA_TEST_LLD=ld.lld STELA_TEST_LLVM_MC=llvm-mc STELA_TEST_SM3_QEMU=qemu-aarch64 cargo test -p stela-compiler --lib x86_64::simd::sm3::tests::oracle::baseline_sm3_matches_stock_aarch64_qemu -- --ignored --exact --nocapture
STELA_TEST_LLD=ld.lld STELA_TEST_LLVM_MC=llvm-mc STELA_TEST_SM4_QEMU=qemu-aarch64 cargo test -p stela-compiler --lib x86_64::simd::sm4::tests::oracle::baseline_and_gfni_sm4_match_stock_aarch64_qemu -- --ignored --exact --nocapture
```

These tests compare QEMU destination vectors with an expected stream also checked against native recipes. They check QEMU exit status and exact output length. They do not provide the full GPR/flags/memory/exception comparison of arbitrary translated programs. Other compiler tests often use the project's own models or compare emitter paths, so independent coverage remains uneven. The engine, shadow-MMU implementation, boot host and macOS were not executed.
