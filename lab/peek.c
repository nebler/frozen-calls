// What the lab reads from the server's own memory: the outcome of a call that is about to be recorded.
#include <stdio.h>
#include "call.h"
void lab_outcome(uint64_t user_data, char *o, size_t cap) {
    struct call *k = (void *)user_data;
    struct rd r = {k->pend.p, 0, k->pend.n};
    *o = 0;
    if (k->failed) {
        rk_str g = rt_(&r), c = rt_(&r);
        snprintf(o, cap, "!%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    } else
        for (size_t i = 0; i < k->pend.n && 2 * i + 3 < cap; i++) sprintf(o + 2 * i, "%02x", (unsigned char)k->pend.p[i]);
}
