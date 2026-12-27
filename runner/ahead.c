#include "ahead.h"
#include "clock.h"
#include "life.h"
#include "settings.h"
#include "wall.h"
#include <stdlib.h>
#include <string.h>
static void *copy(const void *p, size_t n) {
    void *to = malloc(n + 1);
    if (n)
        memcpy(to, p, n);
    return to;
}
void ahead_drop(struct call *k) {
    count.copies -= k->ahead.c != 0;
    wall_drop(&k->ahead);
    memset(&k->ahead, 0, sizeof k->ahead);
}
void ahead_joined(struct call *k) {
    wall_drop(&k->c);
    k->c = k->ahead;
    count.copies--;
    memset(&k->ahead, 0, sizeof k->ahead);
    k->ends = 0;
    k->pend.n = 0;
    u due = wallclock() + k->rest_ns;
    if (k->due < due)
        k->due = due;
}
int look_ahead(struct call *k, int ends, int rests) {
    static const char done[8]; // the answer to a wait
    displace();
    struct comp c = k->c;
    c.c = copy(k->c.c, c.n * sizeof(struct chg));
    c.cap = c.n;
    c.box = c.late = 0;
    c.at_once = 0; // nothing is answered here but a wait
    c.len = c.nlate = 0;
    if (c.frame)
        c.frame = copy(k->c.frame, c.nframe);
    const char *in = k->pend.p;
    size_t n = k->pend.n;
    u wait = 0, t = now();
    int found = 0;
    for (int asked = 0, turns = 0; asked < 8; asked++) {
        do { // a busy machine may interrupt it long before it has computed for one turn
            wall_step(&c, in, n);
            count.slices++;
        } while (c.state == W_PREEMPTED && c.cpu - k->c.cpu < set.turn_ns && ++turns < 1000);
        struct rd r = {c.box, 0, c.len};
        if (c.cpu > set.cpu_ns || c.len < 8)
            break;
        u first = rn(&r);
        if (c.state == W_DONE && !first && ends && !(ends == AT_ONCE && asked)) { // an answer, and no error
            rk_str s = rt_(&r);
            k->end.n = 0;
            raw(&k->end, s.ptr, s.len);
            k->end_wait = wait;
            found = ENDS;
        }
        if (c.state == W_DONE && first && ends == AT_ONCE && !asked) {
            k->end.n = 0;
            raw(&k->end, c.box + 8, c.len - 8);
            found = FAILS;
        }
        if (c.state != W_DOOR || first != 27 || ends == AT_ONCE && !rests)
            break;
        u ns = rn(&r);
        if (ns > SHORT_WAIT && ns <= set.max_wait_ns && rests) {
            ahead_drop(k); // of an earlier try, if storage was too busy for the commit
            k->ahead = c;
            count.copies++;
            k->rest_ns = wait + ns;
            k->due = wallclock() + k->rest_ns;
            count.busy_ns += now() - t;
            return RESTS;
        }
        if (ns > SHORT_WAIT || (wait += ns) > SHORT_WAIT)
            break;
        in = done, n = sizeof done;
    }
    count.busy_ns += now() - t;
    wall_drop(&c);
    return found;
}
