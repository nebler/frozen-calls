#include "ahead.h"
#include "clock.h"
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
int ends_ahead(struct call *k) {
    static const char done[8]; // the answer to a wait
    struct comp c = k->c;
    c.c = copy(k->c.c, c.n * sizeof(struct chg));
    c.cap = c.n;
    c.box = c.late = 0;
    c.len = c.nlate = 0;
    if (c.frame)
        c.frame = copy(k->c.frame, c.nframe);
    const char *in = k->pend.p;
    size_t n = k->pend.n;
    u wait = 0, t = now();
    int ends = 0;
    for (int asked = 0, turns = 0; asked < 8; asked++) {
        do { // a busy machine may interrupt it long before it has computed for one turn
            wall_step(&c, in, n);
            count.slices++;
        } while (c.state == W_PREEMPTED && c.cpu - k->c.cpu < set.turn_ns && ++turns < 1000);
        struct rd r = {c.box, 0, c.len};
        if (c.cpu > set.cpu_ns || c.len < 8)
            break;
        u first = rn(&r);
        if (c.state == W_DONE && !first) { // an answer, and no error
            rk_str s = rt_(&r);
            k->end.n = 0;
            raw(&k->end, s.ptr, s.len);
            k->end_wait = wait;
            ends = 1;
        }
        if (c.state != W_DOOR || first != 27)
            break;
        u ns = rn(&r);
        if (ns > SHORT_WAIT || (wait += ns) > SHORT_WAIT)
            break;
        in = done, n = sizeof done;
    }
    count.busy_ns += now() - t;
    wall_drop(&c);
    return ends;
}
