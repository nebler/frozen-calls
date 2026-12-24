// A server for Rivet Actors with one thread for all actors and all calls. Every call runs in a computer of its own.
// A call that waits, for its database or for something slow, is frozen: it holds memory, but no thread.
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "rivetkit.h"
#include "row.h"
#ifdef server_time // the kill test brings its own clock
u server_time(int which);
#else
#define server_time clock_gettime_nsec_np
#endif
static u now(void) {
    return server_time(CLOCK_UPTIME_RAW);
}
static rk_runtime *rt;
static uint64_t cq, reg;
static volatile sig_atomic_t stopping;
static void on_stop(int s) {
    if (stopping++)
        _exit(1);
}
struct buf {
    char *p;
    size_t n, cap;
};
static void room(struct buf *b, size_t n) {
    if (b->n + n > b->cap) {
        b->cap = (b->n + n) * 2;
        b->p = realloc(b->p, b->cap);
    }
}
static void raw(struct buf *b, const void *d, size_t n) {
    room(b, n);
    if (n)
        memcpy(b->p + b->n, d, n);
    b->n += n;
}
static void num(struct buf *b, u v) {
    raw(b, &v, 8);
}
static void txt(struct buf *b, const void *d, size_t n) {
    num(b, n);
    raw(b, d, n);
}
struct rd {
    const char *p;
    size_t at, n;
};
static u rn(struct rd *r) {
    u v = 0;
    if (r->n - r->at < 8) {
        r->at = r->n;
        return 0;
    }
    memcpy(&v, r->p + r->at, 8);
    r->at += 8;
    return v;
}
static rk_str rt_(struct rd *r) {
    u k = rn(r);
    if (k > r->n - r->at)
        k = 0;
    rk_str s = {r->p + r->at, k};
    r->at += k;
    return s;
}
struct type {
    rk_str name;
    u sleep_ms, action_ms;
    size_t nmig;
    rk_str *mig;
};
static struct type types[32];
static int ntypes;
struct actor {
    u h;
    struct type *t;
    int calls, ended;
    struct actor *next;
};
static struct actor *tab[1 << 16];
static struct actor **find(u h) {
    struct actor **a = &tab[(h * 11400714819323198485ull) >> 48];
    while (*a && (*a)->h != h)
        a = &(*a)->next;
    return a;
}
// One event being worked on: an action in its computer, or the migrations of an actor that starts.
enum { NORMAL, SAVE_WAIT, TX_BEGIN, TX_RUN, TX_SAVE, TX_COMMIT, TX_UNDO, LOAD, IGNORE };
static int durable;
static u resumed, refused, saves, saved_bytes;
struct call {
    struct comp c;
    struct actor *a;
    u reply, inv, cancel, due, id, tx, awake;
    int stage;
    size_t mig;
    struct call *next;
    struct buf first, pend;
};
static struct call *head, *tail;
static void ready(struct call *k) {
    k->next = 0;
    if (tail)
        tail->next = k;
    else
        head = k;
    tail = k;
}
static struct call **heap;
static size_t nheap, capheap;
static void hpush(struct call *k) {
    if (nheap == capheap)
        heap = realloc(heap, (capheap = capheap * 2 + 64) * sizeof *heap);
    size_t i = nheap++;
    while (i && heap[(i - 1) / 2]->due > k->due) {
        heap[i] = heap[(i - 1) / 2];
        i = (i - 1) / 2;
    }
    heap[i] = k;
}
static struct call *hpop(void) {
    struct call *r = heap[0], *k = heap[--nheap];
    size_t i = 0;
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= nheap)
            break;
        if (c + 1 < nheap && heap[c + 1]->due < heap[c]->due)
            c++;
        if (heap[c]->due >= k->due)
            break;
        heap[i] = heap[c];
        i = c;
    }
    heap[i] = k;
    return r;
}
static u live, peak, done, crashed, frozen_bytes, peak_bytes, slices, busy_ns;
static void size_(struct call *k, int s) {
    frozen_bytes += s * (long)(k->c.n * 12 + k->c.len + sizeof *k);
    if (frozen_bytes > peak_bytes)
        peak_bytes = frozen_bytes;
}
static rk_str S(const char *s) {
    return (rk_str){s, strlen(s)};
}
static u wallclock(void) {
    return server_time(CLOCK_REALTIME);
}
// The frozen computer as one row in its actor's own database.
static struct buf blob;
static rk_status save(struct call *k, u tx, int answered) {
    struct row r = {k->c.cpu, answered, (const char *)k->c.c, k->c.n, k->pend.p, answered ? k->pend.n : 0};
    blob.n = 0;
    room(&blob, row_size(&r));
    row_write(&r, blob.p);
    blob.n = row_size(&r);
    rk_sql_value v[3] = {{.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id},
                         {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->due},
                         {.kind = RK_SQL_BLOB, .bytes = {(const uint8_t *)blob.p, blob.n}}};
    rk_str q = S("INSERT INTO _frozen (id, due, computer) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET due = "
                 "excluded.due, computer = excluded.computer");
    saves++;
    saved_bytes += blob.n;
    return tx ? rk_sql_tx_execute(rt, tx, q, v, 3, (u)k, 0) : rk_sql_execute(rt, k->a->h, q, v, 3, (u)k, 0);
}
static void forget(struct call *k) {
    rk_sql_value v = {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id};
    rk_sql_execute(rt, k->a->h, S("DELETE FROM _frozen WHERE id = ?"), &v, 1, 0, 0);
}
static void actor_gone(struct actor *a) {
    if (a->ended && !a->calls) {
        struct actor **p = find(a->h);
        *p = a->next;
        rk_actor_ctx_release(rt, a->h, 0);
        free(a);
    }
}
static void finish(struct call *k) {
    if (k->id)
        forget(k);
    if (k->awake)
        rk_region_end(rt, k->awake, 0);
    if (k->inv)
        rk_actor_ctx_release(rt, k->inv, 0);
    if (k->cancel)
        rk_cancel_token_release(rt, k->cancel, 0);
    k->a->calls--;
    actor_gone(k->a);
    wall_drop(&k->c);
    free(k->first.p);
    free(k->pend.p);
    free(k);
    live--;
    done++;
}
static void fail(struct call *k, rk_str g, rk_str c, rk_str m) {
    rk_reply_error(rt, k->reply, g, c, m, (rk_str){0}, 0);
    finish(k);
}
static struct buf ans;
static void deny(rk_str g, rk_str c, rk_str m) {
    ans.n = 0;
    num(&ans, 1);
    txt(&ans, g.ptr, g.len);
    txt(&ans, c.ptr, c.len);
    txt(&ans, m.ptr, m.len);
}
static int deny_with(rk_error *e) {
    if (e) {
        deny(rk_error_group(e), rk_error_code(e), rk_error_message(e));
        rk_error_free(e);
    } else
        deny(S("rivet"), S("failed"), S("the request failed"));
    return 1;
}
// Answers a request of the computer now (1), or starts it and leaves the computer frozen (0).
static int serve(struct call *k) {
    struct rd r = {k->c.box, 0, k->c.len};
    u op = rn(&r), ctx = k->inv ? k->inv : k->a->h;
    rk_error *e = 0;
    ans.n = 0;
    num(&ans, 0);
    switch (op) {
    case 26: {
        rk_str q = rt_(&r);
        u n = rn(&r);
        if (n > 999) {
            deny(S("wall"), S("bad_query"), S("too many values"));
            return 1;
        }
        rk_sql_value *v = calloc(n + 1, sizeof *v);
        for (u i = 0; i < n; i++) {
            v[i].kind = (rk_sql_value_kind)rn(&r);
            if (v[i].kind == RK_SQL_INTEGER)
                v[i].integer = rn(&r);
            else if (v[i].kind == RK_SQL_FLOAT) {
                u b = rn(&r);
                memcpy(&v[i].real, &b, 8);
            } else if (v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB) {
                rk_str s = rt_(&r);
                v[i].bytes = (rk_bytes){(const uint8_t *)s.ptr, s.len};
            } else
                v[i].kind = RK_SQL_NULL;
        }
        rk_status s =
            k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, n, (u)k, &e) : rk_sql_execute(rt, ctx, q, v, n, (u)k, &e);
        free(v);
        return s ? deny_with(e) : 0;
    }
    case 25: {
        rk_str n = rt_(&r), d = rt_(&r);
        rk_status s = rk_actor_ctx_broadcast(rt, ctx, n, (rk_bytes){(const uint8_t *)d.ptr, d.len}, &e);
        return s ? deny_with(e) : 1;
    }
    case 27: {
        u ns = rn(&r);
        if (ns > 3600000000000ull)
            ns = 3600000000000ull;
        k->due = wallclock() + ns;
        if (k->id && ns > 100000000) {
            k->stage = SAVE_WAIT;
            if (!save(k, 0, 0))
                return 0;
            k->stage = NORMAL;
        }
        hpush(k);
        return 0;
    }
    case 22:
        num(&ans, server_time(CLOCK_REALTIME));
        return 1;
    case 23:
        num(&ans, now());
        return 1;
    case 21:
        num(&ans, 0);
        return 1;
    default:
        deny(S("wall"), S("no_such_door"), S("this server does not offer that yet"));
        return 1;
    }
}
enum { CPU_LIMIT = 1000000000 }; // ns of computing per call
static void go(struct call *k, const char *in, size_t n) {
    for (;;) {
        u t = now();
        wall_step(&k->c, in, n);
        busy_ns += now() - t;
        slices++;
        if ((k->c.state == W_PREEMPTED || k->c.state == W_DOOR) && k->c.cpu > CPU_LIMIT) {
            crashed++;
            fail(k, S("user"), S("actor_crashed"), S("the actor computed for more than a second"));
            return;
        }
        if (k->c.state == W_PREEMPTED) {
            size_(k, 1);
            ready(k);
            return;
        }
        if (k->c.state == W_DOOR) {
            if (k->id && *(u *)k->c.box == 26 && k->c.len >= 8) {
                k->stage = TX_BEGIN;
                if (!rk_sql_begin_transaction(rt, k->inv ? k->inv : k->a->h, 0, S("step"), (u)k, 0)) {
                    size_(k, 1);
                    return;
                }
                k->stage = NORMAL;
            }
            if (!serve(k)) {
                size_(k, 1);
                return;
            }
            in = ans.p;
            n = ans.n;
            continue;
        }
        if (k->c.state == W_CRASHED) {
            crashed++;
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
        rk_reply_bytes(rt, k->reply, (rk_bytes){(const uint8_t *)o.ptr, o.len}, 0);
        finish(k);
        return;
    }
}
static void migrate(struct call *k) {
    if (k->mig < k->a->t->nmig) {
        rk_error *e = 0;
        if (rk_sql_execute(rt, k->a->h, k->a->t->mig[k->mig], 0, 0, (u)k, &e)) {
            deny_with(e);
            fail(k, S("sql"), S("migration"), S("a migration failed"));
        }
    } else {
        rk_reply_unit(rt, k->reply, 0);
        finish(k);
        done--;
    }
}
static struct call *newcall(const rk_completion *c, struct actor *a) {
    struct call *k = calloc(1, sizeof *k);
    k->a = a;
    a->calls++;
    k->reply = c->reply;
    k->inv = c->invocation;
    k->cancel = c->cancel;
    if (++live > peak)
        peak = live;
    return k;
}
static void pack_answer(const rk_completion *c) {
    ans.n = 0;
    if (c->status) {
        if (c->error)
            deny(rk_error_group(c->error), rk_error_code(c->error), rk_error_message(c->error));
        else
            deny_with(0);
    } else {
        const rk_op_result *o = c->payload;
        num(&ans, 0);
        if (o->kind != RK_OP_SQL_RESULT)
            return;
        const rk_sql_result *q = o->sql;
        num(&ans, q->column_count);
        for (size_t i = 0; i < q->column_count; i++)
            txt(&ans, q->columns[i].ptr, q->columns[i].len);
        num(&ans, q->row_count);
        for (size_t i = 0; i < q->row_count * q->column_count; i++) {
            const rk_sql_value *v = q->cells + i;
            num(&ans, v->kind);
            if (v->kind == RK_SQL_INTEGER)
                num(&ans, v->integer);
            else if (v->kind == RK_SQL_FLOAT)
                raw(&ans, &v->real, 8);
            else if (v->kind != RK_SQL_NULL)
                txt(&ans, v->bytes.ptr, v->bytes.len);
        }
    }
}
// Puts the answer for the computer into `ans`. Returns 1 if it is an error, also when the answer does not fit.
static int read_answer(const rk_completion *c) {
    pack_answer(c);
    if (ans.n > WALL_BOX)
        deny(S("wall"), S("too_large"), S("the database's answer has more than 65472 bytes"));
    return *(u *)ans.p != 0;
}
// The step failed: nothing of it stays, and the actor gets the error that is in `ans`.
static void undo(struct call *k) {
    if (k->tx) {
        rk_sql_tx_rollback(rt, k->tx, 0, 0);
        rk_sql_tx_release(rt, k->tx, 0);
        k->tx = 0;
    }
    k->stage = NORMAL;
    size_(k, -1);
    if (!ans.n || !*(u *)ans.p)
        deny(S("sql"), S("step_failed"), S("the step could not be saved"));
    struct buf b = {0};
    raw(&b, ans.p, ans.n);
    go(k, b.p, b.n);
    free(b.p);
}
// The computers that were frozen when this actor last ran, continued where they were.
static void load(struct call *l, const rk_sql_result *q) {
    struct actor *a = l->a;
    for (size_t i = 0; q && i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * 3;
        struct row r;
        const char *why = v[0].integer <= 0 || v[1].kind != RK_SQL_INTEGER || v[1].integer < 0 ? "number"
                          : v[2].kind != RK_SQL_BLOB ? "not_bytes"
                                                     : row_read(v[2].bytes.ptr, v[2].bytes.len, CPU_LIMIT, &r);
        if (why) { // it stays where it is
            refused++;
            fprintf(stderr, "one: refused a saved call: %s (number %lld)\n", why, (long long)v[0].integer);
            continue;
        }
        struct call *k = calloc(1, sizeof *k);
        k->a = a;
        a->calls++;
        live++;
        k->mig = ~0ull;
        k->id = v[0].integer;
        k->due = v[1].integer;
        k->c.cpu = r.cpu;
        k->c.n = k->c.cap = r.n;
        k->c.c = malloc(r.n * sizeof(struct chg) + 1);
        memcpy(k->c.c, r.change, r.n * sizeof(struct chg));
        k->c.state = W_DOOR;
        rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
        resumed++;
        if (r.answered) {
            struct buf b = {0};
            raw(&b, r.answer, r.len);
            go(k, b.p, b.n);
            free(b.p);
        } else {
            size_(k, 1);
            hpush(k);
        }
    }
    l->id = 0;
    finish(l);
    done--;
}
static void event(const rk_completion *c) {
    struct actor *a = c->actor ? *find(c->actor) : 0;
    if (c->kind == RK_EV_OP_COMPLETE) {
        struct call *k = (void *)c->user_data;
        if (!k)
            return;
        const rk_op_result *o = c->payload;
        if (k->mig != ~0ull) {
            if (c->status) {
                fail(k, S("sql"), S("migration"), S("a migration failed"));
                return;
            }
            k->mig++;
            migrate(k);
            return;
        }
        if (k->stage == LOAD) {
            load(k, c->status ? 0 : o->sql);
            return;
        }
        if (k->stage == SAVE_WAIT) {
            k->stage = NORMAL;
            hpush(k);
            return;
        }
        if (k->stage == TX_BEGIN) {
            if (!c->status) {
                k->tx = o->handle;
                k->stage = TX_RUN;
                if (!serve(k))
                    return;
            } else {
                read_answer(c);
            }
            undo(k);
            return;
        }
        if (k->stage == TX_RUN) {
            int bad = read_answer(c);
            k->pend.n = 0;
            raw(&k->pend, ans.p, ans.n);
            if (bad || save(k, k->tx, 1)) {
                undo(k);
                return;
            }
            k->stage = TX_SAVE;
            return;
        }
        if (k->stage == TX_SAVE) {
            ans.n = 0;
            if (c->status || rk_sql_tx_commit(rt, k->tx, (u)k, 0)) {
                undo(k);
                return;
            }
            k->stage = TX_COMMIT;
            return;
        }
        if (k->stage == TX_COMMIT) {
            rk_sql_tx_release(rt, k->tx, 0);
            k->tx = 0;
            k->stage = NORMAL;
            size_(k, -1);
            ans.n = 0;
            if (c->status)
                read_answer(c);
            else
                raw(&ans, k->pend.p, k->pend.n);
            go(k, ans.p, ans.n);
            return;
        }
        size_(k, -1);
        read_answer(c);
        go(k, ans.p, ans.n);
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
        struct call *k = newcall(c, a);
        migrate(k);
        return;
    }
    if (c->kind == RK_EV_ACTION && a) {
        const rk_ev_action *v = c->payload;
        if (v->conn)
            rk_conn_release(rt, v->conn, 0);
        struct call *k = newcall(c, a);
        k->mig = ~0ull;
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
        rk_reply_unit(rt, c->reply, 0);
        if (durable) {
            struct call *k = calloc(1, sizeof *k);
            k->a = a;
            a->calls++;
            live++;
            k->mig = ~0ull;
            k->stage = LOAD;
            if (rk_sql_execute(rt, a->h, S("SELECT id, due, computer FROM _frozen"), 0, 0, (u)k, 0))
                finish(k);
        }
        return;
    }
    if (c->kind == RK_EV_ACTOR_ENDED && a) {
        a->ended = 1;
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
        t->mig = calloc(t->nmig + 1, sizeof *t->mig);
        for (size_t i = 0; i < t->nmig; i++)
            t->mig[i] = rt_(&r);
        t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _frozen (id INTEGER PRIMARY KEY, due INTEGER NOT NULL, "
                              "computer BLOB NOT NULL)");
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
        u t = wallclock(), wait = head ? 0 : 200;
        if (nheap) {
            u w = heap[0]->due <= t ? 0 : (heap[0]->due - t) / 1000000 + 1;
            if (w < wait)
                wait = w;
        }
        if (rk_cq_wait(rt, cq, b, 256, wait, &n, &id, 0)) {
            fprintf(stderr, "queue failed\n");
            return 1;
        }
        for (size_t i = 0; i < n; i++)
            event(b + i);
        if (n)
            rk_cq_release(rt, cq, id, 0);
        t = wallclock();
        for (int i = 0; i < 64 && nheap && heap[0]->due <= t; i++) {
            struct call *k = hpop();
            size_(k, -1);
            ans.n = 0;
            num(&ans, 0);
            go(k, ans.p, ans.n);
        }
        if (head) {
            struct call *k = head;
            head = k->next;
            if (!head)
                tail = 0;
            size_(k, -1);
            go(k, 0, 0);
        }
        t = now();
        if (t - told > 1000000000 && (done != last || live)) {
            fprintf(stderr,
                    "one: %llu calls inside (most at once %llu, %.0f bytes each), %llu done, %llu crashed, %.2f us per "
                    "turn, %llu saves of %.0f bytes, %llu continued after a restart\n",
                    live, peak, peak ? (double)peak_bytes / peak : 0, done, crashed,
                    slices ? busy_ns / 1e3 / slices : 0, saves, saves ? (double)saved_bytes / saves : 0, resumed);
            told = t;
            last = done;
        }
    }
}
