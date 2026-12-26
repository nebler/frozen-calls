// What the lab reads from the server's own memory: the outcome of a call that is about to be recorded.
#include <stdio.h>
#include "call.h"
#ifdef LAB_JOIN_WAIT    // set by lab/from.sh for a server that knows it
#include "ahead.h"
int lab_rests(uint64_t user_data) { return ((struct call *)(void *)user_data)->ends == RESTS; }
#else
int lab_rests(uint64_t user_data) { return 0; }
#endif
void lab_outcome(uint64_t user_data, char *o, size_t cap) {
    struct call *k = (void *)user_data;
    struct buf b = k->pend;
#ifdef LAB_JOIN_WAIT    // `ends` can also say that the write holds the wait after it (docs/join-wait.md)
    if (k->ends == ENDS) b = k->end;
#elif __has_include("ahead.h")    // a server whose last write can hold the end (docs/ending.md): then the outcome is not the answer to that write
    if (k->ends) b = k->end;
#endif
    struct rd r = {b.p, 0, b.n};
    *o = 0;
    if (k->failed) {
        rk_str g = rt_(&r), c = rt_(&r);
        snprintf(o, cap, "!%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    } else
        for (size_t i = 0; i < b.n && 2 * i + 3 < cap; i++) sprintf(o + 2 * i, "%02x", (unsigned char)b.p[i]);
}
