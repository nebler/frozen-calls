// The parts of the hostile program that C cannot say. See raw.h.
#define RAW_SP 272
#define RAW_FPCR 288
#define RAW_MAIL 832
#define RAW_NPOKE 904
#define RAW_SIZE 1104
.text
// The first instruction of the program in a call. Every register goes to `arrived` before anything can change it.
.globl cell_call
cell_call:
  str x30, [sp, #-16]!
  ldr x30, =arrived
  stp x0,x1,[x30]
  stp x2,x3,[x30,#16]
  stp x4,x5,[x30,#32]
  stp x6,x7,[x30,#48]
  stp x8,x9,[x30,#64]
  stp x10,x11,[x30,#80]
  stp x12,x13,[x30,#96]
  stp x14,x15,[x30,#112]
  stp x16,x17,[x30,#128]
  stp x18,x19,[x30,#144]
  stp x20,x21,[x30,#160]
  stp x22,x23,[x30,#176]
  stp x24,x25,[x30,#192]
  stp x26,x27,[x30,#208]
  stp x28,x29,[x30,#224]
  mrs x9, nzcv
  mrs x10, fpcr
  mrs x11, fpsr
  mrs x12, tpidr_el0
  mov x13, sp
  stp x9,x10,[x30,#240]
  stp x11,x12,[x30,#256]
  str x13,[x30,#272]
  add x9, x30, #288
.irp r,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
  str q\r, [x9], #16
.endr
  ldr x30, [sp], #16
  b call

// leave(struct raw *): never comes back by itself.
.globl leave
leave:
  mov x28, x0
  ldr x1, [x28,#16]
  cbz x1, 2f
  ldr x1, [x28,#8]
  ldr x2, =__rw
  ldr x3, =__ram_end
  add x4, x28, #RAW_SIZE
1: cmp x2, x28
  ccmp x2, x4, #0, hs
  b.lo 3f                 // the list itself stays until it is used
  str x1, [x2]
3: add x2, x2, #8
  cmp x2, x3
  b.lo 1b
2: ldr x2, =mail
  add x3, x28, #RAW_MAIL
  mov x4, #9
4: ldr x5, [x3], #8
  str x5, [x2], #8
  subs x4, x4, #1
  b.ne 4b
  ldr x4, [x28,#RAW_NPOKE]
  add x3, x28, #RAW_NPOKE+8
5: cbz x4, 6f
  ldp x5,x6,[x3], #16
  str x6, [x5]
  sub x4, x4, #1
  b 5b
6: ldr x1, [x28,#RAW_FPCR]
  msr fpcr, x1
  ldr x1, [x28,#RAW_FPCR+8]
  msr fpsr, x1
  ldr x1, [x28,#RAW_FPCR+16]
  msr nzcv, x1
  ldr x1, [x28,#RAW_FPCR+24]
  msr tpidr_el0, x1
  add x1, x28, #RAW_FPCR+32
.irp r,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
  ldr q\r, [x1], #16
.endr
  ldr x1, [x28,#RAW_SP]
  mov sp, x1
  ldr x1, [x28,#RAW_SP+8]
  ldr x30, =ways
  add x30, x30, x1, lsl #4
  add x0, x28, #24
.irp r,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29
  ldr x\r, [x0,#8*\r]
.endr
  ldr x0, [x0]
  br x30
.balign 16
ways:
.irp n,0,1,2,3,4,5,6,7,8,9
  hvc #\n
  hvc #\n                 // once more if it is let on where it stood
  b .
  nop
.endr
  mov x0, #8
  str xzr, [x0]
  b .
  nop
  b .
  nop
  nop
  nop
  svc #0
  b .
  nop
  nop
  brk #0
  b .
  nop
  nop
  .inst 0
  b .
  nop
  nop
  wfi
  b .
  nop
  nop
  smc #0
  b .
  nop
  nop
  hvc #4                  // offers what is in the box as a frame, and asks
  hvc #2
  b .
  nop

#ifndef DATA
// Every system register there can be, read and written: 16 bits of its name (op0 is 2 or 3), 8 bytes of code for each.
.balign 16
.globl reads, writes
reads:
.set i, 0
.rept 32768
  .inst 0xd5300000 | (i << 5)
  ret
.set i, i + 1
.endr
writes:
.set i, 0
.rept 32768
  .inst 0xd5100000 | (i << 5)
  ret
.set i, i + 1
.endr
#endif

// A page that a program can put where the wall's own page is, for its successor: whoever comes there goes straight back.
.balign 4096
.globl elsewhere
elsewhere:
.rept 1024
  ret
.endr

// matrix(from): turns the matrix unit on, both its modes, fills one row of it, and a predicate. How it was found: matrix_was().
.globl matrix, matrix_was
matrix_open:              // lets this level use it
  mrs x1, cpacr_el1
  orr x1, x1, #(3<<24)
  orr x1, x1, #(3<<16)
  msr cpacr_el1, x1
  isb
  ret
matrix:
  mov x9, x30
  bl matrix_open
  .inst 0xd503477f        // smstart
  mov w12, #0
  .inst 0xe1000000        // ldr za[w12, 0], [x0]
  .inst 0x2518e3e0        // ptrue p0.b
  mov x30, x9
  ret
matrix_was:               // x0: where the row goes if the unit is on. Gives back the mode register
  mov x9, x30
  bl matrix_open
  .inst 0xd53b4241        // mrs x1, svcr
  tbz x1, #1, 1f
  mov w12, #0
  .inst 0xe1200000        // str za[w12, 0], [x0]
1: mov x0, x1
  mov x30, x9
  ret
