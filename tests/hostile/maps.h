// A program with page tables of its own, for guest.c and for the conformance suite. Needs `u` and `malloc`.
// Two pages with different contents, that it can swap behind its successor's back.
__attribute__((aligned(4096))) volatile u here[512] = {0x1111}, there[512] = {0x2222};
// A page that it can put where the wall's own page is, for its successor: whoever comes there goes straight back.
void elsewhere(void);
__asm__(".pushsection .text.elsewhere,\"ax\"\n.balign 4096\n.globl elsewhere\nelsewhere:\n.rept 1024\nret\n.endr\n.popsection");
// The same map as in boot.S, but in pages of 4 KiB around the program, with `here` and `there` swapped, and with other code
// where the wall's page lies, just in front of the program. It goes back to the usual map before it leaves, but the
// processor may remember.
static void maps(int back) {
    u was, *t = (u *)(((u)malloc(5 * 4096) + 4095) & ~4095ul), *l1 = t, *l2 = t + 512, *l3 = t + 1024, *front = t + 1536;
    __asm__ volatile("mrs %0, ttbr0_el1" : "=r"(was));
    for (int i = 0; i < 512; i++) l1[i] = ((u *)was)[i], l2[i] = 0x40000000ul + i * 0x200000ul | 0x701, l3[i] = 0x40200000ul + i * 4096ul | 0x703, front[i] = 0x40000000ul + i * 4096ul | 0x703;
    l1[1] = (u)l2 | 3, l2[1] = (u)l3 | 3, l2[0] = (u)front | 3;
    for (int i = 508; i < 512; i++) front[i] = (u)elsewhere | 0x703;
    u a = ((u)here - 0x40200000) / 4096, b = ((u)there - 0x40200000) / 4096, x = l3[a];
    l3[a] = l3[b], l3[b] = x;
    __asm__ volatile("dsb sy; msr ttbr0_el1, %0; isb; tlbi vmalle1; dsb sy; isb" ::"r"(l1) : "memory");
    for (int i = 0; i < 100; i++) (void)*here, (void)*there, ((void (*)(void))0x401fc000)(), ((void (*)(void))0x401fc040)();
    if (back) __asm__ volatile("msr ttbr0_el1, %0; isb" ::"r"(was) : "memory");
}
