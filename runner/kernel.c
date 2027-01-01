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
void *memchr(const void *src, int c, size_t len) {
    const unsigned char *p = src;
    for (size_t i = 0; i < len; i++)
        if (p[i] == (unsigned char)c)
            return (void *)(p + i);
    return 0;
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
static char *heap_limit;
static char *ram_end(void) {
    return heap_limit ? heap_limit : __ram_end;
}
#ifdef GIVE_BACK
#define RAM_END (ram_end())
#include "memory.h"
#else
static char *top;
static u used;
static void no_memory(void);
static void *grab(size_t k, size_t al) {
    if (!top)
        top = __heap;
    char *r = (char *)(((u)top + al - 1) & ~(al - 1));
    char *end = ram_end();
    if (r > end || k > (u)(end - r)) {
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
#endif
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
// Blood writes down with this why its program has crashed, and only that is carried out here: "trap: ..." with %s, %.*s,
// %d and %llu. Any other text stays empty.
int snprintf(char *b, size_t k, const char *f, ...) {
    size_t at = 0;
    va_list v;
    if (k)
        *b = 0;
    if (!k || memcmp(f, "trap: ", 6))
        return 0;
    va_start(v, f);
    for (; *f; f++) {
        char d[21];
        const char *p = f;
        size_t m = 1;
        if (*f == '%') {
            int most = -1;
            if (*++f == '.' && f[1] == '*')
                most = va_arg(v, int), f += 2;
            if (*f == 's') {
                p = va_arg(v, const char *);
                for (m = 0; m != (size_t)most && p[m]; m++)
                    ;
            } else { // no number in these texts is negative
                u x = *f == 'd' ? va_arg(v, unsigned) : va_arg(v, u);
                f += *f == 'd' ? 0 : 2;
                m = 0;
                do
                    d[20 - m++] = '0' + x % 10;
                while (x /= 10);
                p = d + 21 - m;
            }
        }
        while (m-- && at + 1 < k)
            b[at++] = *p++;
    }
    va_end(v);
    b[at] = 0;
    return at;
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
#ifndef GIVE_BACK
void *dlsym(void *h, const char *p) {
    return 0;
}
#endif
// There is no dynamic loader. Blood drains its error after a missing optional symbol.
char *dlerror(void) {
    return 0;
}
int nanosleep(const void *request, void *remaining) {
    err = 38; // ENOSYS. Blood's callers bound their own retries.
    return -1;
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
const char *blood_last_trap_msg(void) __attribute__((weak)); // up to 1 KiB, or empty

// ---- One call in one computer. The box is the only memory shared with the outside.
// hvc 1: ready for a call. hvc 2: a request is in the box, freeze me until the answer is there. hvc 3: done.
enum { BOX = 65536 - 64 };
struct mail {
    u len, trap, used, no_memory; // no_memory: an allocation failed since the last request
    u low, parked;                // where the stack may reach down to, and where it says how far it does
    u ram_end, pad;               // ram_end: runtime-extended heap ceiling set by host before warm-up, if > __ram_end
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
// Clears what earlier calls of functions left below the stack in use, or it would be saved with the computer. Nearly all of
// it is zero already, so it looks at 128 bytes at once and writes only where something is.
typedef u two __attribute__((vector_size(16), may_alias));
static __attribute__((noinline)) void wipe(void) {
    u sp;
    __asm__("mov %0,sp" : "=r"(sp));
    two *p = (two *)__stack_low, *end = (two *)((sp - 64) & ~15ul);
    for (; p + 8 <= end; p += 8) {
        two any = p[0] | p[1] | p[2] | p[3] | p[4] | p[5] | p[6] | p[7];
        if (any[0] | any[1])
            p[0] = p[1] = p[2] = p[3] = p[4] = p[5] = p[6] = p[7] = (two){0, 0};
    }
    for (; p < end; p++)
        *p = (two){0, 0};
}
// Both put every register that a function must keep on the stack and leave with all registers zero (boot.S). So all there
// is to a frozen computer is its memory, and it always continues at the same place.
void wall_ready(void), wall_ask(void);
extern u wall_parked;
// A call whose code was split at its waits by a compiler has its whole state in a few bytes, its frame record
// (docs/frames.md). hvc 4: a frame record is in the box; it stands for the request that comes next. hvc 5: this computer
// was started to go on from a frame, and wants the answer to its request. hvc 6: it cannot go on from that frame, because
// that is another program's (mail.len 1) or damaged (0).
static const void *record;
static u record_n, record_op, again;
// The record goes out with the next request and not before: a request that is answered in here takes its record along.
void wall_frame(const void *p, size_t n) {
    record = p, record_n = n, record_op = 0;
}
// The same for the next request of one kind, such as 26 for SQL. Questions about the time may come before it: they change
// nothing. Any other request may, so it takes the record along, and the call is saved as memory.
void wall_frame_for(u op, const void *p, size_t n) {
    record = p, record_n = n, record_op = op;
}
// What a request asks for: its kind, and of SQL the text of the statement. Not the values: a program that goes on from a
// frame may not have them any more.
static u meaning(const char *ask, u n) {
    u op = 0, k = 0;
    if (n >= 8)
        memcpy(&op, ask, 8);
    if (op == 26 && n >= 16)
        memcpy(&k, ask + 8, 8);
    if (n < 16 || k > n - 16)
        k = 0;
    u h = (0xcbf29ce484222325 ^ op) * 0x100000001b3;
    for (u i = 0; i < k; i++)
        h = (h ^ (unsigned char)ask[16 + i]) * 0x100000001b3;
    return h;
}
// The frame and what its request asks for: 8 bytes behind the record, which the program never sees.
static void offer(const char *ask, u size) {
    const void *p = record;
    u n = record_n, op = 0, h;
    if (!n)
        return;
    if (size >= 8)
        memcpy(&op, ask, 8);
    if (record_op && op != record_op && op >= 21 && op <= 23)
        return;
    record = 0, record_n = 0;
    if (record_op && op != record_op || n > BOX - 8)
        return; // then the call is saved as memory
    h = meaning(ask, size);
    memcpy((char *)mail.box, p, n);
    memcpy((char *)mail.box + n, &h, 8);
    mail.len = n + 8;
    __asm__ volatile("hvc #4" ::: "memory");
}
static void refuse(u why) {
    mail.len = why;
    for (;;)
        __asm__ volatile("hvc #6" ::: "memory");
}
void wall_refuse(void) {
    refuse(0);
}
void wall_refuse_other(void) {
    refuse(1);
}
// The program has accepted its frame and makes the frame's request once more, to get to the place that reads the answer.
// The request is not sent again: it gets the answer that was saved with it. It has to be the next one, and the same.
// There is no other way to the answer: the server ends a call that asks for something else first, or for nothing.
void wall_again(void) {
    again = 1;
}
u wall_door(const char *ask, size_t n) {
    if (again) {
        again = 0;
        mail.len = meaning(ask, n); // the server compares it with the frame, and gives nothing for another request
        __asm__ volatile("hvc #5" ::: "memory");
        return mail.len;
    }
    if (n > BOX) { // answered in here: the outside never sees it
        record = 0, record_n = 0;
        *(volatile u *)mail.box = 1;
        return mail.len = put(put(put(8, "wall"), "too_large"), "a request can have at most 65472 bytes");
    }
    offer(ask, n);
    memcpy((char *)mail.box, ask, n);
    mail.len = n;
    mail.used = used;
    mail.low = (u)__stack_low, mail.parked = (u)&wall_parked;
    wall_ask();
    return mail.len;
}
void wall_take(char *out, size_t n) {
    u k = mail.len;
    memcpy(out, (char *)mail.box, n < k ? n : k);
}
void kmain(void) {
    u tl = __tdata_end - __tdata_start;
    memcpy(__tls_base + 64, __tdata_start, tl);
    if (mail.ram_end > (u)__ram_end)
        heap_limit = (char *)mail.ram_end;
    mail.ram_end = 0;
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
    wall_ready();
    u n = mail.len;
    char *in = malloc(n + 1);
    memcpy(in, (char *)mail.box, n);
    u kind = 0;
    if (n >= 8)
        memcpy(&kind, in, 8);
    if (kind == 6) {
        if (n < 16)
            wall_refuse();
        n -= 8; // the number of the request: not the program's business
    }
    u r = cell_call(in, n, (char *)mail.box, BOX);
    mail.trap = blood_cdylib_last_trap();
    if (mail.trap && blood_last_trap_msg) { // for the server's record of the crash. The box holds nothing else then
        const char *why = blood_last_trap_msg();
        r = strlen(why);
        memcpy((char *)mail.box, why, r);
    }
    mail.len = r;
    mail.used = used;
    __asm__ volatile("hvc #3" ::: "memory");
    for (;;)
        ;
}
