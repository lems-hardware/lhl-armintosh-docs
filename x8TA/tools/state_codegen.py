"""AOT x86 assembly emitter for the admitted integer/control/RAM state protocol.

Guest state is settled to the wire buffer on every return. Optional register
retention and deferred NZCV do not change the exit contract. No helper fallback.
The generated function is int execute(record*, instruction_budget).
"""
import instruction_oracle as oracle
from collections import Counter
import a64_extensions
import simd_packing


def retained_registers(words, extra=False):
    """Choose retained GPRs from instruction usage, independent of register IDs."""
    uses = Counter()
    for w in words:
        rd, rn, rm = w & 31, (w >> 5) & 31, (w >> 16) & 31
        registers = []
        if w & 0x1f800000 == 0x12800000:
            registers = [rd] * (2 if (w >> 29) & 3 == 3 else 1)
        elif w & 0x1f800000 == 0x11000000:
            registers = [rn, rd]
        elif w & 0x7f200000 == 0x4a000000:
            registers = [rn, rm, rd]
        elif w & 0x3f000000 == 0x39000000:
            registers = [rn, rd]
        elif w & 0x7e000000 == 0x34000000:
            registers = [rd]
        if w & 0xfffffc1f in (0xd61f0000, 0xd63f0000, 0xd65f0000): registers.append(rn)
        if w & 0xfc000000 == 0x94000000 or w & 0xfffffc1f == 0xd63f0000: registers.append(30)
        if w & 0x1f200000 == 0x0b000000: registers += [rn,rm,rd]
        elif (w & 0x1f000000 == 0x0a000000 or w & 0x1f800000 == 0x12000000) and w & 0x7f200000 != 0x4a000000:
            registers += [rn,rd]+([rm] if w & 0x1f000000 == 0x0a000000 else [])
        elif w & 0x1f000000 == 0x10000000: registers.append(rd)
        elif w & 0x7fe00c00 == 0x1a800000: registers += [rn,rm,rd]
        elif w & 0x3f200c00 == 0x38200800: registers += [rn,rm,rd]
        uses.update(n for n in registers if n != 31)
    hosts = [("rbx", "ebx"), ("r12", "r12d"), ("r13", "r13d"),
             ("r14", "r14d"), ("r15", "r15d")]
    if extra:hosts.append(('rbp','ebp'))
    chosen = sorted(uses, key=lambda n: (-uses[n], n))[:len(hosts)]
    return dict(zip(chosen, hosts))


def invariant_memory_base(words):
    bases, written = Counter(), set()
    for w in words:
        rd, rn = w & 31, (w >> 5) & 31
        if w & 0x3f000000 == 0x39000000 and ((w >> 22) & 3) <= 1:
            if rn != 31: bases[rn] += 1
            if w & (1 << 22): written.add(rd)
        elif (w & 0x1f800000 in (0x12800000, 0x11000000)
              or w & 0x7f200000 == 0x4a000000):
            written.add(rd)
        if w & 0xfc000000 == 0x94000000 or w & 0xfffffc1f == 0xd63f0000: written.add(30)
        if (w & 0x1f200000 == 0x0b000000 or w & 0x1f000000 in (0x0a000000,0x12000000,0x10000000)
            or w & 0x7fe00c00 == 0x1a800000):written.add(rd)
        if w & 0x3f200c00 == 0x38200800 and ((w>>22)&3)<=1:
            if rn!=31:bases[rn]+=1
            if w&(1<<22):written.add(rd)
    choices = [n for n in bases if n not in written]
    return min(choices, key=lambda n: (-bases[n], n)) if choices else None


