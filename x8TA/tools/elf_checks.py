"""Differential execution checks for image permissions, budgets and invalidation."""
import ctypes
from pathlib import Path
import random
import struct
import baseline
import elf_image as elf
import instruction_oracle as oracle
from elf_runtime import Runtime,STOP


def reference(runtime,budget,runner):
    initial=runtime.buffer.raw
    payload=struct.pack('<4Q',runtime.image.base,runtime.image.size,STOP,budget)+initial[:800+runtime.image.size]+initial[runtime.permissions:]
    return oracle.invoke([str(runner)],payload)

def snapshot(runtime,result):
    return struct.pack('<IQ',result['status'],result['budget_remaining'])+runtime.buffer.raw[:800+runtime.image.size]

def synthetic(words):
    code=struct.pack('<'+'I'*len(words),*words);base=0x420000;data=0x500000;top=data+4*4096+65536
    return elf.Image(base,base,top-base,[elf.Segment(base,code,4096,elf.R|elf.X),elf.Segment(data,bytes(3*4096),3*4096,elf.R|elf.W)],top,base,base+len(code),65536)

def memory_checks(root,clang,linker,runner,*,rw_specialization=False):
    cases=[
      ('indirect-misaligned-zero-budget',[0xd61f0280],0x420002,4),
      ('indirect-nx-target',[0xd61f0280],0x500000,4),
      ('cross-page-load',[0xf9400280,0xd65f03c0],0x500000+4092,2),
      ('cross-page-store',[0xf9000280,0xd65f03c0],0x500000+4092,2),
      ('read-rx',[0xf9400280,0xd65f03c0],0x420000,0),
      ('write-rx',[0xf9000280,0xd65f03c0],0x420000,2),
      ('below-image',[0xf9400280,0xd65f03c0],0x41ffff,2),
      ('unaligned-ram',[0xf9400280,0xd65f03c0],0x500003,0),
      ('forward-initial-invalid',[0xf940028f,0xf940028f,0xd65f03c0],0x41ffff,2),
      ('forward-identical-loads',[0xf940028f,0xf940028f,0xd65f03c0],0x500000,0),
      ('forward-invalid-sentinel',[0xf940028f,0xd1000681,0xf940002f,0xd65f03c0],0x500000,2),
      ('stack-roundtrip',[0xd10043ff,0xf90003e0,0xd2800000,0xf94003e0,0x910043ff,0xd65f03c0],0x500000,0),
    ]
    report=[]
    for label,words,address,status in cases:
        for linked in (False,True):
            runtime=Runtime(synthetic(words),root,clang,linker,rw_specialization=rw_specialization,native_links=linked,block_words=32 if label.startswith('forward-') else 2)
            for budget in (0,1,2,3,5,20):
                runtime.reset();runtime.put(0,0x123456789abcdef0);runtime.put(160,address)
                runtime.protect(0x501000,4096,0)
                expected=reference(runtime,budget,runner);result=runtime.run(budget)
                if snapshot(runtime,result)!=expected:raise RuntimeError(f'{label}/{linked}/{budget}: state or partial-write mismatch at {oracle.first_difference(expected,snapshot(runtime,result))}')
                if budget==20 and result['status']!=status:raise RuntimeError(label+': wrong terminal status')
                report.append(dict(name=label,native_links=linked,budget=budget,status=result['status']))
    # Compile the old target first, then overwrite a later instruction from the guest.
    runtime=Runtime(synthetic([0xb9000280,0xd503201f,0xd65f03c0]),root,clang,linker,rw_specialization=rw_specialization)
    runtime.protect(0x420000,4096,elf.R|elf.W|elf.X);runtime.put(0,0xd2800540);runtime.put(160,0x420004)
    runtime.compile(0x420004)
    expected=reference(runtime,20,runner);result=runtime.run(20)
    if snapshot(runtime,result)!=expected or runtime.get(0)!=42 or runtime.invalidations<2:raise RuntimeError('guest code-write invalidation failed')
    report.append(dict(name='guest-code-write',status=0,invalidations=runtime.invalidations))
    # Host permission/write operations must retire populated native slots too.
    runtime=Runtime(synthetic([0xd2800020,0xd65f03c0]),root,clang,linker,rw_specialization=rw_specialization);result=runtime.run(20)
    if result['status'] or runtime.get(0)!=1:raise RuntimeError('initial host patch fixture failed')
    runtime.protect(0x420000,4096,elf.R|elf.W);runtime.write(0x420000,struct.pack('<I',0xd2800040));runtime.protect(0x420000,4096,elf.R|elf.X)
    runtime.put(256,0x420000);expected=reference(runtime,20,runner);result=runtime.run(20)
    if snapshot(runtime,result)!=expected or runtime.get(0)!=2:raise RuntimeError('host code-write invalidation failed')
    runtime.protect(0x420000,4096,elf.R);runtime.put(256,0x420000);expected=reference(runtime,20,runner);result=runtime.run(20)
    if snapshot(runtime,result)!=expected or result['status']!=4:raise RuntimeError('execute revocation failed')
    report.append(dict(name='host-write-and-execute-revocation',status=result['status'],invalidations=runtime.invalidations))
    runtime=Runtime(synthetic([0xf9000280,0xd65f03c0]),root,clang,linker,rw_specialization=rw_specialization)
    runtime.compile(0x420000)
    if runtime.events[-1]['code_write_checks']:raise RuntimeError('W^X proof did not specialize stores')
    runtime.protect(0x500000,4096,elf.R|elf.W|elf.X)
    if runtime.blocks or any(runtime.slots):raise RuntimeError('W^X transition left dependent native entries')
    runtime.compile(0x420000)
    if not runtime.events[-1]['code_write_checks']:raise RuntimeError('W^X transition did not restore write tracking')
    report.append(dict(name='wx-proof-dependency-invalidation',status=0))
    return report


