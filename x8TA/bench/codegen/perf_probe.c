/* Optional Linux-hosted profiling adapter, outside the execution core. */
#include <errno.h>
#include <linux/perf_event.h>
#include <stdint.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <unistd.h>

struct measurement { uint64_t count, enabled, running; };
typedef int (*entry)(unsigned char *, uint64_t);
int profile_native(entry execute, unsigned char *record, uint64_t budget,
                   struct measurement *out, int *status) {
    const uint64_t events[] = {PERF_COUNT_HW_CPU_CYCLES, PERF_COUNT_HW_INSTRUCTIONS,
        PERF_COUNT_HW_BRANCH_INSTRUCTIONS, PERF_COUNT_HW_BRANCH_MISSES};
    int fd[4] = {-1,-1,-1,-1};
    int error = 0;
    for(int i=0;i<4;i++) {
        struct perf_event_attr attr = {0};
        attr.type=PERF_TYPE_HARDWARE; attr.size=sizeof(attr); attr.config=events[i];
        attr.disabled=(i==0); attr.exclude_kernel=1; attr.exclude_hv=1;
        attr.read_format=PERF_FORMAT_TOTAL_TIME_ENABLED|PERF_FORMAT_TOTAL_TIME_RUNNING;
        fd[i]=(int)syscall(SYS_perf_event_open,&attr,0,-1,i?fd[0]:-1,0);
        if(fd[i]<0) { error=errno; goto done; }
    }
    if(ioctl(fd[0],PERF_EVENT_IOC_RESET,PERF_IOC_FLAG_GROUP)<0 ||
       ioctl(fd[0],PERF_EVENT_IOC_ENABLE,PERF_IOC_FLAG_GROUP)<0) {
        error=errno; goto done;
    }
    *status=execute(record,budget);
    if(ioctl(fd[0],PERF_EVENT_IOC_DISABLE,PERF_IOC_FLAG_GROUP)<0) {
        error=errno; goto done;
    }
    for(int i=0;i<4;i++) {
        if(read(fd[i],&out[i],sizeof(out[i]))!=(ssize_t)sizeof(out[i])) {
            error=errno?errno:EIO; goto done;
        }
    }
done:
    for(int i=0;i<4;i++)if(fd[i]>=0)close(fd[i]);
    return error;
}
