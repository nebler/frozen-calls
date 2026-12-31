// runner/memory.h against a simple model: a list of the blocks in use, and what is in them. After each step every byte of
// the memory is accounted for. Built with the address and undefined behaviour checkers.
//   memorytest [SEEDS [FIRST]]
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
typedef uint64_t u;
static _Alignas(1 << 20) char ram[(1 << 20) + 64]; // the last 64 bytes belong to nobody
static u ram_n;
static int failed, expected;
static jmp_buf out;
static void crashed(int c) {
    if (!expected)
        puts("  it refuses what is right"), exit(1);
    longjmp(out, c);
}
#define __heap ram
#define __ram_end (ram + ram_n)
#define _exit crashed
#define malloc its_malloc
#define free its_free
#define calloc its_calloc
#define realloc its_realloc
#define posix_memalign its_memalign
#define mmap its_mmap
#define munmap its_munmap
#define dlsym its_dlsym
#include "../../runner/memory.h"
#undef malloc
#undef free
#undef calloc
#undef realloc
static void no_memory(void) { failed = 1; }
static long wrong, steps;
static u seed;
static void bad(const char *what, u a, u b) {
    if (++wrong < 9)
        printf("  seed %llu, step %ld: %s (%llu, %llu)\n", (unsigned long long)seed, steps, what, (unsigned long long)a, (unsigned long long)b);
}
enum { MOST = 3000 };
static struct { char *p; u k, head, pages; uint8_t fill; } live[MOST]; // head: 16 bytes before a block, none before pages
static int n;
static u rnd_(void) {
    static u x;
    x = (x ^ seed) * 6364136223846793005 + 1442695040888963407;
    return (x ^ x >> 29) >> 7;
}
static u upto(u k) { return rnd_() % k; }
static u whole(int i) { return live[i].pages ? (live[i].k + 4095) / 4096 * 4096 : 16 + (live[i].k + 15) / 16 * 16; }
static char *start(int i) { return live[i].p - live[i].head; }
static int by_place(const void *a, const void *b) {
    const char *const *x = a, *const *y = b;
    return *x < *y ? -1 : *x > *y;
}
// The gaps between the blocks have to be exactly the holes, and empty. Returns the largest place for a block.
static u look(int contents) {
    static struct { char *p; u n; int i; } o[MOST];
    for (int i = 0; i < n; i++)
        o[i].p = start(i), o[i].n = whole(i), o[i].i = i;
    qsort(o, n, sizeof *o, by_place);
    struct hole *h = holes;
    char *at = ram;
    u most = 0;
    for (int i = 0; i <= n; i++) {
        char *to = i < n ? o[i].p : top ? top : ram;
        if (to < at)
            return bad("two blocks lie over each other", at - ram, to - ram), 0;
        if (to > at) {
            if (i == n)
                bad("free memory below the top is not given back to it", at - ram, to - ram);
            if ((char *)h != at || h->size != (u)(to - at))
                return bad("a gap is not a hole", at - ram, to - ram), 0;
            for (char *c = at + 16; contents && c < to; c++)
                if (*c)
                    return bad("free memory is not empty", c - ram, *c), 0;
            most = h->size > most ? h->size : most, h = h->next;
        }
        if (i < n)
            at = to + o[i].n;
        for (u k = 0; contents && i < n && k < live[o[i].i].k; k++)
            if ((uint8_t)live[o[i].i].p[k] != (uint8_t)(live[o[i].i].fill + k * 7))
                return bad("a block has changed", o[i].p - ram, k), 0;
    }
    if (h)
        bad("a hole too many", (char *)h - ram, h->size);
    for (char *c = top ? top : ram; contents && c < ram + ram_n + 64; c++)
        if (*c)
            return bad("memory above the top is not empty", c - ram, *c), 0;
    u rest = ram + ram_n - (top ? top : ram);
    return rest > most ? rest : most;
}
static void fill(int i) {
    for (u k = 0; k < live[i].k; k++)
        live[i].p[k] = live[i].fill + k * 7;
}
static u size(void) {
    u k = upto(20);
    return k < 10 ? upto(100) : k < 16 ? upto(2000) : k < 19 ? upto(12000) : upto(ram_n + ram_n / 8);
}
static void add(char *p, u k, u al, u most) {
    if (!p) {
        if (al == 16 && most >= 16 + (k + 15) / 16 * 16)
            bad("it says that there is no memory, and there is", k, most);
        if (!failed)
            bad("nobody hears that there is no memory", k, 0);
        return;
    }
    if ((u)p % al)
        bad("not aligned", p - ram, al);
    if (p < ram + 16 || p + k > ram + ram_n)
        bad("outside of the memory", p - ram, k);
    if (((u *)p)[-1])
        bad("something is left before a new block", p - ram, k);
    for (u i = 0; i < k; i++)
        if (p[i]) {
            bad("new memory is not empty", p - ram, i);
            break;
        }
    live[n].p = p, live[n].k = k, live[n].head = 16, live[n].pages = 0, live[n].fill = rnd_(), fill(n++);
}
static void one(u memory, int count) {
    memset(ram, 0, sizeof ram), holes = 0, top = 0, used = 0, n = 0, ram_n = memory;
    for (int i = 0; i < count && wrong < 9; i++, steps++) {
        u what = upto(100), most = look(i % 16 == 0), k = size();
        failed = 0;
        int grow = i / 400 % 2 ? 35 : 60; // more in, then more out, so that it gets full and empty
        if (n < MOST - 1 && what < grow - 10) {
            u al = 16;
            char *p = 0;
            if (what % 4 == 0) {
                al = 8ull << upto(11);
                int e = its_memalign((void **)&p, al, k);
                if (e != (p ? 0 : 12))
                    bad("memalign says something else than it does", e, k);
                al = al < 16 ? 16 : al;
            } else
                p = what % 4 == 1 ? its_calloc(1 + k / 8, 8) : its_malloc(k), k = what % 4 == 1 ? (1 + k / 8) * 8 : k;
            add(p, k, al, most);
        } else if (n < MOST - 1 && what < grow - 8) {
            char *p = its_mmap(0, k + 1, 3, 34, -1, 0);
            if (p != (void *)-1) {
                if ((u)p % 65536)
                    bad("pages are not aligned", p - ram, k);
                if (((u *)p)[0] || ((u *)p)[1])
                    bad("new pages are not empty", p - ram, k);
                live[n].p = p, live[n].k = k + 1, live[n].head = 0, live[n].pages = 1, live[n].fill = rnd_(), fill(n++);
            }
        } else if (n) {
            int j = upto(n);
            if (live[j].pages) {
                its_munmap(live[j].p, live[j].k), live[j] = live[--n];
            } else if (what % 3 == 0) {
                char *p = its_realloc(live[j].p, k);
                if (!p) { // then the old block is still there
                    if (!failed || most >= 16 + (k + 15) / 16 * 16)
                        bad("realloc says that there is no memory", k, most);
                    continue;
                }
                for (u b = 0; b < k && b < live[j].k; b++)
                    if ((uint8_t)p[b] != (uint8_t)(live[j].fill + b * 7)) {
                        bad("realloc lost something", b, k);
                        break;
                    }
                live[j].p = p, live[j].k = k, fill(j);
            } else
                its_free(live[j].p), live[j] = live[--n];
        }
    }
    while (n) { // everything goes back, and nothing stays
        if (live[--n].pages)
            its_munmap(live[n].p, live[n].k);
        else
            its_free(live[n].p);
        if (n % 64 == 0)
            look(1);
    }
    if (top != ram || holes)
        bad("not everything came back", top - ram, 0);
}
static void fresh(u memory) { memset(ram, 0, sizeof ram), holes = 0, top = 0, used = 0, n = 0, ram_n = memory, steps = 0; }
// Giving back what is not in use crashes the call, and changes nothing before.
#define REFUSED(what, ...)                                                                                             \
    do {                                                                                                               \
        static char before[sizeof ram];                                                                                \
        int refused = 1;                                                                                               \
        memcpy(before, ram, sizeof ram), expected = 1;                                                                 \
        if (!setjmp(out)) {                                                                                            \
            __VA_ARGS__;                                                                                               \
            refused = 0;                                                                                               \
        }                                                                                                              \
        expected = 0;                                                                                                  \
        if (!refused)                                                                                                  \
            bad("not refused: " what, 0, 0);                                                                           \
        else if (memcmp(before, ram, sizeof ram))                                                                      \
            bad("refused, but something was changed: " what, 0, 0);                                                    \
    } while (0)
