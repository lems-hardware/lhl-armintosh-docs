# Initial source audits: Anathema and Stambha

Audit date: 2026-12-13. Static source review, not whole-repository verification.
The upstream Rust test suites and boot images were not built or run: Rust/Cargo
are not installed in this environment. x8TA harness validation is separate.
No macOS files, disk images, firmware, or credentials were downloaded.

## Revisions and scope

| Input | Pinned revision | Purpose |
|---|---|---|
| Anathema original translator introduction | `5490dc2cb5aeb5dc941bea35d8f5f19a11c3bf19` | Compare original integer translator structure |
| Anathema last tree before translator removal | `0a3efff6ce280c1095d91739d16e1de98e3af292` | Primary ARM translator/runtime audit |
| Anathema current snapshot | `ddc5a3d319944a8a7e81984ade7b32230666ba06` | Establish project direction and removal history |
| Stambha snapshot | `9ba551af1a8206571471a7ae3bd91ca6016eeed6` | Compiler/engine/host boundaries and existing optimizations |

The originally supplied Anathema URL redirects to the project now identified as
`summythq/anathema`. At the current pin, its README describes an Intel kernel,
Intel shared cache and selected ARM userspace AOT. Commit `6d7212e` removes the
old ARM translator crates. That current boot strategy fails x8TA's independence
from Intel macOS components. The historical translator remains separately useful.

