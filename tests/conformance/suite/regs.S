.text
.globl jump_to, lost_stack
jump_to:
  br x0
lost_stack:
  mov x0, #8
  mov sp, x0
  stp x0, x0, [sp, #-16]!
  b lost_stack

.macro SAVE
  stp x29,x30,[sp,#-192]!
  stp x19,x20,[sp,#16]
  stp x21,x22,[sp,#32]
  stp x23,x24,[sp,#48]
  stp x25,x26,[sp,#64]
  stp x27,x28,[sp,#80]
  stp d8,d9,[sp,#96]
  stp d10,d11,[sp,#112]
  stp d12,d13,[sp,#128]
  stp d14,d15,[sp,#144]
.endm
.macro BACK
  msr fpcr, xzr
  ldp x19,x20,[sp,#16]
  ldp x21,x22,[sp,#32]
  ldp x23,x24,[sp,#48]
  ldp x25,x26,[sp,#64]
  ldp x27,x28,[sp,#80]
  ldp d8,d9,[sp,#96]
  ldp d10,d11,[sp,#112]
  ldp d12,d13,[sp,#128]
  ldp d14,d15,[sp,#144]
  ldp x29,x30,[sp],#192
  ret
.endm

// Computes for x0 rounds with a value in every other register, then mixes all of them into one number.
.globl regs_turn
regs_turn:
  SAVE
.irp r,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
  mov x9, #(0x1000 + \r)
  mov x10, #(0x2000 + \r)
  fmov d\r, x9
  fmov v\r\().d[1], x10
.endr
  mov x9, #(1<<24)
  msr fpcr, x9
  msr fpsr, xzr
.irp r,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30
  mov x\r, #(0x3000 + \r)
.endr
  cmp x1, x1                 // flags: zero and carry
1:
  sub x0, x0, #1
  cbnz x0, 1b
.irp r,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30
  eor x0, x\r, x0, ror #7
.endr
  mrs x1, nzcv
  eor x0, x1, x0, ror #7
.irp r,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
  umov x1, v\r\().d[0]
  eor x0, x1, x0, ror #7
  umov x1, v\r\().d[1]
  eor x0, x1, x0, ror #7
.endr
  mrs x1, fpcr
  eor x0, x1, x0, ror #7
  mrs x1, fpsr
  eor x0, x1, x0, ror #7
  mrs x1, tpidr_el0
  eor x0, x1, x0, ror #7
  mov x1, sp
  eor x0, x1, x0, ror #7
  BACK

// Asks with a value in every register that a function must keep. Returns how many came back wrong.
.globl regs_ask
regs_ask:
  SAVE
.irp r,19,20,21,22,23,24,25,26,27,28
  mov x\r, #(0x4000 + \r)
.endr
.irp r,8,9,10,11,12,13,14,15
  mov x9, #(0x5000 + \r)
  fmov d\r, x9
.endr
  mov x9, #(1<<24)
  msr fpcr, x9
  mov x9, sp
  str x9, [sp,#160]
  mrs x9, tpidr_el0
  str x9, [sp,#168]
  adr x0, 9f
  mov x1, #8
  bl wall_door
  mov x0, #0
.irp r,19,20,21,22,23,24,25,26,27,28
  mov x9, #(0x4000 + \r)
  cmp x\r, x9
  cinc x0, x0, ne
.endr
.irp r,8,9,10,11,12,13,14,15
  mov x9, #(0x5000 + \r)
  fmov x10, d\r
  cmp x10, x9
  cinc x0, x0, ne
.endr
  mov x9, #(1<<24)
  mrs x10, fpcr
  cmp x10, x9
  cinc x0, x0, ne
  ldr x9, [sp,#160]
  mov x10, sp
  cmp x10, x9
  cinc x0, x0, ne
  ldr x9, [sp,#168]
  mrs x10, tpidr_el0
  cmp x10, x9
  cinc x0, x0, ne
  BACK
.balign 8
9: .ascii "register"
