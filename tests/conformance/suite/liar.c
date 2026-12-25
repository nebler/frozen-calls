// A machine that tells one lie, chosen by LIE. The suite must notice each. Linked in place of the real one, for tests only.
#define machine liar_unused
#include "../../../runner/walls/machine.h"
#undef machine
#include <stdlib.h>
#include <string.h>
extern const struct machine_ops real_machine, machine;
static const char *lie;
static struct { char *mem; uint64_t base, data, end; } g;
static int is(const char *s) { return !strcmp(lie, s); }
static void *l_open(const struct image *im, char **mem, char err[256]) {
    lie = getenv("LIE") ? getenv("LIE") : "";
    void *m = real_machine.open(im, mem, err);
    g.mem = m ? *mem : 0, g.base = im->base, g.data = im->data, g.end = im->end;
    return m;
}
static int l_run(void *m, struct regs *r, int starting, uint64_t turn, const int *stop, uint64_t *cpu) {
    static int n;
    n++;
    if (!starting) {
        if (is("x28")) r->x[28] = 0;
        if (is("v9")) r->v[18] = 0;
        if (is("v31-high") ) r->v[63] = 0;
        if (is("fpcr")) r->fpcr = 0;
        if (is("flags")) r->flags = 0;
        if (is("thread")) r->thread += 8;
        if (is("memory")) g.mem[g.end - g.base - 9000] ^= 1;      // the same wrong byte for every call
        if (is("leftover")) g.mem[g.end - g.base - 9000] = n; // something of another call
        if (is("no-turns") && turn) turn = 1000000000;
    }
    int e = real_machine.run(m, r, starting, turn, stop, cpu);
    if (is("record-lost") && e == 4) return real_machine.run(m, r, 0, turn, stop, cpu);
    if (is("record-wrong") && e == 4) g.mem[g.data - g.base + 64 + 24] ^= 1;
    if (is("other-name") && e == 5) g.mem[g.data - g.base + 64] ^= 1;
    if (is("late-lost") && e == 5) return real_machine.run(m, r, 0, turn, stop, cpu);
    if (is("reason-lost") && e == 6) memset(g.mem + (g.data - g.base), 0, 8);
    if (is("reason-is-other") && e == 6) g.mem[g.data - g.base] = 1;
    if (is("refusal-is-fault") && e == 6) return M_FAULT;
    if (starting) return e;
    if (is("door") && e == 5) return 3;
    if (is("fault-is-done") && e == M_FAULT) return 3;
    if (is("fault-is-host") && e == M_FAULT) return M_HOST;
    if (is("host-is-fault") && e == M_HOST) return M_FAULT;
    if (is("host-is-done") && e == M_HOST) return 3;
    if (is("free-computing")) *cpu = 0;
    if (is("wrong-unit")) *cpu = *cpu * 3 / 125; // ticks of 24 MHz, as if they were nanoseconds
    if (is("asks-for-done") && e == 3) return 2;
    if (is("answer") && e == 2 && n % 50 == 0) g.mem[g.data - g.base + 64] ^= 1;
    return e;
}
static void l_kick(void *m) { if (!is("deaf")) real_machine.kick(m); }
static void l_close(void *m) { real_machine.close(m); }
const struct machine_ops machine = {"liar", l_open, l_run, l_kick, l_close};