def emit(words, *, simd_mode="state", pack_fusion=True, barrier_elision=True, native_flags=False, select_ops=False, extra_gpr=False, fuse_reg_flags=False, forward_loads=False, rw_window=None, code_base=oracle.CODE, memory_base=oracle.DATA, memory_size=256, paged=False, track_code_writes=True, external=False, native_links=False, link=True, dispatch='linear', cache=True, lazy=True, exit_pc=True, direct_alu=True, batch_budget=True, fast_addr=True, fuse_flags=True, lahf=False):
    if not 1 <= len(words) <= 64 or any(not 0 <= w <= 0xffffffff for w in words):
        raise ValueError('program must contain 1..64 words')
    if dispatch not in ('linear', 'table'):
        raise ValueError('dispatch must be linear or table')
    if not 0 < memory_size <= 64*1024*1024 or not 0 <= memory_base < (1<<31) or not 0 <= code_base < (1<<31):
        raise ValueError('unsupported memory/code layout')
    if paged and (memory_base%4096 or memory_size%4096):
        raise ValueError('paged execution requires aligned RAM')
    if rw_window is not None:
        if (not paged or not isinstance(rw_window,(tuple,list)) or len(rw_window)!=2 or not all(isinstance(v,int) for v in rw_window)
            or not 0<=rw_window[0]<rw_window[1]<=memory_size or any(v%4096 for v in rw_window)):
            raise ValueError('RW window must be a page-aligned span inside paged RAM')
        rw_window=tuple(rw_window)
    extensions=[a64_extensions.decode(w) for w in words]
    vector_plan=simd_packing.plan(words,simd_mode,pack_fusion and batch_budget)
    vector_mode=vector_plan["mode"]
    vector_registers=vector_plan["registers"];vector_pairs=vector_plan["pairs"]
    vector_groups=vector_plan.get('groups',[])
    vector_slots={2*n+half:(host,half) for n,host in vector_pairs.items() for half in (0,1)}
    vector_slots.update({n:(group['host'],half) for group in vector_groups for half,n in enumerate(group['members'])})
    avx=vector_mode in ("avx2","packed","adaptive","values","values-packed")
    if any(extensions):
        # The old invariant/forwarding analyses know only scalar instructions.
        # Extended accesses and ordering boundaries must not inherit their proof.
        fast_addr=False
        forward_loads=False
    meta=800+memory_size
    permissions=meta+48
    address_base = invariant_memory_base(words) if fast_addr else None
    pinned = retained_registers(words,extra=extra_gpr and address_base is None) if cache else {}
    flag_image=native_flags and lazy and not lahf
    load_counts=Counter(w&31 for w in words if (w&0x3f000000==0x39000000 or w&0x3f200c00==0x38200800)
                        and ((w>>22)&3)==1 and w>>30==3 and (w&31)<30)
    eligible=[n for n,count in load_counts.items() if count>=2]
    forward_target=max(eligible,key=lambda n:(load_counts[n],-n)) if forward_loads and address_base is None and eligible else None
    preserved = list(pinned.values()) + ([('rbp','ebp')] if address_base is not None else [])
    def control(w):
        return (w & 0x7c000000 == 0x14000000 or w & 0xff000010 == 0x54000000
                or w & 0x7e000000 == 0x34000000
                or w & 0xfffffc1f in (0xd61f0000, 0xd63f0000, 0xd65f0000))
    fused = set()
    if batch_budget and lazy and fuse_flags:
        fused = {i for i in range(1,len(words)) if words[i] & 0xff000010 == 0x54000000
                 and (words[i-1] & 0x1f800000 == 0x11000000 or (fuse_reg_flags and words[i-1] & 0x1f200000 == 0x0b000000)) and words[i-1] & (1<<29)}
    segment_lengths = []
    for i in range(len(words)):
        end = next((j for j in range(i,len(words)) if control(words[j])),len(words)-1)
        segment_lengths.append(end-i+1)
    out = ['.text', '.p2align 4', '.global execute', '.type execute,@function', 'execute:']
    for n,(host,_) in pinned.items():
        out += [f'push %{host}', f'mov {8*n}(%rdi),%{host}']
    if address_base is not None:
        out.append('push %rbp')
        source = '%'+pinned[address_base][0] if address_base in pinned else f'{8*address_base}(%rdi)'
        out.extend([f'mov {source},%rbp',f'sub ${memory_base},%rbp', 'lea 800(%rdi,%rbp),%r11'])
    for n,host in vector_registers.items():
        out.append(f'{"v" if avx else ""}movdqu {288+16*n}(%rdi),%xmm{host}')
    for n,host in vector_pairs.items():out.append(f'vmovdqu {288+32*n}(%rdi),%ymm{host}')
    for group in vector_groups:
        lo,hi=group['members'];host=group['host']
        if hi==lo+1:out.append(f'vmovdqu {288+16*lo}(%rdi),%ymm{host}')
        else:out.extend([f'vmovdqu {288+16*lo}(%rdi),%xmm{host}',f'vinserti128 $1,{288+16*hi}(%rdi),%ymm{host},%ymm{host}'])
    if lazy: out.append('xor %ecx,%ecx')  # 0=materialized, 2=ADD, 3=SUB
    if flag_image:
        # Native-shaped initial NZCV image; ECX remains clean so an exit without
        # a flag writer preserves the original record rather than canonicalizing.
        out.extend(['mov 264(%rdi),%r8','shr $24,%r8','and $192,%r8d',
                    'mov 264(%rdi),%r9','shr $29,%r9','and $1,%r9d','or %r9,%r8',
                    'mov 264(%rdi),%r9','shr $17,%r9','and $2048,%r9d','or %r9,%r8'])
    if forward_target is not None:out.append('mov $-1,%r11')
    out.append('mov 256(%rdi),%rax')
    out.append('.Ldispatch:')
    if dispatch == 'table':
        out.extend(['mov %rax,%rdx', f'sub ${code_base},%rdx',
                    f'cmp ${4*len(words)},%rdx', 'ja .Linvalid',
                    'test $3,%edx', 'jnz .Linvalid', 'shr $2,%rdx',
                    'lea .Ltargets(%rip),%rax', 'movslq (%rax,%rdx,4),%rdx',
                    'add %rdx,%rax', 'jmp *%rax'])
    else:
        for i in range(len(words)+1):
            out += [f'cmp ${code_base+4*i},%rax', f'je .Li{i}']
        out.append('jmp .Linvalid')
    out += ['.Linvalid:', 'mov %rax,256(%rdi)', f'mov ${5 if external else 4},%eax', 'jmp .Lreturn']
    slow_checks=[]
    edges = set()
    def edge_label(n):return f'.Ledge_m{-n}' if n<0 else f'.Ledge{n}'
    if batch_budget:
        for i,length in enumerate(segment_lengths):
            out.extend([f'.Li{i}:', f'cmp ${length},%rsi',f'jb .Lshort{i}',
                        f'sub ${length},%rsi',f'jmp .Lgeneric{i}' if i in fused else f'jmp .Lf{i}',f'.Lshort{i}:',
                        f'movq ${code_base+4*i},256(%rdi)','jmp .Lfallback'])

    def load(n, host='rax', sp=False):
        if n == 31 and not sp:
            out.append(f'xor %{host},%{host}')
        elif n in pinned:
            out.append(f'mov %{pinned[n][0]},%{host}')
        else:
            out.append(f'mov {248 if n == 31 else 8*n}(%rdi),%{host}')

    def store(n, sp=False):
        if n in pinned:
            out.append(f'mov %rax,%{pinned[n][0]}')
        elif n != 31 or sp:
            out.append(f'mov %rax,{248 if n == 31 else 8*n}(%rdi)')

    def vector_load(n,scratch):
        if n in vector_slots:
            host,half=vector_slots[n]
            if half:out.append(f'vextracti128 $1,%ymm{host},%xmm{scratch}')
            else:out.append(f'vmovdqa %xmm{host},%xmm{scratch}')
        elif n in vector_registers:
            out.append(f'{"v" if avx else ""}movdqa %xmm{vector_registers[n]},%xmm{scratch}')
        else:out.append(f'{"v" if avx else ""}movdqu {288+16*n}(%rdi),%xmm{scratch}')

    def vector_store(n):
        if n in vector_slots:
            host,half=vector_slots[n]
            out.append(f'vinserti128 ${half},%xmm0,%ymm{host},%ymm{host}')
        elif n in vector_registers:
            out.append(f'{"v" if avx else ""}movdqa %xmm0,%xmm{vector_registers[n]}')
        else:out.append(f'{"v" if avx else ""}movdqu %xmm0,{288+16*n}(%rdi)')

    def adaptive_operand(n,scratch,allow_memory=False):
        if n in vector_registers:return f'%xmm{vector_registers[n]}'
        if n in vector_slots:
            host,half=vector_slots[n]
            if not half:return f'%xmm{host}'
            out.append(f'vextracti128 $1,%ymm{host},%xmm{scratch}')
            return f'%xmm{scratch}'
        if allow_memory:return f'{288+16*n}(%rdi)'
        out.append(f'vmovdqu {288+16*n}(%rdi),%xmm{scratch}')
        return f'%xmm{scratch}'

    def target(i, value, bits):
        if value & (1 << (bits-1)): value -= 1 << bits
        n = i+value
        if not 0 <= n <= len(words):
            if not external: raise ValueError('branch outside admitted code')
            edges.add(n)
            return edge_label(n)
        if link: return f'.Li{n}'
        edges.add(n)
        return edge_label(n)

    def flags(sub):
        if lazy:
            if lahf:
                # Preserve native flags for a following fused Jcc. SETO follows
                # the native condition-code approach illustrated in Captive Fig.4.
                out.extend(['lahf','seto %ch','movzbl %ah,%edx','mov %edx,%r8d',f'mov ${3 if sub else 2},%cl'])
            else:out.extend(['pushfq', 'pop %r8', f'mov ${3 if sub else 2},%ecx'])
            return
        out.extend(['pushfq', 'pop %r8', 'xor %r9d,%r9d'])
        for source,destination,invert in [(7,31,False),(6,30,False),(0,29,sub),(11,28,False)]:
            out.extend(['mov %r8,%r10', f'shr ${source},%r10', 'and $1,%r10d'])
            if invert: out.append('xor $1,%r10d')
            out.extend([f'shl ${destination},%r10', 'or %r10,%r9'])
        out.append('mov %r9,264(%rdi)')

    serial = 0
    def branch_condition(cond, dest):
        nonlocal serial
        serial += 1
        fallback=f'.Lflags_fallback{serial}'
        done=f'.Lflags_done{serial}'
        if lazy and cond < 14:
            if not flag_image:out.extend(['test %ecx,%ecx', f'jz {fallback}'])
            pair=cond>>1
            if pair in (0,2,3):
                if pair==3 and lahf:out.append('test $256,%ecx')
                else:out.append(f'test ${[64,0,128,2048][pair]},%r8')
                jump='jnz'
            elif pair==1:
                out.extend(['mov %r8,%rax','xor %rcx,%rax','test $1,%eax']);jump='jnz'
            elif pair==4:
                out.extend(['mov %r8,%rax','xor %rcx,%rax','and $1,%eax',
                            'mov %r8,%rdx','shr $5,%rdx','and $2,%edx','or %edx,%eax','cmp $1,%eax']);jump='je'
            else:
                if lahf:
                    out.extend(['mov %r8,%rdx','shr $7,%rdx','mov %ecx,%eax','shr $8,%eax','xor %eax,%edx','and $1,%edx'])
                    if pair==6:out.extend(['mov %r8,%rax','shr $6,%rax','and $1,%eax','or %eax,%edx'])
                else:
                    out.extend(['mov %r8,%rdx','shr $4,%rdx','xor %r8,%rdx','and $128,%edx'])
                    if pair==6:out.extend(['mov %r8,%rax','shl $1,%rax','and $128,%eax','or %eax,%edx'])
                out.append('test %edx,%edx');jump='jz'
            if cond&1:jump={'jnz':'jz','je':'jne','jz':'jnz'}[jump]
            if flag_image:
                out.append(f'{jump} {dest}');return
            out.extend([f'{jump} {dest}', f'jmp {done}', f'{fallback}:'])
        if cond >= 14:
            out.append(f'jmp {dest}'); return
        out.append('mov 264(%rdi),%eax')
        out.append('shr $28,%eax')
        pair = cond >> 1
        if pair <= 3:
            out.append(f'test ${[4,2,8,1][pair]},%eax')
            jump = 'jnz'
        elif pair == 4:
            out.extend(['and $6,%eax', 'cmp $2,%eax']); jump='je'
        else:
            out.extend(['mov %eax,%edx', 'shr $3,%edx', 'xor %eax,%edx', 'and $1,%edx'])
            if pair == 6:
                out.extend(['shr $2,%eax', 'and $1,%eax', 'or %eax,%edx'])
            out.append('test %edx,%edx'); jump='jz'
        if cond & 1: jump={'jnz':'jz','je':'jne','jz':'jnz'}[jump]
        out.append(f'{jump} {dest}')
        if lazy:out.append(f'{done}:')

    value_windows={}
    if vector_mode in ('values','values-packed') and batch_budget and exit_pc:
        import neon_values
        for start,end in neon_values.windows(words):
            body,_=neon_values.compile_window(words[start:end],packing=vector_mode=='values-packed' and pack_fusion)
            value_windows[start]=(end,body)
    second_labels={i+1 for i in vector_plan["fusions"]}
    for i,w in enumerate(words):
        instruction_start=len(out)
        sf=bool(w>>31); rd=w&31; rn=(w>>5)&31
        ext=extensions[i]
        out.append(f'.Lf{i}:' if batch_budget else f'.Li{i}:')
        if i in value_windows:out.append(f'jmp .LV{i}')
        memory_op=(w&0x3f000000==0x39000000 or w&0x3f200c00==0x38200800) and ((w>>22)&3)<=1
        cached_load=forward_target is not None and memory_op and bool(w&(1<<22)) and w>>30==3 and rd==forward_target
        if forward_target is not None and ((memory_op and not w&(1<<22)) or (not control(w) and rd==forward_target and not cached_load)):
            out.append('mov $-1,%r11')
        if not exit_pc:out.append(f'movq ${code_base+4*i},256(%rdi)')
        if not batch_budget:out.extend(['sub $1,%rsi', f'jb .Lbudget{i}'])
        width='q' if sf else 'l'; a='%rax' if sf else '%eax'; d='%rdx' if sf else '%edx'
        mask=(1<<64)-1 if sf else (1<<32)-1
        if ext and ext['kind']=='simd':
            rm=(w>>16)&31
            pair=vector_plan["fusions"].get(i)
            op=ext['op']
            opcode={'and':'pand','or':'por','xor':'pxor'}.get(op)
            if opcode is None:opcode='p'+op+{1:'b',2:'w',4:'d',8:'q'}[ext['lane']]
            if pair and vector_mode=='adaptive':
                out.append(f'v{opcode} %ymm{pair["rm"]["host"]},%ymm{pair["rn"]["host"]},%ymm{pair["rd"]["host"]}')
            elif pair:
                out.append(f'v{opcode} %ymm{pair["rm"]},%ymm{pair["rn"]},%ymm{pair["rd"]}')
                # Both operations were prepaid. The second instruction's
                # independent-entry body is emitted out of line below, leaving
                # the fused hot path free of jump-over-body branches.
            elif vector_mode=='adaptive':
                source=adaptive_operand(rn,0)
                operand=adaptive_operand(rm,1,True)
                dest=f'%xmm{vector_registers[rd]}' if rd in vector_registers else '%xmm0'
                out.append(f'v{opcode} {operand},{source},{dest}')
                if not ext['q']:out.append(f'vmovq {dest},{dest}')
                if rd not in vector_registers:vector_store(rd)
            elif vector_mode in ('sse2','avx2') and rd in vector_registers and ext['q']:
                dest=f'%xmm{vector_registers[rd]}'
                operand=f'%xmm{vector_registers[rm]}' if rm in vector_registers else f'{288+16*rm}(%rdi)'
                if avx:
                    if rn in vector_registers:source=f'%xmm{vector_registers[rn]}'
                    else:vector_load(rn,0);source='%xmm0'
                    out.append(f'v{opcode} {operand},{source},{dest}')
                elif rd==rn:out.append(f'{opcode} {operand},{dest}')
                elif rd==rm:
                    if op!='sub':
                        operand=f'%xmm{vector_registers[rn]}' if rn in vector_registers else f'{288+16*rn}(%rdi)'
                        out.append(f'{opcode} {operand},{dest}')
                    else:
                        vector_load(rn,0);out.append(f'{opcode} {operand},%xmm0');vector_store(rd)
                else:
                    source=f'%xmm{vector_registers[rn]}' if rn in vector_registers else f'{288+16*rn}(%rdi)'
                    move='movdqa' if rn in vector_registers else 'movdqu'
                    out.extend([f'{move} {source},{dest}',f'{opcode} {operand},{dest}'])
            else:
                vector_load(rn,0);vector_load(rm,1)
                out.append(f'v{opcode} %xmm1,%xmm0,%xmm0' if avx else f'{opcode} %xmm1,%xmm0')
                if not ext['q']:out.append(f'{"v" if avx else ""}movq %xmm0,%xmm0')
                vector_store(rd)
        elif ext and ext['kind']=='barrier':
            # CrossMapping section 5.3: x86 WB memory already orders LL/LS/SS.
            # Full DMB still orders the store->load pair using MFENCE.
            if ext['full'] or not barrier_elision:out.append('mfence')
        elif ext and ext['kind']=='memory':
            size=ext['size'];op=ext['op'];is_load=ext['load']
            rmw=op in ('add','swap','cas')
            load(rn,'rdx',sp=True)
            if op=='vector':
                offset=((w>>10)&4095)*size
                if offset:out.append(f'add ${offset},%rdx')
            else:
                out.extend([f'test ${size-1},%rdx',f'jnz .Lunaligned{i}'])
            out.append(f'sub ${memory_base},%rdx')
            checks=[f'cmp ${memory_size-size},%rdx',f'ja .Laddress{i}']
            if paged:
                permission=3 if rmw else 1 if is_load else 2
                for displacement in (0,size-1):
                    checks.extend([f'lea {displacement}(%rdx),%r9','shr $12,%r9',
                        f'movzbl {permissions}(%rdi,%r9),%r9d',f'and ${permission},%r9d',f'cmp ${permission},%r9d',f'jne .Laddress{i}'])
            if rw_window is not None:
                begin,end=rw_window
                out.extend([f'lea {-begin}(%rdx),%r9',f'cmp ${end-begin-size},%r9',f'ja .Lslowcheck{i}',f'.Laccess{i}:'])
                slow_checks.extend([f'.Lslowcheck{i}:',*checks,f'jmp .Laccess{i}'])
            else:out.extend(checks)
            operand='800(%rdi,%rdx)'
            if op=='vector':
                instruction=('v' if avx else '')+('movdqu' if size==16 else 'movq')
                if rd in vector_registers:
                    host=f'%xmm{vector_registers[rd]}'
                    out.append(f'{instruction} {operand},{host}' if is_load else f'{instruction} {host},{operand}')
                elif not is_load and rd in vector_slots and vector_slots[rd][1]==0:
                    out.append(f'{instruction} %xmm{vector_slots[rd][0]},{operand}')
                elif is_load:
                    out.append(f'{instruction} {operand},%xmm0');vector_store(rd)
                else:
                    vector_load(rd,0);out.append(f'{instruction} %xmm0,{operand}')
            elif op=='ordered':
                if is_load:
                    out.append({1:'movzbq',2:'movzwq',4:'movl',8:'movq'}[size]+f' {operand},'+('%eax' if size==4 else '%rax'));store(rd)
                else:
                    load(rd);out.append(f'mov{ {1:"b",2:"w",4:"l",8:"q"}[size]} '+{1:'%al',2:'%ax',4:'%eax',8:'%rax'}[size]+f',{operand}')
                    # STLR is RCsc: preserve release->later acquire ordering
                    # across block boundaries, not just x86 store-release.
                    out.append('mfence')
            else:
                rs=(w>>16)&31;suffix='q' if size==8 else 'l';acc='%rax' if size==8 else '%eax'
                if op=='cas':
                    load(rd,'r10');load(rs)
                    out.append(f'lock cmpxchg{suffix} '+('%r10' if size==8 else '%r10d')+f',{operand}')
                    # CMPXCHG success may leave RAX's high half untouched;
                    # every ARM W-register result must zero-extend.
                    if size==4:out.append('mov %eax,%eax')
                    store(rs)
                else:
                    load(rs)
                    out.append(('lock xadd' if op=='add' else 'xchg')+suffix+f' {acc},{operand}')
                    store(rd)
            if paged and track_code_writes and not is_load:
                out.extend(['mov %rdx,%r9','shr $12,%r9',f'testb $4,{permissions}(%rdi,%r9)',f'jnz .Lcodewrite{i}',
                            f'lea {size-1}(%rdx),%r9','shr $12,%r9',f'testb $4,{permissions}(%rdi,%r9)',f'jnz .Lcodewrite{i}'])
            if op!='vector':
                slow_checks.extend([f'.Lunaligned{i}:',f'sub ${memory_base},%rdx',f'jmp .Laddress{i}'])
        elif w == 0xd503201f:
            pass
        elif w & 0x1f800000 == 0x12800000:
            opc=(w>>29)&3; shift=((w>>21)&3)*16; imm=((w>>5)&65535)<<shift
            if opc==1 or (not sf and shift>=32): raise ValueError('reserved move')
            if opc==3:
                load(rd); out.extend([f'movabs ${(~(65535<<shift)) & mask},%rdx', 'and %rdx,%rax',f'movabs ${imm},%rdx','or %rdx,%rax'])
            else: out.append(f'movabs ${(~imm if opc==0 else imm)&mask},%rax')
            if not sf: out.append('mov %eax,%eax')
            store(rd)
        elif w & 0x1f800000 == 0x11000000 or w & 0x1f200000 == 0x0b000000:
            sub=bool(w&(1<<30)); setflags=bool(w&(1<<29))
            immediate=w & 0x1f800000 == 0x11000000
            rm=(w>>16)&31
            if select_ops and not sub and not setflags:
                if immediate and rn in pinned and rd in pinned:
                    imm=((w>>10)&4095) << (12 if w&(1<<22) else 0)
                    out.append(f'lea {imm}(%{pinned[rn][0]}),%{pinned[rd][0 if sf else 1]}');continue
                if not immediate and ((w>>22)&3)==0 and ((w>>10)&63)<=3 and rn in pinned and rm in pinned:
                    destination='%'+pinned[rd][0 if sf else 1] if rd in pinned else a
                    out.append(f'lea (%{pinned[rn][0]},%{pinned[rm][0]},{1<<((w>>10)&63)}),{destination}')
                    if rd not in pinned:store(rd)
                    continue
            if select_ops and not immediate and not sub and ((w>>10)&63)==0 and rd==rm:rn,rm=rm,rn
            in_place=direct_alu and rd==rn and rd in pinned
            if not in_place:load(rn,sp=immediate)
            if immediate: operand='$'+str(((w>>10)&4095) << (12 if w&(1<<22) else 0))
            else:
                shift=(w>>10)&63;kind=(w>>22)&3
                if kind==3 or (not sf and shift>=32):raise ValueError('reserved add shift')
                load(rm,'rdx')
                if shift:out.append(f'{["shl","shr","sar"][kind]}{width} ${shift},{d}')
                operand=d
            result=('%'+pinned[rd][0 if sf else 1]) if in_place else a
            out.append(f'{"sub" if sub else "add"}{width} {operand},{result}')
            # A MOV store preserves hardware flags; commit before LAHF can use AH.
            if not in_place:store(rd,sp=immediate and not setflags)
            if setflags: flags(sub)
        elif w & 0x7f200000 == 0x4a000000:
            shift=(w>>10)&63
            if not sf and shift>=32: raise ValueError('reserved shift')
            in_place=direct_alu and rd==rn and rd in pinned
            rm=(w>>16)&31
            if not in_place:load(rn)
            if in_place and not shift and rm in pinned:
                out.append(f'xor{width} %{pinned[rm][0 if sf else 1]},%{pinned[rd][0 if sf else 1]}')
                continue
            load(rm,'rdx')
            if shift: out.append(f'{["shl","shr","sar","ror"][(w>>22)&3]}{width} ${shift},{d}')
            result=('%'+pinned[rd][0 if sf else 1]) if in_place else a
            out.append(f'xor{width} {d},{result}')
            if not in_place:store(rd)
        elif w & 0x1f000000 in (0x0a000000,0x12000000):
            immediate=w & 0x1f000000 == 0x12000000
            opc=(w>>29)&3;setflags=opc==3
            operation=['and','or','xor','and'][opc]
            if select_ops and not immediate and opc==1 and rn==31 and not w&(1<<21) and ((w>>10)&63)==0:
                rm=(w>>16)&31
                if rd==31:continue
                if rd in pinned and rm in pinned:
                    if rd!=rm or not sf:out.append(f'mov %{pinned[rm][0 if sf else 1]},%{pinned[rd][0 if sf else 1]}')
                else:
                    load(rm)
                    if not sf:out.append('mov %eax,%eax')
                    store(rd)
                continue
            load(rn)
            if immediate:
                from a64_decode import logical_immediate
                value=logical_immediate(w)
                out.append(f'movabs ${value},%rdx')
            else:
                shift=(w>>10)&63
                if (not sf and shift>=32) or w&(1<<21):raise ValueError('unsupported logical shift')
                load((w>>16)&31,'rdx')
                if shift:out.append(f'{["shl","shr","sar","ror"][(w>>22)&3]}{width} ${shift},{d}')
            out.append(f'{operation}{width} {d},{a}')
            store(rd,sp=immediate and not setflags)
            if setflags:flags(False)
        elif w & 0x1f000000 == 0x10000000:
            value=((w>>5)&0x7ffff)<<2|((w>>29)&3)
            if value&(1<<20):value-=1<<21
            pc=code_base+4*i
            value=((pc&~4095)+(value<<12)) if w>>31 else pc+value
            out.append(f'movabs ${value & ((1<<64)-1)},%rax');store(rd)
        elif w & 0x7fe00c00 == 0x1a800000:
            branch_condition((w>>12)&15,f'.Lcsel{i}')
            load((w>>16)&31);out.extend([f'jmp .Lcsel_done{i}',f'.Lcsel{i}:'])
            load(rn);out.append(f'.Lcsel_done{i}:')
            if not sf:out.append('mov %eax,%eax')
            store(rd)
        elif (w & 0x3f000000 == 0x39000000 or w & 0x3f200c00 == 0x38200800) and ((w>>22)&3)<=1:
            size=1<<(w>>30); offset=((w>>10)&4095)*size
            index = 'rdx'
            indexed=w & 0x3f200c00 == 0x38200800
            if indexed:
                option=(w>>13)&7
                if option not in (2,3,6,7):raise ValueError('unsupported address extension')
                load(rn,'rdx',sp=True);load((w>>16)&31,'r10')
                if option==2:out.append('mov %r10d,%r10d')
                elif option==6:out.append('movslq %r10d,%r10')
                if w&(1<<12):out.append(f'shl ${w>>30},%r10')
                out.extend(['add %r10,%rdx',f'sub ${memory_base},%rdx'])
                offset=0
            elif rn == address_base:
                if offset:out.append(f'lea {offset}(%rbp),%rdx')
                else:index='rbp'
            else:
                load(rn,'rdx',sp=True)
                if offset:out.append(f'add ${offset},%rdx')
                out.append(f'sub ${memory_base},%rdx')
            checks=[f'cmp ${memory_size-size},%{index}',f'ja .Laddress{i}']
            if cached_load:
                # The invalid forwarding tag cannot bypass the arena bound.
                out.extend(checks);checks=[]
                out.extend([f'cmp %r11,%{index}',f'je .Lforwarded{i}'])
            if paged:
                for displacement in (0,size-1):
                    checks.extend([f'lea {displacement}(%{index}),%r9','shr $12,%r9',
                        f'testb ${1 if w&(1<<22) else 2},{permissions}(%rdi,%r9)',f'jz .Laddress{i}'])
            if rw_window is not None:
                begin,end=rw_window
                # A successful span guard proves bounds and both endpoint R/W
                # permissions. Permission mutations must retire this proof.
                out.extend([f'lea {-begin}(%{index}),%r9',f'cmp ${end-begin-size},%r9',f'ja .Lslowcheck{i}',f'.Laccess{i}:'])
                slow_checks.extend([f'.Lslowcheck{i}:',*checks,f'jmp .Laccess{i}'])
            else:out.extend(checks)
            operand = f'{offset}(%r11)' if rn == address_base and not indexed else f'800(%rdi,%{index})'
            if w&(1<<22):
                out.append({1:'movzbq',2:'movzwq',4:'movl',8:'movq'}[size]+f' {operand},'+('%eax' if size==4 else '%rax'))
                store(rd)
            else:
                load(rd)
                out.append(f'mov{ {1:"b",2:"w",4:"l",8:"q"}[size]} '+{1:'%al',2:'%ax',4:'%eax',8:'%rax'}[size]+f',{operand}')
            if cached_load:out.extend([f'mov %{index},%r11',f'.Lforwarded{i}:'])
            if paged and track_code_writes and not w&(1<<22):
                out.extend([f'mov %{index},%r9','shr $12,%r9',f'testb $4,{permissions}(%rdi,%r9)',f'jnz .Lcodewrite{i}',
                            f'lea {size-1}(%{index}),%r9','shr $12,%r9',f'testb $4,{permissions}(%rdi,%r9)',f'jnz .Lcodewrite{i}'])
        elif w & 0x7c000000 == 0x14000000:
            if w & (1<<31):
                if 30 in pinned: out.append(f'mov ${code_base+4*(i+1)},%{pinned[30][0]}')
                else: out.append(f'movq ${code_base+4*(i+1)},240(%rdi)')
            out.append('jmp '+target(i,w&0x3ffffff,26))
        elif w & 0xfffffc1f in (0xd61f0000, 0xd63f0000, 0xd65f0000):
            # Read the target before BLR writes LR, including BLR X30.
            load(rn)
            if w & 0xfffffc1f == 0xd63f0000:
                if 30 in pinned: out.append(f'mov ${code_base+4*(i+1)},%{pinned[30][0]}')
                else: out.append(f'movq ${code_base+4*(i+1)},240(%rdi)')
            out.append('jmp .Ldispatch')
        elif w & 0xff000010 == 0x54000000:
            if i in fused:
                # Fallthrough has live native flags. Arbitrary entry/branches
                # use the generic label, so this does not assume an entry state.
                cond=w&15;sub=bool(words[i-1]&(1<<30));dest=target(i,(w>>5)&0x7ffff,19)
                if cond>=14:out.append(f'jmp {dest}')
                elif cond in (8,9) and not sub:
                    if cond==8:out.extend([f'jz .Linext{i}',f'jc {dest}'])
                    else:out.extend([f'jz {dest}',f'jnc {dest}'])
                else:
                    jumps=['je','jne','jnc' if sub else 'jc','jc' if sub else 'jnc',
                           'js','jns','jo','jno','ja','jbe','jge','jl','jg','jle']
                    out.append(f'{jumps[cond]} {dest}')
                out.extend([f'.Linext{i}:', f'jmp .Li{i+1}', f'.Lgeneric{i}:'])
            branch_condition(w&15,target(i,(w>>5)&0x7ffff,19))
            if batch_budget:out.append(f'jmp .Li{i+1}')
        elif w & 0x7e000000 == 0x34000000:
            load(rd);out.extend([f'test{width} {a},{a}',f'{"jnz" if w&(1<<24) else "jz"} '+target(i,(w>>5)&0x7ffff,19)])
            if batch_budget:out.append(f'jmp .Li{i+1}')
        else:
            raise ValueError(f'unsupported instruction {w:08x}')
        if i in second_labels:
            body=out[instruction_start:];del out[instruction_start:]
            body.append(f'jmp .Lf{i+1}' if i+1<len(words) else f'jmp .Li{len(words)}')
            slow_checks.extend(body)
    out.extend([f'.Li{len(words)}:', f'movq ${code_base+4*len(words)},256(%rdi)', 'xor %eax,%eax','jmp .Lreturn'])
    for n in sorted(edges):
        out.extend([edge_label(n)+':', f'mov ${code_base+4*n},%rax', 'jmp .Linvalid' if not 0 <= n <= len(words) else 'jmp .Ldispatch'])
    out.extend(slow_checks)
    for start,(end,body) in value_windows.items():
        out.extend([f'.LV{start}:']+body+[f'jmp .Lf{end}' if end<len(words) else f'jmp .Li{end}'])
    if paged and track_code_writes:
        for i,w in enumerate(words):
            ext=extensions[i]
            extended_store=ext and ext['kind']=='memory' and not ext['load']
            if extended_store or ((w & 0x3f000000 == 0x39000000 or w & 0x3f200c00 == 0x38200800) and ((w>>22)&3)==0):
                write_size=ext['size'] if extended_store else 1<<(w>>30)
                out.extend([f'.Lcodewrite{i}:']+([f'add ${segment_lengths[i]-1},%rsi'] if batch_budget and segment_lengths[i]>1 else [])+[f'lea {memory_base}(%rdx),%r9',f'mov %r9,{meta+32}(%rdi)',
                            f'movq ${write_size},{meta+40}(%rdi)',f'movq ${code_base+4*(i+1)},256(%rdi)', 'mov $6,%eax','jmp .Lreturn'])
    for i in range(len(words)):
        for label,status in [('address',2),('budget',3)]:
            out.append(f'.L{label}{i}:')
            if exit_pc:out.append(f'movq ${code_base+4*i},256(%rdi)')
            if external:out.append(f'add ${segment_lengths[i] if batch_budget else 1},%rsi')
            if paged and label=='address':
                out.extend([f'lea {memory_base}(%rdx),%r9',f'mov %r9,{meta+32}(%rdi)',f'movq $0,{meta+40}(%rdi)'])
            out.extend([f'mov ${status},%eax','jmp .Lreturn'])
    if batch_budget:out.extend(['.Lfallback:','mov $1,%r11d','jmp .Lsettle'])
    out.append('.Lreturn:')
    if batch_budget:out.extend(['xor %r11d,%r11d','.Lsettle:'])
    for n,(host,_) in pinned.items():out.append(f'mov %{host},{8*n}(%rdi)')
    for n,host in vector_registers.items():out.append(f'{"v" if avx else ""}movdqu %xmm{host},{288+16*n}(%rdi)')
    for n,host in vector_pairs.items():out.append(f'vmovdqu %ymm{host},{288+32*n}(%rdi)')
    for group in vector_groups:
        lo,hi=group['members'];host=group['host']
        if hi==lo+1:out.append(f'vmovdqu %ymm{host},{288+16*lo}(%rdi)')
        else:out.extend([f'vmovdqu %xmm{host},{288+16*lo}(%rdi)',f'vextracti128 $1,%ymm{host},{288+16*hi}(%rdi)'])
    if avx:out.append('vzeroupper')
    if lazy:
        out.extend(['test %ecx,%ecx','jz .Lsettled','xor %r9d,%r9d'])
        for source,destination in [(7,31),(6,30),(0,29),(11,28)]:
            if source==11 and lahf:out.extend(['mov %rcx,%r10','shr $8,%r10'])
            else:out.extend(['mov %r8,%r10',f'shr ${source},%r10'])
            if source==0:out.append('xor %rcx,%r10')
            out.extend(['and $1,%r10d',f'shl ${destination},%r10','or %r10,%r9'])
        out.extend(['mov %r9,264(%rdi)','.Lsettled:'])
    for host,_ in reversed(preserved):out.append(f'pop %{host}')
    if batch_budget:out.extend(['test %r11d,%r11d','jnz execute_precise'])
    if external:
        out.append(f'mov %rsi,{meta}(%rdi)')
    if native_links:
        out.extend(['cmp $0,%eax','je .Lchain','cmp $5,%eax','jne .Lchain_return','.Lchain:',
                    'mov 256(%rdi),%r9',f'sub {meta+8}(%rdi),%r9',
                    'test $3,%r9d','jnz .Lchain_return','shr $2,%r9',f'cmp {meta+16}(%rdi),%r9','jae .Lchain_return',
                    f'mov {meta+24}(%rdi),%r10','mov (%r10,%r9,8),%r10','test %r10,%r10','jz .Lchain_return','jmp *%r10','.Lchain_return:'])
    out.extend(['ret','.size execute,.-execute','.section .note.GNU-stack,"",@progbits'])
    if dispatch == 'table':
        out.extend(['.section .rodata', '.p2align 2', '.Ltargets:'])
        out.extend(f'.long .Li{i}-.Ltargets' for i in range(len(words)+1))
    assembly = '\n'.join(out)+'\n'
    if batch_budget:
        precise = emit(words,simd_mode=simd_mode,pack_fusion=pack_fusion,barrier_elision=barrier_elision,native_flags=native_flags,select_ops=select_ops,extra_gpr=extra_gpr,fuse_reg_flags=fuse_reg_flags,forward_loads=forward_loads,rw_window=rw_window,code_base=code_base,memory_base=memory_base,memory_size=memory_size,paged=paged,track_code_writes=track_code_writes,external=external,native_links=native_links,link=link,dispatch=dispatch,cache=cache,lazy=lazy,exit_pc=exit_pc,direct_alu=direct_alu,fast_addr=fast_addr,lahf=lahf,batch_budget=False,fuse_flags=False)
        assembly += '.hidden execute_precise\n' + precise.replace('execute','execute_precise').replace('.L','.LP')
    return assembly
