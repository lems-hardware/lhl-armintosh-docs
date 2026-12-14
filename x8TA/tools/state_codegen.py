"""AOT x86 assembly emitter for the admitted integer/control/RAM state protocol.

Guest state stays in the wire buffer. No interpreter helper calls or fallback.
The generated function is int execute(record*, instruction_budget).
"""
import instruction_oracle as oracle


def emit(words):
    if not 1 <= len(words) <= 64 or any(not 0 <= w <= 0xffffffff for w in words):
        raise ValueError('program must contain 1..64 words')
    out = ['.text', '.global execute', '.type execute,@function', 'execute:',
           'mov 256(%rdi),%rax']
    for i in range(len(words)+1):
        out += [f'cmp ${oracle.CODE+4*i},%rax', f'je .Li{i}']
    out += ['mov $4,%eax', 'ret']

    def load(n, host='rax', sp=False):
        if n == 31 and not sp:
            out.append(f'xor %{host},%{host}')
        else:
            out.append(f'mov {248 if n == 31 else 8*n}(%rdi),%{host}')

    def store(n, sp=False):
        if n != 31 or sp:
            out.append(f'mov %rax,{248 if n == 31 else 8*n}(%rdi)')

    def target(i, value, bits):
        if value & (1 << (bits-1)): value -= 1 << bits
        n = i+value
        if not 0 <= n <= len(words): raise ValueError('branch outside admitted code')
        return f'.Li{n}'

    def flags(sub):
        out.extend(['pushfq', 'pop %r8', 'xor %r9d,%r9d'])
        for source,destination,invert in [(7,31,False),(6,30,False),(0,29,sub),(11,28,False)]:
            out.extend(['mov %r8,%r10', f'shr ${source},%r10', 'and $1,%r10d'])
            if invert: out.append('xor $1,%r10d')
            out.extend([f'shl ${destination},%r10', 'or %r10,%r9'])
        out.append('mov %r9,264(%rdi)')

    def branch_condition(cond, dest):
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

    for i,w in enumerate(words):
        sf=bool(w>>31); rd=w&31; rn=(w>>5)&31
        out.extend([f'.Li{i}:', f'movq ${oracle.CODE+4*i},256(%rdi)',
                    'test %rsi,%rsi', 'jz .Lbudget', 'sub $1,%rsi'])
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
            load(rn,sp=True)
            imm=((w>>10)&4095) << (12 if w&(1<<22) else 0)
            out.append(f'{"sub" if sub else "add"}{width} ${imm},{a}')
            if setflags: flags(sub)
            store(rd,sp=not setflags)
        elif w & 0x7f200000 == 0x4a000000:
            shift=(w>>10)&63
            if not sf and shift>=32: raise ValueError('reserved shift')
            load(rn);load((w>>16)&31,'rdx')
            if shift: out.append(f'{["shl","shr","sar","ror"][(w>>22)&3]}{width} ${shift},{d}')
            out.append(f'xor{width} {d},{a}');store(rd)
        elif w & 0x3f000000 == 0x39000000 and ((w>>22)&3)<=1:
            size=1<<(w>>30); load(rn,'rdx',sp=True)
            out.extend([f'add ${((w>>10)&4095)*size},%rdx',f'sub ${oracle.DATA},%rdx',f'cmp ${256-size},%rdx','ja .Laddress'])
            if w&(1<<22):
                out.append({1:'movzbq',2:'movzwq',4:'movl',8:'movq'}[size]+f' 800(%rdi,%rdx),'+('%eax' if size==4 else '%rax'))
                store(rd)
            else:
                load(rd)
                out.append(f'mov{ {1:"b",2:"w",4:"l",8:"q"}[size]} '+{1:'%al',2:'%ax',4:'%eax',8:'%rax'}[size]+',800(%rdi,%rdx)')
        elif w & 0xfc000000 == 0x14000000:
            out.append('jmp '+target(i,w&0x3ffffff,26))
        elif w & 0xff000010 == 0x54000000:
            branch_condition(w&15,target(i,(w>>5)&0x7ffff,19))
        elif w & 0x7e000000 == 0x34000000:
            load(rd);out.extend([f'test{width} {a},{a}',f'{"jnz" if w&(1<<24) else "jz"} '+target(i,(w>>5)&0x7ffff,19)])
        else:
            raise ValueError(f'unsupported instruction {w:08x}')
    out.extend([f'.Li{len(words)}:', f'movq ${oracle.CODE+4*len(words)},256(%rdi)', 'xor %eax,%eax','ret',
                '.Laddress:','mov $2,%eax','ret','.Lbudget:','mov $3,%eax','ret',
                '.size execute,.-execute','.section .note.GNU-stack,"",@progbits'])
    return '\n'.join(out)+'\n'
