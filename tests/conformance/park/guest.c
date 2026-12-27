// A guest without Blood for the real boot.S and kernel.c: it fills every register a called function must keep, asks,
// and says which of them changed. Input: one byte. 'k' keep registers, 'd' ask from deep in the stack, 'l' loop.
// 't' and eight bytes: ends with this number as its trap. 'r' lets its own timer ring and waits for it.
// With five bytes more it writes to its memory: 'w', how it goes on ('a' asks, 'l' asks and loops, 't' asks and traps, 'e' ends), four of a seed.
typedef unsigned long u;
u wall_door(const char *, u);
void wall_take(char *, u);
int blood_cdylib_last_trap(void) { return 0; }
extern volatile u mail[]; // the box: its second word is the trap (runner/kernel.c)
u keep(const char *ask, u n); // keep.S: how many registers came back wrong
static __attribute__((noinline)) u deep(int n) {
    volatile u a[8];
    for (int i = 0; i < 8; i++) a[i] = n * 1000 + i;
    u bad = n ? deep(n - 1) : keep("deep", 4);
    for (int i = 0; i < 8; i++) bad += a[i] != (u)(n * 1000 + i);
    return bad;
}
#ifdef DATA // the second program: as much again that is not zero in a fresh computer
#define D8(x) x + 1, x + 2, x + 3, x + 4, 0, x + 6, 0, x + 8
#define D64(x) D8(x), D8(x + 8), D8(x + 16), D8(x + 24), D8(x + 32), D8(x + 40), D8(x + 48), D8(x + 56)
static u table[2048] = {[100] = D64(100), [700] = D64(700), D64(764), D64(828), [2000] = 1};
#else
static u table[2048] = {[5] = 5};
#endif
static u field[16384];
static u next(u *s) { *s ^= *s << 13, *s ^= *s >> 7; return *s ^= *s << 17; }
// Writes to places that the seed chooses, or counts which of them are not as it left them.
static u places(u seed, int look) {
    u s = seed * 2 + 1, bad = 0;
    for (u i = 0, n = next(&s) % 150; i < n; i++) {
        u at = next(&s) % (2048 + 16384);
        volatile u *p = at < 2048 ? table + at : field + at - 2048;
        u v = at % 5 ? at * 0x9e3779b97f4a7c15 : at % 2 ? 0 : 1ul << seed % 64;
        if (look) bad += *p != v;
        else *p = v;
    }
    return bad;
}
// Leaves something on the stack below everything that is still in use.
static __attribute__((noinline)) void scribble(u seed) {
    volatile u on[700];
    for (int i = 0; i < 700; i += 7) on[i] = seed | 1;
}
static u writes(int how, u seed) {
    u bad = 0;
    for (int i = 0; i < 4; i++) {
        places(seed + i, 0);
        scribble(seed);
        u ask[2] = {25, seed};
        if (how != 'e') wall_door((char *)ask, 16);
        if (how == 'l')
            for (volatile u k = 0; k < 400000; k++) if (k % 50000 == 0) places(seed + i, 0);
        if (how == 't' && i == 2) *(volatile u *)8 = 1;
        bad += places(seed + i, 1);
    }
    return bad;
}
u cell_call(const char *in, u n, char *out, u cap) {
    (void)cap;
    u bad = 0;
    if (n == 1 && *in == 'k')
        for (int i = 0; i < 3; i++) bad += keep("keep", 4);
    if (n == 1 && *in == 'd') bad = deep(40);
    if (n == 9 && *in == 't') {
        u v = 0;
        for (int i = 0; i < 8; i++) v |= (u)(unsigned char)in[1 + i] << 8 * i;
        mail[1] = v;
        __asm__ volatile("hvc #3" ::: "memory");
    }
    if (n == 1 && *in == 'r') {
        __asm__ volatile("msr cntv_cval_el0, xzr; msr cntv_ctl_el0, %0; isb" ::"r"(1ul));
        for (;;) __asm__ volatile("");
    }
    if (n == 1 && *in == 'l') { // a sum kept in registers: only right if every turn goes on where the last one stopped
        u i = 0;
        for (; i < 60000000; i++) __asm__ volatile("add %0,%0,%1" : "+r"(bad) : "r"(i));
    }
    if (n == 6 && *in == 'w') bad = writes(in[1], (u)(unsigned char)in[2] | (u)(unsigned char)in[3] << 8 | (u)(unsigned char)in[4] << 16);
    *(u *)out = bad;
    return 8;
}
