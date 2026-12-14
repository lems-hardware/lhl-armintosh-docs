# Bounded code-generation evidence

**Platform:** Linux x86-64; experimental AOT assembly backend.

**Coverage:** Two fixed ARM64 loop shapes and their native/QEMU comparisons, December 13, 2026.

## Contents

- [Recorded result and limits](#recorded-result-and-limits)
- [Recorded repeat](#recorded-repeat)
- [Correctness and scope](#correctness-and-scope)
- [Reproduction](#reproduction)

## Recorded result and limits

The backend admits exactly two ARM64 loop shapes and lowers their instructions into x86 assembly. Clang assembles and links the result. This is a specialized fast-path experiment, not a general instruction decoder, in-memory JIT or full architectural execution engine. Unsupported or modified shapes are rejected.

## Recorded repeat

200 million iterations, seven samples per backend, CPU 0 affinity, powersave governor, one separate warmup invocation per backend. Measurement order rotates. Internal CLOCK_MONOTONIC timing covers the kernel call and excludes process startup, file I/O and compilation. Each QEMU process starts with a fresh TCG cache, so its timed call includes initial translation. Native C uses O2 with vectorization/unrolling disabled and a noinline function to match the call boundary. All use the same freestanding driver and input protocol.

| Kernel | Native C | Generated x86 | QEMU A64 | Generated/native throughput | Generated function bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| integer-branch | 57.464 ms | 58.292 ms | 296.687 ms | 98.6% | 108 |
| memory-cell | 75.361 ms | 98.570 ms | 350.205 ms | 76.5% | 114 |

[First run](evidence/2026-12-13-codegen-run1.json) and [repeat](evidence/2026-12-13-codegen-run2.json) retain samples, binary/source/tool hashes, host identity, CPU affinity, governor, instruction words and build times. The first run measured 59.624 ms integer and 101.513 ms memory for generated x86.

The repeat's complete generated-code build took 70.6 ms and 72.6 ms, including Clang startup, driver compilation, assembly and linking. Single Python emission samples took 32.1 and 14.9 microseconds. These emission samples are noisy and are not a JIT compilation benchmark. Code size includes the entry and final register/flag snapshot, not just the loop body.

## Correctness and scope

32 fixtures (four seeds × four positive counts × two kernels) agree across native C, generated x86, QEMU, the x8TA interpreter and a Python model. Checks cover the accumulator, RAM cell, final counter, key register and terminal NZCV. Timed runs also compare accumulator/RAM results. Ten Python tests passed, including explicit rejection of unsupported or modified program shapes. Zero-count inputs are rejected by the driver.

The instruction stream is ADD-immediate, EOR, SUBS and B.NE, with LDR/STR for the memory case. Guest values remain in host registers. The backend maps the benchmark's vetted RAM pointer directly and reconstructs terminal ARM flags from the final x86 SUB. It uses a temporary kernel ABI, separate from the architectural state protocol. This is not the full 1,056-byte state oracle.

The memory workload accesses **one 8-byte cell**, not a cache hierarchy or MMU working set. There are no guest address lookups, bounds checks, dispatch costs, interrupt checkpoints, faults, privileged operations or multicore semantics. No LLVM optimization of guest IR is involved; LLVM supplies the assembler and native C baseline compiler. The generated and C loops differ in layout and SUB versus DEC lowering. Early exploratory samples used an inlined native baseline; those were superseded by the matched noinline trials retained here.

Frequency, temperature and background load are uncontrolled. The native C baseline is not a hardware throughput ceiling. These two loop results do not establish 75%-native performance for general ARM64 applications or macOS.

## Reproduction

With the existing tools and built reference runner, from `x8TA/`:

```sh
cargo build --locked
python3 tools/codegen_bench.py --iterations 200000000 --repeats 7 --cpu 0
```

`--clang`, `--linker` and `--qemu` accept explicit tool paths. Results are written to `results/codegen.json`; generated assembly and ELF files remain under `build/codegen/`. Use an allowed affinity CPU. Build timing is single-sample; the raw execution samples are the repeatability evidence.