static void misuse(void) {
    fresh(131072);
    char *a = its_malloc(100), *b = its_malloc(100), *c = its_malloc(5000), *d = its_malloc(100), *m;
    its_memalign((void **)&m, 4096, 100);
    its_free(a);
    REFUSED("twice, at the start", its_free(a));
    its_free(c);
    REFUSED("twice, between two others", its_free(c));
    REFUSED("a place in a hole", its_free(c + 160));
    REFUSED("the middle of a block", its_free(d + 16));
    REFUSED("a place that is not aligned", its_free(d + 8));
    REFUSED("above the top", its_free(m + 8192));
    REFUSED("before the memory", its_free(ram));
    REFUSED("outside", its_free((void *)&steps));
    REFUSED("realloc of what was given back", its_realloc(c, 10));
    REFUSED("pages that are a hole", its_munmap(c - 16, 4096));
    REFUSED("pages above the top", its_munmap(ram + 65536, 4096));
    REFUSED("pages before the memory", its_munmap((char *)((u)ram - 4096), 4096));
    REFUSED("more than all pages", its_munmap(ram, ~0ull));
    its_free(b), its_free(d);
    its_free(m);
    REFUSED("twice, the last one", its_free(m));
    its_free(0);
    if (top != ram || holes)
        bad("not everything came back", top - ram, 0);
    char *p = its_mmap(0, 16384, 3, 34, -1, 0); // pages can go back in parts, as Blood's runtime does it
    its_munmap(p + 4096, 4096), its_munmap(p, 4096), its_munmap(p + 8192, 8192);
    if (p == (void *)-1 || top != ram || holes)
        bad("pages in parts do not come back", top - ram, 0);
}
static void sizes(void) { // nothing here may overflow
    static const u big[] = {131072, 131057, 1ull << 32, ~0ull, ~0ull - 15, ~0ull - 31, 1ull << 63};
    fresh(131072);
    for (int i = 0; i < 7; i++) {
        void *p = 0;
        failed = 0;
        if (its_malloc(big[i]) || its_calloc(big[i], 1) || its_memalign(&p, 16, big[i]) != 12 || p || its_mmap(0, big[i], 0, 0, 0, 0) != (void *)-1 && big[i] != 131072 && big[i] != 131057 || !failed)
            bad("a size that is too large is given", big[i], 0);
        fresh(131072);
    }
    void *p = 0;
    if (its_calloc(1ull << 33, 1ull << 33) || its_calloc(3, ~0ull / 2) || its_memalign(&p, 1ull << 40, 8) != 12)
        bad("a product or an alignment that is too large is given", 0, 0);
    char *all = its_malloc(131072 - 16); // all there is, twice
    its_free(all);
    if (!all || its_malloc(131072 - 16) != all)
        bad("not all memory can be used", 0, 0);
}
// Full of small blocks, every second one goes back: half is free, in holes. What fits into them is still given; what does
// not is refused. When their neighbours go too, all of it is one piece again.
static void fragments(void) {
    fresh(131072);
    static char *p[4000];
    int k = 0, again = 0;
    while (k < 4000 && (p[k] = its_malloc(48)))
        k++;
    for (int i = 0; i < k; i += 2)
        its_free(p[i]);
    failed = 0;
    if (k != 131072 / 64 || its_malloc(49) || !failed)
        bad("holes: a block that does not fit is given", k, 0);
    char *q[4000];
    while ((q[again] = its_malloc(20)))
        again++;
    if (again != k / 2) // 32 bytes each: what is left of a hole of 64 is another place for one
        again == k ? 0 : bad("holes: not all are used", again, k);
    for (int i = 0; i < again; i++)
        its_free(q[i]);
    for (int i = 1; i < k; i += 2)
        its_free(p[i]);
    if (top != ram || holes || !its_malloc(131072 - 16))
        bad("holes: the memory is not one piece again", top - ram, 0);
    // As a long call has it: one small block stays from each round between large ones that go.
    fresh(131072);
    static char *keep[8];
    for (int i = 0; i < 100000 && !wrong; i++) {
        char *big = its_malloc(20000 + i * 37 % 9000), *more = its_malloc(30000), *small = its_malloc(200 + i % 50);
        if (!big || !more || !small)
            return bad("holes: a long call runs out", i, used);
        its_free(big), its_free(keep[i % 8]), keep[i % 8] = small, its_free(more);
    }
}
int main(int c, char **v) {
    u seeds = c > 1 ? strtoull(v[1], 0, 10) : 60;
    setrlimit(RLIMIT_CPU, &(struct rlimit){60, 60}); // a list that goes round
    misuse(), sizes(), fragments();
    long all = 0;
    for (seed = c > 2 ? strtoull(v[2], 0, 10) : 1, seeds += seed; seed < seeds && wrong < 9; seed++) {
        static const u memory[] = {4096, 32768, 131072, 262144};
        steps = 0, one(memory[seed % 4], 6000), all += steps;
    }
    printf("%ld steps, %ld wrong\n", all, wrong);
    return wrong != 0;
}