def instruction_programs():
    cases=[]
    for sf in (0,1):
        for sub in (0,1):
            for flags in (0,1):
                for shift in range(3):
                    w=(sf<<31)|(sub<<30)|(flags<<29)|0x0b000000|(shift<<22)|(2<<16)|((31 if not sf else 63)<<10)|(1<<5)|3
                    cases.append((f'addreg-{sf}-{sub}-{flags}-{shift}',[w]))
        for opc in range(4):
            for shift in range(4):
                cases.append((f'logical-{sf}-{opc}-{shift}',[(sf<<31)|(opc<<29)|0x0a000000|(shift<<22)|(2<<16)|(7<<10)|(1<<5)|3]))
        for cond in range(16):cases.append((f'csel-{sf}-{cond}',[(sf<<31)|0x1a800000|(2<<16)|(cond<<12)|(1<<5)|3]))
        for opc in range(4):
            # Repeated byte masks, assembled immediate fields chosen independently.
            cases.append((f'logical-imm-{sf}-{opc}',[(sf<<31)|(opc<<29)|0x12000000|(0x27<<10)|(1<<5)|3]))
    cases += [('adr-forward',[0x10000020]),('adr-backward',[0x10ffffe0]),('adrp-forward',[0xb0000000]),('adrp-backward',[0xf0ffffe0])]
    for size in range(4):
        for option in (2,3,6,7):
            cases.append((f'indexed-{size}-{option}',[0xd2800025,(size<<30)|0x38200800|(5<<16)|(option<<13)|(1<<12)|(20<<5),
               (size<<30)|0x38600800|(5<<16)|(option<<13)|(1<<12)|(20<<5)|3]))
    for sf in (0,1):
        for sub in (0,1):
            for cond in range(16):
                setter=(sf<<31)|(sub<<30)|0x2b000000|(2<<16)|(1<<5)|3
                cases.append((f'reg-flag-branch-{sf}-{sub}-{cond}',[setter,0x54000040|cond,0xd2800020,0xd503201f]))
    cases += [
      ('forward-same-address',[0xf940028f,0xf940028f]),
      ('forward-destination-write',[0xf940028f,0x910005ef,0xf940028f]),
      ('forward-aliasing-store',[0xf940028f,0xf9000280,0xf940028f]),
      ('forward-width-change',[0xf940028f,0xb940028f,0xf940028f]),
    ]
    cases += [(f'initial-cond-{cond}',[0x54000040|cond,0xd2800020,0xd503201f]) for cond in range(16)]
    for size in range(4):
        for option in (6,7):
            cases.append((f'signed-index-{size}-{option}',[0x91020295,0x92800005,
                (size<<30)|0x38200800|(5<<16)|(option<<13)|(1<<12)|(21<<5),
                (size<<30)|0x38600800|(5<<16)|(option<<13)|(1<<12)|(21<<5)|3]))
    return cases


def instruction_checks(root,clang,linker,qemu,runner):
    from execution_suite import arm_binary
    from tune_codegen import bind,invoke_state
    configurations={'linear':{},'table':{},'research':dict(native_flags=True,select_ops=True,extra_gpr=True,fuse_reg_flags=True,forward_loads=True),
       'native-flags':dict(native_flags=True),'selection':dict(select_ops=True),'six-gprs':dict(extra_gpr=True),'reg-fusion':dict(fuse_reg_flags=True),'load-forwarding':dict(forward_loads=True)}
    inputs=b''.join(oracle.state(random.Random(9000+n),n) for n in range(16))
    rows=[inputs[n*1056:(n+1)*1056] for n in range(16)];cases=[]
    for label,words in instruction_programs():
        raw=root/'instruction.bin';raw.write_bytes(struct.pack('<'+'I'*len(words),*words))
        arm=arm_binary('instruction',words,root,clang,linker)
        expected=oracle.invoke([qemu,'-cpu','max',str(arm)],inputs)
        oracle.validate_outputs(expected,oracle.invoke([str(runner),str(raw)],inputs),16)
        for mode,options in configurations.items():
            source=root/'instruction.S';source.write_text(__import__('state_codegen').emit(words,dispatch='linear' if mode=='linear' else 'table',**options))
            # Unique paths avoid the dynamic loader reusing a previous image.
            library=root/(label+'-'+mode+'.so')
            oracle.invoke([clang,'--ld-path='+linker,'-shared','-fPIC',str(source),'-o',str(library)])
            module,fn=bind(library);actual=b''.join(invoke_state(fn,d,16) for d in rows)
            wanted=b''.join(struct.pack('<I',0)+expected[n*1056:(n+1)*1056] for n in range(16))
            if actual!=wanted:raise RuntimeError(label+'/'+mode+': full-state mismatch at '+str(oracle.first_difference(wanted,actual)))
        cases.append(dict(name=label,words=[f'{w:08x}' for w in words]))
    return dict(programs=len(cases),states_per_program=16,configurations=len(configurations),options=configurations,comparisons=len(cases)*16*len(configurations),cases=cases)
