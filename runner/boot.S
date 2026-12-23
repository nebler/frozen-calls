.section .text.boot
.globl _start
_start:
  mrs x0, mpidr_el1
  mov x1, #(3<<20)
  msr cpacr_el1, x1
  isb
  ldr x1, =__stack_top
  mov sp, x1
  ldr x1, =vectors
  msr vbar_el1, x1
  ldr x1, =__tls_base
  msr tpidr_el0, x1
  ldr x1, =pt
  msr ttbr0_el1, x1
  ldr x1, =0x00000000000044ff
  msr mair_el1, x1
  ldr x1, =0x0000000280803519
  msr tcr_el1, x1
  isb
  tlbi vmalle1
  dsb sy
  isb
  ldr x1, =0x30d0198d
  msr sctlr_el1, x1
  isb
  bl kmain
1: wfe
  b 1b
.globl _setjmp
_setjmp:
  stp x19,x20,[x0]
  stp x21,x22,[x0,#16]
  stp x23,x24,[x0,#32]
  stp x25,x26,[x0,#48]
  stp x27,x28,[x0,#64]
  stp x29,x30,[x0,#80]
  mov x2,sp
  str x2,[x0,#104]
  stp d8,d9,[x0,#112]
  stp d10,d11,[x0,#128]
  stp d12,d13,[x0,#144]
  stp d14,d15,[x0,#160]
  mov x0,#0
  ret
.globl _longjmp
_longjmp:
  ldp x19,x20,[x0]
  ldp x21,x22,[x0,#16]
  ldp x23,x24,[x0,#32]
  ldp x25,x26,[x0,#48]
  ldp x27,x28,[x0,#64]
  ldp x29,x30,[x0,#80]
  ldr x2,[x0,#104]
  mov sp,x2
  ldp d8,d9,[x0,#112]
  ldp d10,d11,[x0,#128]
  ldp d12,d13,[x0,#144]
  ldp d14,d15,[x0,#160]
  cmp w1,#0
  csinc w0,w1,wzr,ne
  ret
.balign 2048
vectors:
.rept 16
.balign 128
  b fault
.endr
fault:
  mrs x0, esr_el1
  mrs x1, elr_el1
  mrs x2, far_el1
  bl on_fault
2: wfe
  b 2b

.section .rodata.pt,"a"
.balign 4096
pt:
  .quad 0x0060000000000405
  .quad 0x0000000040000701
  .fill 510,8,0
