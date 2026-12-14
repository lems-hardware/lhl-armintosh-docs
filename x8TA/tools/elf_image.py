"""Bounded ELF64/AArch64 ET_EXEC loader and explicit guest memory permissions.

No host pointers are guest addresses. This module has no executable-memory API.
"""
from dataclasses import dataclass
import struct

PAGE=4096
R,W,X=1,2,4
MAX_MEMORY=64*1024*1024

@dataclass(frozen=True)
class Segment:
    address:int
    data:bytes
    size:int
    permissions:int

@dataclass
class Image:
    entry:int
    base:int
    size:int
    segments:list
    stack_top:int
    code_base:int
    code_end:int
    stack_size:int

    @classmethod
    def load(cls,data,stack_size=65536):
        if len(data)<64 or data[:7]!=b'\x7fELF\x02\x01\x01':raise ValueError('expected little-endian ELF64')
        kind,machine,version=struct.unpack_from('<HHI',data,16)
        entry,phoff=struct.unpack_from('<QQ',data,24)
        ehsize,phsize,phnum=struct.unpack_from('<HHH',data,52)
        if (kind,machine,version,ehsize,phsize)!=(2,183,1,64,56) or not 1<=phnum<=128:raise ValueError('unsupported ELF header')
        if phoff<64 or phoff+phsize*phnum>len(data):raise ValueError('truncated program headers')
        if stack_size<=0 or stack_size%PAGE or stack_size>MAX_MEMORY:raise ValueError('invalid stack size')
        segments=[];pages=set()
        for i in range(phnum):
            ptype,flags,offset,address,physical,filesz,memsz,align=struct.unpack_from('<IIQQQQQQ',data,phoff+i*phsize)
            if ptype in (2,3):raise ValueError('dynamic/interpreter ELF unsupported')
            if ptype!=1:continue
            if not memsz:continue
            if flags&~7 or not flags or filesz>memsz or offset+filesz>len(data):raise ValueError('invalid load segment')
            if address<PAGE or address+memsz>0x7fffffff:raise ValueError('unsupported guest address')
            if align not in (0,1) and (align&(align-1) or address%align!=offset%align):raise ValueError('invalid segment alignment')
            lo=address//PAGE;hi=(address+memsz+PAGE-1)//PAGE
            if hi-lo>MAX_MEMORY//PAGE or any(n in pages for n in range(lo,hi)):raise ValueError('overlapping or oversized load segments')
            pages.update(range(lo,hi))
            permission=(R if flags&4 else 0)|(W if flags&2 else 0)|(X if flags&1 else 0)
            segments.append(Segment(address,data[offset:offset+filesz],memsz,permission))
        executable=[s for s in segments if s.permissions&X]
        if not executable or entry%4 or not any(s.address<=entry<s.address+s.size for s in executable):raise ValueError('entry is not executable')
        base=min(s.address for s in segments)&~(PAGE-1)
        end=(max(s.address+s.size for s in segments)+PAGE-1)&~(PAGE-1)
        # One unmapped guard page separates the image from the RW stack.
        stack_top=end+PAGE+stack_size
        if stack_top-base>MAX_MEMORY:raise ValueError('guest image exceeds memory limit')
        code_base=min(s.address for s in executable)&~3
        code_end=(max(s.address+s.size for s in executable)+3)&~3
        return cls(entry,base,stack_top-base,segments,stack_top,code_base,code_end,stack_size)

    def initial_memory(self):
        memory=bytearray(self.size);permissions=bytearray(self.size//PAGE)
        for s in self.segments:
            offset=s.address-self.base;memory[offset:offset+len(s.data)]=s.data
            for page in range(offset//PAGE,(offset+s.size+PAGE-1)//PAGE):permissions[page]=s.permissions
        for page in range((self.stack_top-self.base-self.stack_size)//PAGE,len(permissions)):permissions[page]=R|W
        return memory,permissions


def symbols(data):
    """Read symbols for fixture inspection; runtime entry comes from ELF e_entry."""
    shoff=struct.unpack_from('<Q',data,40)[0];shsize,shnum=struct.unpack_from('<HH',data,58)
    if shsize!=64 or shoff+shsize*shnum>len(data):raise ValueError('invalid section table')
    headers=[struct.unpack_from('<IIQQQQIIQQ',data,shoff+i*shsize) for i in range(shnum)]
    result={}
    for h in headers:
        if h[1]!=2:continue
        if h[9]!=24 or h[6]>=len(headers) or h[4]+h[5]>len(data):raise ValueError('invalid symbol table')
        string=headers[h[6]]
        if string[4]+string[5]>len(data):raise ValueError('invalid string table')
        names=data[string[4]:string[4]+string[5]]
        for off in range(h[4],h[4]+h[5],24):
            name,info,other,section,value,size=struct.unpack_from('<IBBHQQ',data,off)
            if section and name<len(names):result[names[name:].split(b'\0',1)[0].decode()]=(value,size)
    return result
