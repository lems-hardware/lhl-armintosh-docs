"""Declared ARM64 streams and independent C baselines for the execution suite.

These programs fit the current 64-word / 256-byte RAM protocol. Larger working
sets, FP, NEON and atomics are separate native/QEMU baseline-only workloads.
"""
import instruction_oracle as oracle

SHIFT='eor x0,x0,x0,lsl #13\neor x0,x0,x0,lsr #7\neor x0,x0,x0,lsl #17\n'
PROGRAMS={
 'branch-mix': 'loop:\n'+SHIFT+'''subs w4,w0,#128
 b.mi alternative
 eor x0,x0,x2,lsl #1
 b join
alternative:
 eor x0,x0,x2,lsr #1
join:
 subs x1,x1,#1
 b.ne loop
''',
 'indirect-call': 'loop:\n'+SHIFT+f'''subs w4,w0,#128
 b.mi choose_b
 movz x5,#0
 movk x5,#0x42,lsl #16
 b selected
choose_b:
 movz x5,#0
 movk x5,#0x42,lsl #16
selected:
 blr x5
 subs x1,x1,#1
 b.ne loop
 b done
function_a:
 eor x0,x0,x2,lsl #1
 ret
function_b:
 eor x0,x0,x2,lsr #1
 ret
done:
''',
 'memory-window': '''loop:
 ldr x4,[x20,#0]
 eor x0,x0,x4
 str x0,[x20,#64]
 ldr x4,[x20,#128]
 eor x0,x0,x4,lsl #1
 str x0,[x20,#192]
 subs x1,x1,#1
 b.ne loop
''',
 'register-pressure': 'loop:\n'+''.join(f'eor x{n},x{n},x{n-1},lsl #1\n' for n in range(2,18))+'''eor x0,x0,x17
 subs x1,x1,#1
 b.ne loop
''',
 'freestanding-checksum': '''movz x0,#0
 movz x1,#32
 movz x20,#0x50,lsl #16
 bl checksum
 b done
checksum:
 ldr x2,[x20]
 eor x0,x0,x2
 add x20,x20,#8
 subs x1,x1,#1
 b.ne checksum
 ret
done:
'''
}
# Patching targets is done from symbols after assembly, never from hard-coded
# instruction counts. The source remains readable and the final words are saved.
NATIVE=r'''
#include <stdint.h>
#include <string.h>
static uint64_t get(const unsigned char *p,int off){uint64_t x;memcpy(&x,p+off,8);return x;}
static void put(unsigned char *p,int off,uint64_t x){memcpy(p+off,&x,8);}
__attribute__((noinline)) void run_native(unsigned char *p,uint64_t count,int kind){
 uint64_t x=get(p,0),k=get(p,16),r[18];
 for(int j=0;j<18;j++)r[j]=get(p,j*8);
 for(uint64_t i=0;i<count;i++){
  r[1]=count-i;
  if(kind<2){
   x^=x<<13;x^=x>>7;x^=x<<17;
   if((uint32_t)((uint32_t)x-128)&0x80000000U)x^=k>>1;else x^=k<<1;
  }else if(kind==2){
   x^=get(p,800);put(p,864,x);x^=get(p,928)<<1;put(p,992,x);
  }else{
   r[2]^=r[1]<<1;
   r[3]^=r[2]<<1;
   r[4]^=r[3]<<1;
   r[5]^=r[4]<<1;
   r[6]^=r[5]<<1;
   r[7]^=r[6]<<1;
   r[8]^=r[7]<<1;
   r[9]^=r[8]<<1;
   r[10]^=r[9]<<1;
   r[11]^=r[10]<<1;
   r[12]^=r[11]<<1;
   r[13]^=r[12]<<1;
   r[14]^=r[13]<<1;
   r[15]^=r[14]<<1;
   r[16]^=r[15]<<1;
   r[17]^=r[16]<<1;
   x^=r[17];r[0]=x;
  }
 }
 put(p,0,x);
}
'''
