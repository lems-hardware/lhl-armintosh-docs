#include "kernel.h"
/* Equivalent workloads, not a model of arbitrary ARM instructions. */
static volatile u64 memory[262144]; /* 2 MiB; initialization is timed. */
static u64 counter;
typedef u64 pair __attribute__((vector_size(16)));
static __attribute__((noinline)) u64 left(u64 x){return x^(x<<11);}
static __attribute__((noinline)) u64 right(u64 x){return x^(x>>11);}
static u64 (*volatile functions[2])(u64)={left,right};
__attribute__((noinline)) u64 workload(u64 count,u64 seed,u64 kind){
 u64 x=seed,sum=0;
 if(kind==0){
  for(u64 j=0;j<262144;j++)memory[j]=seed^j;
 }else if(kind==2){
  double value=(double)(seed&1023)*0.5+1.0;
  for(u64 i=0;i<count;i++)value=value*1.00000001+0.125;
  union { double fp;u64 bits; } out={.fp=value};return out.bits;
 }else if(kind==3){
  pair v={seed,seed^0xa5a55a5a12345678ULL};
  const pair k={0x123456789abcdef0ULL,0xfedcba9876543210ULL};
  for(u64 i=0;i<count;i++){v^=v<<13;v^=v>>7;v+=k;}
  return v[0]^v[1];
 }else if(kind==4){
  __atomic_store_n(&counter,seed,__ATOMIC_RELAXED);
 }
 for(u64 i=0;i<count;i++){
  x^=x<<13;x^=x>>7;x^=x<<17;
  if(kind==0){u64 at=x&262143;sum+=memory[at];memory[at]=sum^x;}
  else if(kind==1)x=functions[x&1](x);
  else sum^=__atomic_fetch_add(&counter,x|1,__ATOMIC_SEQ_CST);
 }
 return sum^x;
}
