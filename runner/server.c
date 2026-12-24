// A server for Rivet Actors with one thread for all actors and all calls. Every call runs in a computer of its own.
// A call that waits, for its database or for something slow, is frozen: it holds memory, but no thread.
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "answer.h"
#include "clock.h"
#include "queue.h"
#include "store.h"
rk_runtime *rt;
struct counters count;
static uint64_t cq, reg;
static volatile sig_atomic_t stopping;
static void on_stop(int s) {
    if (stopping++)
        _exit(1);
}
static struct type types[32];
static int ntypes;
static struct actor *tab[1 << 16];
static struct actor **find(u h) {
    struct actor **a = &tab[(h * 11400714819323198485ull) >> 48];
    while (*a && (*a)->h != h)
        a = &(*a)->next;
    return a;
}
static int durable;
// Counts the memory of a call while it is frozen.
static void frozen(struct call *k, int yes) {
    long n = yes ? (long)(k->c.n * 12 + k->c.len + sizeof *k) : 0;
    count.frozen_bytes += n - k->counted;
    k->counted = n;
    if (count.frozen_bytes > count.peak_bytes)
        count.peak_bytes = count.frozen_bytes;
}
static void actor_gone(struct actor *a) {
    if (a->ended && !a->calls) {
        struct actor **p = find(a->h);
        *p = a->next;
        rk_actor_ctx_release(rt, a->h, 0);
        free(a);
    }
}
static struct call *newcall(struct actor *a, u reply) {
    struct call *k = calloc(1, sizeof *k);
    k->a = a;
    k->reply = reply;
    k->mig = ~0ull;
    k->sister = a->all;
    k->me = &a->all;
    if (a->all)
        a->all->me = &k->sister;
    a->all = k;
    a->calls++;
    if (++count.live > count.peak)
        count.peak = count.live;
    return k;
}
// Lets go of a call. This sends nothing for it and changes nothing that is saved.
static void drop(struct call *k) {
    frozen(k, 0);
    if (k->slot)
        not_later(k);
    if (k->sent || k->queued) { // still on its way somewhere; let go when it comes back
        k->dead = 1;
        return;
    }
    if (k->tx)
        rk_sql_tx_release(rt, k->tx, 0);
    if (k->awake)
        rk_region_end(rt, k->awake, 0);
    if (k->inv)
        rk_actor_ctx_release(rt, k->inv, 0);
    if (k->cancel)
        rk_cancel_token_release(rt, k->cancel, 0);
    *k->me = k->sister;
    if (k->sister)
        k->sister->me = k->me;
    k->a->calls--;
    actor_gone(k->a);
    wall_drop(&k->c);
    free(k->pend.p);
    free(k);
    count.live--;
}
static void tell_error(struct call *k, rk_str g, rk_str c, rk_str m) {
    if (k->reply)
        rk_reply_error(rt, k->reply, g, c, m, (rk_str){0}, 0);
    k->reply = 0;
}
static void submit(struct call *k, enum place p);
// The call has its outcome, in `pend`. Whoever waits hears it once it is recorded.
static void tell_outcome(struct call *k) {
    if (k->failed) {
        struct rd r = {k->pend.p, 0, k->pend.n};
        rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
        tell_error(k, g, c, m);
    } else if (k->reply)
        rk_reply_bytes(rt, k->reply, (rk_bytes){(const uint8_t *)k->pend.p, k->pend.n}, 0);
    count.done++;
    drop(k);
}
static void conclude(struct call *k) {
    wall_drop(&k->c);
    if (k->saved)
        submit(k, AT_RECORD);
    else // nothing was ever written for it
        tell_outcome(k);
}
static void fail(struct call *k, rk_str g, rk_str c, rk_str m) {
    struct buf b = {0}; // the texts may lie in the computer's box
    txt(&b, g.ptr, g.len);
    txt(&b, c.ptr, c.len);
    txt(&b, m.ptr, m.len);
    free(k->pend.p);
    k->pend = b;
    k->failed = 1;
    conclude(k);
}
static void step(struct call *k, enum event e, const rk_completion *c);
// Sends the request of a place. One that is refused at once is an event like any other.
static void submit(struct call *k, enum place p) {
    k->at = p;
    frozen(k, 1);
    enum event e = store_send(k, p);
    if (e == EV_DONE)
        k->sent = 1;
    else
        step(k, e, 0);
}
static void wait_until(struct call *k, u when, int again) {
    k->wake = when;
    k->again = again;
    frozen(k, 1);
    later(k);
}
enum { MAX_WAIT_MS = 3600000 };
enum served { ANSWERED, WAITING }; // WAITING: something else goes on with this call, or it is over
static enum served serve(struct call *k) {
    struct rd r = {k->c.box, 0, k->c.len};
    u op = rn(&r), ctx = k->inv ? k->inv : k->a->h;
    rk_error *e = 0;
    ans.n = 0;
    num(&ans, 0);
    switch (op) {
    case 26:
        if (k->id)
            submit(k, AT_BEGIN);
        else if (send_statement(k)) // answered here: an actor that repeats it must not make this stack grow
            return ANSWERED;
        else {
            k->at = AT_DIRECT;
            k->sent = 1;
            frozen(k, 1);
        }
        return WAITING;
    case 25: {
        rk_str n = rt_(&r), d = rt_(&r);
        rk_status s = rk_actor_ctx_broadcast(rt, ctx, n, (rk_bytes){(const uint8_t *)d.ptr, d.len}, &e);
        if (s)
            deny_with(e);
        return ANSWERED;
    }
    case 27: {
        u ns = rn(&r);
        if (ns > MAX_WAIT_MS * 1000000ull) { // an actor cannot see that a wait failed, so the call may not go on
            fail(k, S("wall"), S("wait_too_long"), S("a call can wait for at most one hour at a time"));
            return WAITING;
        }
        k->due = wallclock() + ns;
        if (k->id && ns > 100000000)
            submit(k, AT_SAVE_WAIT);
        else
            wait_until(k, k->due, 0);
        return WAITING;
    }
    case 22:
        num(&ans, wallclock());
        return ANSWERED;
    case 23:
        num(&ans, now());
        return ANSWERED;
    case 21:
        num(&ans, 0);
        return ANSWERED;
    default:
        deny(S("wall"), S("no_such_door"), S("this server does not offer that yet"));
        return ANSWERED;
    }
}
static void go(struct call *k, const char *in, size_t n) {
    k->at = AT_COMPUTE;
    frozen(k, 0);
    for (;;) {
        u t = now();
        wall_step(&k->c, in, n);
        count.busy_ns += now() - t;
        count.slices++;
        if ((k->c.state == W_PREEMPTED || k->c.state == W_DOOR) && k->c.cpu > CPU_LIMIT) {
            count.crashed++;
            fail(k, S("user"), S("actor_crashed"), S("the actor computed for more than a second"));
            return;
        }
        if (k->c.state == W_PREEMPTED) {
            frozen(k, 1);
            ready(k);
            return;
        }
        if (k->c.state == W_DOOR) {
            if (serve(k) == WAITING)
                return;
            in = ans.p;
            n = ans.n;
            continue;
        }
        if (k->c.state == W_CRASHED) {
            count.crashed++;
            if (k->c.why == WHY_NO_MEMORY)
                fail(k, S("wall"), S("out_of_memory"), S("the actor needed more memory than its computer has"));
            else
                fail(k, S("user"), S("actor_crashed"), S("the actor crashed in its own computer"));
            return;
        }
        if (k->c.state == W_TOO_LARGE) {
            fail(k, S("wall"), S("too_large"), S("an answer can have at most 65472 bytes"));
            return;
        }
        struct rd r = {k->c.box, 0, k->c.len};
        if (rn(&r)) {
            rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
            fail(k, g, c, m);
            return;
        }
        rk_str o = rt_(&r);
        k->pend.n = 0;
        raw(&k->pend, o.ptr, o.len);
        conclude(k);
        return;
    }
}
static void migrate(struct call *k) {
    if (k->mig < k->a->t->nmig) {
        rk_error *e = 0;
        if (rk_sql_execute(rt, k->a->h, k->a->t->mig[k->mig], 0, 0, (u)k, &e)) {
            deny_with(e);
            fail(k, S("sql"), S("migration"), S("a migration failed"));
        } else
            k->sent = 1;
    } else {
        rk_reply_unit(rt, k->reply, 0);
        drop(k);
    }
}
static void answer(struct call *k) {
    struct buf b = k->pend; // `pend` is used again before the computer has read all of this
    k->pend = (struct buf){0};
    go(k, b.p, b.n);
    free(b.p);
}
static void go_on(struct call *k) {
    if (k->pend.n)
        answer(k);
    else
        wait_until(k, k->due, 0);
}
// The computers that were frozen when this actor last ran, continued where they were.
static void continue_all(struct actor *a, const rk_sql_result *q) {
    for (size_t i = 0; i < q->row_count; i++) {
        struct call *k = newcall(a, 0);
        if (from_row(k, q->cells + i * 3)) {
            drop(k);
            continue;
        }
        rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
        count.resumed++;
        go_on(k);
    }
}
// One thing happened to a call that waited for the storage. next_step decides; this carries it out.
static void step(struct call *k, enum event e, const rk_completion *c) {
    struct next x = next_step(k->at, e, k->failures, k->saved);
    struct actor *a = k->a;
    if (e == EV_DONE && (k->at == AT_COMMIT || k->at == AT_SAVE_WAIT))
        k->saved = 1;
    int over = e == EV_DONE && (k->at == AT_COMMIT || k->at == AT_UNDO);
    if (k->tx && (x.act != DO_SEND || x.place < AT_BEGIN || x.place > AT_COMMIT)) { // the transaction is left
        if (!over)
            rk_sql_tx_rollback(rt, k->tx, 0, 0);
        rk_sql_tx_release(rt, k->tx, 0);
        k->tx = 0;
    }
    k->failures = x.failures;
    switch (x.act) {
    case DO_SEND:
        k->at = x.place;
        if (x.pause_ms)
            wait_until(k, wallclock() + x.pause_ms * 1000000ull, 1);
        else
            submit(k, x.place);
        return;
    case DO_ANSWER:
        answer(k);
        return;
    case DO_SLEEP:
        wait_until(k, k->due, 0);
        return;
    case DO_CONTINUE:
        go_on(k);
        return;
    case DO_START:
        rk_reply_unit(rt, k->reply, 0);
        continue_all(a, ((const rk_op_result *)c->payload)->sql);
        drop(k);
        return;
    case DO_END:
        tell_outcome(k);
        return;
    case TELL_NOTHING_SAVED:
        tell_error(k, S("wall"), S("not_saved"), S("the call could not be saved: nothing of it was written"));
        drop(k);
        return;
    case TELL_LOST:
        fprintf(stderr, "one: a running call lost what was saved about it (number %llu)\n", k->id);
        tell_error(k, S("wall"), S("lost"), S("what was saved about this call is gone or damaged"));
        drop(k);
        return;
    case GIVE_UP:
        fprintf(stderr, "one: the storage does not answer; the actor stops and its saved calls stay\n");
        tell_error(k, S("wall"), S("unknown"), S("the storage does not answer: this call may still finish"));
        // A start that failed ends the actor by itself.
        if (k->at != AT_LOAD && !a->stopping) {
            a->stopping = 1;
            rk_actor_ctx_stop_with_error(rt, a->h, S("the storage does not answer"), 0);
        }
        drop(k);
        return;
    }
}
static void completed(struct call *k, const rk_completion *c) {
    const rk_op_result *o = c->payload;
    k->sent = 0;
    if (k->dead) {
        if (k->at == AT_BEGIN && !c->status)
            rk_sql_tx_release(rt, o->handle, 0);
        drop(k);
        return;
    }
    if (k->mig != ~0ull) {
        if (c->status) {
            fail(k, S("sql"), S("migration"), S("a migration failed"));
            return;
        }
        k->mig++;
        migrate(k);
        return;
    }
    enum event e = store_event(c, k->at);
    if (k->at == AT_BEGIN && !c->status)
        k->tx = o->handle;
    if (k->at == AT_STATEMENT || k->at == AT_DIRECT || k->at == AT_SAVE && e == EV_WRONG) {
        if (read_answer(c) && e == EV_DONE)
            e = EV_WRONG; // it does not fit
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    }
    if (k->at == AT_READ_BACK && !c->status)
        e = !o->sql->row_count ? EV_NO_ROW : from_row(k, o->sql->cells) ? EV_BAD_ROW : EV_DONE;
    step(k, e, c);
}
static void event(const rk_completion *c) {
    struct actor *a = c->actor ? *find(c->actor) : 0;
    if (c->kind == RK_EV_OP_COMPLETE) {
        struct call *k = (void *)c->user_data;
        if (!k)
            return;
        completed(k, c);
        return;
    }
    if (c->kind == RK_EV_ACTOR_STARTING) {
        const rk_ev_actor_starting *s = c->payload;
        a = calloc(1, sizeof *a);
        a->h = c->actor;
        for (int i = 0; i < ntypes; i++)
            if (types[i].name.len == s->name.len && !memcmp(types[i].name.ptr, s->name.ptr, s->name.len))
                a->t = types + i;
        *find(a->h) = a;
        if (c->reply)
            rk_reply_unit(rt, c->reply, 0);
        return;
    }
    if (c->kind == RK_EV_ON_MIGRATE && a) {
        struct call *k = newcall(a, c->reply);
        k->mig = 0;
        migrate(k);
        return;
    }
    if (c->kind == RK_EV_ACTION && a) {
        const rk_ev_action *v = c->payload;
        if (v->conn)
            rk_conn_release(rt, v->conn, 0);
        struct call *k = newcall(a, c->reply);
        k->inv = c->invocation;
        k->cancel = c->cancel;
        if (durable)
            arc4random_buf(&k->id, 8), k->id = (k->id >> 1) | 1;
        struct buf in = {0};
        num(&in, 4);
        txt(&in, a->t->name.ptr, a->t->name.len);
        txt(&in, v->name.ptr, v->name.len);
        txt(&in, v->args.ptr, v->args.len);
        num(&in, v->has_scheduled_fire);
        if (in.n > WALL_BOX)
            fail(k, S("wall"), S("too_large"), S("a call's input can have at most 65472 bytes with its names"));
        else
            go(k, in.p, in.n);
        free(in.p);
        return;
    }
    if (c->kind == RK_EV_ON_WAKE && a) {
        if (durable) // ready when its saved calls are known
            submit(newcall(a, c->reply), AT_LOAD);
        else
            rk_reply_unit(rt, c->reply, 0);
        return;
    }
    if (c->kind == RK_EV_ACTOR_ENDED && a) { // its calls stop here; what is saved may go on elsewhere
        a->ended = 1;
        a->calls++; // keeps `a` until the last one is let go
        for (struct call *k = a->all, *n; k; k = n) {
            n = k->sister;
            drop(k);
        }
        a->calls--;
        actor_gone(a);
        return;
    }
    if (c->kind == RK_EV_REGISTRY) {
        rk_registry_event e = c->payload ? ((const rk_ev_registry *)c->payload)->event : RK_REGISTRY_SERVE_ENDED;
        if (e == RK_REGISTRY_READY)
            fprintf(stderr, "one: serving %d actor types with one thread\n", ntypes);
        if (e == RK_REGISTRY_SERVE_ENDED || e == RK_REGISTRY_SHUTDOWN_DONE)
            _exit(0);
        return;
    }
    if (c->reply)
        rk_reply_unit(rt, c->reply, 0);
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
    durable = getenv("DURABLE") != 0;
    wall_boot(argc > 1 ? argv[1] : "build/images/waiter.elf");
    fprintf(stderr, "one: %llu KB code, %llu KB private memory per computer, image %llx\n", wall_code_bytes() / 1024,
            wall_private_bytes() / 1024, wall_image);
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
    struct rd r = {d.box, 0, d.len};
    rn(&r);
    for (u n = rn(&r); n--; ntypes++) {
        struct type *t = types + ntypes;
        t->name = rt_(&r);
        t->sleep_ms = rn(&r);
        t->action_ms = rn(&r);
        rn(&r);
        t->nmig = rn(&r);
        t->mig = calloc(t->nmig + 2, sizeof *t->mig);
        for (size_t i = 0; i < t->nmig; i++)
            t->mig[i] = rt_(&r);
        t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen (id INTEGER PRIMARY KEY, due INTEGER NOT NULL, "
                              "computer BLOB NOT NULL)");
        t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen_failed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, "
                              "code TEXT NOT NULL, message TEXT NOT NULL)");
        for (u h = rn(&r); h--;)
            rt_(&r);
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
                             .max_incoming_message_size = -1,
                             .max_outgoing_message_size = -1,
                             .tracing_sampler = -1.0};
        uint64_t f = 0;
        OK(rk_actor_factory_new(rt, cq, &c, 1ull << 0 | 1ull << 4 | 1ull << 7, &f, 0));
        OK(rk_registry_register(rt, reg, t->name, f, 0));
        rk_actor_factory_release(rt, f, 0);
    }
    OK(rk_registry_serve(rt, reg, 0, 0, 0));
    OK(rk_registry_wait_ready(rt, reg, 0, 0));
    u told = now(), last = 0;
    int asked = 0;
    for (;;) {
        if (stopping && !asked) {
            asked = 1;
            rk_registry_shutdown(rt, reg, 0, 0);
        }
        rk_completion b[256];
        size_t n = 0;
        uint64_t id = 0;
        u t = wallclock(), wait = any_ready() ? 0 : 200;
        u w = next_due() <= t ? 0 : (next_due() - t) / 1000000 + 1;
        if (w < wait)
            wait = w;
        if (rk_cq_wait(rt, cq, b, 256, wait, &n, &id, 0)) {
            fprintf(stderr, "queue failed\n");
            return 1;
        }
        for (size_t i = 0; i < n; i++)
            event(b + i);
        if (n)
            rk_cq_release(rt, cq, id, 0);
        t = wallclock();
        struct call *k;
        for (int i = 0; i < 64 && (k = due(t)); i++) {
            if (k->again) {
                submit(k, k->at);
                continue;
            }
            ans.n = 0;
            num(&ans, 0);
            go(k, ans.p, ans.n);
        }
        if ((k = next_ready())) {
            if (k->dead)
                drop(k);
            else
                go(k, 0, 0);
        }
        t = now();
        if (t - told > 1000000000 && (count.done != last || count.live)) {
            fprintf(stderr,
                    "one: %llu calls inside (most at once %llu, %.0f bytes each), %llu done, %llu crashed, %.2f us per "
                    "turn, %llu saves of %.0f bytes, %llu continued after a restart\n",
                    count.live, count.peak, count.peak ? (double)count.peak_bytes / count.peak : 0, count.done, count.crashed,
                    count.slices ? count.busy_ns / 1e3 / count.slices : 0, count.saves, count.saves ? (double)count.saved_bytes / count.saves : 0, count.resumed);
            told = t;
            last = count.done;
        }
    }
}
