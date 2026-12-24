// Prints, checks and compares saved calls (ROW.md). The other reader, row.py, was written from ROW.md alone.
//   row check FILE...     one line per saved call
//   row print FILE[:N]    everything in it
//   row compare A[:N] B[:N]   what differs, by name; ends with 0 only if the calls are the same
//   row verdicts          rows on stdin, each after its length in 4 bytes
//   row unpack FILE DIR   the rows of a file of tools/move, one file each
// FILE is one row, or a file of saved calls made by tools/move; then N is the place in it (default 0).
#include "../../runner/walls/row.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static uint8_t *all(const char *path, size_t *n) {
    FILE *f = fopen(path, "rb");
    size_t cap = 1 << 16;
    uint8_t *b = malloc(cap);
    *n = 0;
    if (!f) perror(path), exit(2);
    for (size_t k; (k = fread(b + *n, 1, cap - *n, f)) > 0;)
        if ((*n += k) == cap) b = realloc(b, cap *= 2);
    if (!b || ferror(f)) perror(path), exit(2);
    fclose(f);
    return b;
}
// The rows inside b: calls f for each; returns how many. Envelopes are opened, not judged: move.py does that.
static int each(const uint8_t *b, size_t n, const char *path, void (*f)(const uint8_t *, size_t, int, void *), void *x) {
    if (n < 8 || memcmp(b, "FRXS", 4)) return f(b, n, 0, x), 1;
    size_t at = 8;
    uint32_t count = row_u32(b + 4);
    for (uint32_t i = 0; i < count; i++) {
        uint64_t k = n - at < 4 ? 0 : row_u32(b + at), l = 0;
        if (k < 196 || k > n - at - 4 || (l = row_u64(b + at + 4 + 156)) != k - 196) fprintf(stderr, "%s: broken at call %u\n", path, i), exit(2);
        f(b + at + 4 + 164, l, i, x);
        at += 4 + k;
    }
    return count;
}
static void summary(const uint8_t *b, size_t n) {
    struct row r;
    int v = row_read(b, n, &r);
    if (v) { printf("%s\n", row_verdicts[v]); return; }
    uint64_t runs = 0, words = 0, sum = 0;
    for (size_t at = 0; at < r.changes_n; runs++) {
        uint64_t s = row_u32(r.changes + at), k = row_u32(r.changes + at + 4);
        at += 8, words += k;
        for (; k--; s++, at += 8) sum += s * row_u64(r.changes + at);
    }
    printf("ok runs=%" PRIu64 " words=%" PRIu64 " request=%u answer=%u stage=%u cpu=%" PRIu64 " call=", runs, words, r.request_n, r.answer_n, r.stage, r.cpu_ns);
    for (int i = 0; i < 16; i++) printf("%02x", r.call[i]);
    printf(" sum=%016" PRIx64 "\n", sum);
}
static int bad;
static void check(const uint8_t *b, size_t n, int i, void *path) {
    struct row r;
    bad += row_read(b, n, &r) != 0;
    printf("%s:%d: ", (char *)path, i);
    summary(b, n);
}
struct pick { int want; const uint8_t *b; size_t n; };
static void pick(const uint8_t *b, size_t n, int i, void *x) {
    struct pick *p = x;
    if (i == p->want) p->b = b, p->n = n;
}
static struct pick load(char *arg) {
    char *colon = strrchr(arg, ':');
    struct pick p = {0, 0, 0};
    size_t n;
    if (colon && colon[1] >= '0' && colon[1] <= '9') p.want = atoi(colon + 1), *colon = 0;
    uint8_t *b = all(arg, &n);
    each(b, n, arg, pick, &p);
    if (!p.b) fprintf(stderr, "%s has no call at place %d\n", arg, p.want), exit(2);
    return p;
}
static const char *reg(int i) {
    static char s[16];
    static const char *const other[] = {"sp", "pc", "flags", "thread", "fpcr", "fpsr"};
    if (i < 31) snprintf(s, 16, "x%d", i);
    else if (i < 37) return other[i - 31];
    else snprintf(s, 16, "v%d.%s", (i - 37) / 2, (i - 37) % 2 ? "high" : "low");
    return s;
}
static void hex(const char *t, const uint8_t *b, int n) {
    printf("%-10s ", t);
    for (int i = 0; i < n; i++) printf("%02x", b[i]);
    puts("");
}
static void text(const char *t, const uint8_t *b, size_t n) {
    printf("%-10s ", t);
    for (size_t i = 0; i < n; i++) putchar(b[i] >= 32 && b[i] < 127 ? b[i] : '.');
    puts("");
}
static void print(const uint8_t *b, size_t n) {
    struct row r;
    int v = row_read(b, n, &r);
    if (v) { puts(row_verdicts[v]); return; }
    printf("format 1, %zu bytes, stage %u, computing time %" PRIu64 " ns, save %" PRIu64 ", life %" PRIu64 "\n", n, r.stage, r.cpu_ns, r.saves, r.life);
    printf("deadline %" PRIu64 ", clock %" PRIu64 ", saved at %" PRIu64 "\n", r.deadline, r.clock, r.saved_at);
    hex("program", r.program, 32), hex("start", r.start, 32), hex("namespace", r.space, 16), hex("actor", r.actor, 16), hex("call", r.call, 16);
    for (int i = 0; i < 101; i++) if (row_u64(r.regs + 8 * i)) printf("%-10s %016" PRIx64 "\n", reg(i), row_u64(r.regs + 8 * i));
    for (size_t at = 0; at < r.changes_n;) {
        uint32_t s = row_u32(r.changes + at), k = row_u32(r.changes + at + 4);
        at += 8;
        for (; k--; s++, at += 8) printf("%-10u %016" PRIx64 "\n", s, row_u64(r.changes + at));
    }
    text("request", r.request, r.request_n), text("answer", r.answer, r.answer_n);
}
// The changed word at the place *at points to; 0 at the end.
struct walk { const uint8_t *p; size_t n, at; uint32_t left; uint64_t place, value; };
static int step(struct walk *w) {
    if (!w->left) {
        if (w->at == w->n) return 0;
        w->place = (uint64_t)row_u32(w->p + w->at) - 1, w->left = row_u32(w->p + w->at + 4), w->at += 8;
    }
    w->place++, w->left--, w->value = row_u64(w->p + w->at), w->at += 8;
    return 1;
}
static int differ, note;
static void d(const char *what) { printf("differs: %s\n", what), differ++; }
static int compare(struct pick a, struct pick b) {
    struct row x, y;
    int v = row_read(a.b, a.n, &x), q = row_read(b.b, b.n, &y);
    if (v || q) return printf("not comparable: %s and %s\n", row_verdicts[v], row_verdicts[q]), 1;
#define SAME(f) if (memcmp(&x.f, &y.f, sizeof x.f)) d(#f)
    SAME(program); SAME(start); SAME(space); SAME(actor); SAME(call); SAME(life); SAME(deadline); SAME(stage); SAME(data_words);
    // These say when and how it was saved, not what the call is.
    if (x.cpu_ns != y.cpu_ns) note++, printf("note: computing time %" PRIu64 " and %" PRIu64 "\n", x.cpu_ns, y.cpu_ns);
    if (x.saves != y.saves || x.clock != y.clock || x.saved_at != y.saved_at) note++, puts("note: saved at another time");
    for (int i = 0; i < 101; i++)
        if (row_u64(x.regs + 8 * i) != row_u64(y.regs + 8 * i)) differ++, printf("differs: %s %016" PRIx64 " and %016" PRIx64 "\n", reg(i), row_u64(x.regs + 8 * i), row_u64(y.regs + 8 * i));
    struct walk s = {.p = x.changes, .n = x.changes_n}, t = {.p = y.changes, .n = y.changes_n};
    int i = step(&s), j = step(&t), shown = 0;
    while (i || j) {
        int left = i && (!j || s.place <= t.place), right = j && (!i || t.place <= s.place);
        if (!left || !right || s.value != t.value) {
            differ++;
            if (shown++ < 20) {
                printf("differs: word %" PRIu64 " ", left ? s.place : t.place);
                left ? printf("%016" PRIx64, s.value) : printf("unchanged");
                right ? printf(" and %016" PRIx64 "\n", t.value) : printf(" and unchanged\n");
            }
        }
        if (left) i = step(&s);
        if (right) j = step(&t);
    }
    if (shown > 20) printf("and %d more words\n", shown - 20);
    if (x.request_n != y.request_n || memcmp(x.request, y.request, x.request_n)) d("request");
    if (x.answer_n != y.answer_n || memcmp(x.answer, y.answer, x.answer_n)) d("answer");
    printf("%s\n", differ ? "different calls" : "the same call");
    return differ != 0;
}
static void unpack(const uint8_t *b, size_t n, int i, void *dir) {
    char p[4096];
    snprintf(p, sizeof p, "%s/%d.row", (char *)dir, i);
    FILE *f = fopen(p, "wb");
    if (!f || fwrite(b, 1, n, f) != n || fclose(f)) perror(p), exit(2);
}
int main(int c, char **v) {
    size_t n;
    if (c > 2 && !strcmp(v[1], "check")) {
        for (int i = 2; i < c; i++) { uint8_t *b = all(v[i], &n); each(b, n, v[i], check, v[i]); free(b); }
        return bad != 0;
    }
    if (c == 3 && !strcmp(v[1], "print")) { struct pick p = load(v[2]); print(p.b, p.n); return 0; }
    if (c == 4 && !strcmp(v[1], "compare")) { struct pick a = load(v[2]), b = load(v[3]); return compare(a, b); }
    if (c == 4 && !strcmp(v[1], "unpack")) { uint8_t *b = all(v[2], &n); printf("%d rows\n", each(b, n, v[2], unpack, v[3])); return 0; }
    if (c == 2 && !strcmp(v[1], "verdicts")) {
        uint8_t h[4], *b = 0;
        size_t k, cap = 0;
        while ((k = fread(h, 1, 4, stdin)) == 4) {
            n = row_u32(h);
            if (n > cap && !(b = realloc(b, cap = n))) return 2;
            if (fread(b, 1, n, stdin) != n) return fprintf(stderr, "the stream ends inside a row\n"), 1;
            // A copy of the exact size, so that a memory checker sees every read past the end.
            uint8_t *q = malloc(n ? n : 1);
            if (n) memcpy(q, b, n);
            summary(q, n);
            free(q);
        }
        free(b);
        return k != 0;
    }
    return fprintf(stderr, "usage: row check FILE... | print FILE[:N] | compare A[:N] B[:N] | unpack FILE DIR | verdicts\n"), 2;
}
