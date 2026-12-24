// A guest without Blood for the real boot.S and kernel.c: it fills every register a called function must keep, asks,
// and says which of them changed. Input: one byte. 'k' keep registers, 'd' ask from deep in the stack, 'l' loop.
typedef unsigned long u;
u wall_door(const char *, u);
void wall_take(char *, u);
int blood_cdylib_last_trap(void) { return 0; }
u keep(const char *ask, u n); // keep.S: how many registers came back wrong
static __attribute__((noinline)) u deep(int n) {
    volatile u a[8];
    for (int i = 0; i < 8; i++) a[i] = n * 1000 + i;
    u bad = n ? deep(n - 1) : keep("deep", 4);
    for (int i = 0; i < 8; i++) bad += a[i] != (u)(n * 1000 + i);
    return bad;
}
u cell_call(const char *in, u n, char *out, u cap) {
    (void)cap;
    u bad = 0;
    if (n == 1 && *in == 'k')
        for (int i = 0; i < 3; i++) bad += keep("keep", 4);
    if (n == 1 && *in == 'd') bad = deep(40);
    if (n == 1 && *in == 'l') { // a sum kept in registers: only right if every turn goes on where the last one stopped
        u i = 0;
        for (; i < 60000000; i++) __asm__ volatile("add %0,%0,%1" : "+r"(bad) : "r"(i));
    }
    *(u *)out = bad;
    return 8;
}
