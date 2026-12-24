.text
.globl keep
keep:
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
.irp r,19,20,21,22,23,24,25,26,27,28
  ldr x\r, =0x1111000000000000 + \r
.endr
.irp r,8,9,10,11,12,13,14,15
  ldr x9, =0x2222000000000000 + \r
  fmov d\r, x9
.endr
  mov x9, #(1<<24)          // flush tiny numbers to zero: a setting a call must keep
  msr fpcr, x9
  mov x9, sp
  str x9, [sp,#160]
  bl wall_door
  mov x0, #0
.irp r,19,20,21,22,23,24,25,26,27,28
  ldr x9, =0x1111000000000000 + \r
  cmp x\r, x9
  cinc x0, x0, ne
.endr
.irp r,8,9,10,11,12,13,14,15
  ldr x9, =0x2222000000000000 + \r
  fmov x10, d\r
  cmp x10, x9
  cinc x0, x0, ne
.endr
  mrs x10, fpcr
  mov x9, #(1<<24)
  cmp x10, x9
  cinc x0, x0, ne
  msr fpcr, xzr
  ldr x9, [sp,#160]
  mov x10, sp
  cmp x10, x9
  cinc x0, x0, ne
  mrs x10, tpidr_el0
  ldr x9, =__tls_base
  cmp x10, x9
  cinc x0, x0, ne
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
