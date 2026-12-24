// Everything a Blood cell needs from "an operating system", for a machine that has none.
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
typedef uint64_t u;
u cell_call(const char *, u, char *, u);
int blood_cdylib_last_trap(void) __attribute__((weak));
extern char __bss_start[], __bss_end[], __tls_base[], __tdata_start[], __tdata_end[], __heap[], __ram_end[],
    __stack_low[];
extern void (*__init_start[])(void), (*__init_end[])(void);
static void ch(char c) {}
static void s(const char *p) {
    while (*p)
        ch(*p++);
}
static void n(u v) {
    char b[21];
    int i = 20;
    b[20] = 0;
    do
        b[--i] = '0' + v % 10;
    while (v /= 10);
    s(b + i);
}
static void hx(u v) {
    s("0x");
    for (int i = 60; i >= 0; i -= 4)
        ch("0123456789abcdef"[v >> i & 15]);
}
void _exit(int c) {
    s("[exit ");
    n(c);
    s("]\n");
    __asm__("mov x0,%0; hvc #7" ::"r"((u)c) : "x0");
    for (;;)
        ;
}
void on_fault(u e, u l, u f) {
    __asm__("mov x0,%0; mov x1,%1; mov x2,%2; hvc #9" ::"r"(e), "r"(l), "r"(f) : "x0", "x1", "x2");
    hx(e);
    s(" at ");
    hx(l);
    s(" addr ");
    hx(f);
    s("\n");
    _exit(9);
}
void *memset(void *d, int c, size_t k) {
    char *p = d;
    while (k--)
        *p++ = c;
    return d;
}
void *memcpy(void *d, const void *a, size_t k) {
    char *p = d;
    const char *q = a;
    while (k--)
        *p++ = *q++;
    return d;
}
void *memmove(void *d, const void *a, size_t k) {
    char *p = d;
    const char *q = a;
    if (p < q)
        while (k--)
            *p++ = *q++;
    else
        while (k--)
            p[k] = q[k];
    return d;
}
int bcmp(const void *a, const void *b, size_t k) {
    const char *p = a, *q = b;
    while (k--)
        if (*p++ != *q++)
            return 1;
    return 0;
}
int memcmp(const void *a, const void *b, size_t k) {
    const unsigned char *p = a, *q = b;
    for (; k--; p++, q++)
        if (*p != *q)
            return *p - *q;
    return 0;
}
size_t strlen(const char *p) {
    size_t k = 0;
    while (p[k])
        k++;
    return k;
}
static char *top;
static u used;
static void no_memory(void);
static void *grab(size_t k, size_t al) {
    if (!top)
        top = __heap;
    char *r = (char *)(((u)top + al - 1) & ~(al - 1));
    if (r > __ram_end || k > (u)(__ram_end - r)) {
        no_memory();
        return 0;
    }
    top = r + k;
    used = top - __heap;
    return r;
}
void *malloc(size_t k) {
    u *p = grab(k + 16, 16);
    if (!p)
        return 0;
    p[0] = k;
    return p + 2;
}
void free(void *p) {}
void *calloc(size_t a, size_t b) {
    void *p = malloc(a * b);
    return p ? memset(p, 0, a * b) : 0;
}
void *realloc(void *p, size_t k) {
    void *q = malloc(k);
    if (p && q) {
        u o = ((u *)p)[-2];
        memcpy(q, p, o < k ? o : k);
    }
    return q;
}
int posix_memalign(void **o, size_t al, size_t k) {
    *o = grab(k, al < 16 ? 16 : al);
    return *o ? 0 : 12;
}
void *mmap(void *a, size_t k, int p, int f, int d, long o) {
    void *r = grab(k, 65536);
    return r ? r : (void *)-1;
}
int munmap(void *a, size_t k) {
    return 0;
}
int mprotect(void *a, size_t k, int p) {
    return 0;
}
int madvise(void *a, size_t k, int p) {
    return 0;
}
static int err;
int *__errno_location(void) {
    return &err;
}
int getpagesize(void) {
    return 4096;
}
long sysconf(int x) {
    return 4096;
}
unsigned long getauxval(unsigned long t) {
    return t == 6 ? 4096 : 0;
}
int getpid(void) {
    return 1;
}
int getppid(void) {
    return 0;
}
int sched_yield(void) {
    return 0;
}
char **environ;
long write(int d, const char *b, size_t k) {
    for (size_t i = 0; i < k; i++)
        ch(b[i]);
    return k;
}
long read(int d, void *b, size_t k) {
    return 0;
}
int open(const char *p, int f, ...) {
    return -1;
}
int close(int d) {
    return 0;
}
int fcntl(int d, int c, ...) {
    return -1;
}
int fstat(int d, void *b) {
    return -1;
}
long syscall(long c, ...) {
    s("[syscall ");
    n(c);
    s("]");
    return -1;
}
int dprintf(int d, const char *f, ...) {
    s(f);
    return 0;
}
int snprintf(char *b, size_t k, const char *f, ...) {
    if (k)
        *b = 0;
    return 0;
}
int printf(const char *f, ...) {
    s(f);
    return 0;
}
int putchar(int c) {
    ch(c);
    return c;
}
int fflush(void *f) {
    return 0;
}
int puts(const char *p) {
    s(p);
    ch('\n');
    return 0;
}
int clock_gettime(int c, long *t) {
    u v, f;
    __asm__("mrs %0,cntvct_el0;mrs %1,cntfrq_el0" : "=r"(v), "=r"(f));
    t[0] = v / f;
    t[1] = (v % f) * 1000000000 / f;
    return 0;
}
int raise(int x) {
    s("[raise ");
    n(x);
    s("]\n");
    _exit(8);
}
int sigprocmask(int h, const void *a, void *b) {
    return 0;
}
int atexit(void (*f)(void)) {
    return 0;
}
void *dlsym(void *h, const char *p) {
    return 0;
}
int pthread_atfork(void *a, void *b, void *c) {
    return 0;
}
int pthread_key_create(unsigned *k, void *d) {
    *k = 1;
    return 0;
}
static const void *slot[8];
int pthread_setspecific(unsigned k, const void *v) {
    slot[k & 7] = v;
    return 0;
}
void *pthread_getspecific(unsigned k) {
    return (void *)slot[k & 7];
}
u pthread_self(void) {
    return 1;
}
int blood_last_trap_msg(char *, size_t) __attribute__((weak));

