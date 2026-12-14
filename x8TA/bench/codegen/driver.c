typedef unsigned long long U;
struct Time { long sec, ns; };
#ifdef __aarch64__
static long call(long n,long a,long b,long c) { register long x8 __asm__("x8")=n; register long x0 __asm__("x0")=a; register long x1 __asm__("x1")=b; register long x2 __asm__("x2")=c; __asm__ volatile("svc #0":"+r"(x0):"r"(x8),"r"(x1),"r"(x2):"memory"); return x0; }
#define READ 63
#define WRITE 64
#define CLOCK 113
#else
static long call(long n,long a,long b,long c) { long out; __asm__ volatile("syscall":"=a"(out):"a"(n),"D"(a),"S"(b),"d"(c):"rcx","r11","memory"); return out; }
#define READ 0
#define WRITE 1
#define CLOCK 228
#endif
extern U run(U,U,U,volatile U*,U*);
#ifdef NATIVE
__attribute__((noinline)) U run(U a,U count,U key,volatile U *ram,U *snapshot) {
    do {
#ifdef MEMORY
        key=*ram;
#endif
        a=(a+7)^key;
#ifdef MEMORY
        *ram=a;
#endif
    } while (--count);
    snapshot[0]=count; snapshot[1]=key; snapshot[2]=0x60000000;
    return a;
}
#endif
int bench_entry(void) {
    U input[4], output[6]; long done=0;
    while(done<32) { long n=call(READ,0,(long)input+done,32-done); if(n<=0)return 2; done+=n; }
    if(!input[1])return 3;
    volatile U ram=input[3]; struct Time before,after;
    if(call(CLOCK,1,(long)&before,0))return 4;
    output[0]=run(input[0],input[1],input[2],&ram,&output[3]);
    if(call(CLOCK,1,(long)&after,0))return 4;
    output[1]=ram;
    output[2]=(after.sec-before.sec)*1000000000ULL+after.ns-before.ns;
    done=0;
    while(done<48) { long n=call(WRITE,1,(long)output+done,48-done); if(n<=0)return 5; done+=n; }
    return 0;
}
