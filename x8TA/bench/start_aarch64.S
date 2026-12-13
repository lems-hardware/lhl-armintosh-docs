.text
.global _start
.type _start,%function
_start:
    bl bench_entry
    mov x8, #93
    svc #0
.section .note.GNU-stack,"",%progbits
