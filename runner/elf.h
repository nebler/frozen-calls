#include <stdint.h>
#define PT_LOAD 1
typedef struct {
    unsigned char i[16];
    uint16_t t, m;
    uint32_t v;
    uint64_t e_entry, e_phoff, so;
    uint32_t f;
    uint16_t eh, pe, e_phnum, a, b, c;
} Elf64_Ehdr;
typedef struct {
    uint32_t p_type, fl;
    uint64_t p_offset, p_vaddr, pa, p_filesz, p_memsz, al;
} Elf64_Phdr;
