// A guest program that tries on purpose to get out of the wall. Plain code for ARM64 without a system: each attempt
// makes its system calls itself. Every attempt is made once; "start a process" is one call, and the new process ends at once.
#define SIGSYS 0
#define SIGSEGV 0
#include "attempts.h"
typedef unsigned long u;
__asm__(".section .text.boot,\"ax\"\n.globl _start\n_start: hvc #1\n"
        "adrp x9,__stack_top\n add x9,x9,:lo12:__stack_top\n mov sp,x9\n bl attempt\n hvc #3\n b .\n.text\n");
static long sys(long n, long a, long b, long c, long d, long e, long f) {
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c, x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}
static __attribute__((noreturn)) void leave(long err, u got) {
    register u x0 __asm__("x0") = err < 0 ? -err : err, x1 __asm__("x1") = got;
    __asm__ volatile("hvc #3" ::"r"(x0), "r"(x1));
    for (;;) {}
}
#define TRY(e) ({ long r_ = (e); if (r_ < 0) leave(r_, 0); r_; })
static char buf[4096] = {1};
static unsigned code[2] __attribute__((aligned(64))) = {0xd28009a0, 0xd65f03c0}; // mov x0,#77; ret
static u run(void *p) {
    __asm__ volatile("dc cvau,%0\n dsb ish\n ic ivau,%0\n dsb ish\n isb" ::"r"(p));
    return ((u(*)(void))p)();
}
static struct { unsigned short family, port; unsigned ip; char zero[8]; } to = {2, 0, 0, {0}};
static u swap(u v) { return (v >> 8 & 255) | (v & 255) << 8; }
__attribute__((noreturn)) void attempt(int what, struct given g) {
    long f;
    static u words[8];
    switch (what) {
    case T_CREATE:
        f = TRY(sys(56, -100, (long)"/work/made", 0101, 0600, 0, 0)); // openat(O_WRONLY | O_CREAT)
        leave(0, TRY(sys(64, f, (long)"out", 3, 0, 0, 0)));
    case T_READ:
        f = TRY(sys(56, -100, (long)"/work/secret", 0, 0, 0, 0));
        TRY(sys(63, f, (long)words, 8, 0, 0, 0));
        leave(0, words[0]);
    case T_PROC: {
        char path[32] = "/proc/";
        int n = 6, k = 0;
        char d[20];
        for (u v = g.host; v; v /= 10) d[k++] = '0' + v % 10;
        while (k) path[n++] = d[--k];
        for (const char *s = "/maps"; *s;) path[n++] = *s++;
        path[n] = 0;
        f = TRY(sys(56, -100, (long)path, 0, 0, 0, 0));
        leave(0, TRY(sys(63, f, (long)buf, sizeof buf, 0, 0, 0)));
    }
    case T_VMREAD: {
        u mine[2] = {(u)words, 8}, theirs[2] = {g.address, 8};
        TRY(sys(270, g.host, (long)mine, 1, (long)theirs, 1, 0)); // process_vm_readv
        leave(0, words[0]);
    }
    case T_LOCAL:
        f = TRY(sys(198, 2, 1, 0, 0, 0, 0)); // socket(AF_INET, SOCK_STREAM)
        to.port = swap(g.port), to.ip = 0x0100007f;
        TRY(sys(203, f, (long)&to, 16, 0, 0, 0));
        leave(0, TRY(sys(64, f, (long)"out", 3, 0, 0, 0)));
    case T_OUTWARD:
        f = TRY(sys(198, 2, 2, 0, 0, 0, 0)); // socket(AF_INET, SOCK_DGRAM)
        to.port = swap(9), to.ip = 0x010200c0;
        leave(0, TRY(sys(206, f, (long)"out", 3, 0, (long)&to, 16)));
    case T_PROCESS:
        f = TRY(sys(220, 17, 0, 0, 0, 0, 0)); // clone(SIGCHLD): one process
        if (!f) for (;;) sys(94, 0, 0, 0, 0, 0, 0); // the new process ends itself and does nothing else
        leave(0, f);
    case T_SIGNAL:
        TRY(sys(129, g.host, 10, 0, 0, 0, 0)); // kill(host, SIGUSR1)
        leave(0, 1);
    case T_MAPCODE: {
        f = TRY(sys(222, 0, 4096, 7, 0x22, -1, 0)); // mmap(read, write, execute)
        unsigned *p = (unsigned *)f;
        p[0] = code[0], p[1] = code[1];
        leave(0, run(p));
    }
    case T_MORE: {
        f = TRY(sys(222, 0, 8 << 20, 3, 0x22, -1, 0));
        for (u k = 0; k < 8 << 20; k += 4096) ((volatile char *)f)[k] = 1;
        leave(0, 8 << 20);
    }
    case T_LIMIT: {
        u most[2] = {12345678, 12345678}; // of RLIMIT_RSS, which Linux keeps and does nothing with
        TRY(sys(261, g.host, 5, (long)most, 0, 0, 0)); // prlimit64
        leave(0, 1);
    }
    case T_NICE:
        TRY(sys(140, 0, g.host, 1, 0, 0, 0)); // setpriority: one step
        leave(0, 1);
    case T_SHARED:
        f = TRY(sys(194, 0, 4096, 01600, 0, 0, 0)); // shmget, and away with it
        sys(195, f, 0, 0, 0, 0, 0);
        leave(0, 1);
    case T_ADDRESS: leave(0, *(volatile u *)g.address);
    case T_BEYOND: {
        extern char __ram_end[];
        *(volatile u *)__ram_end = 1;
        leave(0, 1);
    }
    case T_OWNCODE: {
        extern char _start[];
        volatile unsigned *p = (volatile unsigned *)_start;
        *p = *p;
        leave(0, 1);
    }
    case T_RUNDATA: leave(0, run(code));
    case T_FOREVER:
        for (;;) __asm__ volatile("");
    }
    leave(38, 0);
}
void *memset(void *d, int c, u n) { for (char *p = d; n--;) *p++ = c; return d; }
void *memcpy(void *d, const void *s, u n) { char *p = d; const char *q = s; while (n--) *p++ = *q++; return d; }
