// Memory that a call gives back is used again: for GIVE_BACK=1 (build.sh, docs/memory.md), in place of the functions in
// kernel.c that only take.
//
// Below `top` there are blocks in use and holes, above it nothing was used yet. The holes stand in a list by address. No two
// of them touch, and none touches `top`. Every byte that is not in use is zero, but for the first 16 of a hole: a saved
// call holds only the words that differ from its start, so what was given back costs nothing there and cannot be read there.
struct hole {
    u size;
    struct hole *next;
};
static struct hole *holes;
static char *top;
static u used; // the most there was below `top`
static void no_memory(void);
static u round_up(u k, u to) {
    return k + to - 1 & ~(to - 1);
}
static struct hole *hole(char *from, char *to, struct hole *next) { // or none, if there is nothing between them
    if (from == to)
        return next;
    *(struct hole *)from = (struct hole){to - from, next};
    return (struct hole *)from;
}
// The first place where `n` bytes fit, so that `head` bytes behind its start is a multiple of `al`. All sizes here are
// multiples of 16, and `al` is a power of two and at least 16.
#ifndef RAM_END
#define RAM_END __ram_end
#endif
static char *take(u n, u al, u head) {
    struct hole **at = &holes, *h;
    char *limit = RAM_END;
    u room = limit - __heap;
    char *s;
    if (!top)
        top = __heap;
    if (n > room || al > room) {
        no_memory();
        return 0;
    }
    for (; (h = *at); at = &h->next) {
        char *end = (char *)h + h->size;
        s = (char *)round_up((u)h + head, al) - head;
        if (s <= end && n <= (u)(end - s)) {
            struct hole *next = h->next;
            *h = (struct hole){0, 0};
            *at = hole((char *)h, s, hole(s + n, end, next));
            return s;
        }
    }
    s = (char *)round_up((u)top + head, al) - head;
    if (s > limit || n > (u)(limit - s)) {
        no_memory();
        return 0;
    }
    *at = hole(top, s, 0);
    top = s + n;
    if (used < (u)(top - __heap))
        used = top - __heap;
    return s;
}
// The program gave back what it does not have. To go on would damage its memory without a word, so the call crashes.
static void not_in_use(void) {
    _exit(10);
}
static void give(char *s, u n) {
    struct hole **at = &holes, *h;
    if (s < __heap || s > top || n > (u)(top - s) || ((u)s | n) % 16)
        not_in_use();
    while ((h = *at) && (char *)h + h->size < s)
        at = &h->next;
    // h, if there is one, ends where this begins, or lies behind it, or some of this is a hole already
    int touches = h && (char *)h + h->size == s;
    struct hole *behind = touches ? h->next : h;
    if (behind && (char *)behind < s + n)
        not_in_use();
    memset(s, 0, n);
    char *end = s + n;
    if (touches) {
        s = (char *)h;
        *h = (struct hole){0, 0};
    }
    if (behind && (char *)behind == end) {
        struct hole *next = behind->next;
        end += behind->size;
        *behind = (struct hole){0, 0};
        behind = next;
    }
    if (end == top)
        top = s, *at = 0;
    else
        *at = hole(s, end, behind);
}
// A block has 16 bytes before it: its size with them, and in the upper half a mark that only a block at this address has.
static u mark(const void *p) {
    return (u)p * 0x9e3779b97f4a7c15 >> 32 << 32;
}
static void *block(u k, u al) {
    if (k > (u)(RAM_END - __heap)) {
        no_memory();
        return 0;
    }
    u n = 16 + round_up(k, 16);
    char *s = take(n, al, 16);
    if (!s)
        return 0;
    *(u *)s = n | mark(s + 16);
    return s + 16;
}
static u size_of(const void *p) { // with the 16 bytes
    if ((u)p % 16 || (char *)p < __heap + 16 || (char *)p > top)
        not_in_use();
    u w = ((const u *)p)[-2];
    if ((w ^ mark(p)) >> 32)
        not_in_use();
    return (uint32_t)w;
}
void *malloc(size_t k) {
    return block(k, 16);
}
void free(void *p) {
    if (p)
        give((char *)p - 16, size_of(p));
}
void *calloc(size_t a, size_t b) { // what is taken is zero already, see above
    return malloc(b && a > ~0ul / b ? ~0ul : a * b);
}
void *realloc(void *p, size_t k) {
    if (!p)
        return malloc(k);
    u o = size_of(p) - 16;
    if (k <= o && round_up(k, 16) == o)
        return p;
    void *q = malloc(k);
    if (q) {
        memcpy(q, p, o < k ? o : k);
        free(p);
    }
    return q;
}
int posix_memalign(void **o, size_t al, size_t k) {
    *o = block(k, al < 16 ? 16 : al);
    return *o ? 0 : 12;
}
void *mmap(void *a, size_t k, int p, int f, int d, long o) {
    char *s = k > (u)(RAM_END - __heap) ? (no_memory(), (char *)0) : take(round_up(k, 4096), 65536, 0);
    return s ? s : (void *)-1;
}
int munmap(void *a, size_t k) { // also a part of what mmap gave
    if (k > (u)(RAM_END - __heap))
        not_in_use();
    give(a, round_up(k, 4096));
    return 0;
}
// Blood's runtime keeps small blocks that the program has given back, with the old text in them. It does not when an
// address checker watches the memory, and finds out by asking for this name. Here it is told that there is one, and then
// gives back every block at once. It never calls it. Without this answer it would only do as before.
void *dlsym(void *h, const char *p) {
    static const char checker[] = "__asan_init";
    return strlen(p) == sizeof checker - 1 && !memcmp(p, checker, sizeof checker) ? (void *)checker : 0;
}
