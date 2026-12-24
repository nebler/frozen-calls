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
#include "step.h"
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
    int calls, ended, stopping;
    struct call *all; // its calls, linked by `sister`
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
static int durable;
static u resumed, refused, saves, saved_bytes;
struct call {
    struct comp c;
    struct actor *a;
    u reply, inv, cancel, id, tx, awake;
    u due;  // when its wait ends, on the wall clock
    u wake; // when to take it from the heap: `due`, or the next try after a failure of the storage
    enum place at;
    int failures, saved, failed; // failed: `pend` holds an error as its outcome, not an answer
    int sent, queued, again, dead; // sent: a request is on its way. again: taken from the heap, it sends once more
    size_t mig, slot; // slot: its place in the heap, counted from 1
    long counted;     // bytes in frozen_bytes
    struct call *next, *sister, **me;
    struct buf pend; // the answer the computer gets when this step is saved, or the outcome of the call
};
static struct call *head, *tail;
static void ready(struct call *k) {
    k->queued = 1;
    k->next = 0;
    if (tail)
        tail->next = k;
    else
        head = k;
    tail = k;
}
static struct call **heap;
static size_t nheap, capheap;
static void place_at(size_t i, struct call *k) {
    heap[i] = k;
    k->slot = i + 1;
}
static void hup(size_t i, struct call *k) {
    while (i && heap[(i - 1) / 2]->wake > k->wake) {
        place_at(i, heap[(i - 1) / 2]);
        i = (i - 1) / 2;
    }
    place_at(i, k);
}
static void hpush(struct call *k) {
    if (nheap == capheap)
        heap = realloc(heap, (capheap = capheap * 2 + 64) * sizeof *heap);
    hup(nheap++, k);
}
static void hremove(struct call *r) {
    size_t i = r->slot - 1;
    struct call *k = heap[--nheap];
    r->slot = 0;
    if (r == k)
        return;
    for (;;) {
        size_t c = 2 * i + 1;
        if (c >= nheap)
            break;
        if (c + 1 < nheap && heap[c + 1]->wake < heap[c]->wake)
            c++;
        if (heap[c]->wake >= k->wake)
            break;
        place_at(i, heap[c]);
        i = c;
    }
    hup(i, k);
}
static struct call *hpop(void) {
    struct call *r = heap[0];
    hremove(r);
    return r;
}
static u live, peak, done, crashed, frozen_bytes, peak_bytes, slices, busy_ns;
// Counts the memory of a call while it is frozen.
static void frozen(struct call *k, int yes) {
    long n = yes ? (long)(k->c.n * 12 + k->c.len + sizeof *k) : 0;
    frozen_bytes += n - k->counted;
    k->counted = n;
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
static rk_status save(struct call *k, int answered) {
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
    return k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, 3, (u)k, 0) : rk_sql_execute(rt, k->a->h, q, v, 3, (u)k, 0);
}
// The call is over. Its row goes, and in the same transaction the reason stays, if it failed.
static rk_status record(struct call *k) {
    rk_sql_value id = {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id};
    rk_str gone = S("DELETE FROM _frozen WHERE id = ?");
    if (!k->failed)
        return rk_sql_execute(rt, k->a->h, gone, &id, 1, (u)k, 0);
    struct rd r = {k->pend.p, 0, k->pend.n};
    rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
    char code[200];
    snprintf(code, sizeof code, "%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    rk_sql_value v[4] = {id,
                         {.kind = RK_SQL_INTEGER, .integer = (int64_t)wallclock()},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)code, strlen(code)}},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)m.ptr, m.len}}};
    rk_sql_statement s[2] = {
        {S("INSERT INTO _frozen_failed (id, at, code, message) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO NOTHING"), v, 4},
        {gone, &id, 1}};
    return rk_sql_execute_batch(rt, k->a->h, s, 2, (u)k, 0);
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
    if (++live > peak)
        peak = live;
    return k;
}
// Lets go of a call. This sends nothing for it and changes nothing that is saved.
static void drop(struct call *k) {
    frozen(k, 0);
    if (k->slot)
        hremove(k);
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
    live--;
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
    done++;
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
static struct buf ans;
static void deny(rk_str g, rk_str c, rk_str m) {
    ans.n = 0;
    num(&ans, 1);
    txt(&ans, g.ptr, g.len);
    txt(&ans, c.ptr, c.len);
    txt(&ans, m.ptr, m.len);
}
static void deny_with(rk_error *e) {
    if (e) {
        deny(rk_error_group(e), rk_error_code(e), rk_error_message(e));
        rk_error_free(e);
    } else
        deny(S("rivet"), S("failed"), S("the request failed"));
}
// The statement in the box, in the transaction of this step if there is one. An event other than EV_DONE means that it
// was not sent, and `ans` says why.
static enum event send_statement(struct call *k) {
    struct rd r = {k->c.box, 8, k->c.len};
    rk_error *e = 0;
    rk_str q = rt_(&r);
    u n = rn(&r);
    if (n > 999) {
        deny(S("wall"), S("bad_query"), S("too many values"));
        return EV_WRONG;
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
    rk_status s = k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, n, (u)k, &e)
                        : rk_sql_execute(rt, k->inv ? k->inv : k->a->h, q, v, n, (u)k, &e);
    free(v);
    if (!s)
        return EV_DONE;
    deny_with(e);
    return s == RK_STATUS_INVALID_ARG ? EV_WRONG : EV_BROKEN;
}
static void step(struct call *k, enum event e, const rk_completion *c);
// Sends the request of a place. One that is refused at once is an event like any other.
static void submit(struct call *k, enum place p) {
    enum event e = EV_DONE;
    rk_status s = 0;
    rk_sql_value id = {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id};
    k->at = p;
    frozen(k, 1);
    if (p == AT_BEGIN)
        s = rk_sql_begin_transaction(rt, k->inv ? k->inv : k->a->h, 0, S("step"), (u)k, 0);
    else if (p == AT_STATEMENT) {
        e = send_statement(k);
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    } else if (p == AT_UNDO)
        s = rk_sql_tx_rollback(rt, k->tx, (u)k, 0);
    else if (p == AT_SAVE || p == AT_SAVE_WAIT)
        s = save(k, p == AT_SAVE);
    else if (p == AT_COMMIT)
        s = rk_sql_tx_commit(rt, k->tx, (u)k, 0);
    else if (p == AT_READ_BACK)
        s = rk_sql_execute(rt, k->a->h, S("SELECT id, due, computer FROM _frozen WHERE id = ?"), &id, 1, (u)k, 0);
    else if (p == AT_RECORD)
        s = record(k);
    else if (p == AT_LOAD)
        s = rk_sql_execute(rt, k->a->h, S("SELECT id, due, computer FROM _frozen"), 0, 0, (u)k, 0);
    if (s)
        e = EV_BROKEN;
    if (e == EV_DONE)
        k->sent = 1;
    else
        step(k, e, 0);
}
static void wait_until(struct call *k, u when, int again) {
    k->wake = when;
    k->again = again;
    frozen(k, 1);
    hpush(k);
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
        num(&ans, server_time(CLOCK_REALTIME));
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
enum { CPU_LIMIT = 1000000000 }; // ns of computing per call
static void go(struct call *k, const char *in, size_t n) {
    k->at = AT_COMPUTE;
    frozen(k, 0);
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
// What the storage says about a request, sorted into the statement's own mistakes and failures of the storage. An error
// this list does not know counts as the statement's: undoing it then shows whether the storage still works.
static enum event sort(const rk_completion *c, enum place at) {
    if (!c->status)
        return EV_DONE;
    if (!c->error || c->status != RK_STATUS_ERROR)
        return EV_BROKEN;
    rk_str g = rk_error_group(c->error), d = rk_error_code(c->error);
#define IS(s, w) ((s).len == strlen(w) && !memcmp((s).ptr, w, (s).len))
    int too_large = IS(g, "sqlite") && IS(d, "transaction_too_large");
    if (at == AT_STATEMENT)
        return IS(g, "actor") || IS(g, "sqlite") && !too_large && !IS(d, "remote_execution_failed") &&
                                     !IS(d, "invalid_bind_parameter")
                   ? EV_BROKEN
                   : EV_WRONG;
    return at == AT_SAVE && too_large ? EV_WRONG : EV_BROKEN;
}
// Fills a call from its row: id, due, computer. Returns 0, or why it cannot be continued.
static const char *from_row(struct call *k, const rk_sql_value *v) {
    struct row r;
    const char *why = v[0].integer <= 0 || v[1].kind != RK_SQL_INTEGER || v[1].integer < 0 ? "number"
                      : v[2].kind != RK_SQL_BLOB ? "not_bytes"
                                                 : row_read(v[2].bytes.ptr, v[2].bytes.len, CPU_LIMIT, &r);
    if (why) { // it stays where it is
        refused++;
        fprintf(stderr, "one: refused a saved call: %s (number %lld)\n", why, (long long)v[0].integer);
        return why;
    }
    wall_drop(&k->c);
    k->id = v[0].integer;
    k->due = v[1].integer;
    k->saved = 1;
    k->c.cpu = r.cpu;
    k->c.n = k->c.cap = r.n;
    k->c.c = malloc(r.n * sizeof(struct chg) + 1);
    memcpy(k->c.c, r.change, r.n * sizeof(struct chg));
    k->c.state = W_DOOR;
    k->pend.n = 0;
    if (r.answered)
        raw(&k->pend, r.answer, r.len);
    return 0;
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
        resumed++;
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
    enum event e = sort(c, k->at);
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
        u t = wallclock(), wait = head ? 0 : 200;
        if (nheap) {
            u w = heap[0]->wake <= t ? 0 : (heap[0]->wake - t) / 1000000 + 1;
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
        for (int i = 0; i < 64 && nheap && heap[0]->wake <= t; i++) {
            struct call *k = hpop();
            if (k->again) {
                submit(k, k->at);
                continue;
            }
            ans.n = 0;
            num(&ans, 0);
            go(k, ans.p, ans.n);
        }
        if (head) {
            struct call *k = head;
            head = k->next;
            if (!head)
                tail = 0;
            k->queued = 0;
            if (k->dead)
                drop(k);
            else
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
