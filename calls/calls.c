// The shell around decide.c: carries out its actions with Rivet's interface, and tells it what became of them.
// The table, its transactions and the names of the reserved actions are described in calls/README.md.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "answer.h"
#include "calls.h"
#include "cbor.h"
#include "clock.h"
#include "decide.h"
#include "other.h"
#include "place.h"
#include "post.h"
#include "watch.h"
#include "dispatch.h"
#include "life.h"
#include "queue.h"
#include "seal.h"
#include "settings.h"
#include "store.h"
#include "walls/sha256.h"
#define COLS "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended, seal"
enum { C_NUMBER, C_INPUT, C_OWNER, C_STATE, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_BUILD, C_ACCEPTED, C_SAVED, C_ENDED, C_SEAL, C_ALL };
enum { ROW_OPEN, ROW_ANSWERED, ROW_FAILED, ROW_FORGOTTEN }; // `state` in the database
enum { O_LIFE = 1, O_ROWS, O_SWEEP, O_LOOK, O_ONE, O_BEGIN, O_SAVE, O_COMMIT, O_THANKS };
enum { MANY_DOUBTS = 7 }; // so many commits in a row whose result nobody knows: the actor stops, and starts again
static bool over(struct entry *r) { return r->state == ENDED || r->state == FORGOTTEN; }
void calls_tables(struct type *t) {
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _life (one INTEGER PRIMARY KEY CHECK (one = 1), life INTEGER NOT NULL, who BLOB NOT NULL)");
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _calls (number TEXT PRIMARY KEY, input BLOB NOT NULL, owner BLOB NOT NULL, state INTEGER NOT NULL, "
                          "step INTEGER NOT NULL, due INTEGER NOT NULL, place BLOB, answer BLOB, fault_group TEXT, fault_code TEXT, fault_message TEXT, "
                          "life INTEGER NOT NULL, build TEXT NOT NULL, accepted INTEGER NOT NULL, saved INTEGER NOT NULL, ended INTEGER NOT NULL, seal BLOB)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_open ON _calls (state) WHERE state NOT IN (1, 2, 3)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_kept ON _calls (ended) WHERE state IN (1, 2)");
}
// One row, as it is in the database or will be. Empty texts and blobs are saved as NULL.
struct line { struct buf text[C_ALL]; int64_t n[C_ALL]; };
static const char IS_TEXT[C_ALL] = {[C_NUMBER] = 1, [C_GROUP] = 1, [C_CODE] = 1, [C_MESSAGE] = 1, [C_BUILD] = 1}, IS_BLOB[C_ALL] = {[C_INPUT] = 1, [C_OWNER] = 1, [C_PLACE] = 1, [C_ANSWER] = 1, [C_SEAL] = 1};
static void put(struct buf *b, const void *p, size_t n) { b->n = 0, raw(b, p, n); }
static void line_free(struct line *l) { for (int i = 0; i < C_ALL; i++) free(l->text[i].p); }
// The seal covers every column, so a damaged row is noticed. It does not protect from somebody who computes a new one.
static void seal(struct line *l, uint8_t out[32]) {
    static struct buf b;
    b.n = 0;
    for (int i = 0; i < C_SEAL; i++) if (IS_TEXT[i] || IS_BLOB[i]) txt(&b, l->text[i].p, l->text[i].n); else num(&b, l->n[i]);
    sha256(b.p, b.n, out);
}
struct kept { // a call in memory
    struct line row;   // as committed
    struct line next;  // as the commit on its way will leave it
    char *number;
    struct call *k;    // its computer, or 0
    struct buf in;     // what the computer gets when it goes on
    int64_t run;
    int broken;        // how often in a row the machine under its computer failed
    char child[CHILD + 1]; // the number of its request, as the row had it when it was read
    struct buf to;         // and whom it asks
    int early;         // its end was committed together with its last write
    struct buf out[4]; // its end: answer, or group, code, message
    int failed;
    struct buf request;      // what its computer asks of another actor, until that is saved
    struct buf said;         // the other actor's reply, as the computer will get it, until that is saved
    struct sending *sending; // the saved request is under way
    struct kept *after;
};
enum { SEND, ATTACH, PEEK, THANKS };
struct want { // somebody who waits for a reply
    char conn[24], input[65], *number;
    int kind, value; // value: the outcome is told as a value, also an error
    struct actor *a; // counts as one of its calls
    u reply, inv, cancel;
    struct buf start;
    struct want *next;
};
struct table {
    struct decide *d;
    enum { CLOSED, OPENING, READY } phase;
    int64_t life, epoch, ticket;
    u conns, swept;
    int pumping, closing, doubts, wants_job, cut;
    u start;         // Rivet waits for this reply until the rows are read
    uint8_t who[16]; // this start of the actor
    struct kept *kept, *flying; // flying: the call of the commit on its way
    struct want *wants, *early; // early: requests that came before the rows were read
    struct watched seen;      // what the watcher knows of this actor (watch.h)
    struct asking *asking;    // our request to be stored that is on its way
    int64_t visit;            // the watcher was here with this number, before the rows were read
    char *id;                 // our name for others
    struct want *late;          // told "unknown" when the actor leaves, but only when the storage owes it nothing: they hold it here
};
// ---- the saved form of a call that has not ended: its place, and while it asks another actor the request in front of it (other.h)
static struct buf place_of(struct line *l) {
    struct asked x;
    return asked_read(&l->text[C_PLACE], &x) ? x.place : l->text[C_PLACE];
}
static int from_actor(const char *number) { return !strncmp(number, ASKED, 4); }
// ---- operations: each has a small record, and its address with the lowest bit set is the user_data
struct op_ { int what; struct actor *a; int64_t epoch; struct want *w; };
static u op_new(struct actor *a, int what, struct want *w) {
    struct op_ *o = malloc(sizeof *o);
    *o = (struct op_){what, a, a->table->epoch, w};
    a->calls++;
    return (u)o | 1;
}
static void op_refused(u me) { // it was not even submitted
    rk_completion c = {.kind = RK_EV_OP_COMPLETE, .status = RK_STATUS_ERROR, .user_data = me};
    calls_done(&c);
}
static u keep_ns(void) { // how long an answer is kept
    static u ns;
    if (!ns) ns = getenv("CALL_KEEP_MS") ? strtoull(getenv("CALL_KEEP_MS"), 0, 10) * 1000000 : 7ull * 86400 * 1000000000;
    return ns;
}
static void hex(const uint8_t *p, char *out) { for (int i = 0; i < 32; i++) sprintf(out + 2 * i, "%02x", p[i]); }