// ---- One call in one computer. The box is the only memory shared with the outside.
// hvc 1: ready for a call. hvc 2: a request is in the box, freeze me until the answer is there. hvc 3: done.
enum { BOX = 65536 - 64 };
struct mail {
    u len, trap, used, no_memory, pad[4]; // no_memory: an allocation failed since the last request
    char box[BOX];
};
__attribute__((section(".mail"), used)) volatile struct mail mail;
static void no_memory(void) {
    mail.no_memory = 1;
}
static u put(u at, const char *p) {
    u n = strlen(p);
    memcpy((char *)mail.box + at, &n, 8);
    memcpy((char *)mail.box + at + 8, p, n);
    return at + 8 + n;
}
static __attribute__((noinline)) void wipe(void) {
    u sp;
    __asm__("mov %0,sp" : "=r"(sp));
    for (u *p = (u *)__stack_low; p < (u *)(sp - 64); p++)
        if (*(volatile u *)p)
            *(volatile u *)p = 0;
}
// Leftovers in scratch registers would only make a frozen computer bigger.
#define ZX                                                                                                             \
    "mov x0,#0;mov x1,#0;mov x2,#0;mov x3,#0;mov x4,#0;mov x5,#0;mov x6,#0;mov x7,#0;mov x8,#0;mov x9,#0;mov "         \
    "x10,#0;mov x11,#0;mov x12,#0;mov x13,#0;mov x14,#0;mov x15,#0;mov x16,#0;mov x17,#0;"
#define ZV                                                                                                             \
    "movi v0.2d,#0;movi v1.2d,#0;movi v2.2d,#0;movi v3.2d,#0;movi v4.2d,#0;movi v5.2d,#0;movi v6.2d,#0;movi "          \
    "v7.2d,#0;movi v16.2d,#0;movi v17.2d,#0;movi v18.2d,#0;movi v19.2d,#0;movi v20.2d,#0;movi v21.2d,#0;movi "         \
    "v22.2d,#0;movi v23.2d,#0;movi v24.2d,#0;movi v25.2d,#0;movi v26.2d,#0;movi v27.2d,#0;movi v28.2d,#0;movi "        \
    "v29.2d,#0;movi v30.2d,#0;movi v31.2d,#0;"
#define CL                                                                                                             \
    "memory", "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15",    \
        "x16", "x17", "v0", "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v16", "v17", "v18", "v19", "v20", "v21", "v22", \
        "v23", "v24", "v25", "v26", "v27", "v28", "v29", "v30", "v31"
u wall_door(const char *ask, size_t n) {
    if (n > BOX) { // answered in here: the outside never sees it
        *(volatile u *)mail.box = 1;
        return mail.len = put(put(put(8, "wall"), "too_large"), "a request can have at most 65472 bytes");
    }
    memcpy((char *)mail.box, ask, n);
    mail.len = n;
    mail.used = used;
    wipe();
    __asm__ volatile(ZX ZV "hvc #2" ::: CL);
    return mail.len;
}
void wall_take(char *out, size_t n) {
    u k = mail.len;
    memcpy(out, (char *)mail.box, n < k ? n : k);
}
void kmain(void) {
    u tl = __tdata_end - __tdata_start;
    memcpy(__tls_base + 64, __tdata_start, tl);
    for (void (**f)(void) = __init_start; f < __init_end; f++)
        (*f)();
    // Warm up once, so what the runtime sets up on its first call is part of the shared starting point.
    {
        char *in = malloc(8);
        *(u *)in = 3;
        cell_call(in, 8, (char *)mail.box, BOX);
        memset((char *)mail.box, 0, BOX);
        mail.len = 0;
    }
    wipe();
    __asm__ volatile(ZX ZV "hvc #1" ::: CL);
    u n = mail.len;
    char *in = malloc(n + 1);
    memcpy(in, (char *)mail.box, n);
    u r = cell_call(in, n, (char *)mail.box, BOX);
    mail.trap = blood_cdylib_last_trap();
    mail.len = r;
    mail.used = used;
    __asm__ volatile("hvc #3" ::: "memory");
    for (;;)
        ;
}
