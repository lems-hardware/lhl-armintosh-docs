"""Permission-premise lifetime and range-boundary differential checks."""
import ctypes
from pathlib import Path
import random
import struct
import elf_checks
import elf_image as elf
from elf_runtime import Runtime


def check(root,clang,linker,runner):
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    rng=random.Random(0x57494e444f57);report=[]
    # Every width, both candidate/control, random 64-bit addresses and each
    # boundary of data, executable memory, the arena and the guarded stack.
    sample=elf_checks.synthetic([0xd503201f]);base=sample.base;top=sample.stack_top
    addresses=[0,(1<<64)-1,(1<<64)-4,base-1,base,base+3,0x500000-8,0x500000-1,
       0x500000,0x500001,0x500fff,0x501000,0x502ff8,0x502ffc,0x503000,top-8,top-4,top]
    addresses += [rng.getrandbits(64) for _ in range(24)]
    for size in range(4):
        words=[(size<<30)|0x39000280,(size<<30)|0x39400282,0xd65f03c0]
        for fast in (False,True):
            runtime=Runtime(elf_checks.synthetic(words),root/str(fast),clang,linker,rw_specialization=fast)
            for address in addresses:
                for budget in (1,4):
                    runtime.reset();runtime.put(0,rng.getrandbits(64));runtime.put(160,address)
                    data=rng.randbytes(3*4096)
                    offset=runtime.check(0x500000,len(data),elf.W)
                    ctypes.memmove(ctypes.addressof(runtime.buffer)+800+offset,data,len(data))
                    expected=elf_checks.reference(runtime,budget,runner);actual=runtime.run(budget)
                    if elf_checks.snapshot(runtime,actual)!=expected:raise RuntimeError(f'window boundary mismatch width={size}, address={address:#x}, fast={fast}, budget={budget}')
                    report.append(dict(kind='boundary',bytes=1<<size,address=address,fast=fast,budget=budget,status=actual['status']))
    # R/W changes to data must retire proof-dependent code on a different page,
    # even when the global W^X premise stays unchanged.
    for permission in (0,elf.R,elf.W,elf.R|elf.W,elf.R|elf.X,elf.W|elf.X,elf.R|elf.W|elf.X):
        runtime=Runtime(elf_checks.synthetic([0xf9000280,0xf9400282,0xd65f03c0]),root/'dependency',clang,linker,rw_specialization=True)
        runtime.put(160,0x500000);runtime.put(0,0xfeedfacecafebeef)
        runtime.compile(runtime.image.entry)
        window=runtime.blocks[runtime.image.entry]['permission_window']
        if not window or not window[0]<=0x501000<window[1]:raise RuntimeError('fixture failed to establish spanning proof')
        runtime.protect(0x501000,4096,permission)
        if runtime.image.entry in runtime.blocks or runtime.slots[0]:raise RuntimeError('data permission change retained dependent native code')
        for address in (0x500ffc,0x501000):
            runtime.put(256,runtime.image.entry);runtime.put(160,address)
            expected=elf_checks.reference(runtime,10,runner);actual=runtime.run(10)
            if elf_checks.snapshot(runtime,actual)!=expected:raise RuntimeError('permission transition mismatch '+str(permission))
        report.append(dict(kind='permission-dependency',permission=permission,status=actual['status'],invalidations=runtime.invalidations))
    # Writes to ordinary RAM do not invalidate a permission-only premise; reset
    # may still retire code conservatively through the adapter's existing policy.
    runtime=Runtime(elf_checks.synthetic([0xf9400280,0xd65f03c0]),root/'writes',clang,linker,rw_specialization=True)
    runtime.compile(runtime.image.entry);key=runtime.blocks[runtime.image.entry]['key']
    runtime.write(0x500000,struct.pack('<Q',0x123456789abcdef0))
    if runtime.blocks[runtime.image.entry]['key']!=key:raise RuntimeError('ordinary data write retired a permission-only proof')
    runtime.put(160,0x500000);expected=elf_checks.reference(runtime,10,runner);actual=runtime.run(10)
    if elf_checks.snapshot(runtime,actual)!=expected or runtime.get(0)!=0x123456789abcdef0:raise RuntimeError('data write was not observed through the fast path')
    report.append(dict(kind='ordinary-data-write',status=0))
    # Re-entering via a permission-revoked stack path uses the full checked path.
    runtime=Runtime(elf_checks.synthetic([0xf90003e0,0xd65f03c0]),root/'stack',clang,linker,rw_specialization=True)
    runtime.put(248,runtime.image.stack_top-8);runtime.compile(runtime.image.entry)
    runtime.protect(runtime.image.stack_top-4096,4096,elf.R)
    expected=elf_checks.reference(runtime,10,runner);actual=runtime.run(10)
    if elf_checks.snapshot(runtime,actual)!=expected or actual['status']!=2:raise RuntimeError('slow stack-path permissions ignored')
    report.append(dict(kind='out-of-window-stack-fault',status=2))
    return dict(seed=0x57494e444f57,address_cases=len(addresses),comparisons=len(report),cases=report)
