/* Linux adapter only; guest execution remains independent of this protocol. */
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
extern int execute(unsigned char *, uint64_t);
static int transfer(int writing, void *p, size_t n) {
    unsigned char *b=p;
    while(n) {
        ssize_t done=writing?write(1,b,n):read(0,b,n);
        if(done<0 && errno==EINTR)continue;
        if(done<=0)return 0;
        b+=done;n-=(size_t)done;
    }
    return 1;
}
int main(int argc,char **argv) {
    unsigned char record[1056];char *end;
    if(argc!=2)return 2;
    errno=0;uint64_t budget=strtoull(argv[1],&end,10);
    if(errno || !argv[1][0] || *end || !transfer(0,record,sizeof(record)))return 2;
    struct timespec a,b;
    if(clock_gettime(CLOCK_MONOTONIC,&a))return 3;
    uint32_t status=(uint32_t)execute(record,budget);
    if(clock_gettime(CLOCK_MONOTONIC,&b))return 3;
    uint64_t elapsed=(uint64_t)(b.tv_sec-a.tv_sec)*1000000000ULL+(uint64_t)(b.tv_nsec-a.tv_nsec);
    return transfer(1,&status,4)&&transfer(1,record,sizeof(record))&&transfer(1,&elapsed,8)?0:4;
}