Evidence: [current README](https://github.com/summythq/anathema/blob/ddc5a3d319944a8a7e81984ade7b32230666ba06/README.md),
[original translator](https://github.com/summythq/anathema/blob/5490dc2cb5aeb5dc941bea35d8f5f19a11c3bf19/crates/anathema-xlat/src/trans.rs).
Audited files and SHA-256 digests are in [`sources.lock.json`](research/sources.lock.json); local checkouts were held
under the development workspace's ignored `research/upstream/`. Review project instructions when working there.
Upstream contributor instructions do not authorize publishing from this workspace.

## Anathema: implementation and reuse

Source root for links below is the historical pre-removal revision.

| Area | Source observation | x8TA decision |
|---|---|---|
| Decoder/emitter | Separate ARM decoder and hand-written x86 encoder; translator lowers decoded instructions directly. | Candidate donor behind a new contract; independently verify encodings and edge cases before importing. |
| Host boundary | `lib.rs` supports `no_std` with `alloc`; runner has Unix mmap code and a freestanding allocator hook. | Reuse the separation pattern; replace memory ownership and executable permissions with explicit host services. `no_std` alone is not runtime portability. |
| Register ABI | `Config` pins up to 11 guest scalar registers into host GPRs, with a separate vector pin map. Temporary registers and fixed state offsets are global assumptions. | Good baseline experiment; do not freeze these offsets or a fixed allocation order into x8TA's public ABI. |
| Linking | `Trace` carries hot/cold code, relocations, exits and per-instruction metadata; runner dispatches and links compiled traces. | Study relocation and linking design; prove displacement bounds, code lifetime and invalidation separately. |
| Memory | `Identity`, `Biased`, `Checked`, and `Exit` modes exist. The runtime chooses `Exit`, and translation stops at memory instructions so the runtime can handle them. | Direct modes can support isolated hosted tests; the full-system exit-per-access path is a reference, not the performance target. |
| Flags | Translator tracks host flags and scans guest flag use. Default configuration enables `indirect_flags_dead`; VM turns it off. | Treat indirect-transfer flag liveness as a semantic obligation; test with flags live across calls/returns. |
| FP/vector state | Oracle state includes GPRs, SP, NZCV and 32 vector registers; its assembly initializes FPCR to zero. It does not expose FPCR/FPSR as compared state fields. | Insufficient evidence for arbitrary rounding modes, cumulative FP exceptions, trapping behavior or all NaN rules. Extend the state/protocol first. |
| PAC | Translator's `Insn::Pac` arm can do nothing, or write zero when the decoded `zero` field requests it. | Do not reuse as architectural pointer-authentication semantics. Deliberate boot accommodations must remain separate from correct CPU semantics. |
| System registers/barriers | Small explicit system-register slot table and selected barrier lowering. Unknown register slots have no read/write action in these match arms. | Do not advertise complete EL1/system support. Audit decode admission and fallback behavior instruction by instruction. |
| MMU | Software walker handles granule selection including 16 KiB and returns permission flags. | Candidate reference for tests; not a qualified ARM MMU. Audit canonicality, reserved encodings, inherited permissions, overflow and fault precedence before reuse. |

Primary evidence:

- [translator/config/linking/PAC/system](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/trans.rs)
- [memory lowering](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/trans/memops.rs)
- [runner/allocation](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/run.rs)
- [oracle](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/src/oracle.rs)
- [VM memory configuration](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-rt/src/vm.rs)
- [MMU walker](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-rt/src/mmu.rs)

### Differential harness concern

`tests/diff.rs::fuzz_cfg` increments `skipped` and continues when the QEMU oracle
returns an error, then asserts only that `fails == 0`. Thus this test's acceptance
condition does not itself require a minimum number of successful oracle cases.
A broken oracle can reduce effective coverage without failing that assertion.
This is a static finding; no failure was reproduced in the upstream suite.

The oracle requires GNU ARM assembler/linker tools and QEMU; failure disassembly
uses a fixed `/tmp/anx-dis.bin`, which also needs isolation for parallel runners.

x8TA should preserve seeds and failing binaries, fail on oracle infrastructure
errors, and count accepted/rejected/skipped cases separately with minimum coverage.
The current x8TA baseline already fails on backend execution errors, but is a
workload check, not the requested future instruction differential harness.

Evidence: [diff tests](https://github.com/summythq/anathema/blob/0a3efff6ce280c1095d91739d16e1de98e3af292/crates/anathema-xlat/tests/diff.rs).

## Stambha: architecture and optimizations already present

| Area | Source evidence | Implication |
|---|---|---|
| Separation | `stela-compiler` is `no_std` with explicit guest state, targets and lifter interface; engine exposes Host/Devices. | Useful boundary reference. Read service/ownership contracts before assuming a drop-in embedding. |
| Native execution | Boot `engine/host.rs` implements bare-metal shadow tables, fault handling, APIC timer and code arenas. | Contains Linux-derived code, but is not adequately described as just a Linux desktop process. |
| Memory | Shadow roots for EL0/EL1/PAN/other views; tagged variants, demand fills, retained roots/PCIDs, targeted invalidation; LA57-aware roots. | Hardware MMU acceleration is already implemented in this path. Measure its costs instead of proposing to add it generically. |
| Registers | Scalar regions retain guest values in host registers; allocation/liveness, constants, spill statistics and fault-recovery metadata exist. Region contract settles the full bank at exits. | Cross-region register contracts are a candidate experiment; gain is unmeasured. Need precise recovery at every fault/interrupt point. |
| Tiering | Hot blocks promote to superblocks, with side exits and conditional NZCV capture. Contract keeps source contiguous in one page. | Measure excluded regions, page-boundary exits and promotion costs before widening regions. |
| Cache | Tier 1 goes to the persistent store; tier 2 is rebuilt from heat each boot and not stored/rebased. HLE composites and shared blocks are excluded from promotion. | Persistent optimized code and shared-code promotion are concrete research candidates, not proven speedups. |
| TLB retention | Optional `tlbi_keep` verifies descriptor walk records instead of always forgetting lookup contexts. | Already explores retention. Measure verification work, hit rates and fallback behavior under XNU. |
| Checking | `tier2_check` replays sampled read-only regions against tier 1; faulting/writing and other excluded regions are not checked by that path. | Complement it with independent hardware/QEMU oracles and memory-effect/fault tests; tier 1 and tier 2 can share bugs. |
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

## Reuse decision and remaining work

Anathema's historical decoder/emitter and test generator are the smallest candidate
donors. Its full-system memory strategy, incomplete oracle state and PAC behavior
make an unmodified adoption inappropriate. Stambha provides stronger architectural
reference material but much larger ownership/service contracts. No assertion here
establishes either engine's correctness, current macOS boot status or performance.

Anathema's audited root license is MIT. Stambha's root is GPL-2.0-or-later with
per-file exceptions and mixed dependencies; NOTICE identifies its combined boot
program as GPL-2.0-only. Do not copy components into a permissively licensed x8TA
tree by assumption. Preserve notices and decide the resulting license before reuse.
No translator code was imported during this audit.

Next: install a scoped Rust toolchain, run isolated upstream decoder/oracle tests,
reproduce the skip-coverage concern, and select a narrow tested donor boundary.
Measure custom versus LLVM generation and cross-region state retention only after
the basic x8TA instruction oracle exists. Physical Apple Silicon testing, upstream
engine timings, FP/NEON/atomic qualification, MMU benchmarks and macOS boot remain
unperformed. Source review is preliminary rather than an exhaustive correctness or
security audit.
