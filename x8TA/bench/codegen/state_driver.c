#include <errno.h>
#include <stdint.h>
#include <unistd.h>
extern int execute(unsigned char *, uint64_t);
int main(void) {
    unsigned char record[1056];
    for (;;) {
        size_t done=0;
        while(done<sizeof(record)) {
            ssize_t n=read(0,record+done,sizeof(record)-done);
            if(n<0 && errno==EINTR)continue;
            if(n==0)return done?2:0;
            if(n<0)return 2;
            done+=(size_t)n;
        }
        int status=execute(record,4096);
        if(status)return status;
        done=0;
        while(done<sizeof(record)) {
            ssize_t n=write(1,record+done,sizeof(record)-done);
            if(n<0 && errno==EINTR)continue;
            if(n<=0)return 2;
            done+=(size_t)n;
        }
    }
}

/* Explicit host dispatch baseline, not a basic-block cache or linker. */
int dispatch(unsigned char *record, uint64_t budget, uint64_t quantum) {
    if(!quantum)return 4;
    while(budget) {
        uint64_t portion=budget<quantum?budget:quantum;
        int status=execute(record,portion);
        if(status!=3)return status;
        budget-=portion;
    }
    return 3;
}
