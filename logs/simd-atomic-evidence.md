# Integer NEON and atomic execution evidence

**Platform:** Linux x86-64 development host; ARM64 instruction streams, x86 SSE2 and native locked memory operations.

**Coverage:** December 14, 2026; bounded integer SIMD, vector memory, acquire/release accesses, LSE and inner-shareable data barriers. No throughput claim.

## Contents

- [Current result and limits](#current-result-and-limits)
- [Admitted functionality](#admitted-functionality)
- [Paper adaptations and ordering](#paper-adaptations-and-ordering)
- [Correctness coverage](#correctness-coverage)
- [Failures and conservative choices](#failures-and-conservative-choices)
- [Reproduction and evidence](#reproduction-and-evidence)

## Current result and limits

I extended both the allocation-free Rust reference and the native emitter beyond scalar integer execution. The Linux image runtime admits the same slice with bounds, permissions, exact instruction budgets and executable-write invalidation. Ordinary guest RAM remains separate from host pointers.

The qualification compares complete architectural records, including every vector register and RAM byte. A separate two-thread smoke test exercises native instructions over shared RAM with private architectural records. It does not qualify concurrent use of the image runtime, its permission changes, native slots or retired code. Guest processes, full-system execution, exclusive monitors, device memory and macOS remain outside this result.

A later [packing experiment](simd-packing-evidence.md) adds opt-in SIMD retention and fixed-pair AVX2. The original qualification and scope below remain separate evidence.

## Admitted functionality

| Family | Admitted forms | Native lowering |
| --- | --- | --- |
| Integer NEON arithmetic | ADD/SUB, 8/16/32-bit lanes in 64/128-bit vectors; 64-bit lanes in 128-bit vectors | SSE2 packed arithmetic with per-lane wraparound |
| Integer NEON logic | AND/ORR/EOR, 64/128-bit vectors | SSE2 packed logic |
| Vector memory | D/Q unsigned-immediate LDR/STR | Checked 8/16-byte moves; D loads clear the upper half |
| Acquire/release | LDAR/STLR, including byte and halfword forms | Naturally aligned native moves; STLR retains an RCsc fence |
| LSE read-modify-write | 32/64-bit LDADD, SWP and CAS; plain, acquire, release and acquire-release variants | LOCK XADD, memory XCHG and LOCK CMPXCHG |
| Data barriers | DMB ISH, ISHLD and ISHST | MFENCE for ISH; partial barriers elided under the ordinary write-back RAM contract |

The 64-bit vector forms clear bits 127:64. Vector register 31 is an ordinary vector register; GPR 31 retains its instruction-specific zero/SP behavior. Results preserve NZCV, FPCR and FPSR unless an existing scalar flag-setting instruction changes NZCV. No floating-point arithmetic, saturating SIMD, QC updates, vector permutations, SVE, byte/halfword LSE, pair atomics or LDXR/STXR are admitted.

The initial atomic contract requires natural alignment. Address and alignment failures use the bounded address-fault status, not a complete ARM exception syndrome. The reference's memory trait has optional full-width vector and atomic operations; unsupported backends reject before modification. The two hosted reference adapters implement serialized ordinary RAM. Their read/modify/write model is not a concurrent atomic backend.

## Paper adaptations and ordering

[CrossMapping, section 5.3](https://www.usenix.org/conference/atc24/presentation/gao-chen) motivates explicit guest-to-host ordering mappings and removal of unnecessary partial barriers. I retain the emitted order of guest accesses; extended instructions disable scalar load forwarding and invariant-base analysis that do not understand them. Full DMB preserves store-to-load ordering through MFENCE. A conservative ablation emits MFENCE for all three admitted DMB forms.

The mapping also needs the architecture's RCsc requirement. [Arm's acquire/release description](https://support.arm.com/documentation/102336/0101/Load-Acquire-and-Store-Release-instructions) distinguishes the RCsc model from a generic acquire/release assumption. STLR therefore emits a conservative trailing MFENCE, including across translation boundaries. The paper's general weak-to-strong summary alone is insufficient justification for lowering every ordered access to an unfenced move. Locked LSE operations are stronger than some guest variants, which is a deliberate initial choice. Removing more fences needs an explicit cross-block ordering proof and concurrency tests.

[Liu et al.'s SIMD asymmetry work](https://doi.org/10.1145/3301488) motivates evaluating host SIMD capacity and spill costs. My current implementation establishes direct SSE2 semantics; it does not implement spill-aware SLP, AVX2 packing, gather synthesis or adaptive allocation. Those transformations require the now-explicit vector state and fault contract plus separate cost measurements. The papers' speedups are not reproduced here.

## Correctness coverage

The harness assembles mnemonic fixtures with Clang, independently of the emitter's admission masks. QEMU executes those instruction words. The Rust core independently decodes them and computes lane results without Python execution helpers.

| Check | Coverage |
| --- | ---: |
| Instruction programs | 265 |
| Rust versus QEMU full-record comparisons | 4,240 |
| Native versus QEMU full-record comparisons | 12,720 across three configurations |
| Exact budget-prefix comparisons against Rust | 26,496 |
| Paged bounds, alignment and permission comparisons | 3,456 |

Cases include vector operand overlap and register 31, lane overflow, D-register upper-half clearing, all admitted LSE order variants, CAS matches/mismatches and W-register zero extension. Mixed sequences test deferred scalar flags and scalar loads around atomic writes. The checked, research and conservative-fence configurations all receive complete snapshots; oracle failures are fatal and no cases are skipped.

Paged cases compare the whole RAM image and remaining budget against the Rust image adapter. They cross page boundaries, revoke read/write permissions, use invalid/wrapping addresses and vary native linking and permission specialization. Executable vector/atomic stores must retire cached translations before continuation. Bounds and permissions are checked before a full-width store, preserving RAM on a fault.

The shared-RAM smoke test uses two private state records with aliased ordinary RAM mappings. It checks 100,000 STLR/LDAR store-buffering rounds for the forbidden both-zero result, and 100,000 LDADDAL increments per worker for a total of 200,000. These are bounded native-entry checks, not a formal memory-model proof or multicore-runtime qualification. The raw record retains actual outcomes.

## Failures and conservative choices

An initial W-form CAS lowering failed differential checking at register X1's upper bytes. A successful x86 CMPXCHG can leave the accumulator's high half intact; ARM writes to a W register clear it. Explicit zero extension after 32-bit CMPXCHG fixes both success and failure paths. High-half inputs remain in the qualification corpus.

I retained STLR fences after checking RCsc requirements rather than accepting an unfenced move based only on host TSO. Unaware scalar forwarding and invariant-base optimizations are disabled for extended blocks, avoiding stale loads across atomic writes and invalid proofs after new GPR destinations. This costs potential optimization opportunities; it does not establish a performance regression or improvement.

Two intermediate runs overlapped in the original scratch build directory during development. They are not retained as qualification evidence. The delivered record comes from a separate build directory with stable-source checks. No timing result is inferred from qualification runs.

## Reproduction and evidence

From the x8TA directory, with Rust/Cargo, Clang, LLD and qemu-aarch64 available:

```sh
cargo test --locked
cargo build --locked
python3 -m unittest discover -s tests -q
python3 tools/simd_atomic_checks.py --build-dir build/simd-atomic-final --output results/simd-atomic-final.json
```

The [legacy execution regression record](evidence/2026-12-14-simd-atomic-legacy.json) separately retains the existing scalar/control/RAM checks. Its short timing samples are not used as a SIMD/atomic performance claim.

The full harness also needs the Linux C library, pthreads and memfd support for its shared-RAM smoke test. Keep separate build and output paths for simultaneous runs. [The raw qualification record](evidence/2026-12-14-simd-atomic.json) includes source/tool/runner hashes, exact instruction encodings, output hashes and all paged outcomes. [ADR 0008](../x8TA/docs/adr/0008-integer-simd-and-ordinary-ram-atomics.md) records the admission and maintenance boundaries.
