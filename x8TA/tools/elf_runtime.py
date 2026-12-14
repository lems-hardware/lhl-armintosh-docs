"""Linux-hosted on-demand AOT adapter; linked blocks use a native tail dispatcher."""
import ctypes
import hashlib
import json
from pathlib import Path
import struct
import time
import baseline
import elf_image
import instruction_oracle as oracle
import state_codegen
import a64_extensions

STOP=0x410000
class AdmissionError(ValueError):pass
class Runtime:
    def __init__(self,image,cache_dir,clang,linker,*,native_links=True,block_words=32,trace_regions=True,batch_budget=True,wx_proof=True,compiler_options=None,rw_specialization=True,host_features=()):
        if not 1<=block_words<=64:raise ValueError('block size must be 1..64')
        if image.entry==STOP:raise ValueError('entry uses the reserved monitor return address')
        self.rw_specialization=rw_specialization
        self.compiler_options=dict(native_flags=True,select_ops=True,extra_gpr=True,fuse_reg_flags=True,forward_loads=True)
        if compiler_options:
            if set(compiler_options)-(set(self.compiler_options)|{'simd_mode','pack_fusion'}):raise ValueError('unknown compiler option')
            self.compiler_options.update(compiler_options)
        self.required_features=('avx2',) if self.compiler_options.get('simd_mode') in ('avx2','packed','auto','adaptive','values','values-packed') else ()
        if not set(self.required_features)<=set(host_features):raise ValueError('SIMD mode requires caller-verified AVX2 and OS YMM support')
        self.image=image;self.cache_dir=Path(cache_dir);self.cache_dir.mkdir(parents=True,exist_ok=True)
        self.clang,self.linker=clang,linker;self.native_links=native_links;self.block_words=block_words;self.trace_regions=trace_regions;self.batch_budget=batch_budget;self.wx_proof=wx_proof
        self.meta=800+image.size;self.permissions=self.meta+48
        self.buffer=ctypes.create_string_buffer(self.permissions+image.size//4096)
        self.slots=(ctypes.c_void_p*((image.code_end-image.code_base)//4))()
        self.blocks={};self.events=[];self.invalidations=0
        self.tools={name:baseline.digest(path) for name,path in [('clang',clang),('linker',linker)]}
        self.reset()

    def put(self,offset,value):struct.pack_into('<Q',self.buffer,offset,value)
    def get(self,offset):return struct.unpack_from('<Q',self.buffer,offset)[0]
    def reset(self,count=0,seed=0):
        memory,permissions=self.image.initial_memory()
        ctypes.memset(self.buffer,0,len(self.buffer));ctypes.memmove(ctypes.addressof(self.buffer)+800,bytes(memory),len(memory))
        ctypes.memmove(ctypes.addressof(self.buffer)+self.permissions,bytes(permissions),len(permissions))
        for offset,value in [(0,count),(8,seed),(240,STOP),(248,self.image.stack_top),(256,self.image.entry),
                             (self.meta+8,self.image.code_base),(self.meta+16,len(self.slots)),(self.meta+24,ctypes.addressof(self.slots))]:self.put(offset,value)
        # Reset may restore modified executable bytes: invalidate old entries.
        if self.blocks and getattr(self,'code_modified',False):self.invalidate(self.image.base,self.image.size)
        self.code_modified=False

    def check(self,address,size,permission):
        if size<=0 or address<self.image.base or address+size>self.image.base+self.image.size:raise ValueError('guest address fault')
        first=(address-self.image.base)//4096;last=(address+size-1-self.image.base)//4096
        flags=ctypes.string_at(ctypes.addressof(self.buffer)+self.permissions+first,last-first+1)
        if any((p&permission)!=permission for p in flags):raise ValueError('guest permission fault')
        return address-self.image.base

    def read(self,address,size,permission=elf_image.R):
        offset=self.check(address,size,permission);return ctypes.string_at(ctypes.addressof(self.buffer)+800+offset,size)

    def invalidate(self,address,size,*,permission_change=False):
        removed=[]
        for pc,block in list(self.blocks.items()):
            window=block.get('permission_window')
            dependency=permission_change and window is not None and address<window[1] and window[0]<address+size
            if (address<block['end'] and pc<address+size) or dependency:
                self.slots[(pc-self.image.code_base)//4]=None
                removed.append(self.blocks.pop(pc))
        # Retain mapped libraries for the adapter lifetime; no concurrent execution.
        if not hasattr(self,'retired'):self.retired=[]
        self.retired.extend(removed);self.invalidations+=len(removed)

    def write(self,address,data):
        offset=self.check(address,len(data),elf_image.W)
        self.invalidate(address,len(data));ctypes.memmove(ctypes.addressof(self.buffer)+800+offset,data,len(data));self.code_modified=True

    def has_wx(self):
        return any(p&6==6 for p in ctypes.string_at(ctypes.addressof(self.buffer)+self.permissions,self.image.size//4096))

    def protect(self,address,size,flags):
        if address%4096 or size<=0 or size%4096 or flags&~7:raise ValueError('page-aligned permissions required')
        if address<self.image.base or address+size>self.image.base+self.image.size:raise ValueError('permission range outside image')
        had_wx=self.has_wx()
        self.invalidate(address,size,permission_change=True)
        offset=(address-self.image.base)//4096
        ctypes.memset(ctypes.addressof(self.buffer)+self.permissions+offset,flags,size//4096)
        if had_wx!=self.has_wx():self.invalidate(self.image.base,self.image.size)
        self.code_modified=True

    def writable_window(self):
        # Prefer loaded writable data over the separately supplied stack. The
        # selected run is checked from current page flags, not ELF declarations.
        flags=ctypes.string_at(ctypes.addressof(self.buffer)+self.permissions,self.image.size//4096)
        runs=[];start=None
        for page,p in enumerate([*flags,0]):
            if p==elf_image.R|elf_image.W:
                if start is None:start=page
            elif start is not None:
                lo=self.image.base+start*4096;hi=self.image.base+page*4096
                if any(s.permissions&elf_image.W and s.address<hi and lo<s.address+s.size for s in self.image.segments):runs.append((lo,hi))
                start=None
        return max(runs,key=lambda span:(span[1]-span[0],-span[0])) if runs else None

    @staticmethod
    def control(w):
        return (w&0x7c000000==0x14000000 or w&0xff000010==0x54000000 or w&0x7e000000==0x34000000
                or w&0xfffffc1f in (0xd61f0000,0xd63f0000,0xd65f0000))

    def compile(self,pc):
        if pc==STOP:raise AdmissionError('reserved monitor return address')
        if pc%4:raise ValueError('misaligned instruction fetch')
        if not self.image.code_base<=pc<self.image.code_end:raise AdmissionError('outside admitted executable segment span')
        begin=time.perf_counter_ns();words=[]
        for n in range(self.block_words):
            address=pc+4*n
            try:raw=self.read(address,4,elf_image.X)
            except ValueError:
                if not words:raise
                break
            word=struct.unpack('<I',raw)[0];words.append(word)
            if self.control(word) and (not self.trace_regions or word&0x7c000000==0x14000000 or word&0xfffffc1f in (0xd61f0000,0xd63f0000,0xd65f0000)):break
        track_writes=not(self.wx_proof and not self.has_wx())
        memory_ops=any((w&0x3f000000==0x39000000 or w&0x3f200c00==0x38200800) and ((w>>22)&3)<=1 for w in words)
        try:extensions=[a64_extensions.decode(w) for w in words]
        except ValueError as error:raise AdmissionError(str(error)) from error
        memory_ops=memory_ops or any((ext or {}).get('kind')=='memory' for ext in extensions)
        window=self.writable_window() if self.rw_specialization and memory_ops else None
        relative_window=tuple(v-self.image.base for v in window) if window else None
        try:source=state_codegen.emit(words,code_base=pc,memory_base=self.image.base,memory_size=self.image.size,
           paged=True,rw_window=relative_window,track_code_writes=track_writes,external=True,native_links=self.native_links,batch_budget=self.batch_budget,fast_addr=False,dispatch='table',**self.compiler_options)
        except ValueError as error:raise AdmissionError(str(error)) from error
        emission=time.perf_counter_ns()-begin
        identity=dict(assembly_sha256=hashlib.sha256(source.encode()).hexdigest(),tools=self.tools,flags=['-shared','-fPIC'])
        if self.required_features:identity['required_features']=list(self.required_features)
        key=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest();root=self.cache_dir/key;root.mkdir(exist_ok=True)
        library=root/'block.so';manifest=root/'manifest.json';hit=manifest.exists();start=time.perf_counter_ns()
        if hit:
            saved=json.loads(manifest.read_text())
            if saved['identity']!=identity or saved['library_sha256']!=baseline.digest(library):raise RuntimeError('invalid persistent block cache')
        else:
            (root/'block.S').write_text(source)
            oracle.invoke([self.clang,'--ld-path='+self.linker,'-shared','-fPIC',str(root/'block.S'),'-o',str(library)])
            manifest.write_text(json.dumps(dict(identity=identity,library_sha256=baseline.digest(library)),indent=2)+'\n')
        construction=time.perf_counter_ns()-start;start=time.perf_counter_ns()
        module=ctypes.CDLL(str(library));fn=module.execute;fn.argtypes=[ctypes.c_void_p,ctypes.c_uint64];fn.restype=ctypes.c_int
        sizes=elf_image.symbols(library.read_bytes());size=sum(v[1] for name,v in sizes.items() if name in ('execute','execute_precise'))
        block=dict(permission_window=window,module=module,fn=fn,end=pc+len(words)*4,words=words,key=key,code_bytes=size)
        self.blocks[pc]=block;self.slots[(pc-self.image.code_base)//4]=ctypes.cast(fn,ctypes.c_void_p).value
        self.events.append(dict(pc=pc,words=[f'{w:08x}' for w in words],cache_hit=hit,permission_window=window,code_write_checks=track_writes,emission_ns=emission,
           lookup_or_compile_ns=construction,load_and_symbols_ns=time.perf_counter_ns()-start,code_bytes=size,library_bytes=library.stat().st_size,key=key))
        return block

    def run(self,budget=10000000):
        if not 0<=budget<1<<64:raise ValueError('instruction budget must be uint64')
        begin=time.perf_counter_ns();transfers=0
        while self.get(256)!=STOP:
            pc=self.get(256)
            try:
                if pc%4:raise ValueError('misaligned instruction fetch')
                self.check(pc,4,elf_image.X)
                if budget==0:return dict(status=3,pc=pc,budget_remaining=0,host_resolutions=transfers,elapsed_ns=time.perf_counter_ns()-begin)
                block=self.blocks.get(pc) or self.compile(pc)
            except ValueError as error:
                return dict(status=1 if isinstance(error,AdmissionError) else 4,pc=pc,budget_remaining=budget,host_resolutions=transfers,elapsed_ns=time.perf_counter_ns()-begin,error=str(error))
            status=block['fn'](self.buffer,budget);budget=self.get(self.meta);transfers+=1
            if status==6:
                self.invalidate(self.get(self.meta+32),self.get(self.meta+40));self.code_modified=True
                continue
            if status not in (0,5):return dict(status=status,pc=self.get(256),budget_remaining=budget,host_resolutions=transfers,elapsed_ns=time.perf_counter_ns()-begin)
        return dict(status=0,pc=STOP,budget_remaining=budget,host_resolutions=transfers,elapsed_ns=time.perf_counter_ns()-begin)
