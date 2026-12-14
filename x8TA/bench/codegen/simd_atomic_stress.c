#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

/* Private architectural records, aliased shared WB RAM. This exercises generated
 * instructions, not the Python runtime's unqualified concurrent cache APIs. */
typedef int (*entry_fn)(void *, uint64_t);
static entry_fn execute;
static pthread_barrier_t start, done;
static uint64_t *records[2];
static _Atomic uint64_t *shared;
static unsigned rounds;
static int rmw;
static _Atomic int failed;
static void sync_barrier(pthread_barrier_t *b) {
    int r=pthread_barrier_wait(b);
    if (r && r!=PTHREAD_BARRIER_SERIAL_THREAD) abort();
}
static void *worker(void *arg) {
    uintptr_t id=(uintptr_t)arg;
    uint64_t *r=records[id];
    r[0]=1;r[1]=1;
    r[20]=0x500000+3296+(rmw?0:8*id);
    r[21]=0x500000+3296+8*(1-id);
    for (unsigned n=0;n<rounds;n++) {
        if (!rmw) sync_barrier(&start);
        r[32]=0x420000;
        if (execute(r,rmw?1:2)) atomic_store(&failed,1);
        if (!rmw) sync_barrier(&done);
    }
    return NULL;
}
int main(int argc,char **argv) {
    if (argc!=4) return 2;
    rmw=strcmp(argv[1],"rmw")==0;
    rounds=(unsigned)strtoul(argv[3],NULL,10);
    if (!rounds || rounds>1000000) return 2;
    void *module=dlopen(argv[2],RTLD_NOW);
    if (!module) { fprintf(stderr,"%s\n",dlerror());return 2; }
    *(void **)(&execute)=dlsym(module,"execute");
    if (!execute) return 2;
    int fd=memfd_create("x8ta-atomic-smoke",0);
    if (fd<0 || ftruncate(fd,8192)) return 2;
    for (unsigned i=0;i<2;i++) {
        void *r=mmap(NULL,12288,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
        if (r==MAP_FAILED) return 2;
        void *ram=mmap((char *)r+4096,8192,PROT_READ|PROT_WRITE,MAP_SHARED|MAP_FIXED,fd,0);
        if (ram==MAP_FAILED) return 2;
        records[i]=r;
    }
    shared=(_Atomic uint64_t *)((char *)records[0]+4096);
    if (pthread_barrier_init(&start,NULL,3) || pthread_barrier_init(&done,NULL,3)) return 2;
    pthread_t threads[2];
    for (uintptr_t i=0;i<2;i++) if (pthread_create(&threads[i],NULL,worker,(void *)i)) return 2;
    unsigned forbidden=0;
    if (!rmw) for (unsigned n=0;n<rounds;n++) {
        atomic_store(&shared[0],0);atomic_store(&shared[1],0);
        sync_barrier(&start);sync_barrier(&done);
        if (records[0][1]==0 && records[1][1]==0) forbidden++;
    }
    for (unsigned i=0;i<2;i++) if (pthread_join(threads[i],NULL)) return 2;
    uint64_t total=atomic_load(&shared[0]);
    printf("{\"mode\":\"%s\",\"rounds\":%u,\"forbidden_zero_zero\":%u,\"total\":%llu,\"entry_failures\":%d}\n",
           rmw?"rmw":"rcsc",rounds,forbidden,(unsigned long long)total,atomic_load(&failed));
    return atomic_load(&failed) || forbidden || (rmw && total!=2*(uint64_t)rounds);
}
