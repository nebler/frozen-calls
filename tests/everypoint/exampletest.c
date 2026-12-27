// Waiting calls that are kept as what makes them different from an example (runner/example.c), against copies that were
// never packed. Real computers of build A and B of guest.c, two actors, and lists that were made up.
// usage: exampletest IMAGE IMAGE_B
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../runner/example.c"
struct settings set;
struct counters count;
static u time_ = 1000000000000;
u wallclock(void) {
    return time_;
}
static long holds(const struct call *k) { // as in life.c
    return k->c.n * 12l + k->c.len + example_holds(k) + sizeof *k;
}
void frozen(struct call *k, int yes) {
    long n = yes ? holds(k) : 0;
    k->a->bytes += n - k->counted, count.frozen_bytes += n - k->counted, k->counted = n;
}
static long checks, wrong;
static void ok(int good, const char *what) {
    checks++;
    if (!good && ++wrong < 9)
        printf("  wrong: %s\n", what);
}
static u rnd(void) {
    static u s = 88172645463325252;
    s ^= s << 13, s ^= s >> 7;
    return s ^= s << 17;
}
enum { CALLS = 300 };
static struct actor actor[2];
static struct call calls[CALLS];
static struct chg *was[CALLS]; // its list before it was packed
static uint32_t nwas[CALLS];
static struct image *images[2];
// What an actor's calls hold, counted anew.
static void books(void) {
    long all = 0;
    for (int a = 0; a < 2; a++) {
        long n = 0;
        int many = 0, refs = 0, packed = 0;
        for (struct example *x = actor[a].examples; x; x = x->next)
            n += sizeof *x + x->n * 12l, many++, refs += x->refs, ok(x->refs > 0, "an example that nobody uses");
        for (int i = 0; i < CALLS; i++)
            if (calls[i].a == actor + a) {
                n += calls[i].counted ? holds(calls + i) : 0;
                if (!calls[i].packed)
                    continue;
                packed++;
                struct example *x = actor[a].examples;
                while (x && x != calls[i].packed->of)
                    x = x->next;
                ok(x != 0, "a call that uses another actor's example, or one that is gone");
            }
        ok(n == actor[a].bytes, "the bytes of an actor");
        ok(many == actor[a].nexamples && many <= (int)set.examples && refs == packed, "the number of examples");
        all += n;
    }
    ok(all == (long)count.frozen_bytes, "the bytes of all");
}
static void waits(int i, int a) { // its list is in place
    struct call *k = calls + i;
    k->a = actor + a;
    k->c.state = W_DOOR;
    k->wake = time_ + 1000000000;
    nwas[i] = k->c.n;
    was[i] = malloc(k->c.n * 12 + 1);
    memcpy(was[i], k->c.c, k->c.n * 12);
    frozen(k, 1);
    example_pack(k);
}
static int same(int i) {
    struct call *k = calls + i;
    return k->c.state == W_DOOR && !k->packed && k->c.n == nwas[i] && k->c.cap >= k->c.n &&
           !memcmp(k->c.c, was[i], nwas[i] * 12);
}
static void leaves_(int i) {
    struct call *k = calls + i;
    frozen(k, 0);
    example_drop(k);
    free(k->c.c), free(k->c.box), free(was[i]);
    memset(k, 0, sizeof *k), was[i] = 0;
}
static void wakes(int i, const char *what) {
    example_unpack(calls + i);
    ok(same(i), what);
}
// A list that the wall could have written: a base that many share, and some words of its own.
static void made_up(int i, int kind, int own, struct image *im) {
    static u memory[1 << 17];
    struct call *k = calls + i;
    u words, seed = 77 + kind;
    const u *fresh = wall_fresh(im, &words);
    memcpy(memory, fresh, words * 8);
    for (int j = 0; j < 400; j++) {
        seed = seed * 6364136223846793005 + 1442695040888963407;
        memory[8192 + (seed >> 33) % (words - 8192)] = seed >> (seed >> 60 << 2);
    }
    for (int j = 0; j < own; j++) {
        u at = 8192 + rnd() % (words - 8192);
        memory[j ? at : own % 2 ? 8192 : words - 1] =
            j % 4 == 0 ? fresh[at] : j % 4 == 1 ? memory[at] ^ 255ull << rnd() % 8 * 8 : rnd();
    }
    uint32_t n = 0;
    for (u w = 8192; w < words; w++)
        n += memory[w] != fresh[w];
    k->c.image = im, k->c.c = malloc(n * 12 + 1), k->c.cap = k->c.n = n, n = 0;
    for (u w = 8192; w < words; w++)
        if (memory[w] != fresh[w])
            k->c.c[n++] = (struct chg){w, (uint32_t)memory[w], (uint32_t)(memory[w] >> 32)};
}
static long packed_bytes, today_bytes, npacked;
// Calls come, wait, go on and are cancelled in any order, with every number of examples.
static void crowds(void) {
    for (int most = 0; most <= 5; most++) {
        set.examples = most;
        for (int step = 0; step < 6000; step++) {
            int i = rnd() % CALLS;
            if (!calls[i].a) {
                int a = rnd() % 2; // actor 1 has other kinds than actor 0 half of the time
                made_up(i, rnd() % 7 + a * (rnd() % 2) * 7, rnd() % 5 ? rnd() % 40 : rnd() % 3000, images[rnd() % 8 == 0]);
                waits(i, a);
                if (calls[i].packed && calls[i].packed->len)
                    packed_bytes += example_holds(calls + i), today_bytes += nwas[i] * 12, npacked++;
                if (!most)
                    ok(!calls[i].packed, "packed although it is switched off");
            } else {
                if (rnd() % 3)
                    wakes(i, "a call that comes back is another one");
                leaves_(i);
            }
            if (step % 50 == 0)
                books();
        }
        for (int i = 0; i < CALLS; i++)
            if (calls[i].a)
                wakes(i, "one of the last calls is another one"), leaves_(i);
        books();
        ok(!count.frozen_bytes && !actor[0].examples && !actor[1].examples, "something is left");
    }
    ok(npacked > 1000 && packed_bytes * 2 < today_bytes, "it packs too little to have tested anything");
}
// Lists that do not come back exactly stay as they are, and so does everything that is no long wait.
static void refusals(void) {
    set.examples = 4;
    static const char *what[] = {"a good one is not packed", "a value of a fresh computer", "two places in a wrong order", "a place in the box",
                                 "a place outside", "a short wait", "a request that is tried again", "a call without memory", "a long list", "another state"};
    for (int kind = 0; kind < 10; kind++) {
        struct call *k = calls + kind;
        u words;
        const u *fresh = wall_fresh(images[0], &words);
        made_up(kind, 1, kind == 8 ? 9000 : 0, images[0]);
        k->a = actor, k->c.state = W_DOOR, k->wake = time_ + 1000000000;
        struct chg *c = k->c.c, x = c[3];
        if (kind == 1) c[3].v0 = fresh[c[3].i], c[3].v1 = fresh[c[3].i] >> 32;
        if (kind == 2) c[3] = c[4], c[4] = x;
        if (kind == 3) c[0].i = 8191;
        if (kind == 4) c[k->c.n - 1].i = words;
        if (kind == 5) k->wake = time_ + 1000000;
        if (kind == 6) k->again = 1;
        if (kind == 7) k->c.n = 0;
        if (kind == 9) k->c.state = W_PREEMPTED;
        frozen(k, 1), example_pack(k);
        ok(!k->packed == (kind != 0), what[kind]);
    }
    for (int i = 0; i < 10; i++)
        leaves_(i);
}
// Whatever changes in the bytes of a packed call or of its example, the call never goes on with other memory.
static void damage(void) {
    set.examples = 4;
    made_up(0, 1, 0, images[0]), waits(0, 0);
    int noticed = 0;
    for (int round = 0; round < 4000; round++) {
        made_up(1, 1, 1 + round % 30, images[0]), waits(1, 0);
        struct packed *p = calls[1].packed;
        struct example *x = p->of;
        ok(p->len && x->maker == calls, "not packed against the first");
        u at = rnd();
        struct chg had = x->c[at % x->n];
        uint32_t len = p->len;
        if (round % 8 == 0) p->n += at % 2 ? 1 : -1;
        else if (round % 8 == 1) p->len = at % len;
        else if (round % 8 == 2) p->sum ^= 1ull << at % 64;
        else if (round % 8 == 3) x->c[at % x->n].v0 ^= 1u << at % 32;
        else if (round % 8 == 4) x->c[at % x->n].i ^= 1 << at % 14;
        else p->diff[at % len] ^= 1 << (at >> 32) % 8;
        example_unpack(calls + 1);
        if (calls[1].c.state == W_BROKEN) noticed++;
        else ok(same(1), "it goes on with other memory");
        ok(!calls[1].packed && (calls[1].c.state == W_DOOR || !calls[1].c.n), "a damaged call keeps something");
        x->c[at % x->n] = had;
        leaves_(1);
    }
    ok(noticed > 3000, "damage was not noticed"); // a change of the example at a word that the call has anew changes nothing
    wakes(0, "the first one is another one"), leaves_(0), books();
}
// Real computers that wait, and go on from what comes back.
static void real(void) {
    set.examples = 3;
    char in[2][200];
    enum { N = 60 };
    size_t len[2];
    for (int round = 0; round < 2; round++) {
        for (int i = 0; i < N; i++) {
            struct call *k = calls + i;
            struct buf b = {0};
            char act[20];
            snprintf(act, sizeof act, "nap");
            num(&b, 4), txt(&b, "probe", 5), txt(&b, act, strlen(act));
            char arg[100];
            int n = snprintf(arg, sizeof arg, "%d%0*d", 5000 + i, round ? 0 : i % 50, 0);
            txt(&b, arg, round ? 4 : n), num(&b, 0);
            k->c.image = images[i % 4 == 3];
            do wall_step(&k->c, b.p, b.n);
            while (k->c.state == W_PREEMPTED);
            free(b.p);
            ok(k->c.state == W_DOOR && *(u *)k->c.box == 27, "it does not wait");
            waits(i, i % 2);
        }
        books();
        for (int j = 0; j < N; j++) {
            int i = (j * 37 + round) % N;
            struct call *k = calls + i;
            struct comp y = {.state = W_DOOR, .n = nwas[i], .cap = nwas[i], .image = k->c.image, .c = malloc(nwas[i] * 12 + 1)};
            memcpy(y.c, was[i], nwas[i] * 12);
            wakes(i, "a real one is another one");
            u zero = 0;
            do wall_step(&k->c, (char *)&zero, 8);
            while (k->c.state == W_PREEMPTED);
            do wall_step(&y, (char *)&zero, 8);
            while (y.state == W_PREEMPTED);
            ok(k->c.state == y.state && k->c.len == y.len && !memcmp(k->c.box, y.box, y.len) && y.state == W_DONE, "it goes on differently");
            wall_drop(&y), leaves_(i);
        }
    }
    ok(!count.frozen_bytes && !actor[0].examples && !actor[1].examples, "something of the real ones is left");
}
int main(int argc, char **argv) {
    static char elf[1 << 22], line[1000];
    u at[3];
    const char *why = "no file";
    wall_boot(argv[1]);
    snprintf(line, sizeof line, "%s.map", argv[2]);
    FILE *m = fopen(line, "r"), *f = fopen(argv[2], "rb");
    if (!m || !f || fscanf(m, "%llx %llx %llx", at, at + 1, at + 2) != 3 || !(images[1] = wall_image_load(elf, fread(elf, 1, sizeof elf, f), at, &why)))
        return printf("%s: %s\n", argv[2], why), 2;
    images[0] = wall_image_find(wall_image);
    crowds(), refusals(), damage(), real();
    printf("%ld checks, %ld packed to %.1f%% of today's form, %ld wrong\n", checks, npacked, 100. * packed_bytes / today_bytes, wrong);
    return wrong != 0;
}
