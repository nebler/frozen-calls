// A wrong clock for one server: LAB_CLOCK=ms is added to the time of day that the server and Rivet's library in it read.
// The other clocks, which nobody sets, stay right. The program's own definitions win over the system's at linking.
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>
static int64_t off(void) {
    static int64_t ns = INT64_MIN;
    if (ns == INT64_MIN) ns = getenv("LAB_CLOCK") ? atoll(getenv("LAB_CLOCK")) * 1000000 : 0;
    return ns;
}
#define REAL(name) static __typeof__(name) *real; if (!real) real = (__typeof__(name) *)dlsym(RTLD_NEXT, #name)
uint64_t lab_true_ns(clockid_t c) { REAL(clock_gettime_nsec_np); return real(c); }
uint64_t clock_gettime_nsec_np(clockid_t c) { return lab_true_ns(c) + (c == CLOCK_REALTIME ? off() : 0); }
int clock_gettime(clockid_t c, struct timespec *t) {
    REAL(clock_gettime);
    int r = real(c, t);
    if (!r && c == CLOCK_REALTIME && off()) {
        int64_t ns = t->tv_sec * 1000000000ll + t->tv_nsec + off();
        t->tv_sec = ns / 1000000000, t->tv_nsec = ns % 1000000000;
    }
    return r;
}
int gettimeofday(struct timeval *restrict t, void *restrict z) {
    REAL(gettimeofday);
    int r = real(t, z);
    if (!r && t && off()) {
        int64_t us = t->tv_sec * 1000000ll + t->tv_usec + off() / 1000;
        t->tv_sec = us / 1000000, t->tv_usec = us % 1000000;
    }
    return r;
}
