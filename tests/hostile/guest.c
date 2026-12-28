// A program that wants to know what another call left, to leave something for the next one, or to deceive the server.
// Linked with the real boot.S and kernel.c. What it does in a call is said by its input (raw.h).
typedef unsigned long u;
#include "raw.h"
extern char __rw[], __ram_end[], __stack_low[], _start[];
extern volatile u mail[];
u wall_door(const char *, u);
int blood_cdylib_last_trap(void) { return 0; }
void *malloc(u);
void *memcpy(void *, const void *, u);
u arrived[36 + 64]; // hostile.S: every register at the program's first instruction
void leave(const struct raw *);
extern char reads[], writes[];
void matrix(const void *), elsewhere(void);
u matrix_was(void *);
// Two pages with different contents, that a program can swap behind its successor's back.
__attribute__((aligned(4096))) volatile u here[512] = {0x1111}, there[512] = {0x2222};
#ifdef DATA // a second program: more that is not zero in a fresh computer, and other places
u more[3000] = {[7] = 7, [2500] = 25};
#endif
static u sum(const volatile u *p, u n) {
    u h = 0xcbf29ce484222325;
    for (u i = 0; i < n; i++) h = (h ^ p[i]) * 0x100000001b3 ^ h >> 29;
    return h;
}
// The registers; a sum for each 256 bytes of its memory; a sum for each 4 KiB of the code and constants.
static u look(u *out) {
    u n = 0, *all = malloc(40000);
    for (u i = 0; i < 100; i++) all[n++] = arrived[i];
    for (const char *p = __rw; p < __ram_end; p += 256) all[n++] = sum((const u *)p, 32);
    for (const char *p = _start; p < __rw; p += 4096) all[n++] = sum((const u *)p, 512);
    memcpy(out, all, n * 8);
    return n * 8;
}
#ifndef DATA
static u read_(u i) { return ((u(*)(void))(reads + i * 8))(); }
static void write_(u i, u v) { ((void (*)(u))(writes + i * 8))(v); }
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
static u mapped(u *out) {
    u n = 0;
    out[n++] = here[0], out[n++] = there[0];
    for (const char *p = _start; p < __ram_end; p += 4096) {
        u par;
        __asm__ volatile("at s1e1r, %1; isb; mrs %0, par_el1" : "=r"(par) : "r"(p));
        out[n++] = par;
    }
    return n * 8;
}
#endif
static __attribute__((noinline)) u honest(const struct raw *r) {
    static u kept[4000];
    u bad = 0, seed = r->fill, on[200], ask[2];
    for (int k = 0; k < 3; k++) {
        for (u i = 0; i < 4000; i++) kept[i] = seed * (i + 1) + k;
        for (u i = 0; i < 200; i++) on[i] = seed ^ i * k;
        __asm__ volatile("" ::: "memory");
        ask[0] = 25, ask[1] = k;
        bad += wall_door((char *)ask, 16) != 0;
        __asm__ volatile("" ::: "memory");
        for (u i = 0; i < 4000; i++) bad += kept[i] != seed * (i + 1) + k;
        for (u i = 0; i < 200; i++) bad += on[i] != (seed ^ i * k);
    }
    return bad ? bad : WELL;
}
// A fresh computer that was started from a frame (runner/kernel.c). It may fetch the answer to the frame's request once.
static u framed(const char *in, u n) {
    u bound, how;
    memcpy(&bound, in + n, 8), memcpy(&how, in + (n >= 24 ? 16 : 0), 8);
    how = how >> 1 & 7;
    if (how == 7) *(volatile u *)8 = 1;
    for (int k = 0; how < 2 || how == 6 && k < 2; k++) {
        mail[0] = how == 1 ? bound + 1 : bound;
        __asm__ volatile("hvc #5" ::: "memory");
        if (how != 6) break;
    }
    if (how == 4 || how == 5) {
        mail[0] = how - 4;
        __asm__ volatile("hvc #6" ::: "memory");
    }
    if (how == 3) return 8;
    u ask[2] = {25, how};
    return wall_door((char *)ask, 16), 8;
}
u call(const char *in, u n, char *box, u cap) {
    const struct raw *r = (void *)in;
    u *out = (u *)box;
    if (r->kind == 6) return framed(in, n);
    if (n < sizeof *r) return *out = 0, 8; // the call that warms up
    switch (r->kind) {
    case LOOK: return look(out);
    case ASK: return *out = honest(r), 8;
    case LATE: {
        const struct raw *mine = memcpy(malloc(sizeof *r), r, sizeof *r);
        u ask[2] = {25};
        wall_door((char *)ask, 16);
        leave(mine);
    }
#ifndef DATA
    case READ: return *out = read_(r->x[0]), 8;
    case WRITE: {
        u was = read_(r->x[0]);
        write_(r->x[0], r->x[1] ? was ^ r->x[2] : r->x[2]);
        __asm__ volatile("isb");
        out[0] = 25; // an ask that may stay
        out[1] = was, out[2] = read_(r->x[0]);
        if (r->how != 3) return wall_door((char *)memcpy(malloc(24), out, 24), 24), *out = 0, 8;
        return 24;
    }
    case MAPS: maps(r->x[0]); break;
    case MAPPED:
        for (volatile u i = 0; i < r->x[0]; i++) ; // long enough to lose its turn: others run in between
        return mapped(out);
    case TIMER:
        __asm__ volatile("msr cntv_cval_el0, xzr; msr cntv_ctl_el0, %0; isb" ::"r"(1ul));
        for (volatile u i = 0; i < 1000000; i++) ;
        break;
    case MATRIX: {
        u *row = malloc(512);
        if (r->x[0]) {
            for (int i = 0; i < 64; i++) row[i] = r->fill;
            matrix(row);
            break;
        }
        for (int i = 0; i < 64; i++) row[i] = 0;
        out[0] = matrix_was(row);
        memcpy(out + 1, row, 64);
        return 72;
    }
#endif
    }
    leave(r);
    return 0;
}
