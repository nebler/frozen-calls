// Provider for calls of the counter image frozen in a wall (runner/walls), with a stand-in database in this program.
// Call number i adds i % 1000 to an actor that stands at 10 * i. The payload is a row, see row.h.
#include "../../runner/walls/api.h"
#include "../../runner/walls/row.h"
#include <dirent.h>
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
int main(int argc, char **v) {
    char err[256], path[4096];
    if (argc < 3) return 2;
    struct wall *w = wall_open(v[2], (struct wall_limits){1000000000, 0}, err);
    if (!w) return fprintf(stderr, "%s\n", err), 2;
    struct wall_info in;
    wall_info(w, &in);
    if (!strcmp(v[1], "info")) {
        printf("kind 1\npayload_format %d\nfamily arm64\nfeatures 1\nmaker wall/%s\n", ROW_FORMAT, in.kind);
        hex("program", in.program);
        hex("start", in.start);
    } else if (!strcmp(v[1], "freeze") && argc == 6) {
        for (uint64_t i = strtoull(v[3], 0, 0), n = i + strtoull(v[4], 0, 0); i < n; i++) {
            struct wall_call *c = 0;
            struct text t = input(i);
            uint8_t *b;
            size_t k;
            if (run(w, &c, t.b, t.n) != WALL_ASKS || wall_export(w, c, i, &b, &k)) return printf("call %" PRIu64 " did not reach its request\n", i), 1;
            snprintf(path, sizeof path, "%s/%" PRIu64, v[5], i);
            FILE *f = fopen(path, "wb");
            if (!f || fwrite(b, k, 1, f) != 1 || fclose(f)) return perror(path), 1;
            free(b);
            wall_drop(&c);
        }
    } else if (!strcmp(v[1], "resume") && argc == 4) {
        DIR *d = opendir(v[3]);
        struct dirent *e;
        static uint8_t b[1 << 22];
        while (d && (e = readdir(d))) {
            if (e->d_name[0] == '.') continue;
            snprintf(path, sizeof path, "%s/%s", v[3], e->d_name);
            FILE *f = fopen(path, "rb");
            size_t n = f ? fread(b, 1, sizeof b, f) : 0;
            if (f) fclose(f);
            struct wall_call *c = 0;
            uint64_t i = 0;
            int r = wall_import(w, b, n, &c, &i);
            const char *s = r ? 0 : i != strtoull(e->d_name, 0, 10) ? "another number" : finish(w, &c, i);
            printf("%s %s %s\n", e->d_name, r ? "refused" : s ? "wrong" : "ok", r ? row_verdicts[r] : s ? s : "");
            wall_drop(&c);
        }
        if (!d) return 1;
    } else
        return 2;
    wall_close(w);
}
