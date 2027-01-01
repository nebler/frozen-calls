// A server for Rivet Actors with one thread for all actors and all calls. Every call runs in a computer of its own.
// A call that waits, for its database or for something slow, is frozen: it holds memory, but no thread.
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "admin.h"
#include "clock.h"
#include "dispatch.h"
#include "http.h"
#include "images.h"
#include "processes.h"
#include "queue.h"
#include "../calls/calls.h"
#include "../calls/post.h"
#include "../calls/letter.h"
#include "../calls/watching.h"
#include "row.h"
#include "settings.h"
static uint64_t cq, reg;
static volatile sig_atomic_t stopping;
static void on_stop(int s) {
    if (stopping++)
        _exit(1);
}
#define OK(x)                                                                                                          \
    do {                                                                                                               \
        rk_status s_ = (x);                                                                                            \
        if (s_) {                                                                                                      \
            fprintf(stderr, "%s: status %d\n", #x, s_);                                                                \
            exit(1);                                                                                                   \
        }                                                                                                              \
    } while (0)
int main(int argc, char **argv) {
    // Rust would put a backtrace behind the words that tell a refused commit (store.c). A panic still prints its own.
    // Rust asks this variable first and remembers the answer, so it is set before Rivet's library and any thread start.
    setenv("RUST_LIB_BACKTRACE", "0", 1);
    settings_read();
    processes_run(argv);
    if (set.profile && !strcmp(set.profile, "durable"))
        fprintf(stderr,
                "one: profile durable: DURABLE=%d FROZEN_EFFECTS=%llu FROZEN_PLANS=%llu FROZEN_JOIN_END=%llu "
                "FROZEN_JOIN_WAIT=%llu FROZEN_SKIP_READS=%llu FROZEN_FRAMES=%llu FROZEN_EXAMPLES=%llu\n",
                set.durable, set.effects, set.plans, set.join_end, set.join_wait, set.skip_reads, set.frames,
                set.examples);
    letter_keys(); // before any computer starts
    if (set.watcher || set.asks) {
        const char *why = letter_ready() ? post_ready() : "FROZEN_KEY is not set";
        if (why) {
            fprintf(stderr, "one:%s%s stay off: %s\n", set.watcher ? " the watcher" : "", set.asks ? (set.watcher ? " and requests between actors" : " requests between actors") : "", why);
            set.watcher = set.asks = 0;
        }
    }
    if (set.http) {
        const char *why = http_ready();
        if (why) {
            fprintf(stderr, "one: outbound HTTP stays off: %s\n", why);
            set.http = 0;
        }
    }
    if (set.admin && !letter_ready()) {
        fprintf(stderr, "one: the list of saved calls stays off: FROZEN_KEY is not set\n");
        set.admin = 0;
    }
    wall_slice_ns = set.turn_ns;
    wall_lock_pages = set.lock_pages;
    wall_call_memory = set.call_memory;
    wall_boot(argc > 1 ? argv[1] : "build/images/waiter.elf");
    fprintf(stderr, "one: %llu KB code, %llu KB private memory per computer, image %llx\n", wall_code_bytes() / 1024,
            wall_private_bytes() / 1024, wall_image);
    if (!row_keys.n)
        fprintf(stderr, "one: no FROZEN_KEY: whoever can write to the database can change saved calls unnoticed\n");
    else if (row_unsealed)
        fprintf(stderr, "one: FROZEN_UNSEALED=1: saved calls without a seal are still accepted, so the seal protects "
                        "nothing yet\n");
    signal(SIGINT, on_stop);
    signal(SIGTERM, on_stop);
    rk_tracing_init(S("warn"), RK_TRACING_FORMAT_TEXT);
    OK(rk_runtime_new(0, 0, &rt, 0));
    OK(rk_cq_new(rt, 4096, &cq, 0));
    OK(rk_registry_new(rt, cq, &reg, 0));
    static struct comp d;
    u three = 3;
    // On a busy machine its turn can end before it is done.
    do
        wall_step(&d, (char *)&three, 8);
    while (d.state == W_PREEMPTED);
    if (d.state != W_DONE) {
        fprintf(stderr, "the image does not describe itself\n");
        return 1;
    }
    if (images_keep_own(argc > 1 ? argv[1] : "build/images/waiter.elf"))
        return 1;
    struct rd r = {d.box, 0, d.len};
    rn(&r);
    for (u n = rn(&r); n--; ntypes++) {
        struct type *t = types + ntypes;
        t->name = rt_(&r);
        t->sleep_ms = rn(&r);
        t->action_ms = rn(&r);
        t->turns = rn(&r) != 0;
        t->nmig = rn(&r);
        t->mig = calloc(t->nmig + 3 + CALLS_TABLES + ADMIN_TABLES, sizeof *t->mig);
        for (size_t i = 0; i < t->nmig; i++)
            t->mig[i] = rt_(&r);
        t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen (id INTEGER PRIMARY KEY, due INTEGER NOT NULL, "
                              "computer BLOB NOT NULL)");
        t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen_failed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, "
                              "code TEXT NOT NULL, message TEXT NOT NULL)");
        calls_tables(t);
        if (set.crashed || set.crashed_ns) // tools read it: its name and columns stay as they are
            t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen_crashed (id INTEGER PRIMARY KEY, at INTEGER NOT "
                                  "NULL, computer BLOB NOT NULL)");
        if (set.admin)
            admin_tables(t);
        for (u h = rn(&r); h--;)
            rt_(&r);
    }
    static struct buf names;
    for (int i = 0; i < ntypes; i++) {
        raw(&names, types[i].name.ptr, types[i].name.len);
        raw(&names, "\n", 1);
    }
    if (set.admin && set.images && images_note(argc > 1 ? argv[1] : "build/images/waiter.elf", &names))
        return 1;
    if (set.watcher)
        types[ntypes++] = watching_type();
    for (struct type *t = types; t < types + ntypes; t++) {
        rk_actor_config c = {.has_database = true,
                             .state_save_interval_ms = -1,
                             .create_state_timeout_ms = -1,
                             .on_create_timeout_ms = -1,
                             .create_vars_timeout_ms = -1,
                             .create_conn_state_timeout_ms = -1,
                             .on_before_connect_timeout_ms = -1,
                             .on_connect_timeout_ms = -1,
                             .on_migrate_timeout_ms = -1,
                             .on_wake_timeout_ms = -1,
                             .on_before_actor_start_timeout_ms = -1,
                             .action_timeout_ms = (int64_t)t->action_ms,
                             .on_request_timeout_ms = -1,
                             .sleep_timeout_ms = (int64_t)t->sleep_ms,
                             .sleep_grace_period_ms = -1,
                             .connection_liveness_timeout_ms = -1,
                             .connection_liveness_interval_ms = -1,
                             .max_queue_size = -1,
                             .max_schedules = -1,
                             .max_queue_message_size = -1,
                             .max_incoming_message_size = 4 * WALL_BOX, // the table of calls says itself what is too large
                             .max_outgoing_message_size = -1,
                             .tracing_sampler = -1.0};
        uint64_t f = 0;
        OK(rk_actor_factory_new(
            rt, cq, &c, RK_CALLBACK_ON_MIGRATE | RK_CALLBACK_ON_WAKE | RK_CALLBACK_ACTION | RK_CALLBACK_ON_SLEEP, &f,
            0));
        OK(rk_registry_register(rt, reg, t->name, f, 0));
        rk_actor_factory_release(rt, f, 0);
    }
    OK(rk_registry_serve(rt, reg, 0, 0, 0));
    OK(rk_registry_wait_ready(rt, reg, 0, 0));
    u told = now(), last = 0, since = 0;
    int asked = 0;
    for (;;) {
        if ((stopping || processes_alone()) && !asked) {
            asked = 1;
            since = now();
            rk_registry_shutdown(rt, reg, 0, 0);
        }
        // Normally Rivet says when all actors have left, and the server ends there (dispatch.c).
        if (asked && now() - since > set.leave_ns) {
            fprintf(stderr, "one: Rivet does not end this server; it ends itself, and what is saved stays\n");
            _exit(1);
        }
        rk_completion b[256];
        size_t n = 0;
        uint64_t id = 0;
        // To Rivet 0 means for ever, so 1 ms is the least, also when there is work to do.
        u t = wallclock(), wait = any_ready() ? 1 : 200;
        u w = next_due() <= t ? 1 : (next_due() - t) / 1000000 + 1;
        if (w < wait)
            wait = w;
        if ((w = post_wait()) < wait)
            wait = w;
        if ((w = http_wait()) < wait)
            wait = w;
        if (rk_cq_wait(rt, cq, b, 256, wait, &n, &id, 0)) {
            fprintf(stderr, "queue failed\n");
            return 1;
        }
        for (size_t i = 0; i < n; i++)
            event(b + i);
        if (n)
            rk_cq_release(rt, cq, id, 0);
        post_run();
        watching_run();
        http_run(n == 0 && !any_ready());
        // Looking costs up to 1 ms when nothing has happened, so ready calls run for about one turn before the next
        // look.
        t = now();
        for (int i = 0; i == 0 || i < 16 && any_ready() && now() - t < set.turn_ns; i++)
            run_some();
        t = now();
        if (t - told > 1000000000 && (count.done != last || count.live)) {
            fprintf(stderr,
                    "one: %llu calls inside (most at once %llu, %.0f bytes each), %llu done, %llu crashed, %.2f us per "
                    "turn, %llu saves of %.0f bytes, %llu continued after a restart\n",
                    count.live, count.peak, count.peak ? (double)count.peak_bytes / count.peak : 0, count.done,
                    count.crashed, count.slices ? count.busy_ns / 1e3 / count.slices : 0, count.saves,
                    count.saves ? (double)count.saved_bytes / count.saves : 0, count.resumed);
            told = t;
            last = count.done;
        }
    }
}
