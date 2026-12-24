// Moves calls of the counter between machines, with a stand-in database in this program.
//   exchange show IMAGE              what the guest looks like after starting, and one whole call
//   exchange freeze IMAGE N FILE     starts N calls and saves each at its database request
//   exchange continue IMAGE FILE     continues them all here and checks every answer
// Call number i adds i % 1000 to an actor that stands at 10 * i.
#include "../runner/walls/api.h"
#include "../runner/walls/row.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct text { char b[4096]; size_t n; };
static void num(struct text *t, uint64_t v) { row_put((uint8_t *)t->b + t->n, v, 8), t->n += 8; }
static void str(struct text *t, const char *s) {
    size_t k = strlen(s);
    num(t, k);
    memcpy(t->b + t->n, s, k);
    t->n += k;
}
struct rd { const uint8_t *p; size_t n; int bad; };
static uint64_t rn(struct rd *r) {
    if (r->n < 8) return r->bad = 1, 0;
    uint64_t v = row_u64(r->p);
    r->p += 8, r->n -= 8;
    return v;
}
static int rs(struct rd *r, const char *want, int prefix) {
    uint64_t k = rn(r);
    if (k > r->n) return r->bad = 1, 0;
    int ok = prefix ? memmem(r->p, k, want, strlen(want)) != 0 : k == strlen(want) && !memcmp(r->p, want, k);
    r->p += k, r->n -= k;
    return ok;
}
static struct text input(uint64_t i) {
    struct text t = {.n = 0};
    char j[64];
    snprintf(j, 64, "{\"amount\":%d}", (int)(i % 1000));
    num(&t, 1), str(&t, "counter"), str(&t, "increment"), num(&t, 0), str(&t, j);
    return t;
}
static int turns;
static enum wall_result run(struct wall *w, struct wall_call **c, const void *p, size_t n) {
    enum wall_result r = wall_run(w, c, p, n, 5000000);
    while (r == WALL_TURN_OVER) turns++, r = wall_run(w, c, 0, 0, 5000000);
    return r;
}
// Plays the database and the listeners for one call that asks. 0 = it ended with the right answer.
static const char *finish(struct wall *w, struct wall_call **c, uint64_t i) {
    char row[64], event[64];
    uint64_t want = i * 10 + i % 1000;
    int sql = 0, events = 0;
    snprintf(row, 64, "[{\"count\":%" PRIu64 "}]", want);
    snprintf(event, 64, "{\"count\":%" PRIu64 "}", want);
    enum wall_result r = WALL_ASKS;
    while (r == WALL_ASKS) {
        struct rd q;
        q.bad = 0;
        q.p = wall_text(*c, &q.n);
        struct text a = {.n = 0};
        num(&a, 0);
        uint64_t op = rn(&q);
        if (op == 1) {
            if (sql++ || !rs(&q, "INSERT INTO counter", 1) || rn(&q) != 2 || rn(&q) != 1 || rn(&q) != i % 1000) return "wrong statement";
            str(&a, row);
        } else if (op == 5) {
            if (events++ || !rs(&q, "countChanged", 0) || !rs(&q, event, 1)) return "wrong event";
        } else
            return "unknown request";
        if (q.bad) return "short request";
        r = run(w, c, a.b, a.n);
    }
    if (r != WALL_DONE) return "it did not end";
    struct rd q = {0};
    q.p = wall_text(*c, &q.n);
    if (rn(&q) || !rs(&q, event, 0) || q.bad) return "wrong result";
    return sql == 1 && events == 1 ? 0 : "a request is missing";
}
static void hex(const char *t, const uint8_t *b) {
    printf("%s ", t);
    for (int i = 0; i < 32; i++) printf("%02x", b[i]);
    puts("");
}
static void show(const char *t, const struct wall_call *c) {
    size_t n;
    const uint8_t *p = wall_text(c, &n);
    printf("%s (%zu bytes): ", t, n);
    for (size_t i = 0; i < n; i++) putchar(p[i] >= 32 && p[i] < 127 ? p[i] : '.');
    puts("");
}
int main(int argc, char **v) {
    char err[256];
    if (argc < 3) return fprintf(stderr, "usage: exchange show IMAGE | freeze IMAGE N FILE | continue IMAGE FILE\n"), 2;
    struct wall *w = wall_open(v[2], (struct wall_limits){1000000000, 0}, err);
    if (!w) return fprintf(stderr, "%s\n", err), 2;
    struct wall_info in;
    wall_info(w, &in);
    printf("wall %s, %" PRIu64 " words of data\n", in.kind, in.data_bytes / 8);
    hex("program", in.program);
    hex("start  ", in.start);
    if (!strcmp(v[1], "show")) {
        struct wall_call *c = 0;
        struct text t = input(5);
        enum wall_result r = run(w, &c, t.b, t.n);
        if (r != WALL_ASKS) return printf("ended with %d, why %d\n", r, wall_why(c)), 1;
        show("asks", c);
        uint8_t *b;
        size_t n;
        struct row q;
        if (wall_export(w, c, 5, &b, &n) || row_read(b, n, &q)) return 1;
        size_t words = 0;
        for (size_t at = 0; at < q.changes_n; at += 8 + 8 * row_u32(q.changes + at + 4)) words += row_u32(q.changes + at + 4);
        printf("saved: %zu bytes, %zu changed words of memory\n", n, words);
        free(b);
        const char *e = finish(w, &c, 5);
        if (e) return printf("%s\n", e), 1;
        show("result", c);
    } else if (!strcmp(v[1], "freeze") && argc == 5) {
        uint32_t N = strtoul(v[3], 0, 0);
        FILE *f = fopen(v[4], "wb");
        uint8_t h[8] = "FRZS";
        row_put(h + 4, N, 4);
        if (!f || fwrite(h, 8, 1, f) != 1) return perror(v[4]), 2;
        for (uint32_t i = 0; i < N; i++) {
            struct wall_call *c = 0;
            struct text t = input(i);
            uint8_t *b;
            size_t n;
            if (run(w, &c, t.b, t.n) != WALL_ASKS || wall_export(w, c, i, &b, &n)) return printf("call %u did not reach its request\n", i), 1;
            row_put(h, n, 4);
            if (fwrite(h, 4, 1, f) != 1 || fwrite(b, n, 1, f) != 1) return perror(v[4]), 2;
            free(b);
            wall_drop(&c);
        }
        if (fclose(f)) return perror(v[4]), 2;
        printf("froze %u calls, %d turns taken away\n", N, turns);
    } else if (!strcmp(v[1], "continue")) {
        FILE *f = fopen(v[3 < argc ? 3 : 0], "rb");
        uint8_t h[8];
        if (argc != 4 || !f || fread(h, 8, 1, f) != 1 || memcmp(h, "FRZS", 4)) return fprintf(stderr, "not a file of saved calls\n"), 2;
        uint32_t N = row_u32(h + 4), wrong = 0;
        for (uint32_t i = 0; i < N; i++) {
            if (fread(h, 4, 1, f) != 1) return printf("the file ends early at call %u\n", i), 1;
            size_t n = row_u32(h);
            uint8_t *b = n < 1 << 28 ? malloc(n + 1) : 0;
            if (!b || fread(b, 1, n, f) != n) return printf("the file ends early at call %u\n", i), 1;
            struct wall_call *c = 0;
            uint64_t k = 0;
            int e = wall_import(w, b, n, &c, &k);
            const char *s = e ? row_verdicts[e] : k != i ? "wrong number" : finish(w, &c, k);
            if (s && wrong++ < 10) printf("call %u: %s (why %d)\n", i, s, wall_why(c));
            wall_drop(&c);
            free(b);
        }
        if (fgetc(f) != EOF) return printf("bytes left over\n"), 1;
        printf("continued %u calls here: %u wrong, %d turns taken away\n", N, wrong, turns);
        if (wrong) return 1;
    } else
        return 2;
    wall_close(w);
}
