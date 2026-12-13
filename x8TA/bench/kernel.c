#include "kernel.h"

/* Volatile enforces actual memory operations in the memory workload. */
static volatile u64 memory[8192];

__attribute__((noinline)) u64 workload(u64 iterations, u64 seed, u64 kind) {
    u64 x = seed, sum = 0;
    if (kind == 2)
        for (u64 j = 0; j < 8192; ++j) memory[j] = seed ^ j;
    for (u64 i = 0; i < iterations; ++i) {
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        if (kind == 0) {
            sum += x * 0x2545f4914f6cdd1dULL;
        } else if (kind == 1) {
            /* Compiler may if-convert; this is control-flow source, not a
               promise of identical branch instructions across architectures. */
            if (x & 1) sum += x;
            else sum ^= x >> 1;
        } else {
            u64 index = x & 8191;
            sum += memory[index];
            memory[index] = sum ^ x;
        }
    }
    return sum ^ x;
}
