typedef unsigned long long u64;
#ifndef WORDS
#define WORDS 8192
#endif
volatile u64 arena[WORDS];
__attribute__((noinline)) u64 guest_checksum(u64 count,u64 seed) {
    u64 x=seed,sum=0;
    for(u64 i=0;i<WORDS;i++)arena[i]=seed^i;
    for(u64 i=0;i<count;i++) {
        x^=x<<13;x^=x>>7;x^=x<<17;
        u64 at=x&(WORDS-1);
        sum+=arena[at];arena[at]=sum^x;
    }
    return sum^x;
}
__attribute__((noinline)) u64 guest_sort(u64 count,u64 seed) {
    if(count>256)count=256;
    u64 x=seed;
    for(u64 i=0;i<count;i++){x^=x<<13;x^=x>>7;x^=x<<17;arena[i]=x;}
    for(u64 i=1;i<count;i++) {
        u64 value=arena[i],j=i;
        while(j && arena[j-1]>value){arena[j]=arena[j-1];j--;}
        arena[j]=value;
    }
    u64 result=0;
    for(u64 i=0;i<count;i++)result^=arena[i]+i;
    return result;
}
