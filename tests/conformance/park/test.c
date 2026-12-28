// A saved call must be memory only, and nothing of a computer stays behind in the machine. Built around the runner's
// own wall.c.
#include <Hypervisor/Hypervisor.h>
#include <stdint.h>
static uint64_t *W, words, seen[1 << 17]; // seen: the memory as the computer left it, before the wall looked at it
static const uint64_t *left; // what a computer has to find behind the box
static int strange;
static uint64_t start; // where its memory starts
// Words that nobody reads again: below the stack of a computer that asks, as its kernel says in the box (runner/kernel.c).
static int unread(const uint64_t *m, uint64_t i) {
    uint64_t low = m[4], at = m[5];
    return low && i >= (low - start) / 8 && i < (m[(at - start) / 8] - start) / 8;
}
static hv_vcpu_exit_t *ex; // wall.c's
static int ring; // the imitation has no timer: the next run is told as one that ended because it rang
static hv_return_t watched(hv_vcpu_t c) {
    if (left) // once in a step: it runs again after its first write to a page
        for (uint64_t i = 65536 / 8; i < words; i++) strange += W[i] != left[i] && !(unread(left, i) && !W[i]);
    left = 0;
    hv_return_t r = hv_vcpu_run(c);
    __builtin_memcpy(seen, W, words * 8);
#ifdef __linux__
    if (ring && !pretend_timer_masked) ex->reason = HV_EXIT_REASON_VTIMER_ACTIVATED, pretend_timer_masked = 1;
    ring = 0;
#endif
    return r;
}
static int protects; // how often the wall asked for a page to be read-only or open
extern int wall_lock_pages;
static hv_return_t counted(uint64_t at, size_t n, uint64_t how) { // without the setting nothing may ask, and then nothing gets through either
    protects++;
    return wall_lock_pages ? hv_vm_protect(at, n, how) : 0;
}
#define hv_vm_protect counted
#define hv_vcpu_run watched
#include "wall.c"
static int failed, checks;
static void ok(int good, const char *what) {
    checks++;
    failed += !good;
    printf("%s %s\n", good ? "ok  " : "FAIL", what);
}
static void on(struct comp *c, const char *in, size_t n) {
    wall_step(c, in, n);
    while (c->state == W_PREEMPTED) wall_step(c, 0, 0);
}
// What the wall wrote down, against a look at every word: `was` is the memory before.
static int written_down(struct comp *c, const u *was) {
    static u is[1 << 17];
    uint32_t n = 0;
    memcpy(is, was, words * 8);
    for (u i = BOXALL / 8; i < words; i++)
        if (c && c->state == W_DOOR && unread(was, i)) is[i] = 0;
    for (u i = BOXALL / 8; i < words; i++) {
        if (c && is[i] != base[i]) {
            if (n >= c->n || c->c[n].i != i || (c->c[n].v0 | (u)c->c[n].v1 << 32) != is[i]) return 0;
            n++;
        }
    }
    return !c || n == c->n || c->state == W_PREEMPTED && c->c[n].i >= words;
}
// The same, and nothing of it may be left in the machine.
static int all_of_it(struct comp *c, const u *was) {
    for (u i = 0; i < words; i++)
        if (W[i] != (i < BOXALL / 8 ? 0 : base[i])) return 0;
    return written_down(c, was);
}
static u rnd(void) {
    static u s = 88172645463325252;
    s ^= s << 13, s ^= s >> 7;
    return s ^= s << 17;
}
// Memory written from outside, so that any word can be the only one that changed.
static void poked(const char *what) {
    static u is[1 << 17];
    struct comp c = {.state = W_DOOR};
    int bad = 0;
    memset(W, 0, 64);
    for (int round = 0; round < 9 * 128; round++) {
        write_to(0, words);
        if (round < 128) // one bit in each KiB: every word is once the only one
            for (u i = BOXALL / 8 + round; i < words; i += 128) W[i] ^= 1ull << rnd() % 64;
        else
            for (u n = rnd() % 60; n; n--) {
                u i = rnd() % words;
                W[i] = n % 4 ? rnd() : n % 8 ? 0 : base[i];
            }
        for (u i = BOXALL / 8; i < words; i += 128) // what was not zero can be zero now
            if (round >= 128 && rnd() % 8 == 0) memset(W + i, 0, 1024);
        memcpy(is, W, words * 8);
        out(round % 7 ? &c : 0);
        bad += !all_of_it(round % 7 ? &c : 0, is);
    }
    wall_drop(&c);
    ok(!bad, what);
}
static int in_place(void) { // the memory as the computer left it, and nothing in front of the box
    for (u i = 0; i < words; i++)
        if (W[i] != (i < 8 ? 0 : seen[i])) return 0;
    return 1;
}
// The guest writes and asks, loses its turn, ends or traps. Each time the memory is looked at in full. Two computers take
// turns, of the same program or of two, and each has to find what it left and nothing else. With `stay` some requests are
// answered at once: then the computer goes on in place, or leaves for one of many reasons.
static void written(struct image *a, struct image *b, int stay, const char *what) {
    static u was[2][1 << 17];
    static char big[BOXCAP + 1];
    int bad = 0, how[7] = {0}, stayed = 0, noted_ = 0;
    strange = 0;
    for (int round = 0; round < 400; round++) {
        struct comp x[2] = {{.image = a}, {.image = b}};
        for (u p = 0; round % 3 == 0 && p < here->rw / PAGE; p++) page(here, p, 0); // as in a server that has just started
        int over[2] = {0};
        for (int i = 0; !over[0] || !over[1]; i = rnd() % 4 ? i : !i) {
            if (over[i]) i = !i;
            if (!stays && rnd() % 8 == 0)
                for (u p = 0; p < here->rw / PAGE; p++) page(here, p, 0);
            struct comp *c = x + i;
            struct image *im = i ? b : a;
            char in[6] = {'w', "aalet"[rnd() % 5], rnd(), rnd(), rnd(), 0};
            c->at_once = stay && rnd() % 4 ? 1 << 25 : 0;
            start = im->at[1];
            left = c->state ? was[i] : im->base;
            wall_step(c, c->state ? "" : in, c->state ? 0 : 6);
            left = 0;
            memcpy(was[i], seen, im->rw);
            how[c->state]++;
            int on = c->state == W_DOOR || c->state == W_PREEMPTED;
            if (c->state == W_DOOR && c->at_once) {
                stayed++;
                bad += !in_place() || c->n;
                if (rnd() % 2) { // written down, and still there. A second time changes nothing
                    wall_note(c), noted_++;
                    bad += !written_down(c, seen);
                    if (rnd() % 4 == 0) wall_note(c);
                    for (u j = BOXALL / 8; j < words; j++) bad += W[j] != (unread(seen, j) ? 0 : seen[j]);
                }
                if (rnd() % 2) continue; // the next step finds it in place, whoever's that is
                if (rnd() % 8) wall_leave();
                else {
                    if (rnd() % 2) wall_step(c, big, sizeof big), bad += c->state != W_TOO_LARGE;
                    on = 0;
                    wall_drop(c);
                }
            } else if (!on)
                bad += c->state == W_DONE ? *(u *)c->box != 0 : c->state != W_CRASHED;
            bad += !all_of_it(on ? c : 0, seen);
            if (on) continue;
            over[i] = 1;
            wall_drop(c);
        }
    }
    bad += strange + (stay ? stayed < 200 || noted_ < 100 : stayed);
    for (int i = W_DOOR; i <= W_PREEMPTED; i++) bad += how[i] < 50; // all of it has to have happened
    ok(!bad, what);
}
static struct image *load(const char *f) {
    static char elf[1 << 22], line[200];
    snprintf(line, sizeof line, "%s.map", f);
    u at[3];
    const char *why = "no file";
    FILE *m = fopen(line, "r"), *o = fopen(f, "rb");
    struct image *im = 0;
    if (m && o && fscanf(m, "%llx %llx %llx", &at[0], &at[1], &at[2]) == 3)
        im = wall_image_load(elf, fread(elf, 1, sizeof elf, o), at, &why);
    if (!im) printf("%s: %s\n", f, why), exit(2);
    return im;
}
static int registers(struct comp *c) {
    int k = 0;
    for (uint32_t i = 0; i < c->n; i++) k += c->c[i].i >= words;
    return k;
}
// Every request is saved to bytes and continued from them, with another call run in between.
static u whole(const char *in, int *doors, int *regs_) {
    struct comp x = {0}, other = {0};
    on(&x, in, 1);
    *doors = *regs_ = 0;
    while (x.state == W_DOOR) {
        ++*doors;
        *regs_ += registers(&x);
        ok(wall_check(x.c, x.n), "its own saved call is accepted");
        struct comp y = {.n = x.n, .cap = x.n, .state = W_DOOR, .c = malloc(x.n * sizeof(struct chg))};
        memcpy(y.c, x.c, x.n * sizeof(struct chg));
        wall_drop(&x);
        on(&other, "d", 1);
        wall_drop(&other);
        on(&y, "", 0);
        x = y;
    }
    u r = x.state == W_DONE && x.len == 8 ? *(u *)x.box : 999;
    wall_drop(&x);
    return r;
}
// A program that chooses how it ends. It is a crash like any other, and nothing of it stays.
static void crashes(void) {
    u traps[] = {1, 7, 0x7fffffff, 0x80000000, 1ull << 32, -1, WHY_NO_MEMORY, WHY_BAD_FRAME, WHY_OTHER_FRAME,
        (uint32_t)WHY_NO_MEMORY, (uint32_t)WHY_BAD_FRAME, (uint32_t)WHY_OTHER_FRAME, 1ull << 32 | (uint32_t)WHY_OTHER_FRAME};
    int bad = 0, rang = 0;
    for (int i = 0; i < sizeof traps / sizeof *traps; i++) {
        struct comp x = {0};
        char in[9] = "t";
        memcpy(in + 1, traps + i, 8);
        on(&x, in, 9);
        bad += x.state != W_CRASHED || x.why != (traps[i] < 0x7fffffff ? traps[i] : 0x7fffffff) || !all_of_it(0, seen);
        wall_drop(&x);
    }
    ok(!bad, "a program cannot pass its trap off as a reason of the wall");
    for (int i = 0; i < 3; i++) { // more than once: the hypervisor masks a timer that rang
        struct comp x = {0}, next = {0};
        ring = 1;
        wall_step(&x, "r", 1);
        for (int turns = 0; x.state == W_PREEMPTED && turns < 100; turns++) wall_step(&x, 0, 0);
        rang += x.state == W_CRASHED && x.why == TIMER_RANG && all_of_it(0, seen);
        wall_drop(&x);
        on(&next, "d", 1);
        bad += next.state != W_DOOR;
        on(&next, "", 0);
        bad += next.state != W_DONE || *(u *)next.box;
        wall_drop(&next);
    }
    ok(rang == 3 && !bad, "a program whose timer rings has crashed, and the machine goes on");
}
int main(int c, char **v) {
    int doors, k;
    wall_lock_pages = getenv("FROZEN_LOCK_PAGES") && atoi(getenv("FROZEN_LOCK_PAGES"));
    wall_boot(v[1]);
    ok(whole("k", &doors, &k) == 0 && doors == 3, "registers a function must keep survive three requests");
    ok(k == 0, "no register in a saved call");
    ok(whole("d", &doors, &k) == 0 && doors == 1, "a request from deep in the stack");
    ok(k == 0, "no register in a saved call, deep");
    crashes();
    struct comp x = {0};
    int turns = 0;
    for (wall_step(&x, "l", 1); x.state == W_PREEMPTED; wall_step(&x, 0, 0)) turns++;
    ok(turns > 0 && x.state == W_DONE && *(u *)x.box == 60000000ull * 59999999 / 2, "a call whose turn is taken away in the middle of computing");
    wall_drop(&x);
    on(&x, "k", 1);
    // Rows nobody honest wrote.
    struct chg *g = malloc((x.n + 1) * sizeof *g);
    struct { uint32_t i; const char *what; } bad[] = {{words + 31, "refused: a program counter"}, {words + 99 + 8, "refused: the processor's control register"},
        {words + RW, "refused: a place behind the registers"}, {0, "refused: a place in the box"}, {0xffffffff, "refused: a place far outside"}};
    for (int i = 0; i < 5; i++) {
        memcpy(g, x.c, x.n * sizeof *g);
        if (bad[i].i) g[x.n] = (struct chg){bad[i].i, 1, 0};
        else memmove(g + 1, g, x.n * sizeof *g), g[0] = (struct chg){0, 1, 0};
        ok(!wall_check(g, x.n + 1), bad[i].what);
    }
    memcpy(g, x.c, x.n * sizeof *g);
    g[1] = g[0];
    ok(!wall_check(g, x.n), "refused: the same place twice");
    wall_drop(&x);
    x.at_once = 1 << 25;
    wall_slice_ns = 1000000000;
    start = all[0]->at[1];
    on(&x, "wa123", 6);
    memcpy(g = malloc(words * 8), seen, words * 8);
    struct image *one = wall_image_find(wall_image), *two = load(v[2]); // the machine sees another program from here on
    wall_leave();
    see(one);
    ok(x.state == W_DOOR && x.n && all_of_it(&x, (u *)g), "a program is loaded while a computer stays in place");
    wall_drop(&x);
    see(one);
    poked("each word that changed is found and put back");
    see(two);
    poked("the same in a second program");
    see(one);
    poked("and in the first one again");
    wall_slice_ns = 200000; // well below what the loop of `writes` takes, about 1 ms: it has to lose its turn on any machine
    written(one, one, 0, "what two computers of a program write stays theirs");
    written(one, two, 0, "the same with two programs");
    written(one, one, 1, "the same when a computer stays in place for an answer");
    written(one, two, 1, "and with two programs");
    ok(wall_lock_pages ? protects > 1000 : !protects, wall_lock_pages ? "pages were read-only" : "no page was ever read-only");
#ifdef __linux__ // only the books: the real processor is tried by tests/hostile
    ok(!pretend_remembered, "translations and keys are forgotten before every computer, whether it starts, goes on or boots");
    ok(pretend_debug_trapped, "a program that touches the debug registers leaves its computer");
#endif
    printf("%d checks, %d failed\n", checks, failed);
    return failed != 0;
}
