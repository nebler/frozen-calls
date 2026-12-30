// One call of actor/looper, with answers from this program in place of a database: how many rounds it gets, and how large the
// row would be that a server saves (runner/row.c without a key). Its computer is written down at every request, as for a saved call.
//   looptest IMAGE ACTION ROUNDS BYTES     COUNTED=address of `counted` in the image (count.c): also who asked for memory
#include "../../runner/wall.c"
enum { HEAD = 104, CHANGE = 12 }; // runner/row.c
static char say[140000];
static size_t said;
static void raw(const void *p, size_t n) { memcpy(say + said, p, n), said += n; }
static void num(u v) { raw(&v, 8); }
static void txt(const char *s, size_t n) { num(n), raw(s, n); }
static u hear(const char **p) {
    u v;
    memcpy(&v, *p, 8), *p += 8;
    return v;
}
static void cbor(int major, u v) { // a head with eight bytes, whatever the number is
    uint8_t h[9] = {major << 5 | 27};
    for (int i = 0; i < 8; i++)
        h[1 + i] = v >> (56 - 8 * i);
    raw(h, 9);
}
static void key(const char *s) { cbor(3, strlen(s)), raw(s, strlen(s)); }
static u word(const struct comp *c, u at) { // of its memory, where it waits
    u i = (at - here->at[1]) / 8;
    for (uint32_t k = 0; k < c->n; k++)
        if (c->c[k].i == i)
            return c->c[k].v0 | (u)c->c[k].v1 << 32;
    return base[i];
}
static void counts(const struct comp *c) {
    static const char *name[] = {"malloc", "free", "calloc", "realloc", "posix_memalign", "mmap", "munmap", "madvise"};
    u at = getenv("COUNTED") ? strtoull(getenv("COUNTED"), 0, 16) : 0;
    for (int i = 0; at && i < 8; i++)
        printf("  %-14s %8llu times %10llu bytes\n", name[i], word(c, at + 16 * i), word(c, at + 16 * i + 8));
}
int main(int argc, char **v) {
    if (argc < 5)
        return 2;
    u rounds = strtoull(v[3], 0, 10), bytes = strtoull(v[4], 0, 10), n = 0, most = 0, next = 1;
    wall_boot(v[1]);
    struct comp c = {0};
    num(4), txt("looper", 6), txt(v[2], strlen(v[2]));
    size_t at = said;
    num(0), cbor(4, 1), cbor(5, 3);
    key("rounds"), cbor(0, rounds), key("bytes"), cbor(0, bytes), key("wait_ms"), cbor(0, 200);
    u k = said - at - 8;
    memcpy(say + at, &k, 8), num(0);
    for (;;) {
        do
            wall_step(&c, say, said);
        while (c.state == W_PREEMPTED);
        if (c.state != W_DOOR)
            break;
        const char *p = c.box;
        u what = hear(&p);
        said = 0, num(0);
        if (what == 26) { // the statement; its only value; the answer is one row: n, text
            u s = hear(&p);
            int last = s > 17 && !memcmp(p, "INSERT INTO ended", 17); // no answer, and no round
            p += s;
            if (last) {
                num(0), num(0);
                continue;
            }
            if (hear(&p) != 1 || hear(&p) != 3)
                return puts("another statement than expected"), 2;
            u t = hear(&p);
            num(2), txt("n", 1), txt("text", 4), num(1), num(1), num(++n), num(3), txt(p, t);
        }
        u row = HEAD + (u)CHANGE * c.n + 8 + (what == 27 ? 0 : said) + 8;
        most = row > most ? row : most;
        if (what == 27 && n == next)
            printf("round %llu: %llu bytes saved at the wait, %llu at most until then\n", n, row, most), next = n == 1 ? 10 : n * 10;
        if (what == 27 && n == 10)
            counts(&c);
    }
    u ok = c.state == W_DONE && c.len > 8 && !*(u *)c.box;
    printf("%s after %llu rounds, why %d, largest row %llu bytes, %.1f us of computing a round\n",
           ok ? "done" : c.why == WHY_NO_MEMORY ? "out of memory" : "failed", n, c.why, most, c.cpu / 1e3 / (n ? n : 1));
    if (ok)
        fwrite(c.box, 1, c.len, stderr);
    return ok ? 0 : c.why == WHY_NO_MEMORY ? 1 : 2;
}
