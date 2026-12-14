# ADR 0002: Architectural reference and QEMU state comparison

**Date:** December 13, 2026.

**Status:** accepted for the initial bounded instruction slice.

## Contents

- [Decision](#decision)
- [Compared state](#compared-state)
- [Initial admission and limits](#initial-admission-and-limits)
- [Consequences](#consequences)

## Decision

Maintain a small `no_std`, allocation-free architectural reference in `x8ta-core`. It uses guest addresses and a fallible memory interface, with no Linux APIs, host pointers or executable mappings. The hosted runner handles files, wire records, RAM bounds and the execution budget. This keeps the semantic reference usable by later native-code tests and other host adapters.

The reference interprets admitted instructions directly. It is not a JIT or a performance implementation. Unsupported encodings return an explicit error. An access failure leaves architectural state and PC unchanged; the ordinary-RAM adapter validates the whole store before changing memory. Device side effects, fault priority, privilege and asynchronous exceptions need a richer contract.

## Compared state

The little-endian test record is 1,056 bytes. Its layout is a version-1 testing protocol, separate from any future generated-code ABI. Rust structure layout is never serialized directly.

| Offset | Bytes | Field |
| --- | ---: | --- |
| 0 | 248 | X0–X30, 31 little-endian u64 values |
| 248 | 8 | SP |
| 256 | 8 | PC |
| 264 | 8 | NZCV, zero-extended u32 |
| 272 | 8 | FPCR, zero-extended u32 |
| 280 | 8 | FPSR, zero-extended u32 |
| 288 | 512 | Q0–Q31, 16 bytes each |
| 800 | 256 | Ordinary guest RAM |

The QEMU runner restores state, executes baked instruction words in a static AArch64 ELF, captures state before using scratch registers, and emits RAM. The x8TA runner interprets the same words and inputs. Every output byte must match and both backends must produce exactly the requested number of records. Equal empty output, truncation, extra output and nonzero exits are failures. Seeds, words, source/tool/binary hashes and failure inputs are retained.

## Initial admission and limits

Admitted: NOP; MOVN/MOVZ/MOVK; ADD/SUB immediate, optionally setting flags; EOR shifted register; ordinary unsigned-offset byte/halfword/word/doubleword LDR/STR; B, B.cond and CBZ/CBNZ. Tests include 32-bit zero extension, register 31, all condition encodings crossed with all NZCV combinations, bounded backward branches, RAM boundaries and seeded instruction sequences.

Fixtures start at fixed PC `0x420000`, with RAM at `0x500000` and initial SP `0x610000`. Arbitrary initial PC values are outside the QEMU wrapper contract. The terminal PC is compared after reaching the fixture's end; QEMU capture records that known terminal address. This does not compare an instruction-by-instruction PC trace or exception PC. The fixtures reserve X20 for RAM and keep SP inside a writable capture stack. They do not execute arbitrary programs.

FPCR, FPSR and all vector registers are compared for preservation, including four initial rounding modes. No floating-point or vector arithmetic is admitted. Fault preservation is checked locally; guest signals and architectural fault syndromes are not yet compared with QEMU. QEMU user mode is a useful independent implementation, not proof against the ARM specification or Apple Silicon.

## Consequences

This establishes the state-comparison boundary before selecting a decoder donor, IR or register ABI. A future emitter must pass the same fixtures independently of the reference interpreter. Physical-hardware comparison, exception records, coverage-guided generation and FP/NEON/atomic semantics remain separate work.
