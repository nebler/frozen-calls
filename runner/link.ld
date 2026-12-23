ENTRY(_start)
SECTIONS{ . = BASE;
 .text : { *(.text.boot) *(.text*) }
 .rodata : { *(.rodata.pt) *(.rodata*) *(.eh_frame*) *(.gcc_except_table*) }
 .init_array : { __init_start = .; KEEP(*(.init_array*)) __init_end = .; }
 .tdata : ALIGN(64) { __tdata_start = .; *(.tdata*) __tdata_end = .; }
 .tbss : { *(.tbss*) *(.tcommon) }
 . = ALIGN(16384); __rw = .;
 .mail : { KEEP(*(.mail)) . = ALIGN(16384); }
 .data : { *(.data*) *(.got*) }
 .bss : { __bss_start = .; *(.bss*) *(COMMON) . = ALIGN(64); __bss_end = .; }
 __tls_base = .; . += 4096; . = ALIGN(16); __stack_low = .; . += 65536; __stack_top = .; __heap = .; . += HEAP; . = ALIGN(16384); __ram_end = .; }
