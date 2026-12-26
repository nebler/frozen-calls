// See watching.h. watch.c decides, this carries it out: two tables, one repeating job that is never removed, and three actions:
//   _store [name, ms]   sealed as in letter.h, like the next one. Answers with the row's number once it is committed, or 0: not ready yet, ask again in some seconds
//   _remove [name, number]   answers at once; whether it was carried out shows only at the next visit
//   _frozen   its own job. It only keeps the actor coming back
//
// It takes actors once the engine has the alarm of that job. A confirmed job does not prove that, and neither does a job that runs: an
// overdue one runs at every start, also one that a request caused. This does: the engine reads what one actor says in the order in which
// it was said. So a new watcher sets its job, waits until that is confirmed, which means that the alarm is on its way, and then asks to
// sleep. Rivet asks it to sleep (ON_SLEEP) only after the engine has read that wish, so it has read the alarm too. Every life that is
// not ready sets the job again: an alarm said by an earlier life may be lost, and Rivet says an overdue one again only after the start.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "cbor.h"
#include "clock.h"
#include "dispatch.h"
#include "letter.h"
#include "life.h"
#include "post.h"
#include "settings.h"
#include "store.h"
#include "watch.h"
#include "watching.h"
enum { BEAT_MS = 5000, TICK_MS = 1000, AGAIN_MS = 10000 }; // BEAT: Rivet's shortest interval. AGAIN: between two visits to one actor
enum { O_LIFE = 1, O_ROWS, O_JOB, O_READY, O_KEEP };
struct watching {
    struct watcher *w;
    int64_t life;
    uint8_t who[16];
    u start, awake;        // Rivet waits for this reply until the rows are read; holds the actor here while it has rows
    u ticked, slept;       // the last look; Rivet waits for this reply before it ends the actor
    u job_at;              // when to ask for the job again, or 0
    int job, epoch;        // job: this life has set it, and Rivet has confirmed that
    int sleeping, doubts;  // sleeping: it has asked to sleep since then. doubts: starts in a row without a clear answer
};
static struct actor *here; // the watcher of this pool, if it runs on this server
struct op_ { int what, epoch; struct actor *a; };
static u op_new(struct actor *a, int what) {
    struct op_ *o = malloc(sizeof *o);
    *o = (struct op_){what, a->watching->epoch, a};
    a->calls++;
    return (u)o | 3;
}
struct actor *watching_actor(u me) { return ((struct op_ *)(me & ~3ull))->a; }
static void not_sent(u me) {
    rk_completion c = {.kind = RK_EV_OP_COMPLETE, .status = RK_STATUS_ERROR, .user_data = me};
    watching_done(&c);
}
int watching_is(struct actor *a) { return a->t && a->t->name.len == strlen(WATCHER) && !memcmp(a->t->name.ptr, WATCHER, a->t->name.len); }
struct type watching_type(void) {
    static rk_str tables[] = {{0}, {0}};
    tables[0] = S("CREATE TABLE IF NOT EXISTS _watch (whom TEXT PRIMARY KEY, nr INTEGER NOT NULL, due INTEGER NOT NULL)");
    tables[1] = S("CREATE TABLE IF NOT EXISTS _watch_self (one INTEGER PRIMARY KEY, life INTEGER NOT NULL, who BLOB NOT NULL, last INTEGER NOT NULL, ready INTEGER NOT NULL)");
    return (struct type){.name = S(WATCHER), .sleep_ms = 30000, .action_ms = 60000, .nmig = 2, .mig = tables};
}
static rk_sql_value count_(int64_t n) { return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = n}; }
static int64_t now_ms(void) { return wallclock() / 1000000; }

