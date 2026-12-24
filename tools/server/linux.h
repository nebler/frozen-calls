// What runner/server.c takes from macOS, for Linux.
#pragma once
#include <time.h>
#define CLOCK_UPTIME_RAW CLOCK_MONOTONIC
#ifdef REAL_CLOCK
static inline unsigned long long clock_gettime_nsec_np(clockid_t c) {
    struct timespec t;
    clock_gettime(c, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
#else
unsigned long long sim_clock(int); // the time of tests/everypoint
#endif
