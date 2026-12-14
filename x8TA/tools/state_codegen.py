"""AOT x86 assembly emitter for the admitted integer/control/RAM state protocol.

Guest state is settled to the wire buffer on every return. Optional register
retention and deferred NZCV do not change the exit contract. No helper fallback.
The generated function is int execute(record*, instruction_budget).
"""
import instruction_oracle as oracle
from collections import Counter


def retained_registers(words):
    """Choose up to five GPRs from instruction usage, independent of register IDs."""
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
        uses.update(n for n in registers if n != 31)
    hosts = [("rbx", "ebx"), ("r12", "r12d"), ("r13", "r13d"),
             ("r14", "r14d"), ("r15", "r15d")]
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
    choices = [n for n in bases if n not in written]
    return min(choices, key=lambda n: (-bases[n], n)) if choices else None


def emit(words, *, link=True, dispatch='linear', cache=True, lazy=True, exit_pc=True, direct_alu=True, batch_budget=True, fast_addr=True, fuse_flags=True, lahf=False):
    if not 1 <= len(words) <= 64 or any(not 0 <= w <= 0xffffffff for w in words):
        raise ValueError('program must contain 1..64 words')
    if dispatch not in ('linear', 'table'):
        raise ValueError('dispatch must be linear or table')
    pinned = retained_registers(words) if cache else {}
    address_base = invariant_memory_base(words) if fast_addr else None
    preserved = list(pinned.values()) + ([('rbp','ebp')] if address_base is not None else [])
    def control(w):
        return (w & 0x7c000000 == 0x14000000 or w & 0xff000010 == 0x54000000
                or w & 0x7e000000 == 0x34000000
                or w & 0xfffffc1f in (0xd61f0000, 0xd63f0000, 0xd65f0000))
    fused = set()
    if batch_budget and lazy and fuse_flags:
        fused = {i for i in range(1,len(words)) if words[i] & 0xff000010 == 0x54000000
                 and words[i-1] & 0x1f800000 == 0x11000000 and words[i-1] & (1<<29)}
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
        out.extend([f'mov {source},%rbp',f'sub ${oracle.DATA},%rbp', 'lea 800(%rdi,%rbp),%r11'])
    if lazy: out.append('xor %ecx,%ecx')  # 0=materialized, 2=ADD, 3=SUB
    out.append('mov 256(%rdi),%rax')
    out.append('.Ldispatch:')
    if dispatch == 'table':
        out.extend(['mov %rax,%rdx', f'sub ${oracle.CODE},%rdx',
                    f'cmp ${4*len(words)},%rdx', 'ja .Linvalid',
                    'test $3,%edx', 'jnz .Linvalid', 'shr $2,%rdx',
                    'lea .Ltargets(%rip),%rax', 'movslq (%rax,%rdx,4),%rdx',
                    'add %rdx,%rax', 'jmp *%rax'])
    else:
        for i in range(len(words)+1):
            out += [f'cmp ${oracle.CODE+4*i},%rax', f'je .Li{i}']
        out.append('jmp .Linvalid')
    out += ['.Linvalid:', 'mov %rax,256(%rdi)', 'mov $4,%eax', 'jmp .Lreturn']
    edges = set()
    if batch_budget:
        for i,length in enumerate(segment_lengths):
            out.extend([f'.Li{i}:', f'cmp ${length},%rsi',f'jb .Lshort{i}',
                        f'sub ${length},%rsi',f'jmp .Lgeneric{i}' if i in fused else f'jmp .Lf{i}',f'.Lshort{i}:',
                        f'movq ${oracle.CODE+4*i},256(%rdi)','jmp .Lfallback'])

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

    def target(i, value, bits):
        if value & (1 << (bits-1)): value -= 1 << bits
        n = i+value
        if not 0 <= n <= len(words): raise ValueError('branch outside admitted code')
        if link: return f'.Li{n}'
        edges.add(n)
        return f'.Ledge{n}'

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
            out.extend(['test %ecx,%ecx', f'jz {fallback}'])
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

    for i,w in enumerate(words):
        sf=bool(w>>31); rd=w&31; rn=(w>>5)&31
        out.append(f'.Lf{i}:' if batch_budget else f'.Li{i}:')
        if not exit_pc:out.append(f'movq ${oracle.CODE+4*i},256(%rdi)')
        if not batch_budget:out.extend(['sub $1,%rsi', f'jb .Lbudget{i}'])
        width='q' if sf else 'l'; a='%rax' if sf else '%eax'; d='%rdx' if sf else '%edx'
        mask=(1<<64)-1 if sf else (1<<32)-1
        if w == 0xd503201f:
            pass
        elif w & 0x1f800000 == 0x12800000:
            opc=(w>>29)&3; shift=((w>>21)&3)*16; imm=((w>>5)&65535)<<shift
            if opc==1 or (not sf and shift>=32): raise ValueError('reserved move')
            if opc==3:
                load(rd); out.extend([f'movabs ${(~(65535<<shift)) & mask},%rdx', 'and %rdx,%rax',f'movabs ${imm},%rdx','or %rdx,%rax'])
            else: out.append(f'movabs ${(~imm if opc==0 else imm)&mask},%rax')
            if not sf: out.append('mov %eax,%eax')
            store(rd)
        elif w & 0x1f800000 == 0x11000000:
            sub=bool(w&(1<<30)); setflags=bool(w&(1<<29))
            in_place=direct_alu and rd==rn and rd in pinned
            if not in_place:load(rn,sp=True)
            imm=((w>>10)&4095) << (12 if w&(1<<22) else 0)
            result=('%'+pinned[rd][0 if sf else 1]) if in_place else a
            out.append(f'{"sub" if sub else "add"}{width} ${imm},{result}')
            # A MOV store preserves hardware flags; commit before LAHF can use AH.
            if not in_place:store(rd,sp=not setflags)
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
        elif w & 0x3f000000 == 0x39000000 and ((w>>22)&3)<=1:
            size=1<<(w>>30); offset=((w>>10)&4095)*size
            index = 'rdx'
            if rn == address_base:
                if offset:out.append(f'lea {offset}(%rbp),%rdx')
                else:index='rbp'
            else:
                load(rn,'rdx',sp=True)
                if offset:out.append(f'add ${offset},%rdx')
                out.append(f'sub ${oracle.DATA},%rdx')
            out.extend([f'cmp ${256-size},%{index}',f'ja .Laddress{i}'])
            operand = f'{offset}(%r11)' if rn == address_base else f'800(%rdi,%{index})'
            if w&(1<<22):
                out.append({1:'movzbq',2:'movzwq',4:'movl',8:'movq'}[size]+f' {operand},'+('%eax' if size==4 else '%rax'))
                store(rd)
            else:
                load(rd)
                out.append(f'mov{ {1:"b",2:"w",4:"l",8:"q"}[size]} '+{1:'%al',2:'%ax',4:'%eax',8:'%rax'}[size]+f',{operand}')
        elif w & 0x7c000000 == 0x14000000:
            if w & (1<<31):
                if 30 in pinned: out.append(f'mov ${oracle.CODE+4*(i+1)},%{pinned[30][0]}')
                else: out.append(f'movq ${oracle.CODE+4*(i+1)},240(%rdi)')
            out.append('jmp '+target(i,w&0x3ffffff,26))
        elif w & 0xfffffc1f in (0xd61f0000, 0xd63f0000, 0xd65f0000):
            # Read the target before BLR writes LR, including BLR X30.
            load(rn)
            if w & 0xfffffc1f == 0xd63f0000:
                if 30 in pinned: out.append(f'mov ${oracle.CODE+4*(i+1)},%{pinned[30][0]}')
                else: out.append(f'movq ${oracle.CODE+4*(i+1)},240(%rdi)')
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
    out.extend([f'.Li{len(words)}:', f'movq ${oracle.CODE+4*len(words)},256(%rdi)', 'xor %eax,%eax','jmp .Lreturn'])
    for n in sorted(edges):
        out.extend([f'.Ledge{n}:', f'mov ${oracle.CODE+4*n},%rax', 'jmp .Ldispatch'])
    for i in range(len(words)):
        for label,status in [('address',2),('budget',3)]:
            out.append(f'.L{label}{i}:')
            if exit_pc:out.append(f'movq ${oracle.CODE+4*i},256(%rdi)')
            out.extend([f'mov ${status},%eax','jmp .Lreturn'])
    if batch_budget:out.extend(['.Lfallback:','mov $1,%r11d','jmp .Lsettle'])
    out.append('.Lreturn:')
    if batch_budget:out.extend(['xor %r11d,%r11d','.Lsettle:'])
    for n,(host,_) in pinned.items():out.append(f'mov %{host},{8*n}(%rdi)')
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
    out.extend(['ret','.size execute,.-execute','.section .note.GNU-stack,"",@progbits'])
    if dispatch == 'table':
        out.extend(['.section .rodata', '.p2align 2', '.Ltargets:'])
        out.extend(f'.long .Li{i}-.Ltargets' for i in range(len(words)+1))
    assembly = '\n'.join(out)+'\n'
    if batch_budget:
        precise = emit(words,link=link,dispatch=dispatch,cache=cache,lazy=lazy,exit_pc=exit_pc,direct_alu=direct_alu,fast_addr=fast_addr,lahf=lahf,batch_budget=False,fuse_flags=False)
        assembly += '.hidden execute_precise\n' + precise.replace('execute','execute_precise').replace('.L','.LP')
    return assembly
