// What one computer costs, step by step, with answers from this program in place of a database. The server's own wall
// (runner/wall.c) is compiled into this file, with a clock around the calls of Apple's Hypervisor framework. Nothing
// else is changed.
//   cost boot IMAGE        one virtual machine, its processor, and the program's first start, in this process
//   cost increment IMAGE N   N calls of Rivet's counter: a statement, an event, the end. Nobody else runs in between,
//   so the
//                            computer stays in the machine from its start to its end
//   cost saved IMAGE N       the same, and at the statement its memory is written down, as for a call that is saved
//   cost away IMAGE N        the same, but it leaves the machine at the statement, as when another call runs in between
//   cost order IMAGE N       N calls that write, wait and write: three stops
//   cost crash IMAGE N       N calls, every tenth of which divides by zero
//   cost spin IMAGE N        no computer at all: N million steps of plain arithmetic, for comparison
#include <Hypervisor/Hypervisor.h>
#include <stdio.h>
#include <time.h>
typedef unsigned long long u;
static u at(void) {
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
}
static u vm_ns, cpu_ns, vms, cpus, run_ns, runs, first, last;
static hv_return_t timed_vm(hv_vm_config_t c) {
    u t = at();
    hv_return_t r = hv_vm_create(c);
    vm_ns += at() - t, vms++;
    return r;
}
static hv_return_t timed_cpu(hv_vcpu_t *c, hv_vcpu_exit_t **e, hv_vcpu_config_t f) {
    u t = at();
    hv_return_t r = hv_vcpu_create(c, e, f);
    cpu_ns += at() - t, cpus++;
    return r;
}
static hv_return_t timed_run(hv_vcpu_t c) {
    u t = at();
    hv_return_t r = hv_vcpu_run(c);
    last = at(), run_ns += last - t, runs++;
    if (!first)
        first = t;
    return r;
}
#define hv_vm_create timed_vm
#define hv_vcpu_create timed_cpu
#define hv_vcpu_run timed_run
#include "../../runner/wall.c"
#include "../../runner/talk.h"
static u enter_ns, leave_ns, steps, turns;
static void timed(struct comp *c) {
    do {
        first = 0;
        u t = at();
        wall_step(c, say, said);
        enter_ns += first - t, leave_ns += at() - last, steps++, turns += c->state == W_PREEMPTED;
    } while (c->state == W_PREEMPTED);
}
static u count_, wrong;
enum { COUNT, SAVED, AWAY, ORDER, CRASH };
static u one(int kind, int i) { // returns the computing time it used
    struct comp c = {0};
    c.at_once = kind == AWAY ? 1 << AN_EVENT : 1 << AN_EVENT | 1 << A_STATEMENT; // as runner/dispatch.c says
    if (kind == COUNT || kind == SAVED || kind == AWAY) {
        say_increment(i % 7), count_ += i % 7;
        for (timed(&c); c.state == W_DOOR; timed(&c)) {
            u t = at();
            if (say_answer(&c, "count", count_, 0, 0) == A_STATEMENT && kind == SAVED)
                wall_note(&c), leave_ns += at() - t;
        }
        wrong += !counted(&c, count_);
    } else if (kind == ORDER) {
        char text[30], want[60];
        snprintf(text, sizeof text, "job-%06d", i), say_order(text);
        for (timed(&c); c.state == W_DOOR; timed(&c))
            say_answer(&c, "n", i, 0, 0);
        int k = snprintf(want, sizeof want, "order %s was number %d", text, i);
        wrong += c.state != W_DONE || !memmem(c.box, c.len, want, k);
    } else {
        say_split(0), timed(&c);
        wrong += c.state != W_CRASHED;
    }
    u used = c.cpu;
    wall_drop(&c);
    return used;
}
int main(int n, char **v) {
    if (n < 3)
        return puts("usage: cost boot|increment|saved|away|order|crash|spin IMAGE [N]"), 2;
    u t = at();
    if (!strcmp(v[1], "spin")) {
        volatile u x = 1;
        for (u i = 0; i < atoi(v[3]) * 1000000ull; i++)
            x = x * 3 + 1;
        return printf("spin_ns %llu\n", at() - t), 0;
    }
    const char *lock = getenv("FROZEN_LOCK_PAGES"); // as the setting of the server
    wall_lock_pages = lock && !strcmp(lock, "1");
    wall_boot(v[2]);
    t = at() - t;
    int kind = !strcmp(v[1], "order")   ? ORDER
               : !strcmp(v[1], "saved") ? SAVED
               : !strcmp(v[1], "away")  ? AWAY
                                        : COUNT,
        crash = !strcmp(v[1], "crash"), N = n > 3 ? atoi(v[3]) : 0;
    if (!strcmp(v[1], "boot"))
        return printf("vm %llu cpu %llu warm %llu all %llu shared %llu private %llu\n", vm_ns, cpu_ns, wall_boot_ns, t,
                      wall_code_bytes(), wall_private_bytes()),
               0;
    for (int i = 0; i < 500; i++)
        one(kind, i);
    enter_ns = leave_ns = run_ns = steps = turns = runs = 0;
    u guest = 0, good_ns = 0, bad_ns = 0, bads = 0;
    t = at();
    for (int i = 0; i < N; i++) {
        u b = crash ? at() : 0;
        if (crash && i % 10 == 9)
            one(CRASH, i), bad_ns += at() - b, bads++;
        else
            guest += one(kind, i), good_ns += crash ? at() - b : 0;
    }
    t = at() - t;
    if (crash)
        printf(
            "crashed %llu neighbours %llu wrong %llu machines %llu processors %llu crash_ns %.0f neighbour_ns %.0f\n",
            bads, N - bads, wrong, vms, cpus, (double)bad_ns / bads, (double)good_ns / (N - bads));
    else
        printf("all_ns %.0f enter_ns %.0f run_ns %.0f guest_ns %.0f leave_ns %.0f steps %.2f turns %llu wrong %llu\n",
               (double)t / N, (double)enter_ns / N, (double)run_ns / N, (double)guest / N, (double)leave_ns / N,
               (double)steps / N, turns, wrong);
    return wrong != 0;
}