// ---- the callers
// Every error of the table says so in its metadata: {"frozen_call": word}. An author may use any group and code, and Rivet has
// its own; without the mark a caller could not tell a recorded failure ("failed") from trouble on the way.
// Rivet's real route keeps only the group and the code of an error. So a caller can ask for values, {"frozen_reply": "value"}:
// then every outcome is an ordinary answer {"frozen_call": word, ...}, and an error never is one.
static void cbor_pair(struct buf *b, const char *key, rk_str v) { cbor_text(b, key, strlen(key)), cbor_text(b, v.ptr, v.len); }
static void reply_buf(u reply, struct buf *b) { rk_reply_bytes(rt, reply, (rk_bytes){(const uint8_t *)b->p, b->n}, 0), free(b->p); }
static void reply_marked(u reply, int value, rk_str g, rk_str c, rk_str m, const char *word) {
    if (value) {
        struct buf b = {0};
        raw(&b, "\xa4", 1), cbor_pair(&b, "frozen_call", S(word)), cbor_pair(&b, "group", g), cbor_pair(&b, "code", c), cbor_pair(&b, "message", m);
        reply_buf(reply, &b);
        return;
    }
    char x[60];
    snprintf(x, sizeof x, "{\"frozen_call\":\"%s\"}", word);
    rk_reply_error(rt, reply, g, c, m, S(x), 0);
}
static void reply_word(struct want *w, const char *code, const char *message) { reply_marked(w->reply, w->value, S("call"), S(code), S(message), code); }
static void want_done(struct want *w) {
    if (w->inv) rk_actor_ctx_release(rt, w->inv, 0);
    if (w->cancel) rk_cancel_token_release(rt, w->cancel, 0);
    w->a->calls--, actor_gone(w->a);
    free(w->start.p), free(w->number), free(w);
}
static void unknown(struct want *w) { reply_word(w, "unknown", "not known now; ask again with this number"), want_done(w); }
static void gone(struct want *w) { reply_word(w, "gone", "this call has ended, and its answer is no longer kept"), want_done(w); }
static void outcome(struct want *w, int failed, const struct buf *o) {
#define T_(b) ((rk_str){(b).p, (b).n})
    if (failed) reply_marked(w->reply, w->value, T_(o[1]), T_(o[2]), T_(o[3]), "failed");
    else if (w->value) {
        struct buf b = {0};
        raw(&b, "\xa2", 1), cbor_pair(&b, "frozen_call", S("answered")), cbor_text(&b, "value", 5);
        if (o[0].n) raw(&b, o[0].p, o[0].n); else raw(&b, "\xf7", 1); // the answer is CBOR already; nothing is `undefined`
        reply_buf(w->reply, &b);
    }
    else rk_reply_bytes(rt, w->reply, (rk_bytes){(const uint8_t *)o[0].p, o[0].n}, 0);
    want_done(w);
}
static struct want *want_take(struct want **l, const char *conn) { // the one with this name, or the first
    while (*l && conn && strcmp((*l)->conn, conn)) l = &(*l)->next;
    struct want *w = *l;
    if (w) *l = w->next, w->next = 0;
    return w;
}
static void want_add(struct want **l, struct want *w) { while (*l) l = &(*l)->next; w->next = 0, *l = w; }

// ---- calls in memory
static struct kept *kept_find(struct table *t, const char *number) {
    struct kept *e = t->kept;
    while (e && strcmp(e->number, number)) e = e->after;
    return e;
}
static struct kept *kept_new(struct table *t, const char *number) {
    struct kept *e = calloc(1, sizeof *e);
    e->number = strdup(number), e->after = t->kept;
    return t->kept = e;
}
static void drop_call(struct kept *e) { // its computer goes away; its row stays
    struct call *k = e->k;
    e->k = 0;
    if (k) k->kept = 0, drop(k);
}
static void stop_sending(struct kept *);
static void kept_drop(struct table *t, struct kept *e) {
    struct kept **p = &t->kept;
    while (*p != e) p = &(*p)->after;
    *p = e->after;
    if (t->flying == e) t->flying = 0;
    drop_call(e), stop_sending(e), free(e->request.p), free(e->said.p), free(e->to.p);
    line_free(&e->row), line_free(&e->next), free(e->in.p), free(e->number);
    for (int i = 0; i < 4; i++) free(e->out[i].p);
    free(e);
}
static struct call *computer(struct actor *a, struct kept *e) { // from its saved place, or a new one. Before the first save there is no computer yet: then the place is what a new one starts with
    if (e->k) return e->k;
    struct call *k = newcall(a, 0);
    k->kept = e, e->k = k, e->in.n = 0;
    rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
    if (!e->row.n[C_STEP]) raw(&e->in, e->row.text[C_PLACE].p, e->row.text[C_PLACE].n);
    else { struct buf p = place_of(&e->row); place_resume(k, &p, e->row.n[C_STEP], e->row.n[C_DUE], &e->in); }
    return k;
}

