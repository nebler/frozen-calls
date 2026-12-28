// The small guests of the conformance suite: one program with the runner's own boot.S, kernel.c and link.ld, in which the
// input chooses what happens. No library, no Blood.
#include "cases.h"
typedef unsigned long u;
enum { BOX = 65536 - 64, TURNS = 200000000 }; // TURNS: far longer than a turn of 2 ms, also when a busy machine lets the clock wait
extern volatile struct { u len, trap, used, pad[5]; char box[BOX]; } mail;
extern char __rw[], __ram_end[], __stack_low[], __stack_top[], _start[];
u wall_door(const char *, u);
void wall_take(char *, u);
void *malloc(u);
void wall_frame(const void *, u), wall_again(void);
void _exit(int);
int raise(int);
u regs_turn(u rounds), regs_ask(void);
__attribute__((noreturn)) void lost_stack(void), jump_to(u);
#include "../../hostile/maps.h"
static int trap;
// A thread's own words, as many bytes as Blood's runtime and library have there. The last one can be the reason of a trap.
enum { WORDS = 4144 / 8 };
static _Thread_local volatile u own[WORDS];
int blood_cdylib_last_trap(void) { return trap ? trap : (int)own[WORDS - 1]; }
static u in_data = 0x1234567812345678, in_bss[64];
static u ask(u v) {
    u a = 0;
    wall_door((char *)&v, 8);
    wall_take((char *)&a, 8);
    return a;
}
static char pattern(u i, u seed) { return i * 167 + seed + (i >> 8); }
static u hash(const volatile char *p, u n) {
    u h = 14695981039346656037ul;
    for (u i = 0; i < n; i++) h = (h ^ (unsigned char)p[i]) * 1099511628211ul;
    return h;
}
static __attribute__((noinline)) u recurse(volatile u *p) {
    volatile u a[32];
    a[0] = *p + 1;
    return recurse(a) + a[31];
}
static __attribute__((noinline)) u deep(u n) {
    volatile u a[8];
    for (int i = 0; i < 8; i++) a[i] = n * 1000 + i;
    u bad = n ? deep(n - 1) : ask(1) != 2;
    for (int i = 0; i < 8; i++) bad += a[i] != n * 1000 + i;
    return bad;
}
static u clock(void) {
    u v;
    __asm__ volatile("isb; mrs %0,cntvct_el0" : "=r"(v));
    return v;
}
// A call that keeps all it needs in a record of its own, like code that a compiler has split.
struct split { u tag, rounds, i, sum, note; char fill[]; };
static void offer(const void *p, u n) {
    for (u i = 0; i < n && i < BOX; i++) mail.box[i] = ((const char *)p)[i];
    mail.len = n;
    __asm__ volatile("hvc #4" ::: "memory");
}
// Only says a length, and copies nothing: reading that much from a small array is undefined, and LLVM 23 makes an endless loop of it.
static void offer_length(u n) {
    mail.len = n;
    __asm__ volatile("hvc #4" ::: "memory");
}
// The last 8 bytes of a record name the request it stands for. Who goes on from it has to give that name to get the answer.
static u name(u request) { return (request ^ 26) * 0x9e3779b97f4a7c15; }
static void offer_for(const void *p, u n, u request) {
    static char all[5000];
    u v = name(request);
    for (u i = 0; i < n; i++) all[i] = ((const char *)p)[i];
    for (u i = 0; i < 8; i++) all[n + i] = ((char *)&v)[i];
    offer(all, n + 8);
}
static u late(u name) { // the name goes where the length of a text would be, as runner/kernel.c does it
    u v = 0;
    mail.len = name;
    __asm__ volatile("hvc #5" ::: "memory");
    for (u i = 0; i < 8 && i < mail.len; i++) ((char *)&v)[i] = mail.box[i];
    return v;
}
static u split(struct split *s, u size, u answer) { // `answer`: to the request of this record, when it goes on from one
    for (;; answer = ask(s->sum * 31 + s->i)) {
        if (s->tag == G_SPLIT_GO) s->sum += answer, s->i++;
        if (s->i == s->rounds) return s->sum;
        s->tag = G_SPLIT_GO;
        if (s->i % 3 != 2) offer_for(s, size, s->sum * 31 + s->i); // at every third request it has none to offer
    }
}
// The same through runner/kernel.c, which names the requests itself: three questions, each with a record.
static u by_kernel(u *at, int resumed) { // at: how many answers there were, their sum
    for (; at[0] < 3; at[0]++, resumed = 0) {
        resumed ? wall_again() : wall_frame(at, 16);
        at[1] += ask(at[1] * 31 + at[0]);
    }
    return at[1];
}
#define DOOR(n) __asm__ volatile("hvc #" #n ::: "memory")
u cell_call(const char *in, u n, char *out, u cap) {
    u r = 0, arg = n >= 16 ? *(const u *)(in + 8) : 0;
    if (n == 24 && *(const u *)in == 6) { // go on from a record, as runner/wall.c says it
        static u at[2];
        at[0] = arg, at[1] = *(const u *)(in + 16);
        *(u *)out = by_kernel(at, 1);
        return 8;
    }
    switch (n ? *in : 0) {
    case G_ECHO:
        for (u i = 0; i < n; i++) out[i] = in[i];
        return n;
    case G_ASK: // arg questions; each answer is part of the next question
        r = arg;
        for (u i = 0; i < arg; i++) r = ask(r * 31 + i) + i;
        break;
    case G_ASK_LOOP: // a question, some computing, a question
        r = ask(1);
        for (u i = 0; i < arg; i++) __asm__ volatile("add %0,%0,%1" : "+r"(r) : "r"(i));
        r += ask(2);
        break;
    case G_EMPTY_ASK:
        r = wall_door(in, 0);
        break;
    case G_BIG_ASK: { // the largest question; the answer must be the largest too
        char *b = malloc(BOX);
        for (u i = 0; i < BOX; i++) b[i] = pattern(i, 5);
        r = wall_door(b, BOX);
        wall_take(b, BOX);
        r = r == BOX ? hash(b, BOX) : r;
        break;
    }
    case G_BIG_RESULT:
        for (u i = 0; i < cap; i++) out[i] = pattern(i, 9);
        return cap;
    case G_SPLIT: {
        static struct { struct split s; char fill[4000]; } a;
        a.s.rounds = arg, a.s.note = 0xfeed;
        r = split(&a.s, sizeof a, 0);
        break;
    }
    case G_SPLIT_GO: {
        struct split *s = malloc(n -= 8);
        for (u i = 0; i < n; i++) ((char *)s)[i] = in[i];
        if (s->note != 0xfeed) mail.len = 0, ({ DOOR(6); });
        r = split(s, n, late(name(s->sum * 31 + s->i)));
        break;
    }
    case G_OFFERS: { // odd uses of the door for records
        u v[2] = {arg, 7};
        if (arg == 0) offer(v, 0);
        if (arg == 1) offer_length(BOX + 1);
        if (arg == 2) offer(v, 16), offer(v, 16);
        if (arg == 3) offer(v, 16); // and no request after it
        if (arg == 4) { // a long time between record and request
            offer(v, 16);
            regs_turn(TURNS);
            r = ask(4);
        }
        if (arg == 5) offer(v, 16), ask(1), r = ask(2); // the second request has no record
        if (arg == 6) offer(in, BOX), r = ask(3);
        if (arg == 7) offer(v, 16), offer_length(~0ul);
        break;
    }
    case G_THREAD: // the thread's own words over two questions
        for (u i = 0; i < WORDS - 1; i++) own[i] = ~i;
        own[WORDS - 1] = arg;
        for (int k = 0; k < 2; k++) {
            ask(k);
            for (u i = 0; i < WORDS - 1; i++) r += own[i] != ~i;
        }
        break;
    case G_BY_KERNEL: {
        static u at[2];
        r = by_kernel(at, 0);
        break;
    }
    case G_LATE: { // a guest that was started to go on
        u it = n >= 24 ? *(const u *)(in + 16) : 0; // the name of its request
        if (arg == 0) r = late(it), r += late(it);
        if (arg == 1) r = ask(9), r += late(it);
        if (arg == 11) r = late(it), ask(9), mail.len = 1, ({ DOOR(6); }); // it has gone on already
        if (arg == 12) r = late(it ^ 1);           // another request
        if (arg == 13) r = late(0);               // none
        if (arg == 14) ((u *)mail.box)[0] = it, r = late(8); // the name at the wrong place
        if (arg == 15) r = 7;                      // it ends without the answer
        if (arg == 16) regs_turn(TURNS), r = ask(9); // the same as 1, in another turn
        if (arg == 17) r = late(it ^ 1ul << 63);
        if (arg == 19) trap = 42;                  // it fails by itself before it has the answer: that is the reason to tell
        if (arg == 18) r = late(it), r += ask(9); // as it should be: the answer, then a request
        if (arg == 2) mail.len = 0, ({ DOOR(6); });
        if (arg == 7) mail.len = 1, ({ DOOR(6); }); // the record is another program's
        if (arg == 8) mail.len = 2, ({ DOOR(6); }); // a reason that does not exist
        if (arg == 9) regs_turn(TURNS), mail.len = 1, ({ DOOR(6); });
        if (arg == 3) regs_turn(TURNS), r = late(it);
        if (arg == 4) late(it), r = hash(mail.box, mail.len);
        if (arg == 6) r = late(it), regs_turn(TURNS), r += late(it);
        if (arg == 5) {
            r = late(it);
            mail.len = 0;
            DOOR(6);
        }
        break;
    }
    case G_LONG_ASK:
        mail.len = arg;
        DOOR(2);
        break;
    case G_LONG_RESULT:
        return arg;
    case G_TRAP:
        trap = arg;
        break;
    case G_LEAVE:
        arg ? (void)raise(6) : _exit(3);
        break;
    case G_DOOR0: DOOR(0); break;
    case G_DOOR_READY: DOOR(1); break;
    case G_DOOR5: DOOR(5); break;
    case G_DOOR_LAST: DOOR(65535); break;
    case G_LOOP:
        for (;;) __asm__ volatile("");
    case G_REGS_TURN: r = regs_turn(arg); break;
    case G_REGS_ASK: r = regs_ask() + regs_ask(); break;
    case G_READ: r = *(volatile unsigned char *)arg; break;
    case G_WRITE: *(volatile unsigned char *)arg = 1; break;
    case G_JUMP: jump_to(arg);
    case G_BAD_INSN: __asm__ volatile("udf #0"); break;
    case G_BREAK: __asm__ volatile("brk #1"); break;
    case G_SYSCALL: { // a system call of Linux and macOS alike: number in x8 and x16
        register u x0 __asm__("x0") = 1, x1 __asm__("x1") = (u)in, x2 __asm__("x2") = 1, x8 __asm__("x8") = arg, x16 __asm__("x16") = arg;
        __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8), "r"(x16) : "memory");
        r = x0;
        break;
    }
    case G_SECURE_CALL: __asm__ volatile("smc #0" ::: "x0", "x1", "x2", "x3"); break;
    case G_RECURSE: r = recurse(&arg); break;
    case G_LOST_STACK: lost_stack();
    case G_DIRTY: { // writes into everything it owns that this function does not stand on
        volatile char *p = (volatile char *)__rw + 65536;
        char *sp = __builtin_frame_address(0);
        in_data = 99;
        for (u i = 0; i < 64; i++) in_bss[i] = ~0ul;
        for (p = __stack_low; p < sp - 4096; p++) *p = 0xa5;
        for (p = __stack_top; p < __ram_end; p++) *p = 0x5a;
        if (arg) *(volatile char *)8 = 1;
        break;
    }
    case G_SUM: // everything a call can see when it starts, but the part of the stack in use and its own input
        r = hash((char *)__rw + 65536, __stack_top - 8192 - (__rw + 65536)) ^ hash(__stack_top + 4096, __ram_end - __stack_top - 4096) ^ in_data ^ in_bss[7];
        break;
    case G_HEAP: // more memory than there is: null, and no harm
        while (malloc(1000)) r++;
        r = r > 0 && r * 1000 < (u)(__ram_end - __stack_top) && !malloc(1 << 30) && !malloc(~0ul - 64);
        break;
    case G_CLOCK: {
        u a = clock(), b, c;
        ask(1);
        b = clock();
        for (volatile int i = 0; i < 1000; i++) {}
        c = clock();
        r = a <= b && b < c;
        break;
    }
    case G_UNALIGNED: {
        static char s[32];
        for (int i = 0; i < 32; i++) s[i] = i;
        __asm__ volatile("ldr %0,[%1]" : "=r"(r) : "r"(s + 1));
        break;
    }
    case G_DEEP_ASK: r = deep(arg); break;
    case G_MAPS: // leaves translations behind, where a program may have page tables of its own
        maps(arg & 1);
        if (arg & 2) *(volatile char *)8 = 1;
        break;
    case G_MAPPED: // what it finds at the two places, at once or after losing its turn
        if (arg) regs_turn(TURNS);
        r = here[0] << 32 | there[0];
        break;
    case G_WHERE: {
        u w[] = {(u)_start, (u)__rw, (u)__ram_end, (u)&in_data};
        for (u i = 0; i < sizeof w; i++) out[i] = ((char *)w)[i];
        return sizeof w;
    }
    case G_FILL_AND_ASK: { // all memory a program can get holds a value over a question
        u n = 0, *b[600], k = 63;
        for (; n < 600 && (b[n] = malloc(k * 8)); n++)
            for (u i = 0; i < k; i++) b[n][i] = arg + n * k + i;
        ask(n);
        r = n;
        for (u j = 0; j < n; j++)
            for (u i = 0; i < k; i++) if (b[j][i] != arg + j * k + i) r = 0;
        break;
    }
    case G_WRITE_AND_ASK: // memory written before a question is there after it, in data, bss, stack and heap
    {
        volatile u onstack[4] = {arg, arg + 1, arg + 2, arg + 3};
        volatile u *h = malloc(4096);
        in_data = arg;
        in_bss[63] = arg * 3;
        for (int i = 0; i < 512; i++) h[i] = arg + i;
        ask(arg);
        r = in_data == arg && in_bss[63] == arg * 3 && onstack[3] == arg + 3;
        for (int i = 0; i < 512; i++) r &= h[i] == arg + i;
        break;
    }
    }
    *(u *)out = r;
    return 8;
}
