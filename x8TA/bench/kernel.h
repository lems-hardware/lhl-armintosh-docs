#ifndef X8TA_KERNEL_H
#define X8TA_KERNEL_H
typedef unsigned long long u64;
/* No OS types, allocation, syscalls, or implicit CPU state in this interface. */
u64 workload(u64 iterations, u64 seed, u64 kind);
#endif