// ---- rows
static void line_read(struct line *l, const rk_sql_value *v) {
    for (int i = 0; i < C_ALL; i++)
        if (IS_TEXT[i] || IS_BLOB[i]) put(&l->text[i], v[i].bytes.ptr, v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB ? v[i].bytes.len : 0);
        else l->n[i] = v[i].kind == RK_SQL_INTEGER ? v[i].integer : 0;
}
static int line_whole(struct line *l) {
    uint8_t s[32];
    seal(l, s);
    return l->text[C_SEAL].n == 32 && !memcmp(l->text[C_SEAL].p, s, 32);
}
static rk_sql_value cell(struct line *l, int i) {
    if (!IS_TEXT[i] && !IS_BLOB[i]) return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = l->n[i]};
    if (!l->text[i].n && i != C_ANSWER && i != C_GROUP && i != C_CODE && i != C_MESSAGE) return (rk_sql_value){.kind = RK_SQL_NULL};
    if (!l->text[i].n && l->n[C_STATE] != (i == C_ANSWER ? ROW_ANSWERED : ROW_FAILED)) return (rk_sql_value){.kind = RK_SQL_NULL};
    return (rk_sql_value){.kind = IS_TEXT[i] ? RK_SQL_TEXT : RK_SQL_BLOB, .bytes = {(const uint8_t *)(l->text[i].p ? l->text[i].p : ""), l->text[i].n}};
}
// What decide.c gets to know of a row.
static struct entry known(struct actor *a, struct kept *e, char input[65]) {
    struct line *l = &e->row;
    int64_t s = l->n[C_STATE];
    int mine = l->text[C_OWNER].n == 32 && !memcmp(l->text[C_OWNER].p, &a->owner, 32), built = l->text[C_BUILD].n == 16 && !memcmp(l->text[C_BUILD].p, place_build(), 16);
    const char *why = 0;
    int stays = 0;
    struct buf place = place_of(l);
    struct asked x;
    struct request q;
    int asks = s == ROW_OPEN && asked_is(&l->text[C_PLACE]);
    if (asks && mine) { // its number follows from the call. Another one would ask in the name of a call that never asked this
        child_number(&a->owner, e->number, l->n[C_STEP], e->child);
        if (!asked_read(&l->text[C_PLACE], &x) || memcmp(x.child.ptr, e->child, CHILD)) why = "request";
    }
    if (!why && s == ROW_OPEN && mine && built && l->n[C_STEP] && (why = place_check(a, &place, l->n[C_STEP], l->n[C_DUE], &stays)) && stays) built = 0, why = 0; // a later runner's form of a place
    struct entry r = {.call = e->number, .input = input, .step = l->n[C_STEP], .due = l->n[C_DUE], .mine = mine, .runnable = built, .payload = "p", .parent = from_actor(e->number) ? e->number : 0};
    *input = 0;
    if (l->text[C_INPUT].n == 32) hex((uint8_t *)l->text[C_INPUT].p, input);
    if (s == ROW_FORGOTTEN) r.state = FORGOTTEN;
    else if (!line_whole(l) || why) r.state = DAMAGED, r.mine = 1; // a damaged row does not say whose it is either
    else if (s == ROW_ANSWERED) r.state = ENDED, r.value = "v";
    else if (s == ROW_FAILED) r.state = ENDED, r.fault = "f";
    else if (asks) request_read(x.request, &q), to_text(&e->to, q.whom), r.state = ASKING, r.child = e->child, r.to = e->to.p, r.child_input = "i";
    else r.state = l->n[C_DUE] ? WAITING : OPEN;
    e->failed = s == ROW_FAILED;
    for (int i = 0; i < 4; i++) put(&e->out[i], l->text[C_ANSWER + i].p, l->text[C_ANSWER + i].n);
    return r;
}
static rk_status insert(struct table *t, struct actor *a, struct kept *e, u me) {
    rk_sql_value v[C_ALL + 1];
    for (int i = 0; i < C_ALL; i++) v[i] = cell(&e->next, i);
    v[C_ALL] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Looking and inserting are one statement. A row that is there comes back as it is.
    return rk_sql_execute(rt, a->h, S("INSERT INTO _calls (" COLS ") SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE (SELECT life FROM _life) = ? "
                                      "ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING " COLS), v, C_ALL + 1, me, 0);
}
static rk_status update(struct table *t, struct actor *a, struct kept *e, u tx, u me) {
    static const int I[] = {C_STATE, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_SAVED, C_ENDED, C_SEAL};
    rk_sql_value v[15];
    for (int i = 0; i < 12; i++) v[i] = cell(&e->next, I[i]);
    v[12] = cell(&e->row, C_NUMBER), v[13] = cell(&e->row, C_STEP), v[14] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Only from the place this call started from, only while it is open, only in the newest life.
    rk_str q = S("UPDATE _calls SET state = ?, step = ?, due = ?, place = ?, answer = ?, fault_group = ?, fault_code = ?, fault_message = ?, life = ?, saved = ?, ended = ?, "
                 "seal = ? WHERE number = ? AND step = ? AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ? RETURNING step");
    count.saves++, count.saved_bytes += e->next.text[C_PLACE].n;
    return tx ? rk_sql_tx_execute(rt, tx, q, v, 15, me, 0) : rk_sql_execute(rt, a->h, q, v, 15, me, 0);
}
// The row after the next commit: a step further, nothing waits. The caller fills in the rest and seals it.
static struct line *after(struct table *t, struct kept *e, int steps) {
    struct line *n = &e->next;
    for (int i = 0; i < C_ALL; i++)
        if (i == C_PLACE || (i >= C_ANSWER && i <= C_MESSAGE)) n->text[i].n = 0;
        else if (IS_TEXT[i] || IS_BLOB[i]) put(&n->text[i], e->row.text[i].p, e->row.text[i].n);
        else n->n[i] = e->row.n[i];
    n->n[C_STEP] += steps, n->n[C_DUE] = 0, n->n[C_LIFE] = t->life, n->n[C_SAVED] = wallclock();
    return n;
}
static void finish_line(struct kept *e) { uint8_t s[32]; seal(&e->next, s), put(&e->next.text[C_SEAL], s, 32); }
static void end_line(struct kept *e) { // the end of the call: its outcome instead of its place
    struct line *n = &e->next;
    n->n[C_STATE] = e->failed ? ROW_FAILED : ROW_ANSWERED, n->n[C_ENDED] = n->n[C_SAVED];
    for (int i = 0; i < 4; i++) put(&n->text[C_ANSWER + i], e->out[i].p, !i == !e->failed ? e->out[i].n : 0);
}


