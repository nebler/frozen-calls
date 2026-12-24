// A saved call must be memory only. Built around the runner's own wall.c. With -DTODAY it runs against a wall that has no
// wall_check, to show what this test finds there.
#include "wall.c"
#ifdef TODAY
int wall_check(const struct chg *c, uint32_t n) { return 1; } // what the server does today: it looks at the length only
#endif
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
int main(int c, char **v) {
    int doors, k;
    wall_boot(v[1]);
    ok(whole("k", &doors, &k) == 0 && doors == 3, "registers a function must keep survive three requests");
    ok(k == 0, "no register in a saved call");
    ok(whole("d", &doors, &k) == 0 && doors == 1, "a request from deep in the stack");
    ok(k == 0, "no register in a saved call, deep");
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
    printf("%d checks, %d failed\n", checks, failed);
    return failed != 0;
}
