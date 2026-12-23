// Rivet's counter, unchanged, one fresh computer per call, with a stand-in database in this program.
// wtest calls CALLS | frozen N | save N FILE | load FILE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "wall.h"
static u now(void) {
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}
static char b[70000];
static size_t bn;
static void num(u v) {
    memcpy(b + bn, &v, 8);
    bn += 8;
}
static void txt(const char *s) {
    u k = strlen(s);
    num(k);
    memcpy(b + bn, s, k);
    bn += k;
}
static void call(int64_t amount) {
    char j[64];
    snprintf(j, 64, "{\"amount\":%lld}", (long long)amount);
    bn = 0;
    num(1);
    txt("counter");
    txt("increment");
    num(0);
    txt(j);
}
struct rd {
    const char *p;
    u at, n;
};
static u rn(struct rd *r) {
    if (r->n - r->at < 8)
        return 0;
    u v;
    memcpy(&v, r->p + r->at, 8);
    r->at += 8;
    return v;
}
static const char *rt(struct rd *r, u *k) {
    *k = rn(r);
    if (*k > r->n - r->at)
        *k = 0;
    const char *s = r->p + r->at;
    r->at += *k;
    return s;
}
static int events, sqls;
static char lastev[99];
// Answers one request of a computer for the actor whose number is *row.
static int answer(struct comp *c, int64_t *row) {
    struct rd r = {c->box, 0, c->len};
    u op = rn(&r), k;
    const char *s = rt(&r, &k);
    bn = 0;
    num(0);
    if (op == 1) {
        sqls++;
        if (!memmem(s, k, "INSERT INTO counter", 19) || rn(&r) != 2 || rn(&r) != 1)
            return 0;
        *row += (int64_t)rn(&r);
        char j[64];
        snprintf(j, 64, "[{\"count\":%lld}]", (long long)*row);
        txt(j);
        return 1;
    }
    if (op == 5) {
        events++;
        if (k != 12 || memcmp(s, "countChanged", 12))
            return 0;
        u l;
        const char *e = rt(&r, &l);
        snprintf(lastev, 99, "%.*s", (int)l, e);
        return 1;
    }
    return 0;
}
static u preempted, died;
static int settle(struct comp *c) {
    while (c->state == W_PREEMPTED) {
        preempted++;
        wall_step(c, 0, 0);
    }
    if (c->state == W_CRASHED) {
        died++;
        if (died < 4)
            printf("crashed, reason %d\n", c->why);
    }
    return 1;
}
static int finish(struct comp *c, int64_t *row, int64_t want) {
    while (settle(c) && c->state == W_DOOR) {
        if (!answer(c, row))
            return 0;
        wall_step(c, b, bn);
    }
    if (c->state != W_DONE)
        return 0;
    struct rd r = {c->box, 0, c->len};
    if (rn(&r))
        return 0;
    u k;
    const char *s = rt(&r, &k);
    char w[64];
    int l = snprintf(w, 64, "{\"count\":%lld}", (long long)want);
    return k == (u)l && !memcmp(s, w, l);
}
int main(int c, char **v) {
    setbuf(stdout, 0);
    alarm(110);
    if (getenv("SLICE"))
        wall_slice_ns = atof(getenv("SLICE"));
    wall_boot(getenv("WALL") ?: "build/images/counter.elf");
    printf("computer: %llu KB code (shared), %llu KB private, started in %.0f us\n", wall_code_bytes() / 1024,
           wall_private_bytes() / 1024, wall_boot_ns / 1e3);
    if (!strcmp(v[1], "show")) {
        struct comp x = {0};
        bn = 0;
        num(3);
        wall_step(&x, b, bn);
        printf("describe: state %d why %d, %u bytes: ", x.state, x.why, x.len);
        for (u i = 0; i < x.len; i++)
            putchar(x.box[i] >= 32 && x.box[i] < 127 ? x.box[i] : '.');
        puts("");
        int64_t row = 0;
        struct comp y = {0};
        call(5);
        wall_step(&y, b, bn);
        while (y.state == W_DOOR) {
            printf("asks (%u changes, %.1f us so far): ", y.n, y.cpu / 1e3);
            for (u i = 0; i < y.len; i++)
                putchar(y.box[i] >= 32 && y.box[i] < 127 ? y.box[i] : '.');
            puts("");
            if (!answer(&y, &row)) {
                puts("?");
                return 1;
            }
            wall_step(&y, b, bn);
        }
        printf("end: state %d why %d ", y.state, y.why);
        for (u i = 0; i < y.len; i++)
            putchar(y.box[i] >= 32 && y.box[i] < 127 ? y.box[i] : '.');
        printf("\nmemory used %llu KB\n", wall_heap_used / 1024);
        struct comp z = {0};
        call(-5);
        wall_step(&z, b, bn);
        printf("negative: state %d ", z.state);
        for (u i = 0; i < z.len; i++)
            putchar(z.box[i] >= 32 && z.box[i] < 127 ? z.box[i] : '.');
        puts("");
        return 0;
    }
    if (!strcmp(v[1], "calls")) {
        u M = atof(v[2]), A = 1000, bad = 0;
        int64_t *row = calloc(A, 8), *model = calloc(A, 8);
        u t0 = now(), cpu = 0;
        for (u i = 0; i < M; i++) {
            u a = (i * 7919) % A;
            int64_t am = i % 97;
            struct comp x = {0};
            call(am);
            model[a] += am;
            wall_step(&x, b, bn);
            bad += !finish(&x, row + a, model[a]);
            cpu += x.cpu;
            wall_drop(&x);
        }
        double us = (now() - t0) / 1e3 / M;
        printf("%llu calls, each in a fresh computer, %d database requests, %d events, wrong %llu: %.2f us per call "
               "(%.2f us inside the computer)\n",
               M, sqls, events, bad, us, cpu / 1e3 / M);
        printf("turns taken away: %llu, crashed: %llu\n", preempted, died);
        return bad != 0;
    }
    u N = atof(v[2]);
    if (!strcmp(v[1], "load")) {
        FILE *f = fopen(v[2], "rb");
        fread(&N, 8, 1, f);
        u bad = 0, t0 = now();
        for (u i = 0; i < N; i++) {
            struct comp x = {0};
            fread(&x.n, 4, 1, f);
            fread(&x.len, 4, 1, f);
            x.cap = x.n;
            x.c = malloc(12 * x.n);
            x.box = malloc(x.len);
            fread(x.c, 12, x.n, f);
            fread(x.box, 1, x.len, f);
            x.state = W_DOOR;
            int64_t row = i * 10;
            bad += !finish(&x, &row, (int64_t)(i * 10 + i % 1000));
            wall_drop(&x);
        }
        printf("another process: %llu computers continued in the middle of their call, wrong %llu (%.2f us each)\n", N,
               bad, (now() - t0) / 1e3 / N);
        return bad != 0;
    }
    struct comp *x = calloc(N, sizeof *x);
    int64_t *row = calloc(N, 8);
    u t0 = now(), bytes = 0, bad = 0;
    for (u i = 0; i < N; i++) {
        row[i] = i * 10;
        call(i % 1000);
        wall_step(x + i, b, bn);
        settle(x + i);
        bad += x[i].state != W_DOOR;
        bytes += x[i].n * 12 + x[i].len + sizeof *x;
    }
    printf("%llu calls frozen while they wait for the database: %.2f us each, %.0f bytes each (%.2f GB together), "
           "wrong %llu\n",
           N, (now() - t0) / 1e3 / N, (double)bytes / N, bytes / 1e9, bad);
    if (!strcmp(v[1], "save")) {
        FILE *f = fopen(v[3], "wb");
        fwrite(&N, 8, 1, f);
        for (u i = 0; i < N; i++) {
            fwrite(&x[i].n, 4, 1, f);
            fwrite(&x[i].len, 4, 1, f);
            fwrite(x[i].c, 12, x[i].n, f);
            fwrite(x[i].box, 1, x[i].len, f);
        }
        fclose(f);
        return bad != 0;
    }
    t0 = now();
    for (u i = 0; i < N; i++) {
        u j = (i * 1000003) % N;
        bad += !finish(x + j, row + j, (int64_t)(j * 10 + j % 1000));
        wall_drop(x + j);
    }
    printf("all continued in another order: %.2f us each, wrong %llu\n", (now() - t0) / 1e3 / N, bad);
    return bad != 0;
}
