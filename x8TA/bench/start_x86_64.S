.text
.global _start
.type _start,@function
_start:
    xor %ebp, %ebp
    and $-16, %rsp
    call bench_entry
    mov %eax, %edi
    mov $60, %eax
    syscall
.section .note.GNU-stack,"",@progbits
