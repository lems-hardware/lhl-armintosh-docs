# Anathema and Stambha source audits

**Platform:** Linux x86-64 development host; pinned Anathema and Stambha source trees.

**Coverage:** Source review and bounded local execution tests, December 13, 2026.

## Contents

- [Review scope](#review-scope)
- [Revisions and scope](#revisions-and-scope)
- [Anathema: implementation and reuse](#anathema-implementation-and-reuse)
- [Stambha: architecture and optimizations already present](#stambha-architecture-and-optimizations-already-present)
- [Reuse assessment](#reuse-assessment)

## Review scope

Source review and bounded local tests, not whole-repository verification. Historical Anathema and Stambha compiler tests were run in isolated copies using a project-local Rust toolchain. Boot images were not built or run. See the [runtime evidence](logs/instruction-evidence.md) for commands, results and limits. No macOS files, disk images, firmware, or credentials were downloaded.

## Revisions and scope

| Input | Pinned revision | Purpose |
| --- | --- | --- |
| Anathema original translator introduction | `5490dc2cb5aeb5dc941bea35d8f5f19a11c3bf19` | Compare original integer translator structure |
| Anathema last tree before translator removal | `0a3efff6ce280c1095d91739d16e1de98e3af292` | Primary ARM translator/runtime audit |
| Anathema current snapshot | `ddc5a3d319944a8a7e81984ade7b32230666ba06` | Establish project direction and removal history |
| Stambha snapshot | `9ba551af1a8206571471a7ae3bd91ca6016eeed6` | Compiler/engine/host boundaries and existing optimizations |

Anathema is now maintained as `summythq/anathema`. At the current pin, its README describes an Intel kernel, Intel shared cache and selected ARM userspace AOT. Commit `6d7212e` removes the old ARM translator crates. That current boot strategy fails x8TA's independence from Intel macOS components. The historical translator remains separately useful.

Evidence: [current README](https://github.com/summythq/anathema/blob/ddc5a3d319944a8a7e81984ade7b32230666ba06/README.md), [original translator](https://github.com/summythq/anathema/blob/5490dc2cb5aeb5dc941bea35d8f5f19a11c3bf19/crates/anathema-xlat/src/trans.rs). Audited files and SHA-256 digests are in [`sources.lock.json`](research/sources.lock.json). I reviewed isolated local checkouts at the recorded revisions.

## Anathema: implementation and reuse

Source root for links below is the historical pre-removal revision.

| Area | Source observation | x8TA decision |
| --- | --- | --- |
| Decoder/emitter | Separate ARM decoder and hand-written x86 encoder; translator lowers decoded instructions directly. | Candidate decoder/emitter source; encoding and edge-case qualification remains open. |
| Host boundary | `lib.rs` supports `no_std` with `alloc`; runner has Unix mmap code and a freestanding allocator hook. | My design uses explicit host services for memory ownership and executable permissions. The `no_std` split is a useful reference. |
| Register ABI | `Config` pins up to 11 guest scalar registers into host GPRs, with a separate vector pin map. Temporary registers and fixed state offsets are global assumptions. | Fixed register pinning provides a comparison point. x8TA's execution ABI and allocation strategy remain undecided. |
| Linking | `Trace` carries hot/cold code, relocations, exits and per-instruction metadata; runner dispatches and links compiled traces. | Relocation and linking are reuse candidates; displacement bounds, code lifetime and invalidation need qualification. |
| Memory | `Identity`, `Biased`, `Checked`, and `Exit` modes exist. The runtime chooses `Exit`, and translation stops at memory instructions so the runtime can handle them. | Direct modes can support isolated hosted tests; the full-system exit-per-access path is a reference, not the performance target. |
| Flags | Translator tracks host flags and scans guest flag use. Default configuration enables `indirect_flags_dead`; VM turns it off. | Flags live across calls and returns require explicit coverage. |
| FP/vector state | Oracle state includes GPRs, SP, NZCV and 32 vector registers; its assembly initializes FPCR to zero. It does not expose FPCR/FPSR as compared state fields. | The compared state does not establish arbitrary rounding modes, cumulative FP exceptions, trapping behavior or all NaN rules. |
| PAC | Translator's `Insn::Pac` arm can do nothing, or write zero when the decoded `zero` field requests it. | This lowering is unsuitable as x8TA's pointer-authentication implementation. |
| System registers/barriers | Small explicit system-register slot table and selected barrier lowering. Unknown register slots have no read/write action in these match arms. | Complete EL1/system behavior is unqualified; decode admission and fallback need instruction-level review. |
| MMU | Software walker handles granule selection including 16 KiB and returns permission flags. | Candidate MMU test reference. Canonicality, reserved encodings, inherited permissions, overflow and fault precedence remain unqualified. |

Primary evidence:

- [translator/config/linking/PAC/system](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/trans.rs)
- [memory lowering](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/trans/memops.rs)
- [runner/allocation](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/run.rs)
- [oracle](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/oracle.rs)
- [VM memory configuration](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-rt/src/vm.rs)
- [MMU walker](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-rt/src/mmu.rs)

### Differential harness concern

`tests/diff.rs::fuzz_cfg` increments `skipped` and continues when the QEMU oracle returns an error, then asserts only that `fails == 0`. Thus this test's acceptance condition does not itself require a minimum number of successful oracle cases. A broken oracle can reduce effective coverage without failing that assertion. The isolated run also reported skipped oracle cases and translation mismatches. The single-instruction reproduction is `PACGA X22, X23, X1`: QEMU returns a nonzero signature while the translator returns zero. This agrees with the PAC lowering above. A second minimal reproduction confirms PACDB is left unchanged. An explicit admission experiment excludes 26 PAC-bearing programs and reports 12,814 matching cases, with 160 oracle errors left unclassified. This is a bounded component result, not qualification of PAC, fault handling or arbitrary programs.

The oracle requires GNU ARM assembler/linker tools and QEMU; failure disassembly uses a fixed `/tmp/anx-dis.bin`, which also needs isolation for parallel runners.

My instruction-testing requirements include preserved seeds and failing binaries, explicit oracle infrastructure failures, and separate accepted/rejected/skipped counts with minimum coverage. The x8TA workload baseline fails on backend execution errors. The separate instruction oracle now enforces exact record counts and state equality for its bounded reference-interpreter slice.

Evidence: [diff tests](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/tests/diff.rs).

## Stambha: architecture and optimizations already present

| Area | Source evidence | Implication |
| --- | --- | --- |
| Separation | `stela-compiler` is `no_std` with explicit guest state, targets and lifter interface; engine exposes Host/Devices. | Useful boundary reference; embedding depends on its service and ownership contracts. |
| Native execution | Boot `engine/host.rs` implements bare-metal shadow tables, fault handling, APIC timer and code arenas. | The boot host manages native execution and uses Linux-derived support code. |
| Memory | Shadow roots for EL0/EL1/PAN/other views; tagged variants, demand fills, retained roots/PCIDs, targeted invalidation; LA57-aware roots. | My memory investigation concerns fill, invalidation and context-retention costs within this existing hardware-backed path. |
| Registers | Scalar regions retain guest values in host registers; allocation/liveness, constants, spill statistics and fault-recovery metadata exist. Region contract settles the full bank at exits. | Cross-region register contracts are a candidate experiment. Gains are unmeasured; precise fault and interrupt recovery remain requirements. |
| Tiering | Hot blocks promote to superblocks, with side exits and conditional NZCV capture. Contract keeps source contiguous in one page. | Region exclusions, page-boundary exits and promotion costs are relevant profiling targets. |
| Cache | Tier 1 goes to the persistent store; tier 2 is rebuilt from heat each boot and not stored/rebased. HLE composites and shared blocks are excluded from promotion. | Persistent optimized code and shared-code promotion are concrete research candidates, not proven speedups. |
| TLB retention | Optional `tlbi_keep` verifies descriptor walk records instead of always forgetting lookup contexts. | Verification work, hit rates and fallback behavior under XNU remain unmeasured here. |
| Checking | `tier2_check` replays sampled read-only regions against tier 1; faulting/writing and other excluded regions are not checked by that path. | Independent hardware/QEMU references and memory-effect/fault coverage remain necessary because both tiers can share bugs. |
| Host admission | Generic `execution/platform/freestanding.rs` refuses native mappings, while the boot host has its own native machinery. | These are distinct paths; neither the refusal nor the bare-metal implementation proves all hosted APIs are portable. |

Pinned evidence:

- [compiler interface](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-compiler/src/lib.rs)
- [Host/Devices boundary](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/machine/engine/boundary.rs)
- [bare-metal host and shadow roots](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-boot/src/engine/host.rs)
- [shadow invalidation bookkeeping](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/machine/mmu/shadow.rs)
- [region compiler](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-compiler/src/x86_64/region.rs)
- [tiering](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/machine/engine/tier2.rs)
- [TLBI retention](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/machine/engine/tlbi_keep.rs)
- [sampled differential checks](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/machine/engine/tier2_check.rs)
- [generic freestanding refusal](https://github.com/garvitsurana271/stambha/blob/9ba551af1a8206571471a7ae3bd91ca6016eeed6/crates/stela-engine/src/execution/platform/freestanding.rs)

### Compiler execution evidence

The isolated compiler library suite passed 1,602 tests, failed none and ignored
21. Two ignored tests were then executed separately: the opt-in QEMU tests
passed 7,296 SM3 and 576 SM4
destination-vector comparisons. Their native recipe/model checks passed too.
This establishes a small independent correctness result beyond static review;
it does not qualify general FP/NEON, the engine, shadow paging or the boot host.
See the [test commands, artifacts and limits](logs/instruction-evidence.md#stambha-compiler).

## Reuse assessment

Anathema's historical decoder/emitter and test generator are the smallest candidate donors. Its full-system memory strategy, incomplete oracle state and PAC behavior make an unmodified adoption inappropriate. Stambha provides stronger architectural reference material but much larger ownership/service contracts. No assertion here establishes either engine's correctness, current macOS boot status or performance.

Anathema's audited root license is MIT. Stambha's root is GPL-2.0-or-later with per-file exceptions and mixed dependencies; NOTICE identifies its combined boot program as GPL-2.0-only. Any reuse in x8TA is subject to the component's license and notice requirements. No translator code was imported during this audit.

Physical Apple Silicon testing, upstream engine timings, FP/NEON/atomic qualification, MMU benchmarks and macOS boot remain unperformed. Source review is preliminary rather than an exhaustive correctness or security audit.
