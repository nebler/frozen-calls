// speed GUEST [N]: what entering and leaving this system's wall costs, for three calls of the conformance guest, N each (10,000):
//   nothing   starts, gives its input back, ends                                 1 entry
//   asks      asks one question, gets the answer, ends                           2 entries
//   saves     the same; while it asks it is written as a row, dropped and read back
// Prints microseconds: the whole call in the middle and at the 99th percentile, and of the mean: inside machine.run (enter, compute,
// leave), the guest's own computing time in there as the wall reports it, and the rest (core.c: memory back to fresh, copies, the row).
// Linked with a machine that times the real one. PIN=1, Linux: host and guest on one processor.
// BUSY=K besides: with K other processes that compute all the time on that processor, as when an engine and a driver share it.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#define machine speed_unused
#include "../../../runner/walls/machine.h"
#undef machine
#include "../../../runner/walls/api.h"
#include "cases.h"
#ifdef __linux__
#include <sched.h>
#include <signal.h>
#include <sys/prctl.h>
#include <unistd.h>
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
typedef uint64_t u;
extern const struct machine_ops real_machine, machine;
static u inside, computed, entries;
static u ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000ull + t.tv_nsec;
}
static int s_run(void *m, struct regs *r, int starting, u turn, const int *stop, u *cpu) {
    u t = ns();
    int e = real_machine.run(m, r, starting, turn, stop, cpu);
    inside += ns() - t, computed += *cpu, entries++;
    return e;
}
static void *s_open(const struct image *im, char **mem, char err[256]) { return real_machine.open(im, mem, err); }
static void s_kick(void *m) { real_machine.kick(m); }
static void s_close(void *m) { real_machine.close(m); }
const struct machine_ops machine = {"speed", s_open, s_run, s_kick, s_close};
static int order(const void *a, const void *b) { u x = *(const u *)a, y = *(const u *)b; return x < y ? -1 : x > y; }
#define NEED(x) do { if (!(x)) { printf("speed: line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
static void one(struct wall *w, int kind) {
    u in[2] = {kind ? G_ASK : G_ECHO, 1}, v;
    struct wall_call *c = 0;
    size_t n;
    enum wall_result r = wall_run(w, &c, in, 16, 0);
    if (kind) {
        NEED(r == WALL_ASKS);
        if (kind == 2) {
            uint8_t *row;
            NEED(!wall_export(w, c, 1, &row, &n));
            wall_drop(&c);
            NEED(!wall_import(w, row, n, &c, 0));
            free(row);
        }
        memcpy(&v, wall_text(c, &n), 8);
        v += 7;
        r = wall_run(w, &c, &v, 8, 0);
    }
    NEED(r == WALL_DONE);
    const void *p = wall_text(c, &n);
    if (kind) NEED(n == 8 && (memcpy(&v, p, 8), v == 1 * 31 + 0 + 7 + 0)); // what G_ASK must return, see asked() in suite.c
    else NEED(n == 16 && !memcmp(p, in, 16));
    wall_drop(&c);
}
int main(int argc, char **argv) {
    static const char *name[] = {"nothing", "asks", "saves"};
    size_t n = argc > 2 ? strtoul(argv[2], 0, 10) : 10000;
    char err[256] = "";
    u *t = malloc(n * sizeof *t);
    NEED(argc > 1 && n && t);
#ifdef __linux__
    if (getenv("PIN")) {
        cpu_set_t s;
        CPU_ZERO(&s);
        CPU_SET(sched_getcpu(), &s);
        NEED(!sched_setaffinity(0, sizeof s, &s)); // the guest's process inherits it
        int k = getenv("BUSY") ? atoi(getenv("BUSY")) : 0;
        NEED(k >= 0 && k <= 8);
        for (pid_t me = getpid(); k--;) {
            pid_t p = fork();
            NEED(p >= 0);
            if (!p) { // it ends with this process, or after ten minutes
                if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != me) _exit(0);
                alarm(600);
                for (volatile u x = 0;; x++) {}
            }
        }
    }
#endif
    struct wall *w = wall_open(argv[1], (struct wall_limits){0, 0}, err);
    if (!w) return printf("speed: %s\n", err), 1;
    struct wall_info i;
    wall_info(w, &i);
    printf("wall %s%s, %s busy beside it, guest memory %llu KiB, %zu calls each; microseconds\n%-8s %8s %8s %8s | %8s %8s %8s | %8s %8s\n", real_machine.kind, getenv("PIN") ? ", pinned" : "", getenv("PIN") && getenv("BUSY") ? getenv("BUSY") : "0",
           (unsigned long long)(i.data_bytes >> 10), n, "call", "median", "p99", "mean", "inside", "computed", "rest", "entries", "an entry");
    for (int kind = 0; kind < 3; kind++) {
        for (int k = 0; k < 200; k++) one(w, kind); // warm
        inside = computed = entries = 0;
        u all = 0;
        for (size_t k = 0; k < n; k++) {
            u a = ns();
            one(w, kind);
            all += t[k] = ns() - a;
        }
        NEED(entries == n * (kind ? 2 : 1));
        qsort(t, n, sizeof *t, order);
        double d = n * 1000.0;
        printf("%-8s %8.2f %8.2f %8.2f | %8.2f %8.2f %8.2f | %8.0f %8.2f\n", name[kind], t[n / 2] / 1e3, t[n * 99 / 100] / 1e3, all / d, inside / d, computed / d,
               (all - inside) / d, (double)entries / n, inside / 1e3 / entries);
    }
    wall_close(w);
    printf("speed: done\n");
    return 0;
}