// ---- carrying out what decide.c wants
struct asking { struct actor *a; }; // 0: nobody waits for this answer any more
static void forget_asking(struct table *t) { if (t->asking) t->asking->a = 0; t->asking = 0; }
static void shut(struct actor *a) { // forgets everything in memory; who waits hears "unknown"
    struct table *t = a->table;
    forget_asking(t), t->seen = (struct watched){.ok = true};
    t->closing = 0, t->epoch++, t->phase = CLOSED, t->flying = 0, t->wants_job = 0;
    while (t->kept) kept_drop(t, t->kept);
    for (struct want *w; (w = want_take(&t->wants, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->early, 0));) unknown(w);
    if (t->d) decide_free(t->d);
    t->d = 0;
}
static void stop(struct actor *a, const char *why) { // the storage does not answer, or no computer works. Rivet closes it for good after some errors, so only a new start helps
    rk_str why_ = {why, strlen(why)};
    if (a->table->pumping) a->table->closing = 1;
    else shut(a);
    u start = a->table->start;
    a->table->start = 0;
    if (start && !a->ended) { // a start that fails ends the actor by itself
        rk_reply_error(rt, start, S("wall"), S("unknown"), why_, (rk_str){0}, 0);
        return;
    }
    if (a->stopping || a->ended) return;
    fprintf(stderr, "one: %s; the actor stops and its calls stay\n", why);
    a->stopping = 1, rk_actor_ctx_stop_with_error(rt, a->h, why_, 0);
}
static void opening(struct actor *a, int again) {
    struct table *t = a->table;
    t->phase = OPENING;
    // A new life. `again`: only if the newest life is still ours; `who` tells whether a start in doubt was our own.
    rk_sql_value v[4] = {{.kind = RK_SQL_BLOB, .bytes = {t->who, 16}}, {.kind = RK_SQL_INTEGER, .integer = !again || !t->life}, {.kind = RK_SQL_INTEGER, .integer = t->life}, {.kind = RK_SQL_BLOB, .bytes = {t->who, 16}}};
    u me = op_new(a, O_LIFE, 0);
    if (rk_sql_execute(rt, a->h, S("INSERT INTO _life (one, life, who) VALUES (1, 1, ?) ON CONFLICT (one) DO UPDATE SET life = life + 1, who = excluded.who "
                                   "WHERE ? OR _life.life = ? OR _life.who = ? RETURNING life"), v, 4, me, 0)) op_refused(me);
}
static void open_now(struct actor *a) { // the start is over
    u start = a->table->start;
    a->table->start = 0;
    if (start) rk_reply_unit(rt, start, 0), started(a);
}
void calls_opening(struct actor *a, u reply) {
    if (!a->table) a->table = calloc(1, sizeof *a->table), arc4random_buf(a->table->who, 16);
    a->table->start = reply, a->table->seen.ok = true;
    rk_buffer *id = 0;
    if (set.watcher && !a->table->id && !rk_actor_ctx_actor_id(rt, a->h, &id, 0)) a->table->id = strndup((const char *)rk_buffer_bytes(id).ptr, rk_buffer_bytes(id).len);
    if (id) rk_buffer_free(id);
    opening(a, 0);
}
static void tell_late(struct table *t) { for (struct want *w; (w = want_take(&t->late, 0));) unknown(w); }
void calls_closing(struct actor *a) { if (a->table) shut(a), tell_late(a->table), free(a->table->id), a->table->id = 0; }
int calls_open(struct actor *a) {
    struct table *t = a->table;
    return t && (t->phase != READY || t->wants || t->flying || t->d->alarm != NO_ALARM);
}
static void pump(struct actor *);
void calls_leave(struct actor *a) { // decide.c says when nothing computes and no commit is on its way: then A_EMPTY
    struct table *t = a->table;
    if (!t || t->pumping) return;
    if (t->phase == READY && !t->d->draining) t->cut = 0, on_drain(t->d, set.finish_ns), pump(a);
    else if (t->phase == READY && !t->cut && now() - a->leaving >= set.finish_ns) t->cut = 1, on_cut(t->d), pump(a);
    if (t->phase != CLOSED) return; // also a start under way is finished first
    int late = 0;
    for (struct want *w = t->late; w; w = w->next) late++;
    if (a->calls == a->resting + late) tell_late(t);
}
void calls_woken(struct actor *a) { if (a->table && a->table->phase == CLOSED && !a->stopping && !a->ended && !a->leaving) opening(a, 1); } // open calls must not wait for a visitor
static int sweep(struct actor *a) { // answers that were kept long enough go; their numbers stay. 0: not now. Those for other actors stay until they are confirmed
    struct table *t = a->table;
    u w = wallclock();
    if (w <= keep_ns() || (t->swept && w - t->swept < 60000000000ull)) return 0;
    t->swept = w;
    rk_sql_value v[2] = {{.kind = RK_SQL_INTEGER, .integer = w - keep_ns()}, {.kind = RK_SQL_INTEGER, .integer = t->life}};
    u me = op_new(a, O_SWEEP, 0);
    if (rk_sql_execute(rt, a->h, S("UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                   "WHERE state IN (1, 2) AND ended <= ? AND number NOT GLOB '" ASKED "*' AND (SELECT life FROM _life) = ?"), v, 2, me, 0)) op_refused(me);
    return 1;
}
// ---- the watcher's knowledge of this actor (watch.h decides). An alarm counts only when the watcher has our name.
static void ask_watcher(struct actor *, u);
enum { VISIT_AFTER_MS = 30000, ASK_AGAIN_MS = 2000, NOT_READY_MS = 8000 };
static void seen_do(struct actor *, struct watched_do);
static int nothing_open(struct table *t) { return t->phase == READY && t->d->alarm == NO_ALARM; }
static void answered(void *me, int ok, const uint8_t *p, size_t n) { // the row's number; 0: the watcher does not take actors yet
    struct asking *q = me;
    struct actor *a = q->a;
    free(q);
    if (!a) return;
    int64_t nr = ok ? cbor_number(p, n) : -1;
    a->busy++, a->table->asking = 0;
    if (nr > 0) seen_do(a, watched_stored(&a->table->seen, nr, nothing_open(a->table)));
    // Still not stored: also after an answer that a visit has overtaken. It carries no newer number then, and does not count.
    if (!a->table->asking && watched_again(&a->table->seen).store) ask_watcher(a, nr > 0 ? 0 : nr ? ASK_AGAIN_MS : NOT_READY_MS + arc4random() % NOT_READY_MS); // apart, or it never gets to sleep
    settled(a);
}
static void sealed(struct buf *b, const char *what, struct actor *a, int64_t x) {
    struct buf s = {0};
    seal_words(&s, what, &a->owner, S(a->table->id), x), cbor_text(b, s.p, s.n), free(s.p);
}
static void ask_watcher(struct actor *a, u after_ms) {
    struct table *t = a->table;
    struct buf b = {0};
    forget_asking(t);
    *(t->asking = malloc(sizeof *t->asking)) = (struct asking){a};
    raw(&b, "\x83", 1), cbor_text(&b, t->id, strlen(t->id)), cbor_count(&b, VISIT_AFTER_MS), sealed(&b, "store", a, VISIT_AFTER_MS);
    post(TO_WATCHER, (rk_str){0}, "_store", (uint8_t *)b.p, b.n, after_ms, answered, t->asking), free(b.p);
}
static void seen_do(struct actor *a, struct watched_do d) {
    struct table *t = a->table;
    if (d.store) ask_watcher(a, 0);
    if (d.remove) {
        struct buf b = {0};
        raw(&b, "\x83", 1), cbor_text(&b, t->id, strlen(t->id)), cbor_count(&b, d.remove), sealed(&b, "remove", a, d.remove);
        post(TO_WATCHER, (rk_str){0}, "_remove", (uint8_t *)b.p, b.n, 0, 0, 0), free(b.p);
    }
    if (d.set) on_alarm_set(t->d), pump(a);
}
static void visited(struct actor *a) { // once the rows are read it is known whether anything is open
    struct table *t = a->table;
    if (!t->visit || t->phase != READY) return;
    int64_t nr = t->visit;
    t->visit = 0, seen_do(a, watched_visit(&t->seen, nr, nothing_open(t)));
}
// ---- requests to other actors. What is sent is read from the committed row, each time
struct sending { struct actor *a; struct kept *e; int tries; };
static void heard(void *, int, const uint8_t *, size_t);
static void send_request(struct sending *s, u after_ms) {
    struct asked x;
    struct request q;
    if (!asked_read(&s->e->row.text[C_PLACE], &x) || request_read(x.request, &q)) return; // does not happen: it was checked when it was read
    struct buf b = {0};
    request_args(&b, &q, x.child, &s->a->owner);
    char *action = strndup(q.action.ptr, q.action.len);
    post(TO_NAMED, q.whom, action, (uint8_t *)b.p, b.n, after_ms, heard, s), free(b.p), free(action);
}
static void stop_sending(struct kept *e) { if (e->sending) post_drop(e->sending), free(e->sending), e->sending = 0; }
static void heard(void *me, int ok, const uint8_t *p, size_t n) {
    struct sending *s = me;
    struct actor *a = s->a;
    struct kept *e = s->e;
    struct buf b = {0};
    int how = ok ? reply_read(p, n, &b) : 0;
    a->busy++;
    if (how) {
        struct asked x;
        if (asked_read(&e->row.text[C_PLACE], &x)) {
            char child[CHILD + 1] = "";
            memcpy(child, x.child.ptr, CHILD);
            free(e->said.p), e->said = b, b = (struct buf){0};
            on_answer(a->table->d, e->number, child, how == 1 ? "v" : 0, how == 2 ? "f" : 0), pump(a);
        }
    } else send_request(s, (100ull << (s->tries < 7 ? s->tries++ : 7)) + arc4random() % 100); // silence is no failure: the same bytes again
    free(b.p), settled(a);
}
static void commit(struct actor *a, struct todo *x) {
    struct table *t = a->table;
    struct change *c = &x->c;
    struct kept *e = kept_find(t, c->call);
    t->ticket = x->n;
    if (c->kind == ACCEPTED) {
        struct want *w = t->wants;
        while (w && !(w->kind == SEND && !strcmp(w->number, c->call) && !strcmp(w->input, c->input))) w = w->next;
        if (!w) { on_unknown(t->d, x->n); return; } // does not happen: an accept is only asked for by a waiting caller
        if (!e) e = kept_new(t, c->call);
        struct line *n = &e->next;
        uint8_t h[32];
        for (int i = 0; i < 32; i++) sscanf(w->input + 2 * i, "%2hhx", h + i);
        put(&n->text[C_NUMBER], e->number, strlen(e->number)), put(&n->text[C_INPUT], h, 32), put(&n->text[C_OWNER], &a->owner, 32), put(&n->text[C_BUILD], place_build(), 16);
        put(&n->text[C_PLACE], w->start.p, w->start.n); // the start of a computer, before its first save
        n->n[C_LIFE] = t->life, n->n[C_ACCEPTED] = n->n[C_SAVED] = wallclock();
        finish_line(e);
    } else if (c->kind == END) {
        if (e->early) { // it is in the database since the last write
            e->early = 0;
            on_committed(t->d, x->n, 0);
            return;
        }
        if (!strcmp(c->fault ? c->fault : "", DAMAGED_FAULT)) e->failed = 1, put(&e->out[1], "call", 4), put(&e->out[2], "damaged", 7), put(&e->out[3], "the saved call was damaged; its earlier writes stay", 51);
        after(t, e, 1), end_line(e), finish_line(e);
    } else if (c->kind == WAIT) {
        struct line *n = after(t, e, 1);
        n->n[C_DUE] = e->k->due;
        place_save(e->k, n->n[C_STEP], n->n[C_DUE], 0, &n->text[C_PLACE]);
        finish_line(e);
    } else if (c->kind == OUTGOING) { // the request and the place are one row: neither is there without the other
        struct line *n = after(t, e, 1);
        struct buf place = {0};
        n->n[C_DUE] = c->dated ? wallclock() + c->wait : 0;
        place_save(e->k, n->n[C_STEP], n->n[C_DUE], 0, &place);
        asked_write(&n->text[C_PLACE], S(c->child), (rk_str){e->request.p, e->request.n}, &place), free(place.p);
        finish_line(e);
    } else if (c->kind == INCOMING) {
        struct call *k = computer(a, e);
        if (k->slot) not_later(k); // its deadline
        k->pend.n = 0;
        if (c->fault && !strcmp(c->fault, DEADLINE_FAULT)) failure(&k->pend, "call", "deadline", "the other actor has not answered in time; it may still do what it was asked");
        else raw(&k->pend, e->said.p, e->said.n);
        struct line *n = after(t, e, 1);
        place_save(k, n->n[C_STEP], 0, 1, &n->text[C_PLACE]);
        finish_line(e);
    }
    t->flying = e;
    u me = op_new(a, c->kind == SAVED ? O_BEGIN : O_ONE, 0);
    if (c->kind == SAVED ? rk_sql_begin_transaction(rt, a->h, 0, S("step"), me, 0) : c->kind == ACCEPTED ? insert(t, a, e, me) : update(t, a, e, 0, me)) op_refused(me);
}
static void pump(struct actor *a) {
    struct table *t = a->table;
    if (!t || t->pumping || !t->d) return;
    t->pumping = 1, a->calls++;
    int left = 0;
    for (struct todo *x; !left && !t->closing && (x = decide_next(t->d)); decide_done(x)) {
        struct kept *e = x->call ? kept_find(t, x->call) : 0;
        struct want *w = x->conn ? want_take(&t->wants, x->conn) : 0;
        switch (x->what) {
        case A_COMMIT: commit(a, x); break;
        case A_RUN: {
            struct call *k = computer(a, e);
            struct buf in = e->in;
            e->in = (struct buf){0}, e->run = x->n;
            if (e->early) on_effect(t->d, e->number, e->run, e->failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
            else go(k, in.p, in.n); // may end the call, and `k` with it
            free(in.p);
            break;
        }
        case A_KILL: if (e) drop_call(e); break;
        case A_REPLY:
            if (!w) break;
            if (x->value || (x->fault && (!strcmp(x->fault, "f") || !strcmp(x->fault, DAMAGED_FAULT)))) outcome(w, e->failed, e->out);
            else if (!strcmp(x->fault, GONE_FAULT)) gone(w);
            else if (!strcmp(x->fault, CONFLICT_FAULT)) reply_word(w, "conflict", "this number was used with another input; nothing was run"), want_done(w);
            else reply_word(w, "refused", "this actor is a copy and does not have this call; nothing was run"), want_done(w);
            break;
        case A_UNKNOWN:
            if (w && a->leaving) want_add(&t->late, w);
            else if (w) unknown(w);
            break;
        case A_WAKE_AT: {
            struct call *k = computer(a, e);
            k->due = k->wake = x->n, k->again = 0, k->at = AT_SLEEP;
            frozen(k, 1), later(k);
            break;
        }
        case A_REQUEST:
            if (e && !e->sending) *(e->sending = malloc(sizeof *e->sending)) = (struct sending){a, e}, send_request(e->sending, 0);
            break;
        case A_REQUEST_DONE:
            for (struct kept *i = t->kept; i; i = i->after) {
                struct asked q;
                if (i->sending && (!asked_read(&i->row.text[C_PLACE], &q) || !memcmp(q.child.ptr, x->child, CHILD))) stop_sending(i);
            }
            break;
        case A_THANKS: { // once. If it is lost, the other side keeps its answer
            struct buf whom = {0}, b = {0};
            if (from_text(&whom, x->to)) thanks_args(&b, S(x->child), &a->owner), post(TO_NAMED, (rk_str){whom.p, whom.n}, "_thanks", (uint8_t *)b.p, b.n, 0, 0, 0);
            free(whom.p), free(b.p);
            break;
        }
        case A_REFUSE_ROW: fprintf(stderr, "one: saved call %s refused: damaged\n", x->call); break;
        case A_SET_ALARM:
            t->wants_job = 1;
            if (set.watcher) seen_do(a, watched_alarm(&t->seen));
            need_job(a);
            break;
        case A_DROP_ALARM: if (set.watcher) seen_do(a, watched_idle(&t->seen)); break; // the job goes when it fires and calls_open says no
        case A_REOPEN: case A_GONE: case A_EMPTY: left = x->what; break;
        default: break; // A_FORGET_AT: sweep
        }
    }
    t->pumping = 0;
    if (left || t->closing) {
        if (left == A_EMPTY) for (struct entry *r = t->d->rows; r; r = r->next) count.handed_on += r->mine && !over(r);
        shut(a);
        if (left == A_REOPEN && !a->stopping && !a->leaving) opening(a, 1);
    } else if (t->d)
        for (struct kept *e = t->kept, *n; e; e = n) { // what has ended is in the database; memory is for open calls
            struct entry *r = decide_find(t->d, e->number);
            n = e->after;
            if (e != t->flying && (!r || over(r) || !r->mine)) decide_drop(t->d, e->number), kept_drop(t, e);
        }
    a->calls--, actor_gone(a);
}
void calls_job(struct actor *a, int ok) {
    struct table *t = a->table;
    if (!t || !t->wants_job) return;
    t->wants_job = 0;
    if (ok && set.watcher) seen_do(a, watched_job(&t->seen));
    else if (ok) on_alarm_set(t->d), pump(a);
    else if (t->pumping) t->closing = 1;
    else shut(a); // nothing was accepted, and nothing can be now
}

// ---- requests
static void begin(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (w->kind == THANKS) { // the asker has saved this answer: it goes, the number stays
        rk_sql_value v[2] = {{.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)w->number, strlen(w->number)}}, {.kind = RK_SQL_INTEGER, .integer = t->life}};
        u me = op_new(a, O_THANKS, w);
        if (rk_sql_execute(rt, a->h, S("UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                       "WHERE number = ? AND state IN (1, 2) AND (SELECT life FROM _life) = ?"), v, 2, me, 0)) op_refused(me);
        return;
    }
    struct entry *r = decide_find(t->d, w->number);
    if (w->kind == SEND || (r && !over(r))) {
        if (w->kind == PEEK) { reply_word(w, "running", "this call has not ended yet"), want_done(w); return; }
        want_add(&t->wants, w);
        sweep(a);
        on_ask(t->d, w->conn, w->number, w->kind == SEND ? w->input : r->input, from_actor(w->number) ? w->number : 0);
        pump(a);
        return;
    }
    rk_sql_value v = {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)w->number, strlen(w->number)}};
    u me = op_new(a, O_LOOK, w);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE number = ?"), &v, 1, me, 0)) op_refused(me);
}
static void looked(struct actor *a, struct want *w, const rk_completion *c) { // for those who only fetch
    struct table *t = a->table;
    if (c->status || t->phase != READY) { unknown(w); return; }
    const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
    if (decide_find(t->d, w->number)) { begin(a, w); return; } // it was accepted meanwhile
    if (!q->row_count) { reply_word(w, "not_found", "no call with this number was accepted here"), want_done(w); return; }
    struct kept e = {.number = w->number};
    char input[65];
    line_read(&e.row, q->cells);
    struct entry r = known(a, &e, input);
    if (r.state == FORGOTTEN) gone(w);
    else if (r.state == DAMAGED) fprintf(stderr, "one: saved call %s refused: damaged\n", w->number), unknown(w);
    else if (!r.mine) reply_word(w, "refused", "this actor is a copy and does not have this call; nothing was run"), want_done(w);
    else if (r.state == ENDED) outcome(w, e.failed, e.out);
    else unknown(w);
    line_free(&e.row);
    for (int i = 0; i < 4; i++) free(e.out[i].p);
}
static void opened(struct actor *a, const rk_sql_result *q) {
    struct table *t = a->table;
    t->d = decide_new(), t->phase = READY;
    for (size_t i = 0; i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * C_ALL;
        char *number = strndup((const char *)v[C_NUMBER].bytes.ptr, v[C_NUMBER].bytes.len), input[65];
        struct kept *e = kept_new(t, number);
        free(number);
        line_read(&e->row, v);
        struct entry r = known(a, e, input);
        if (!r.mine) { kept_drop(t, e); continue; } // a copy stands still for what it inherited
        if (r.state != DAMAGED && !r.runnable) fprintf(stderr, "one: saved call %s refused: build %.16s, this server runs %s\n", e->number, e->row.text[C_BUILD].p, place_build());
        decide_row(t->d, r);
    }
    open_now(a);
    on_opened(t->d), pump(a);
    if (t->phase == READY) visited(a);
    for (struct want *w; t->phase == READY && (w = want_take(&t->early, 0));) begin(a, w);
}
static void enter(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (!t || a->stopping || (a->leaving && t->phase == CLOSED)) { unknown(w); return; }
    snprintf(w->conn, sizeof w->conn, "%llu", (unsigned long long)++t->conns);
    if (t->phase == READY) { begin(a, w); return; }
    want_add(&t->early, w);
    if (t->phase == CLOSED && !a->stopping) opening(a, 1);
}

// ---- the number in a request: the second argument of the action, {"frozen_call": "the number"}
static int option(const uint8_t *p, size_t n, const char *name, rk_str *out) { // is there `name`, and which text (empty: none)
    rk_str v;
    if (!cbor_field(p, n, name, &v)) return 0;
    if (!cbor_text_at((const uint8_t *)v.ptr, v.len, out)) out->len = 0;
    return 1;
}
static int good_number(rk_str s) { return s.len && s.len <= 200 && !memchr(s.ptr, 0, s.len); }
static void let_go(const rk_completion *c) {
    if (c->invocation) rk_actor_ctx_release(rt, c->invocation, 0);
    if (c->cancel) rk_cancel_token_release(rt, c->cancel, 0);
}
static void bad_seal(const rk_completion *c) { // without a mark: between servers it can mean that one does not have the new key yet
    rk_reply_error(rt, c->reply, S("call"), S("bad_seal"), S("only a server of this namespace may send this"), (rk_str){0}, 0), let_go(c);
}
int calls_action(const rk_completion *c, struct actor *a, const rk_ev_action *v) {
    const uint8_t *p = (const uint8_t *)v->args.ptr;
    size_t n = v->args.len;
    if (set.watcher && cbor_is(v->name, "_visit")) { // that it has started is most of it. The number says which row the watcher may drop
        static const uint8_t null = 0xf6;
        rk_str s = {0}, id = a->table && a->table->id ? S(a->table->id) : (rk_str){0};
        size_t k = n && p[0] == 0x82 ? cbor_skip(p + 1, n - 1, 0) : 0;
        int64_t nr = k ? cbor_number(p + 1, k) : -1;
        if (!k || !cbor_text_at(p + 1 + k, n - 1 - k, &s) || !seal_good(s, "visit", &a->owner, id, nr)) { bad_seal(c); return 1; }
        rk_reply_bytes(rt, c->reply, (rk_bytes){&null, 1}, 0), let_go(c);
        if (nr > 0 && a->table && !a->stopping) a->table->visit = nr, calls_woken(a), visited(a);
        return 1;
    }
    int kind = cbor_is(v->name, "_attach") ? ATTACH : cbor_is(v->name, "_peek") ? PEEK : cbor_is(v->name, "_thanks") ? THANKS : SEND, count = 0;
    rk_str number = {0};
    const uint8_t *arg[2] = {0};
    size_t len[2] = {0};
    if (n && p[0] >> 5 == 4) { // the arguments: an array
        int endless = p[0] == 0x9f;
        size_t all = cbor_skip(p, n, 0), at = 1;
        if (all && (p[0] & 31) >= 24 && !endless) at += 1u << ((p[0] & 31) - 24);
        while (all && count < 2 && at < all && !(endless && p[at] == 0xff)) arg[count] = p + at, at += len[count] = cbor_skip(p + at, n - at, 0), count++;
    }
    if (kind != SEND) {
        if (!count || !cbor_text_at(arg[0], len[0], &number)) number.len = 0;
    } else if (count < 2 || !option(arg[1], len[1], "frozen_call", &number)) return 0; // an ordinary call
    rk_str how = {0};
    int value = count == 2 && option(arg[1], len[1], "frozen_reply", &how) && cbor_is(how, "value");
    if (kind == THANKS && !(count == 2 && cbor_text_at(arg[1], len[1], &how) && number.len == CHILD && seal_good(how, "thanks", &a->owner, number, 0))) { bad_seal(c); return 1; }
    int asked = kind == SEND && option(arg[1], len[1], "frozen_seal", &how);
    if (asked) { // the seal is over the number and the input. So nobody can use the number of a request between actors before it comes
        struct request q = {.action = v->name, .args = {(const char *)arg[0], len[0]}};
        char both[CHILD + 1 + 65];
        if (number.len == CHILD) memcpy(both, number.ptr, CHILD), both[CHILD] = ' ', request_input(&q, both + CHILD + 1);
        if (number.len != CHILD || memcmp(number.ptr, ASKED, 4) || !seal_good(how, "ask", &a->owner, S(both), 0)) { bad_seal(c); return 1; }
    }
    if (!good_number(number) || (kind != THANKS && !asked && number.len >= 4 && !memcmp(number.ptr, ASKED, 4))) {
        reply_marked(c->reply, value, S("call"), S("bad_number"), S("a call number is a text of 1 to 200 bytes that does not begin with ask:; nothing was run"), "bad_number");
        let_go(c);
        return 1;
    }
    if (a->calls > set.actor_calls || a->bytes > (long)set.actor_bytes) { // without a mark: it says nothing about this number, and asking again is right
        rk_reply_error(rt, c->reply, S("wall"), S("too_many_calls"), S("this actor has as many calls as this server allows; ask again with this number"), (rk_str){0}, 0);
        let_go(c);
        return 1;
    }
    struct want *w = calloc(1, sizeof *w);
    w->a = a, a->calls++;
    w->kind = kind, w->value = value, w->number = strndup(number.ptr, number.len), w->reply = c->reply, w->inv = c->invocation, w->cancel = c->cancel;
    if (kind == SEND) {
        struct buf h = {0}, one = {0};
        uint8_t d[32];
        txt(&h, v->name.ptr, v->name.len), raw(&h, arg[0], len[0]); // the same bytes are the same input
        sha256(h.p, h.n, d), hex(d, w->input), free(h.p);
        raw(&one, "\x81", 1), raw(&one, arg[0], len[0]); // the program does not see the number
        bool fits = place_start(a, v->name, (rk_str){one.p, one.n}, v->has_scheduled_fire, &w->start);
        free(one.p);
        if (!fits) {
            reply_word(w, "too_large", "a call's input can have at most 65472 bytes with its names; nothing was run"), want_done(w);
            return 1;
        }
    }
    enter(a, w);
    return 1;
}

// ---- a call computes
void calls_write(struct call *k) { on_effect(k->a->table->d, k->kept->number, k->kept->run, (struct change){SAVED, .payload = "p"}), pump(k->a); }
void calls_wait(struct call *k) { on_effect(k->a->table->d, k->kept->number, k->kept->run, (struct change){WAIT, .payload = "p"}), pump(k->a); }
// It asks another actor: `bytes` as door 28 has them. Returns what is wrong with that; then nothing was asked.
const char *calls_ask(struct call *k, rk_str bytes) {
    struct kept *e = k->kept;
    struct table *t = k->a->table;
    struct request q;
    const char *bad = request_read(bytes, &q);
    if (bad) return bad;
    char child[CHILD + 1];
    struct buf to = {0};
    child_number(&k->a->owner, e->number, e->row.n[C_STEP] + 1, child), to_text(&to, q.whom);
    e->request.n = 0, raw(&e->request, bytes.ptr, bytes.len);
    on_effect(t->d, e->number, e->run, (struct change){OUTGOING, .payload = "p", .child = child, .to = to.p, .input = "i", .dated = q.deadline_ms > 0, .wait = q.deadline_ms * 1000000});
    free(to.p), pump(k->a);
    return 0;
}
void calls_due(struct call *k) {
    if (k->at == AT_COMPUTE) { // once more from its saved place, as the same run
        struct buf in = k->kept->in;
        k->kept->in = (struct buf){0}, go(k, in.p, in.n), free(in.p); // may end the call, and `k` with it
    } else on_due(k->a->table->d, k->kept->number, k->kept->row.n[C_STEP]), pump(k->a);
}
// What the call has saved is still right, so nothing is recorded: a new computer goes on from there after a pause. If that fails
// again and again, the actor stops: the row and the job stay, and callers hear "unknown".
void calls_broken(struct call *k) {
    struct kept *e = k->kept;
    struct actor *a = k->a;
    fprintf(stderr, "one: a computer failed; saved call %s goes on from its row\n", e->number);
    if (++e->broken >= MANY_DOUBTS) { stop(a, "the computers keep failing"); return; }
    e->k = 0;
    struct call *n = computer(a, e); // before the old one goes: it holds the actor here
    k->kept = 0, drop(k);
    n->at = AT_COMPUTE, n->wake = wallclock() + (25000000ull << (e->broken - 1)), frozen(n, 1), later(n);
}
static void take_outcome(struct kept *e, int failed, const struct buf *b) { // as `pend` holds it: the answer, or the three texts of an error
    e->failed = failed;
    if (!failed) { put(&e->out[0], b->p, b->n); return; }
    struct rd r = {b->p, 0, b->n};
    for (int i = 1; i < 4; i++) { rk_str s = rt_(&r); put(&e->out[i], s.ptr, s.len); }
}
void calls_over(struct call *k) {
    struct kept *e = k->kept;
    struct actor *a = k->a;
    take_outcome(e, k->failed, &k->pend);
    on_effect(a->table->d, e->number, e->run, k->failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
    pump(a);
}
// Does the call end right after this write? Then its outcome belongs into the same transaction. A copy of the computer runs
// on for one turn. If it has not ended then, the copy is thrown away and the call goes on after the commit.
static int ends_here(struct call *k, struct kept *e) {
    struct buf b = {0};
    int how = place_ahead(k, &b);
    if (how) take_outcome(e, how == 2, &b);
    free(b.p);
    return how;
}
static void leave_tx(struct call *k, int undo) {
    if (!k || !k->tx) return;
    if (undo) rk_sql_tx_rollback(rt, k->tx, 0, 0);
    rk_sql_tx_release(rt, k->tx, 0), k->tx = 0;
}
static void failed(struct actor *a) { // the commit on its way: nobody knows whether it happened
    struct table *t = a->table;
    t->flying = 0;
    on_unknown(t->d, t->ticket);
    if (++t->doubts < MANY_DOUBTS) pump(a);
    else stop(a, "the storage does not answer");
}
static void save(struct call *k) { // the statement was answered, in `ans`: the place after it, or already the outcome
    struct kept *e = k->kept;
    struct table *t = k->a->table;
    k->pend.n = 0, raw(&k->pend, ans.p, ans.n);
    e->early = k->tx && ends_here(k, e);
    struct line *n = after(t, e, e->early ? 2 : 1);
    if (e->early) end_line(e);
    else place_save(k, n->n[C_STEP], n->n[C_DUE], 1, &n->text[C_PLACE]);
    finish_line(e);
    u me = op_new(k->a, k->tx ? O_SAVE : O_ONE, 0); // a statement that failed is a step too: the program gets the same error again after a stop
    if (update(t, k->a, e, k->tx, me)) op_refused(me);
}
void calls_written(struct call *k, const rk_completion *c) {
    if (store_event(c, AT_STATEMENT) == EV_BROKEN) { leave_tx(k, 1), failed(k->a); return; } // not the statement's fault
    if (read_answer(c)) leave_tx(k, 1); // nothing of this transaction stays, also when its answer does not fit
    save(k);
}
static void begun(struct actor *a, const rk_op_result *r) { // the transaction is open: now the statement
    struct call *k = a->table->flying->k;
    k->tx = r->handle, k->at = AT_STATEMENT;
    enum event e = send_statement(k);
    if (e == EV_DONE) k->sent = 1;
    else {
        leave_tx(k, 1);
        if (e == EV_WRONG) save(k);
        else failed(a);
    }
}
static void committed(struct actor *a) {
    struct table *t = a->table;
    struct kept *e = t->flying;
    struct line l = e->row;
    e->row = e->next, e->next = l, e->broken = 0, t->flying = 0, t->doubts = 0;
    if (e->k && !e->row.n[C_DUE]) put(&e->in, e->k->pend.p, e->k->pend.n);
    else if (e->k) e->in.n = 0, num(&e->in, 0);
    on_committed(t->d, t->ticket, e->row.n[C_DUE]), pump(a);
}
static void written(struct actor *a, int what, const rk_completion *c, const rk_op_result *r, int rows) {
    struct table *t = a->table;
    struct kept *e = t->flying;
    struct call *k = e->k;
    if (what == O_SAVE && r && rows) {
        u me = op_new(a, O_COMMIT, 0);
        if (rk_sql_tx_commit(rt, k->tx, me, 0)) op_refused(me);
        return;
    }
    leave_tx(k, what == O_SAVE);
    if (!r) {
        if (what != O_SAVE || store_event(c, AT_SAVE) != EV_WRONG) { failed(a); return; }
        e->early = 0, read_answer(c), save(k); // the transaction is too large: the program hears it like any wrong statement
        return;
    }
    if (what != O_COMMIT && !rows) { t->flying = 0, on_fenced(t->d, t->ticket), pump(a); return; }
    int fresh = !e->row.text[C_NUMBER].n; // an accept
    if (fresh && !(r->sql->cells[C_LIFE].integer == t->life && r->sql->cells[C_STATE].integer == ROW_OPEN && !r->sql->cells[C_STEP].integer)) {
        char input[65]; // the number is taken: this is its row
        line_read(&e->row, r->sql->cells), t->flying = 0;
        on_found(t->d, t->ticket, known(a, e, input)), pump(a);
    } else committed(a);
}
static void again(struct actor *a) { // the start of a life is in doubt. Those who wait stay
    if (++a->table->doubts < MANY_DOUBTS && !a->ended && !a->stopping) opening(a, 1);
    else stop(a, "the storage does not answer");
}
static void read_rows(struct actor *a) {
    u me = op_new(a, O_ROWS, 0);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE state NOT IN (1, 2, 3) ORDER BY saved, number"), 0, 0, me, 0)) op_refused(me);
}
struct actor *calls_actor(u user_data) { return ((struct op_ *)(user_data & ~1ull))->a; }
void calls_done(const rk_completion *c) {
    struct op_ *p = (struct op_ *)(c->user_data & ~1ull), o = *p;
    free(p);
    struct actor *a = o.a;
    struct table *t = a->table;
    const rk_op_result *r = c->status ? 0 : c->payload;
    int rows = r && r->kind == RK_OP_SQL_RESULT ? r->sql->row_count : 0;
    if (o.what == O_LOOK) looked(a, o.w, c);
    else if (o.what == O_THANKS) { static const uint8_t null = 0xf6; rk_reply_bytes(rt, o.w->reply, (rk_bytes){&null, 1}, 0), want_done(o.w); }
    else if (o.epoch != t->epoch) {
        if (o.what == O_BEGIN && r) {
            if (!a->ended) rk_sql_tx_rollback(rt, r->handle, 0, 0);
            rk_sql_tx_release(rt, r->handle, 0);
        }
    } else if (o.what == O_LIFE) {
        if (!r) again(a);
        else if (!rows) open_now(a), shut(a); // a newer start of the actor has it
        else {
            t->life = r->sql->cells[0].integer;
            if (!sweep(a)) read_rows(a);
        }
    } else if (o.what == O_ROWS) {
        if (r) opened(a, r->sql);
        else again(a);
    } else if (o.what == O_BEGIN) {
        if (r) begun(a, r);
        else failed(a);
    } else if (o.what == O_SWEEP) {
        if (t->phase == OPENING) read_rows(a); // as part of the start, so that the job's action finds nothing under way
    } else written(a, o.what, c, r, rows);
    a->calls--, actor_gone(a);
}
