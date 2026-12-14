"""Freestanding Clang ELF fixtures with an external QEMU measurement adapter."""
from pathlib import Path
import struct
import re
import baseline
import elf_image
from elf_runtime import STOP
import instruction_oracle as oracle

FLAGS=['-O1','-fno-vectorize','-fno-slp-vectorize','-fno-unroll-loops','-ffreestanding','-fno-builtin','-fno-stack-protector','-Wall','-Wextra','-Werror']
DATA=0x500000

def wrapper(function,words):
    load_gprs='\n'.join(f'ldp x{i},x{i+1},[x30,#{8*i}]' for i in range(0,30,2))
    load_vec='\n'.join(f'ldp q{i},q{i+1},[x30,#{288+16*i}]' for i in range(0,32,2))
    save_gprs='\n'.join(f'stp x{i},x{i+1},[sp,#{8*i}]' for i in range(0,30,2))
    save_vec='\n'.join(f'stp q{i},q{i+1},[sp,#{288+16*i}]' for i in range(0,32,2))
    stack=((DATA+words*8+4095)//4096)*4096+0x12000
    clock=lambda name:f'mov x0,#1\nadr x1,{name}\nmov x8,#113\nsvc #0\ncbnz x0,bad\n'
    text=f'''
.section .host,"ax"
.global _start
_start:
 mov x0,#{stack & 65535}
 movk x0,#{stack>>16},lsl #16
 sub x0,x0,#16,lsl #12
 mov x1,#65536
 mov x2,#3
 mov x3,#0x32
 mov x4,#-1
 mov x5,#0
 mov x8,#222
 svc #0
 cmp x0,#0
 b.lt bad
 adr x19,input
 mov x20,#0
read_record:
 mov x0,#0
 add x1,x19,x20
 mov x2,#800
 sub x2,x2,x20
 mov x8,#63
 svc #0
 cmn x0,#4
 b.eq read_record
 cmp x0,#0
 b.lt bad
 b.eq eof
 add x20,x20,x0
 cmp x20,#800
 b.ne read_record
 {clock('timer_begin')}
 adr x30,input
 ldr x0,[x30,#248]
 mov sp,x0
 ldr x0,[x30,#264]
 msr nzcv,x0
 ldr x0,[x30,#272]
 msr fpcr,x0
 ldr x0,[x30,#280]
 msr fpsr,x0
 {load_vec}
 {load_gprs}
 ldr x30,[x30,#240]
 b {function}
.global capture
capture:
 sub sp,sp,#800
 {save_gprs}
 str x30,[sp,#240]
 add x0,sp,#800
 str x0,[sp,#248]
 mov x0,#{STOP & 65535}
 movk x0,#{STOP>>16},lsl #16
 str x0,[sp,#256]
 mrs x0,nzcv
 str x0,[sp,#264]
 mrs x0,fpcr
 str x0,[sp,#272]
 mrs x0,fpsr
 str x0,[sp,#280]
 {save_vec}
 {clock('timer_end')}
 mov x19,sp
 mov x20,#800
 bl write_all
 adrp x19,arena
 add x19,x19,:lo12:arena
 mov x20,#{(words*8)&65535}
 movk x20,#{(words*8)>>16},lsl #16
 bl write_all
 adr x19,timer_begin
 mov x20,#32
 bl write_all
 b _start
write_all:
 mov x0,#1
 mov x1,x19
 mov x2,x20
 mov x8,#64
 svc #0
 cmn x0,#4
 b.eq write_all
 cmp x0,#0
 b.le bad
 add x19,x19,x0
 subs x20,x20,x0
 b.ne write_all
 ret
eof:
 cbnz x20,bad
 mov x0,#0
 b exit
bad:
 mov x0,#2
exit:
 mov x8,#93
 svc #0
.section .stop,"ax"
 b capture
.section .aux,"aw",%nobits
input: .skip 800
timer_begin: .skip 16
timer_end: .skip 16
.section .note.GNU-stack,"",%progbits
'''

    return re.sub(r'\badr (x[0-9]+),([a-z_]+)',lambda m:f'adrp {m[1]},{m[2]}\nadd {m[1]},{m[1]},:lo12:{m[2]}',text)

LINKER='''PHDRS { host PT_LOAD FLAGS(5); stop PT_LOAD FLAGS(5); guest PT_LOAD FLAGS(5); data PT_LOAD FLAGS(6); aux PT_LOAD FLAGS(6); }
SECTIONS {
 . = 0x400000; .host : { *(.host) } :host
 . = 0x410000; .stop : { *(.stop) } :stop
 . = 0x420000; .text : { *(.text) } :guest
 . = 0x500000; .data : { *(.data) *(.bss) *(COMMON) } :data
 . = ALIGN(4096); .aux (NOLOAD) : { *(.aux) } :aux
 /DISCARD/ : { *(.eh_frame) *(.comment) *(.note*) }
}'''

def build(label,function,words,root,clang,linker):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    assembly=root/(label+'-adapter.S');assembly.write_text(wrapper(function,words))
    (root/'layout.ld').write_text(LINKER)
    obj=root/(label+'.o');adapter=root/(label+'-adapter.o');elf=root/(label+'.elf');qemu=root/(label+'-qemu.elf');native=root/(label+'-native.so')
    commands=[
      [clang,'--target=aarch64-linux-gnu',*FLAGS,'-DWORDS='+str(words),'-c',str(baseline.ROOT/'bench/elf/workloads.c'),'-o',str(obj)],
      [clang,'--target=aarch64-linux-gnu','-c',str(assembly),'-o',str(adapter)],
      [linker,'-static','--no-relax','-T',str(root/'layout.ld'),'-e',function,str(obj),str(adapter),'-o',str(elf)],
      [clang,'-shared','-fPIC',*FLAGS,'-DWORDS='+str(words),str(baseline.ROOT/'bench/elf/workloads.c'),'-o',str(native)],
    ]
    for command in commands:oracle.invoke(command)
    data=elf.read_bytes();image=elf_image.Image.load(data);names=elf_image.symbols(data)
    modified=bytearray(data);struct.pack_into('<Q',modified,24,names['_start'][0]);qemu.write_bytes(modified);qemu.chmod(0o755)
    if image.stack_top!=((DATA+words*8+4095)//4096)*4096+0x12000:raise RuntimeError('stack layout differs from adapter')
    return dict(elf=elf,qemu=qemu,native=native,image=image,symbols=names,commands=commands,function=function,words=words)


def reference(count,seed,words,sort=False):
    mask=(1<<64)-1;x=seed;memory=[0]*words
    if sort:
        for i in range(min(count,256)):
            x^=(x<<13)&mask;x^=x>>7;x^=(x<<17)&mask;memory[i]=x
        memory[:min(count,256)]=sorted(memory[:min(count,256)])
        value=0
        for i in range(min(count,256)):value^=(memory[i]+i)&mask
    else:
        memory=[seed^j for j in range(words)];total=0
        for _ in range(count):
            x^=(x<<13)&mask;x^=x>>7;x^=(x<<17)&mask
            at=x&(words-1);total=(total+memory[at])&mask;memory[at]=total^x
        value=total^x
    return value,struct.pack('<'+'Q'*len(memory),*memory)
