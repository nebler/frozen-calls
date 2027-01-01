ENTRY(_start)
PROVIDE(STACK = 65536);
SECTIONS{ . = BASE;
 .text : { *(.text.boot) *(.text*) }
 .rodata : { *(.rodata.pt) *(.rodata*) *(.eh_frame*) *(.gcc_except_table*) }
 .init_array : { __init_start = .; KEEP(*(.init_array*)) __init_end = .; }
 .tdata : ALIGN(64) { __tdata_start = .; *(.tdata*) __tdata_end = .; }
 .tbss : { *(.tbss*) *(.tcommon) __tbss_end = .; }
 . = ALIGN(16384); __rw = .;
 .mail : { KEEP(*(.mail)) . = ALIGN(16384); }
 .data : { *(.data*) *(.got*) }
 .bss : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(64); __bss_end = .; }
 /* The thread register points at __tls_base. A thread's own words start 64 bytes behind it (kernel.c), so that they lie as in .tdata. */
 __tls_base = .; . += 64 + (__tbss_end - __tdata_start); . = ALIGN(128); __stack_low = .; . += STACK; __stack_top = .; __heap = .; . += HEAP; . = ALIGN(16384); __ram_end = .; }
/* What lies below the stack is not the stack's: every request clears all of it that is not in use. */
ASSERT(__stack_low - __tls_base >= 64 + (__tbss_end - __tdata_start), "the thread's own words reach into the stack")
ASSERT(ALIGNOF(.tdata) <= 64 && ALIGNOF(.tbss) <= 64, "a thread's own word wants more than 64 bytes of alignment")