// Who waits for an answer, as the text that watch.c passes on: Rivet's reply, and what seals the answer.
enum { CONN = 24 + 2 * sizeof(struct letter) };
static void conn_write(char out[CONN], u reply, const struct letter *l) {
    int n = sprintf(out, "%llu ", (unsigned long long)reply);
    for (size_t i = 0; i < sizeof *l; i++) n += sprintf(out + n, "%02x", ((const uint8_t *)l)[i]);
}
static void say(struct actor *a, const char *conn, int64_t nr) { // -1: an error, ask again
    struct buf b = {0}, s = {0};
    struct letter l;
    char *hex;
    u reply = strtoull(conn, &hex, 10);
    for (size_t i = 0; i < sizeof l; i++) sscanf(hex + 1 + 2 * i, "%2hhx", (uint8_t *)&l + i);
    if (nr < 0) { rk_reply_error(rt, reply, S("wall"), S("unknown"), S("the watcher does not know; ask again"), (rk_str){0}, 0); return; }
    cbor_count(&b, nr), letter_answer(&s, &l, &a->owner, &b), rk_reply_bytes(rt, reply, (rk_bytes){(const uint8_t *)s.p, s.n}, 0), free(b.p), free(s.p);
}
static void shut(struct actor *a) { // forgets everything in memory. Whoever waits for an answer asks again
    struct watching *w = a->watching;
    w->epoch++, w->job = 0, w->job_at = 0;
    if (w->w) {
        for (struct wish *n = w->w->waiting; n; n = n->next) if (n->conn) say(a, n->conn, -1);
        for (struct wish *n = w->w->replies; n; n = n->next) say(a, n->conn, -1);
        watcher_free(w->w), w->w = 0;
    }
    if (w->awake) rk_region_end(rt, w->awake, 0), w->awake = 0;
}
static void opening(struct actor *a, int again) { // a new life; `again`: only if the newest is still ours, or was our own start in doubt
    struct watching *w = a->watching;
    rk_sql_value v[4] = {{.kind = RK_SQL_BLOB, .bytes = {w->who, 16}}, count_(!again || !w->life), count_(w->life), {.kind = RK_SQL_BLOB, .bytes = {w->who, 16}}};
    u me = op_new(a, O_LIFE);
    if (rk_sql_execute(rt, a->h, S("INSERT INTO _watch_self (one, life, who, last, ready) VALUES (1, 1, ?, 0, 0) ON CONFLICT (one) DO UPDATE SET life = life + 1, who = excluded.who "
                                   "WHERE ? OR _watch_self.life = ? OR _watch_self.who = ? RETURNING life, last, ready"), v, 4, me, 0)) not_sent(me);
}
static void stop(struct actor *a, const char *why) {
    u start = a->watching->start;
    shut(a), a->watching->start = 0;
    if (a->stopping || a->ended) return;
    fprintf(stderr, "one: the watcher stops: %s\n", why);
    if (start) rk_reply_error(rt, start, S("wall"), S("unknown"), S("the watcher cannot start"), (rk_str){0}, 0);
    else rk_actor_ctx_stop_with_error(rt, a->h, S("the watcher cannot go on"), 0);
    a->stopping = 1;
}
static void failed(struct actor *a) { // a start without a clear answer: once more. `who` tells whether it had happened
    if (++a->watching->doubts >= 7) { stop(a, "the storage does not answer"); return; }
    shut(a), opening(a, 1);
}
static void set_job(struct actor *a) { // with the same interval Rivet keeps its time, and says the alarm again
    u me = op_new(a, O_JOB);
    if (rk_cron_every(rt, a->h, S(WAKE_UP), BEAT_MS, S(WAKE_UP), (rk_bytes){0}, true, 0, me, 0)) not_sent(me);
}
static void keep(struct actor *a) { // every statement holds only in the newest life, so all of them do or none
    struct watching *w = a->watching;
    size_t n = w->w->flight.n, i = 0;
    rk_sql_statement *s = calloc(n + 1, sizeof *s);
    rk_sql_value *v = calloc(4 * n + 2, sizeof *v);
    for (struct post *r = w->w->flight.first; r; r = r->next, i++) {
        rk_sql_value *x = v + 4 * i, whom = {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)r->whom, strlen(r->whom)}};
        x[0] = whom;
        if (r->nr) x[1] = count_(r->nr), x[2] = count_(r->due), x[3] = count_(w->life), s[i] = (rk_sql_statement){S("INSERT INTO _watch (whom, nr, due) SELECT ?, ?, ? WHERE (SELECT life FROM _watch_self) = ? ON CONFLICT (whom) DO UPDATE SET nr = excluded.nr, due = excluded.due"), x, 4};
        else x[1] = count_(w->life), s[i] = (rk_sql_statement){S("DELETE FROM _watch WHERE whom = ? AND (SELECT life FROM _watch_self) = ?"), x, 2};
    }
    v[4 * n] = count_(w->w->flight_last), v[4 * n + 1] = count_(w->life);
    s[n] = (rk_sql_statement){S("UPDATE _watch_self SET last = ? WHERE life = ? RETURNING life"), v + 4 * n, 2}; // the last one: its answer says whether this life was the newest
    u me = op_new(a, O_KEEP);
    if (rk_sql_execute_batch(rt, a->h, s, n + 1, me, 0)) not_sent(me);
    free(s), free(v);
}
struct visit { int64_t nr; char whom[]; };
static void visited(void *me, int ok, const uint8_t *p, size_t n) {
    struct visit *v = me;
    if (here && here->watching && here->watching->w) watch_visited(here->watching->w, v->whom, v->nr, ok >= 0, now_ms(), AGAIN_MS);
    free(v);
}
static void pump(struct actor *a) {
    struct watching *w = a->watching;
    int end = 0;
    for (struct watch_act *x; !end && w->w && (x = watch_next(w->w)); watch_done(x))
        switch (x->what) {
        case W_SET_ALARM: if (!w->w->ready) set_job(a); break; // later it is there for good
        case W_SLEEP: break; // watching_run sees to it
        case W_KEEP: keep(a); break;
        case W_STORED: say(a, x->conn, x->nr); break;
        case W_VISIT: {
            struct buf b = {0};
            struct visit *v = malloc(sizeof *v + strlen(x->whom) + 1);
            v->nr = x->nr, strcpy(v->whom, x->whom);
            raw(&b, "\x81", 1), cbor_count(&b, x->nr), letter_send(&a->owner, TO_ACTOR, S(x->whom), "_visit", &b, 0, visited, v, 0);
            break;
        }
        case W_GONE: case W_REOPEN: case W_EMPTY: end = 1 + x->what; break;
        }
    if (end) shut(a);
    if (end == 1 + W_GONE) stop(a, "another server has it");
    if (end == 1 + W_REOPEN && !a->stopping && !a->ended && !a->leaving) opening(a, 1);
    int busy = w->w && (w->w->rows.n || w->w->ticket); // with a row it has to look at the time, so it may not sleep
    if (busy && !w->awake && !a->leaving) rk_actor_ctx_keep_awake_begin(rt, a->h, &w->awake, 0);
    if (!busy && w->awake) rk_region_end(rt, w->awake, 0), w->awake = 0;
}
void watching_opening(struct actor *a, u reply) {
    struct watching *w = a->watching = calloc(1, sizeof *w);
    arc4random_buf(w->who, 16), w->start = reply, here = a;
    if (owner_ask(rt, a->h, &a->owner)) { stop(a, "Rivet cannot name it yet"); return; }
    opening(a, 0);
}
void watching_closing(struct actor *a) { if (a->watching) shut(a); if (here == a) here = 0; }
void watching_leave(struct actor *a) { // a start under way is finished first, and the storage owes it nothing
    struct watching *w = a->watching;
    if (w && w->w && !w->start && !w->w->ticket) watch_drain(w->w), pump(a);
}
static void rest(struct actor *a) { // what Rivet waits for is done: it may end the actor
    struct watching *w = a->watching;
    if (w && w->slept) rk_reply_unit(rt, w->slept, 0), w->slept = 0;
}
void watching_slept(struct actor *a, u reply) { // the storage works until this is answered
    struct watching *w = a->watching;
    if (!w || a->stopping || !w->sleeping) { rk_reply_unit(rt, reply, 0); return; } // sent away: that says nothing about the alarm
    rk_sql_value v = count_(w->life);
    u me = op_new(a, O_READY);
    w->slept = reply;
    if (rk_sql_execute(rt, a->h, S("UPDATE _watch_self SET ready = 1 WHERE life = ?"), &v, 1, me, 0)) not_sent(me);
}
void watching_done(const rk_completion *c) {
    struct op_ *p = (struct op_ *)(c->user_data & ~3ull), o = *p;
    free(p);
    struct actor *a = o.a;
    struct watching *w = a->watching;
    const rk_op_result *r = c->status ? 0 : c->payload;
    const rk_sql_result *q = !r ? 0 : r->kind == RK_OP_SQL_RESULTS && r->sql_count ? r->sql + r->sql_count - 1 : r->kind == RK_OP_SQL_RESULT ? r->sql : 0;
    a->calls--;
    if (o.what == O_READY && !a->ended) {
        if (r) fprintf(stderr, "one: the watcher takes actors from its next start on\n");
        rest(a);
        return;
    }
    if (a->ended || a->stopping || o.epoch != w->epoch) return;
    switch (o.what) {
    case O_LIFE:
        if (!r) { failed(a); return; }
        if (!q || !q->row_count) { stop(a, "another server has it"); return; }
        w->life = q->cells[0].integer;
        w->w = watcher_new(q->cells[1].integer, q->cells[2].integer);
        u me = op_new(a, O_ROWS);
        if (rk_sql_execute(rt, a->h, S("SELECT whom, nr, due FROM _watch ORDER BY nr"), 0, 0, me, 0)) not_sent(me);
        return;
    case O_ROWS:
        if (!q) { failed(a); return; }
        w->doubts = 0;
        for (size_t i = 0; i < q->row_count; i++) {
            const rk_sql_value *v = q->cells + 3 * i;
            char *whom = strndup((const char *)v[0].bytes.ptr, v[0].bytes.len);
            watcher_row(w->w, whom, v[1].integer, v[2].integer), free(whom);
        }
        watch_opened(w->w), pump(a);
        if (w->start) rk_reply_unit(rt, w->start, 0), w->start = 0;
        return;
    case O_JOB:
        if (!r) { // the same job again is harmless
            if (++w->doubts >= 7) stop(a, "its job cannot be set");
            else w->job_at = now() + (25000000ull << (w->doubts - 1));
            return;
        }
        w->doubts = 0, w->job = 1, watch_alarm_set(w->w), pump(a);
        return;
    case O_KEEP:
        if (!q) watch_unknown(w->w);
        else if (!q->row_count) watch_fenced(w->w);
        else watch_committed(w->w);
        pump(a);
    }
}
void watching_action(const rk_completion *c, struct actor *a, const rk_ev_action *v) {
    static const uint8_t null = 0xf6;
    struct watching *w = a->watching;
    int store = cbor_is(v->name, "_store"), take = cbor_is(v->name, "_remove");
    rk_str whom = {0};
    int64_t x = -1;
    if (c->invocation) rk_actor_ctx_release(rt, c->invocation, 0);
    if (c->cancel) rk_cancel_token_release(rt, c->cancel, 0);
    if (cbor_is(v->name, WAKE_UP)) { rk_reply_bytes(rt, c->reply, (rk_bytes){&null, 1}, 0); return; }
    struct letter l;
    rk_str body;
    if (letter_read((rk_str){(const char *)v->args.ptr, v->args.len}, v->name, &a->owner, a->named, &l, &body) == GOOD_LETTER && body.len && (uint8_t)body.ptr[0] == 0x82) {
        const uint8_t *p = (const uint8_t *)body.ptr + 1;
        size_t n = body.len - 1, k = cbor_skip(p, n, 0);
        if (k && cbor_text_at(p, k, &whom)) x = cbor_number(p + k, n - k);
    }
    if ((!store && !take) || x < 0 || !whom.len || whom.len > 200 || memchr(whom.ptr, 0, whom.len)) { rk_reply_error(rt, c->reply, S("wall"), S("not_allowed"), S("only the server itself calls the watcher"), (rk_str){0}, 0); return; }
    char *name, conn[CONN];
    conn_write(conn, c->reply, &l);
    if (!w || !w->w || a->stopping || a->leaving) { say(a, conn, -1); return; }
    if (store && !w->w->ready) { say(a, conn, 0); return; }
    name = strndup(whom.ptr, whom.len);
    if (store) watch_store(w->w, conn, name, now_ms() + x);
    else say(a, conn, 0), watch_remove(w->w, name, x);
    free(name), pump(a);
}
void watching_run(void) {
    struct actor *a = here;
    struct watching *w = a ? a->watching : 0;
    if (!w || !w->w || w->start || a->ended || a->stopping || a->leaving) return;
    u t = now();
    a->busy++;
    if (w->job_at && t >= w->job_at) w->job_at = 0, set_job(a);
    if (!w->w->ready) { // refused until the start is over: then again a moment later
        if (w->job && !w->sleeping) w->sleeping = !rk_actor_ctx_sleep(rt, a->h, 0);
    } else if (t - w->ticked >= TICK_MS * 1000000ull) w->ticked = t, watch_tick(w->w, now_ms(), AGAIN_MS), pump(a);
    settled(a);
}
