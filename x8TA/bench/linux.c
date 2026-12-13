#include "kernel.h"
_Static_assert(sizeof(u64) == 8, "wire requires 64-bit words");

#if defined(__x86_64__)
static long syscall3(long nr, long a, long b, long c) {
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(nr), "D"(a), "S"(b), "d"(c)
                     : "rcx", "r11", "memory");
    return r;
}
#define READ 0
#define WRITE 1
#define CLOCK_GETTIME 228
#elif defined(__aarch64__)
static long syscall3(long nr, long a, long b, long c) {
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x8 __asm__("x8") = nr;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory", "cc");
    return x0;
}
#define READ 63
#define WRITE 64
#define CLOCK_GETTIME 113
#else
#error unsupported Linux architecture
#endif

static int transfer(long nr, long fd, void *buffer, u64 size) {
    u64 done = 0;
    while (done < size) {
        long n = syscall3(nr, fd, (long)((char *)buffer + done), (long)(size - done));
        if (n == -4) continue; /* EINTR */
        if (n <= 0) return 0;
        done += (u64)n;
    }
    return 1;
}
static int now(u64 *value) {
    long ts[2];
    if (syscall3(CLOCK_GETTIME, 1, (long)ts, 0) != 0) return 0;
    *value = (u64)ts[0] * 1000000000ULL + (u64)ts[1];
    return 1;
}

int bench_entry(void) {
    u64 in[3], out[3], begin, end;
    if (!transfer(READ, 0, in, sizeof(in)) || in[2] > 2) return 2;
    /* Touch/translate this workload in this process before starting the timer.
       Timed memory workload still includes its own deterministic initialization. */
    volatile u64 warm = workload(4096, in[1], in[2]);
    (void)warm;
    if (!now(&begin)) return 3;
    out[0] = workload(in[0], in[1], in[2]);
    if (!now(&end) || end < begin) return 3;
    out[1] = end - begin;
    out[2] = in[0];
    return transfer(WRITE, 1, out, sizeof(out)) ? 0 : 4;
}
