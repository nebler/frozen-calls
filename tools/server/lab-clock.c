// lab/clock.c for Linux: LAB_CLOCK=ms is added to the time of day that the server and Rivet's library in it read.
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/time.h>
#include <time.h>
static int real(clockid_t c, struct timespec *t) {
    static int (*f)(clockid_t, struct timespec *);
    if (!f) f = (int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime");
    return f(c, t);
}
static int64_t off(void) {
    static int64_t ns = INT64_MIN;
    if (ns == INT64_MIN) ns = getenv("LAB_CLOCK") ? atoll(getenv("LAB_CLOCK")) * 1000000 : 0;
    return ns;
}
uint64_t lab_true_ns(clockid_t c) {
    struct timespec t;
    real(c, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
int clock_gettime(clockid_t c, struct timespec *t) {
    int r = real(c, t);
    if (!r && c == CLOCK_REALTIME && off()) {
        int64_t ns = t->tv_sec * 1000000000ll + t->tv_nsec + off();
        t->tv_sec = ns / 1000000000, t->tv_nsec = ns % 1000000000;
    }
    return r;
}
int gettimeofday(struct timeval *restrict t, void *restrict z) {
    struct timespec s;
    (void)z;
    int r = clock_gettime(CLOCK_REALTIME, &s);
    if (!r && t) t->tv_sec = s.tv_sec, t->tv_usec = s.tv_nsec / 1000;
    return r;
}
