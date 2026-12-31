// The shell around decide.c: carries out its actions with Rivet's interface, and tells it what became of them.
// The table, its transactions and the names of the reserved actions are described in calls/README.md.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "admin.h"
#include "ahead.h"
#include "answer.h"
#include "calls.h"
#include "cbor.h"
#include "clock.h"
#include "decide.h"
#include "letter.h"
#include "other.h"
#include "place.h"
#include "row.h"
#include "plan.h"
#include "planned.h"
#include "post.h"
#include "watch.h"
#include "dispatch.h"
#include "images.h"
#include "life.h"
#include "queue.h"
#include "settings.h"
#include "store.h"
#include "walls/sha256.h"
#define COLS "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended, seal"
enum { C_NUMBER, C_INPUT, C_OWNER, C_STATE, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_BUILD, C_ACCEPTED, C_SAVED, C_ENDED, C_SEAL, C_ALL };
enum { ROW_OPEN, ROW_ANSWERED, ROW_FAILED, ROW_FORGOTTEN, ROW_PLANNED }; // `state` in the database
enum { O_LIFE = 1, O_ROWS, O_SWEEP, O_LOOK, O_ONE, O_BEGIN, O_SAVE, O_COMMIT, O_THANKS, O_KNOWN, O_PLANNED, O_ENDING };
#define BY_OPERATOR "ended_by_operator"
enum { NEEDED_AFTER_MS = 600000, NEEDED_MOST_MS = 86400000 }; // when an actor that asked is asked whether it still needs an old answer, and the longest pause
enum { MANY_DOUBTS = 7 }; // so many commits in a row whose result nobody knows: the actor stops, and starts again
static bool over(struct entry *r) { return r->state == ENDED || r->state == FORGOTTEN; }
void calls_tables(struct type *t) {
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _life (one INTEGER PRIMARY KEY CHECK (one = 1), life INTEGER NOT NULL, who BLOB NOT NULL)");
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _calls (number TEXT PRIMARY KEY, input BLOB NOT NULL, owner BLOB NOT NULL, state INTEGER NOT NULL, "
                          "step INTEGER NOT NULL, due INTEGER NOT NULL, place BLOB, answer BLOB, fault_group TEXT, fault_code TEXT, fault_message TEXT, "
                          "life INTEGER NOT NULL, build TEXT NOT NULL, accepted INTEGER NOT NULL, saved INTEGER NOT NULL, ended INTEGER NOT NULL, seal BLOB)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_open ON _calls (state) WHERE state NOT IN (1, 2, 3)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_kept ON _calls (ended) WHERE state IN (1, 2)");
    // Who waits for the answers to requests of other actors. A row goes with its answer.
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _askers (number TEXT PRIMARY KEY, whom TEXT NOT NULL, call TEXT NOT NULL, again INTEGER NOT NULL, pause INTEGER NOT NULL)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_planned ON _calls (due, number) WHERE state = 4");
    // The ID of the actor that an open call asks by its name, once that has said it. A row goes some time after its call.
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _known (call TEXT PRIMARY KEY, child TEXT NOT NULL, whom TEXT NOT NULL)");
}
#define OLD_KNOWN "DELETE FROM _known WHERE call NOT IN (SELECT number FROM _calls WHERE state NOT IN (1, 2, 3)) AND (SELECT life FROM _life) = ?"
// One row, as it is in the database or will be. Empty texts and blobs are saved as NULL.
struct line { struct buf text[C_ALL]; int64_t n[C_ALL]; char blob, no_step; }; // as it was read: its number was a blob, its step no number
static const char IS_TEXT[C_ALL] = {[C_NUMBER] = 1, [C_GROUP] = 1, [C_CODE] = 1, [C_MESSAGE] = 1, [C_BUILD] = 1}, IS_BLOB[C_ALL] = {[C_INPUT] = 1, [C_OWNER] = 1, [C_PLACE] = 1, [C_ANSWER] = 1, [C_SEAL] = 1};
// How the log names a call: whoever reads a log may not learn the number, which fetches the answer and cancels the call.
static const char *in_log(const char *number) {
    static char out[13];
    uint8_t h[32];
    sha256(number, strlen(number), h);
    for (int i = 0; i < 6; i++) snprintf(out + 2 * i, 3, "%02x", h[i]);
    return out;
}
static void put(struct buf *b, const void *p, size_t n) { b->n = 0, raw(b, p, n); }
static void line_free(struct line *l) { for (int i = 0; i < C_ALL; i++) free(l->text[i].p); }
// The seal covers every other column. With FROZEN_KEY only a server can make it (docs/seal.md). Without one it is a plain sum: that
// notices damage, but not somebody who computes a new one.
static struct piece sealed_text(struct line *l) {
    static struct buf b;
    b.n = 0;
    for (int i = 0; i < C_SEAL; i++) if (IS_TEXT[i] || IS_BLOB[i]) txt(&b, l->text[i].p, l->text[i].n); else num(&b, l->n[i]);
    return (struct piece){b.p, b.n};
}
static void seal_line(struct line *l) { // its owner is there already
    uint8_t s[SEAL_BYTES];
    struct piece t = sealed_text(l);
    if (row_keys.n) seal_make(&row_keys, SEAL_CALL, l->text[C_OWNER].p, &t, 1, s);
    else sha256(t.p, t.n, s);
    put(&l->text[C_SEAL], s, row_keys.n ? SEAL_BYTES : 32);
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
    const char *stays; // its row cannot be judged here: of a kind that this server does not know, or under another key (calls/README.md). And why
    int early;         // its end is in the commit of its last write, also one on its way
    int rests;         // the wait after its last write is in that commit
    int by_operator;   // who ends it, when its end was not its own
    struct buf out[4]; // its end: answer, or group, code, message
    int failed;
    struct buf request;      // what its computer asks of another actor, or the event that it makes, until that is saved
    int event;               // it is an event
    struct buf said;         // the other actor's reply, as the computer will get it, until that is saved
    struct sending *sending; // the saved request is under way
    char *whom, whose[CHILD + 1]; // the ID of the actor that has the request `whose`, or 0
    long counted; // of its actor's `bytes`
    struct name name;
    struct kept *look; // the next in the table's `look`
    int looked;        // it is in there
};
enum { SEND, ATTACH, PEEK, THANKS, NEEDED, CANCEL, ENDING };
struct want { // somebody who waits for a reply
    char conn[24], input[65], *number;
    int kind, value; // value: the outcome is told as a value, also an error
    int sealed;      // it came from a server: `letter` seals the reply
    struct letter letter;
    char *from, *call; // SEND between actors: the asker's ID and its call. NEEDED: the ID of who asks, and the request it asks about
    struct ask *ender; int64_t step; // ENDING: the operator who ends a call, and the step at which it was shown. It gets no answer of the call
    struct actor *a; // counts as one of its calls
    u reply, inv, cancel;
    u came;         // for the line of an actor whose actions take turns
    int turn, looks_first; // turn: it has its turn, or needs none. looks_first: counted in `turn_looks`
    u until; // Rivet has told it by then that its time is over, so nobody is there any more. 0: never
    struct buf start; // what its call begins with. Nobody needs it once a call with this number is open here
    long counted;     // of its actor's `bytes`
    struct name name;
};
struct table {
    struct actor *a;
    struct decide *d;
    enum { CLOSED, OPENING, READY } phase;
    int64_t life, epoch, ticket;
    u conns, swept;
    int pumping, closing, doubts, wants_job, cut;
    int refusals;    // so many requests in a row that the storage did not carry out
    u start;         // Rivet waits for this reply until the rows are read
    uint8_t who[16]; // this start of the actor
    struct names kept;          // struct kept, by number. The lists of struct want below have their numbers too
    struct kept *flying, *look; // flying: the call of the commit on its way. look: those that may be over by now, see pump()
    struct names wants, early;  // early: requests that came before the rows were read
    struct watched seen;      // what the watcher knows of this actor (watch.h)
    struct asking *asking;    // our request to be stored that is on its way
    int64_t visit;            // the watcher was here with this number, before the rows were read
    char *id;                 // our name for others
    // planned.h. first: when the next planned row is due, or 0. read: rows due up to here were read to start them. reading: they are on their way
    int64_t first, read;
    int64_t begun, asked, added; // so many planned calls have saved something, now and when the read was sent. added: the earliest planned since then
    struct buf others;        // the owners of planned rows that are another actor's (planned_look)
    int reading;
    struct call timer;        // for `first`. No call of the actor: it holds nothing back, neither its sleep nor the end of the repeating job
    struct names ends;          // who wants a call to end, until nothing of it is on its way
    struct names looks;         // who fetches from the database, and waits for its turn
    int looking, lining, cancels; // so many of them ask it now. lining: the line moves on already. cancels: so many are here
    struct names turns;         // new calls that wait for their turn (one_at_a_time): nothing of them is written
    int turn_looks;             // so many requests ask whether their number is new, before they wait there
    bool all_ended;             // when the table was closed no call was open, and nothing was on its way
    struct call patience;       // when somebody who waits is let go. Like `timer` no call of the actor
    struct names late;          // told "unknown" when the actor leaves, but only when the storage owes it nothing: they hold it here
};
#define KEPT(n) MEMBER(struct kept, name, n)
#define WANT(n) MEMBER(struct want, name, n)
// ---- the saved form of a call that has not ended: its place, and while it asks another actor the request in front of it (other.h)
static struct buf place_of(struct line *l) {
    struct asked x;
    struct event_ v;
    return asked_read(&l->text[C_PLACE], &x) ? x.place : event_read(&l->text[C_PLACE], &v) ? v.place : l->text[C_PLACE];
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
// Rivet did not even take a request, because too many of this actor's are waiting (docs/many-calls.md). Nothing happened, and nothing is
// broken: the same request again after a pause, as if it had been on its way all the time. It never counts as a doubt, and there is no
// limit: a place becomes free whenever a request before it is answered. Inside a transaction this does not happen. The other requests of
// the table may get lost: they are asked again anyway (O_SWEEP, O_THANKS, NEEDED), or only spare the next life a question (O_KNOWN).
struct full { struct call timer; struct op_ o; };
static struct kept full; // tells calls_due whose time it is
static u longer(int before) { return 25ull << (before < 6 ? before : 6); } // 25 ms to 1.6 s
// The storage has too much to do, or gave up before it began: this did not happen either, and the same request again is right (docs/rivet-errors.md).
// If that were wrong, nothing would break: each write names the step it goes on from, so a second one finds no row.
// An actor that has to leave does not wait for that any longer than for its calls: then it is a doubt like any other, and after a few of
// them the actor stops by itself. Otherwise Rivet would cut it off, and nobody would hear anything.
static int not_done(struct actor *a, const rk_completion *c) {
    if (a->leaving && now() - a->leaving >= set.finish_ns) return 0;
    if (c->status != RK_STATUS_ERROR || !c->error) return 0;
    rk_str g = rk_error_group(c->error), d = rk_error_code(c->error);
    return cbor_is(g, "sqlite") ? cbor_is(d, "storage_overloaded") || cbor_is(d, "storage_timeout") || cbor_is(d, "writer_busy") : cbor_is(g, "actor") && cbor_is(d, "overloaded");
}
static int put_off(struct op_ o, u pause_ms) {
    if (o.what == O_LOOK ? o.w->kind == NEEDED : o.epoch != o.a->table->epoch || (o.what != O_LIFE && o.what != O_ROWS && o.what != O_PLANNED && o.what != O_BEGIN && o.what != O_ONE)) return 0;
    struct full *f = calloc(1, sizeof *f);
    f->o = o, f->timer.a = o.a, f->timer.kept = &full, f->timer.wake = wallclock() + pause_ms * 1000000, later(&f->timer); // the request still counts as one of the actor's calls
    return 1;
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
static void reply_buf(u reply, const struct letter *l, struct actor *a, struct buf *b) {
    struct buf s = {0};
    if (l) letter_answer(&s, l, &a->owner, b), free(b->p), *b = s;
    rk_reply_bytes(rt, reply, (rk_bytes){(const uint8_t *)b->p, b->n}, 0), free(b->p);
}
static void reply_null(u reply, const struct letter *l, struct actor *a) { struct buf b = {0}; raw(&b, "\xf6", 1), reply_buf(reply, l, a, &b); }
static const struct letter *seal_of(struct want *w) { return w->sealed ? &w->letter : 0; }
static void reply_marked(u reply, struct want *w, int value, rk_str g, rk_str c, rk_str m, const char *word) {
    if (value) {
        struct buf b = {0};
        int named = w && w->sealed && !strcmp(word, "unknown") && w->a->table && w->a->table->id; // who asks again must meet this actor and no later one of the same name
        raw(&b, named ? "\xa5" : "\xa4", 1), cbor_pair(&b, "frozen_call", S(word)), cbor_pair(&b, "group", g), cbor_pair(&b, "code", c), cbor_pair(&b, "message", m);
        if (named) cbor_pair(&b, "frozen_id", S(w->a->table->id));
        reply_buf(reply, w ? seal_of(w) : 0, w ? w->a : 0, &b);
        return;
    }
    char x[60];
    snprintf(x, sizeof x, "{\"frozen_call\":\"%s\"}", word);
    rk_reply_error(rt, reply, g, c, m, S(x), 0);
}
static void reply_word(struct want *w, const char *code, const char *message) {
    if (w->kind == ENDING) { admin_ended(w->ender, code); return; }
    reply_marked(w->reply, w, w->value, S("call"), S(code), S(message), code);
}
// ---- what they hold (FROZEN_ACTOR_BYTES)
// The memory behind the texts, also what lies unused, or a caller could take more of it than we say. The computer of a call counts itself (frozen).
static void counts(struct actor *a, long *counted, long now) { a->bytes += now - *counted, *counted = now; }
static void want_counts(struct want *w) { counts(w->a, &w->counted, sizeof *w + w->start.cap); }
static void kept_counts(struct table *t, struct kept *e) { // after each change of its row
    long n = sizeof *e + e->in.cap + e->request.cap + e->said.cap;
    for (int i = 0; i < C_ALL; i++) n += e->row.text[i].cap + e->next.text[i].cap;
    for (int i = 0; i < 4; i++) n += e->out[i].cap;
    counts(t->a, &e->counted, n);
}
static void trim(struct buf *b) { if (b->n < b->cap && b->n) b->p = realloc(b->p, b->cap = b->n); } // it stays like this for as long as the call waits
static void start_done(struct want *w) { free(w->start.p), w->start = (struct buf){0}, want_counts(w); }
static void turn_looked(struct want *w) { if (w->looks_first) w->looks_first = 0, w->a->table->turn_looks--; }
static void want_done(struct want *w) {
    counts(w->a, &w->counted, 0), turn_looked(w);
    if (w->inv) rk_actor_ctx_release(rt, w->inv, 0);
    if (w->cancel) rk_cancel_token_release(rt, w->cancel, 0);
    if (w->kind == CANCEL && w->a->table) w->a->table->cancels--;
    w->a->calls--, actor_gone(w->a);
    free(w->start.p), free(w->number), free(w->from), free(w->call), free(w);
}
static void unknown(struct want *w) { reply_word(w, "unknown", "not known now; ask again with this number"), want_done(w); }
static void gone(struct want *w) { reply_word(w, w->kind == ENDING ? "changed" : "gone", "this call has ended, and its answer is no longer kept"), want_done(w); }
static void outcome(struct want *w, int failed, const struct buf *o) {
#define T_(b) ((rk_str){(b).p, (b).n})
    if (w->kind == ENDING) { reply_word(w, failed && o[2].n == strlen(BY_OPERATOR) && !memcmp(o[2].p, BY_OPERATOR, o[2].n) ? "ended" : "changed", 0), want_done(w); return; } // else it has ended by itself
    if (failed) reply_marked(w->reply, w, w->value, T_(o[1]), T_(o[2]), T_(o[3]), "failed");
    else if (w->value) {
        struct buf b = {0};
        raw(&b, "\xa2", 1), cbor_pair(&b, "frozen_call", S("answered")), cbor_text(&b, "value", 5);
        if (o[0].n) raw(&b, o[0].p, o[0].n); else raw(&b, "\xf7", 1); // the answer is CBOR already; nothing is `undefined`
        reply_buf(w->reply, seal_of(w), w->a, &b);
    }
    else rk_reply_bytes(rt, w->reply, (rk_bytes){(const uint8_t *)o[0].p, o[0].n}, 0);
    want_done(w);
}
static struct want *want_take(struct names *l, const char *number, const char *conn) { // who asked for this number under this name, or the first of all
    struct name *n = conn ? names_find(l, number) : l->first;
    while (n && conn && strcmp(WANT(n)->conn, conn)) n = names_again(n);
    if (n) names_drop(l, n);
    return WANT(n);
}
static void want_add(struct names *l, struct want *w) { names_add(l, &w->name, w->number); }

// ---- who waits (docs/callers-judged.md)
// Somebody who waits takes one of the actor's places, and one small request is enough for that. So nobody keeps it for longer than
// Rivet lets an action take: then Rivet has answered already. At one call no more than MOST_WAIT wait, whoever they are. And no more than
// MOST_LOOK ask the database at the same time for the answer of a call that is over: the others stand in a line, or they would fill Rivet's queue.
enum { MOST_WAIT = 100, MOST_LOOK = 32, MOST_CANCEL = 16 };
static struct kept patience; // tells calls_due whose time it is
static void be_patient(struct actor *a, struct want *w) { // w has begun to wait
    struct table *t = a->table;
    if (!w->until || (t->patience.slot && t->patience.wake <= w->until)) return;
    if (t->patience.slot) not_later(&t->patience);
    t->patience.a = a, t->patience.kept = &patience, t->patience.wake = w->until, later(&t->patience);
}
static int crowded(struct table *t, const char *number) {
    int n = 0;
    for (struct name *w = names_find(&t->wants, number); w && n < MOST_WAIT; w = names_again(w)) n++;
    return n == MOST_WAIT;
}
static void too_many(struct want *w) { // without a mark: it says nothing about this number, and asking again is right
    rk_reply_error(rt, w->reply, S("wall"), S("too_many_calls"), S("too many wait for this call already; ask again with this number"), (rk_str){0}, 0), want_done(w);
}
static void let_wait_no_longer(struct actor *a) {
    struct table *t = a->table;
    u now = wallclock(), next = 0;
    a->calls++;
    for (struct name *n = t->wants.first, *after; n; n = after) {
        struct want *w = WANT(n);
        after = n->next;
        // Not yet accepted: the row is on its way, and it needs this request. That does not take long.
        if (w->until && w->until <= now && decide_waits(t->d, w->conn, w->number)) { names_drop(&t->wants, n), on_left(t->d, w->conn, w->number), unknown(w); continue; }
        if (w->until && (!next || w->until < next)) next = w->until;
    }
    for (struct name *n = t->looks.first, *after; n; n = after) {
        struct want *w = WANT(n);
        after = n->next;
        if (w->until && w->until <= now) { names_drop(&t->looks, n), unknown(w); continue; }
        if (w->until && (!next || w->until < next)) next = w->until;
    }
    for (struct name *n = t->turns.first, *after; n; n = after) { // nothing of it is written, so it never runs
        struct want *w = WANT(n);
        after = n->next;
        if (w->until && w->until <= now) { names_drop(&t->turns, n), unknown(w); continue; }
        if (w->until && (!next || w->until < next)) next = w->until;
    }
    // At most ten rounds in the time of an action, however many come one after the other.
    u pause = a->t->action_ms * 100000;
    if (next) t->patience.a = a, t->patience.kept = &patience, t->patience.wake = next > now + pause ? next : now + pause, later(&t->patience);
    a->calls--, actor_gone(a);
}

// ---- calls in memory
static struct kept *kept_find(struct table *t, const char *number) { return KEPT(names_find(&t->kept, number)); }
static void look_at(struct table *t, struct kept *e) { if (!e->looked) e->looked = 1, e->look = t->look, t->look = e; }
static void not_look(struct table *t, struct kept *e) { // the list is short: the calls of the last few commits, or at a start all that were read, once
    struct kept **p = &t->look;
    while (*p && *p != e) p = &(*p)->look;
    if (*p) *p = e->look;
    e->looked = 0;
}
static struct kept *kept_new(struct table *t, const char *number) {
    struct kept *e = calloc(1, sizeof *e);
    e->number = strdup(number), names_add(&t->kept, &e->name, e->number), look_at(t, e);
    return e;
}
static void drop_call(struct kept *e) { // its computer goes away; its row stays
    struct call *k = e->k;
    e->k = 0;
    if (k) k->kept = 0, drop(k);
}
static void stop_sending(struct kept *);
static void kept_drop(struct table *t, struct kept *e) {
    counts(t->a, &e->counted, 0);
    names_drop(&t->kept, &e->name);
    not_look(t, e);
    if (t->flying == e) t->flying = 0;
    drop_call(e), stop_sending(e), free(e->request.p), free(e->said.p), free(e->to.p), free(e->whom);
    line_free(&e->row), line_free(&e->next), free(e->in.p), free(e->number);
    for (int i = 0; i < 4; i++) free(e->out[i].p);
    free(e);
}
static struct call *computer(struct actor *a, struct kept *e) { // from its saved place, or a new one. Before the first save there is no computer yet: then the place is what a new one starts with
    if (e->k) return e->k;
    struct call *k = newcall(a, 0);
    k->kept = e, e->k = k, e->in.n = 0;
    place_program(k, &e->row.text[C_BUILD]); // also of a call that has not saved anything yet: it starts on the image that accepted it
    rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
    k->large = set.save_most && e->row.n[C_STEP] && e->row.text[C_PLACE].n > set.save_most;
    if (!e->row.n[C_STEP]) raw(&e->in, e->row.text[C_PLACE].p, e->row.text[C_PLACE].n);
    else { struct buf p = place_of(&e->row); place_resume(k, &p, e->row.n[C_STEP], e->row.n[C_DUE], &e->in); }
    return k;
}

// While a call waits for a time, its saved place would be in memory twice: in its row and as its computer. So the row in memory gives it
// up, but only if the computer gives exactly these bytes again. It has them back before the computer runs: then the row is what is left
// if the machine fails.
static void place_lend(struct table *t, struct kept *e) {
    struct buf again = {0}, *p = &e->row.text[C_PLACE];
    if (e->row.n[C_STATE] != ROW_OPEN || !e->row.n[C_DUE] || !p->n || asked_is(p)) return; // a request is sent again from its row
    place_save(e->k, e->row.n[C_STEP], e->row.n[C_DUE], 0, &again);
    if (again.n == p->n && !memcmp(again.p, p->p, p->n)) free(p->p), *p = (struct buf){0}, kept_counts(t, e);
    free(again.p);
}
static void place_back(struct table *t, struct kept *e) {
    struct buf *p = &e->row.text[C_PLACE];
    if (!e->k || p->n || e->row.n[C_STATE] != ROW_OPEN || !e->row.n[C_DUE]) return;
    place_save(e->k, e->row.n[C_STEP], e->row.n[C_DUE], 0, p), kept_counts(t, e);
}

// ---- rows
static void line_read(struct line *l, const rk_sql_value *v) {
    l->blob = v[C_NUMBER].kind == RK_SQL_BLOB, l->no_step = v[C_STEP].kind != RK_SQL_INTEGER;
    for (int i = 0; i < C_ALL; i++)
        if (IS_TEXT[i] || IS_BLOB[i]) put(&l->text[i], v[i].bytes.ptr, v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB ? v[i].bytes.len : 0);
        else l->n[i] = v[i].kind == RK_SQL_INTEGER ? v[i].integer : 0;
}
// What of a row this server does not know: another one wrote it, so nobody may end, change or run it here, or say what is in it. State
// and seal come before the sum, whose rule may be another one too. Whoever changes what a column means, or what the sum covers, must
// take a new state or a longer seal. A shorter one than 40 bytes, but the plain sum of 32, is no kind and never will be: it is damaged.
static const char *line_unknown(struct line *l) {
    if (l->n[C_STATE] < ROW_OPEN || l->n[C_STATE] > ROW_PLANNED) return "state";
    if (l->n[C_STATE] != ROW_FORGOTTEN && l->text[C_SEAL].n > SEAL_BYTES) return "kind_of_seal";
    return 0;
}
// Columns whose length is fixed have another one: the row is damaged, whatever the seal says and whether its key is here or not. And its
// number is one that a caller can use.
static bool line_cut(struct line *l) {
    struct buf *number = &l->text[C_NUMBER];
    return l->blob || !number->n || memchr(number->p, 0, number->n) || l->text[C_OWNER].n != 32 || l->text[C_BUILD].n != 16 || (l->text[C_INPUT].n && l->text[C_INPUT].n != 32);
}
// What the row is called in memory and in the log. A damaged number may look like that of another row: then it gets a name that no caller can use.
static char *line_name(const rk_sql_value *v) {
    const rk_sql_value *n = v + C_NUMBER;
    size_t len = n->kind == RK_SQL_TEXT || n->kind == RK_SQL_BLOB ? n->bytes.len : 0;
    if (n->kind == RK_SQL_TEXT && len && !memchr(n->bytes.ptr, 0, len)) return strndup((const char *)n->bytes.ptr, len);
    char *name = malloc(32 + 2 * len), *at = name + sprintf(name, DUE "damaged %s ", n->kind == RK_SQL_BLOB ? "blob" : "text");
    for (size_t i = 0; i < len; i++) at += sprintf(at, "%02x", n->bytes.ptr[i]);
    return name;
}
// Whether the seal is right. `stays`: this server cannot judge it, and why. Then nobody may change the row or hear what it says.
static int line_whole(struct actor *a, struct line *l, const char **stays) {
    struct buf *seal = &l->text[C_SEAL];
    struct piece t = sealed_text(l);
    uint8_t s[32];
    *stays = 0;
    if (seal->n == SEAL_BYTES) {
        enum seal_verdict v = seal_check(&row_keys, SEAL_CALL, a->owner.space, &t, 1, (uint8_t *)seal->p);
        if (v == SEAL_OTHER_KEY) *stays = "other_key";
        return v == SEAL_GOOD;
    }
    if (seal->n == 32 && row_keys.n && !row_unsealed) { *stays = "no_seal"; return 0; } // anybody can write such a row
    return seal->n == 32 && (sha256(t.p, t.n, s), !memcmp(seal->p, s, 32));
}
static rk_sql_value cell(struct line *l, int i) {
    if (i == C_NUMBER) return (rk_sql_value){.kind = l->blob ? RK_SQL_BLOB : RK_SQL_TEXT, .bytes = {(const uint8_t *)(l->text[i].p ? l->text[i].p : ""), l->text[i].n}};
    if (!IS_TEXT[i] && !IS_BLOB[i]) return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = l->n[i]};
    if (!l->text[i].n && i != C_INPUT && i != C_ANSWER && i != C_GROUP && i != C_CODE && i != C_MESSAGE) return (rk_sql_value){.kind = RK_SQL_NULL};
    if (!l->text[i].n && i != C_INPUT && l->n[C_STATE] != (i == C_ANSWER ? ROW_ANSWERED : ROW_FAILED)) return (rk_sql_value){.kind = RK_SQL_NULL};
    return (rk_sql_value){.kind = IS_TEXT[i] ? RK_SQL_TEXT : RK_SQL_BLOB, .bytes = {(const uint8_t *)(l->text[i].p ? l->text[i].p : ""), l->text[i].n}};
}
// What decide.c gets to know of a row.
static struct entry known(struct actor *a, struct kept *e, char input[65]) {
    struct line *l = &e->row;
    int64_t s = l->n[C_STATE] == ROW_PLANNED ? ROW_OPEN : l->n[C_STATE]; // it is only read when it is due
    int mine = l->text[C_OWNER].n == 32 && !memcmp(l->text[C_OWNER].p, &a->owner, 32), whole = line_whole(a, l, &e->stays);
    if (line_unknown(l)) e->stays = line_unknown(l), whole = 0;
    else if (line_cut(l)) e->stays = 0, whole = 0;
    int elsewhere = row_keys.n && l->text[C_OWNER].n == 32 && memcmp(l->text[C_OWNER].p, a->owner.space, 16); // the key belongs to a namespace, so this server says nothing about the seal
    int built = s == ROW_OPEN && mine && whole && place_runs(&l->text[C_BUILD]); // here, or its image is in the store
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
    struct event_ v;
    if (s == ROW_OPEN && mine && event_is(&l->text[C_PLACE])) {
        char number[CHILD + 1];
        child_number(&a->owner, e->number, l->n[C_STEP], number);
        if (!event_read(&l->text[C_PLACE], &v) || memcmp(v.number.ptr, number, CHILD)) why = "event";
    }
    if (!why && built && l->n[C_STEP] && (why = place_check(a, &l->text[C_BUILD], &place, l->n[C_STEP], l->n[C_DUE], &stays)) && stays) e->stays = !strcmp(why, "format") ? "place" : strcmp(why, "other_build") ? why : 0, built = 0, why = 0; // a later runner's form of a place
    if (!e->stays && !why && s == ROW_OPEN && mine && whole && l->n[C_STEP] && place_unknown(&place)) e->stays = "place", built = 0;
    struct entry r = {.call = e->number, .input = input, .step = l->n[C_STEP], .due = l->n[C_DUE], .mine = mine, .runnable = built, .payload = "p", .parent = from_actor(e->number) ? e->number : 0};
    *input = 0;
    if (l->text[C_INPUT].n == 32) hex((uint8_t *)l->text[C_INPUT].p, input);
    else if (!l->text[C_INPUT].n) r.input = 0; // cancelled before it came: whatever comes with this number is this call
    if (s == ROW_FORGOTTEN) r.state = FORGOTTEN;
    else if (elsewhere) r.state = OPEN, e->stays = 0;
    else if (e->stays) r.state = OPEN, r.due = 0, r.mine |= l->text[C_OWNER].n != 32; // an owner that is cut is nobody's: the row is named and keeps the job here
    else if (!whole || why) r.state = DAMAGED, r.mine = 1; // a damaged row does not say whose it is either
    else if (s == ROW_ANSWERED) r.state = ENDED, r.value = "v";
    else if (s == ROW_FAILED) r.state = ENDED, r.fault = "f";
    else if (asks) request_read(x.request, &q), to_text(&e->to, q.whom), r.state = ASKING, r.child = e->child, r.to = e->to.p, r.child_input = "i";
    else if (l->n[C_STATE] == ROW_PLANNED) r.state = OPEN, r.due = 0;
    else r.state = l->n[C_DUE] ? WAITING : OPEN;
    e->failed = s == ROW_FAILED;
    for (int i = 0; i < 4; i++) put(&e->out[i], l->text[C_ANSWER + i].p, l->text[C_ANSWER + i].n);
    return r;
}
static rk_sql_value text_(const char *s) { return (rk_sql_value){.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)s, strlen(s)}}; }
static rk_sql_value count_(int64_t n) { return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = n}; }
// The same question for a statement that changes rows without reading them: a plain sum and is that taken here, or a seal under one of our keys.
#define JUDGED "CASE length(seal) WHEN 32 THEN ? WHEN 40 THEN instr(?, substr(seal, 1, 8)) > 0 ELSE 0 END"
static rk_sql_value key_ids(uint8_t *out) {
    for (int i = 0; i < row_keys.n; i++) memcpy(out + i * SEAL_ID, row_keys.key[i].id, SEAL_ID);
    return (rk_sql_value){.kind = RK_SQL_BLOB, .bytes = {out, row_keys.n * SEAL_ID}};
}
static rk_status insert(struct table *t, struct actor *a, struct kept *e, struct want *w, u me) {
    rk_sql_value v[C_ALL + 1];
    for (int i = 0; i < C_ALL; i++) v[i] = cell(&e->next, i);
    v[C_ALL] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Looking and inserting are one statement. A row that is there comes back as it is.
    rk_str q = S("INSERT INTO _calls (" COLS ") SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE (SELECT life FROM _life) = ? "
                                      "ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING " COLS);
    if (!w->from) return rk_sql_execute(rt, a->h, q, v, C_ALL + 1, me, 0);
    // From another actor: with it, whom to ask later whether the answer is still needed. Not for a number that is known.
    rk_sql_value x[7] = {text_(e->number), text_(w->from), text_(w->call), count_(wallclock() / 1000000 + NEEDED_AFTER_MS), count_(NEEDED_AFTER_MS), count_(t->life), text_(e->number)};
    return rk_sql_execute_batch(rt, a->h, (rk_sql_statement[]){{S("INSERT INTO _askers (number, whom, call, again, pause) SELECT ?, ?, ?, ?, ? WHERE (SELECT life FROM _life) = ? "
                                                                  "AND NOT EXISTS (SELECT 1 FROM _calls WHERE number = ?) ON CONFLICT (number) DO NOTHING"), x, 7}, {q, v, C_ALL + 1}}, 2, me, 0);
}
static rk_status update_once(struct table *t, struct actor *a, struct kept *e, u tx, u me, int64_t later) { // later: not 0: only a planned one that is due after that
    static const int I[] = {C_STATE, C_BUILD, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_SAVED, C_ENDED, C_OWNER, C_SEAL};
    rk_sql_value v[19];
    for (int i = 0; i < 14; i++) v[i] = cell(&e->next, I[i]);
    v[14] = cell(&e->row, C_NUMBER), v[15] = cell(&e->row, C_STEP), v[16] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = e->row.no_step}, v[17] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Only from the place this call started from, only while it is open, only in the newest life. A step that is no number was read as 0: it
    // equals nothing, so it is asked for by its kind. Otherwise nobody could end such a row, and every life would stop at it.
    v[18] = count_(later);
#define UPDATE "UPDATE _calls SET state = ?, build = ?, step = ?, due = ?, place = ?, answer = ?, fault_group = ?, fault_code = ?, fault_message = ?, life = ?, saved = ?, ended = ?, owner = ?, " \
               "seal = ? WHERE number = ? AND (step = ? OR (? AND typeof(step) <> 'integer')) AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ?"
    rk_str q = later ? S(UPDATE " AND state = 4 AND due > ? RETURNING step") : S(UPDATE " RETURNING step");
    count.saves++, count.saved_bytes += e->next.text[C_PLACE].n;
    return tx ? rk_sql_tx_execute(rt, tx, q, v, 18, me, 0) : rk_sql_execute(rt, a->h, q, v, later ? 19 : 18, me, 0);
}
static void end_line(struct kept *);
static void finish_line(struct kept *);
// Rivet refuses the texts of a failure at once: it would each time, and the call could never end. So it ends without them, and the actor's
// other calls do not notice. What it wrote before stays. utf8_raw leaves no reason that is known (docs/rivet-errors.md, story 1).
static rk_status update(struct table *t, struct actor *a, struct kept *e, u tx, u me) {
    if (e->next.n[C_STATE] == ROW_OPEN) large_warn(e->next.text[C_PLACE].n);
    rk_status bad = update_once(t, a, e, tx, me, 0);
    if (bad != RK_STATUS_INVALID_ARG || e->next.n[C_STATE] != ROW_FAILED || a->ended) return bad;
    put(&e->out[1], "wall", 4), put(&e->out[2], "bad_error", 9), put(&e->out[3], "the call failed, and Rivet does not accept the text of its error", 64); // as in runner/dispatch.c
    end_line(e), finish_line(e);
    return update_once(t, a, e, tx, me, 0);
}
// The row after the next commit: a step further, nothing waits. The caller fills in the rest and seals it.
static struct line *after(struct table *t, struct kept *e, int steps) {
    struct line *n = &e->next;
    for (int i = 0; i < C_ALL; i++)
        if (i == C_PLACE || (i >= C_ANSWER && i <= C_MESSAGE)) n->text[i].n = 0;
        else if (IS_TEXT[i] || IS_BLOB[i]) put(&n->text[i], e->row.text[i].p, e->row.text[i].n);
        else n->n[i] = e->row.n[i];
    n->blob = e->row.blob, n->no_step = 0;
    n->n[C_STATE] = ROW_OPEN, n->n[C_STEP] += steps, n->n[C_DUE] = 0, n->n[C_LIFE] = t->life, n->n[C_SAVED] = wallclock();
    return n;
}
static void finish_line(struct kept *e) { seal_line(&e->next); }
static void end_line(struct kept *e) { // the end of the call: its outcome instead of its place
    struct line *n = &e->next;
    n->n[C_STATE] = e->failed ? ROW_FAILED : ROW_ANSWERED, n->n[C_ENDED] = n->n[C_SAVED];
    for (int i = 0; i < 4; i++) put(&n->text[C_ANSWER + i], e->out[i].p, !i == !e->failed ? e->out[i].n : 0);
}
static void end_by_operator(struct table *t, struct actor *a, struct kept *e) { // also a row that could not be judged: from here on this server answers for it
    struct line *n = &e->next;
    e->failed = 1, put(&e->out[1], "call", 4), put(&e->out[2], BY_OPERATOR, strlen(BY_OPERATOR)), put(&e->out[3], "an operator ended this call; its earlier writes stay", 52);
    put(&n->text[C_OWNER], &a->owner, 32);
    if (n->text[C_BUILD].n != 16) put(&n->text[C_BUILD], place_build(), 16);
    if (n->text[C_INPUT].n != 32) n->text[C_INPUT].n = 0;
}

// ---- carrying out what decide.c wants
struct asking { struct actor *a; struct letter letter; }; // 0: nobody waits for this answer any more
static void forget_asking(struct table *t) { if (t->asking) t->asking->a = 0; t->asking = 0; }
static void shut(struct actor *a) { // forgets everything in memory; who waits hears "unknown"
    struct table *t = a->table;
    if (t->d) t->all_ended = !(t->d->open || t->d->ticket || t->d->queue.n);
    forget_asking(t), t->seen = (struct watched){.ok = true};
    t->reading = 0, t->first = 0;
    if (t->timer.slot) not_later(&t->timer);
    if (t->patience.slot) not_later(&t->patience);
    t->closing = 0, t->epoch++, t->phase = CLOSED, t->flying = 0, t->wants_job = 0;
    t->look = 0;
    for (struct name *n; (n = t->kept.first);) kept_drop(t, KEPT(n));
    for (struct want *w; (w = want_take(&t->wants, 0, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->early, 0, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->ends, 0, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->looks, 0, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->turns, 0, 0));) unknown(w);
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
                                   "WHERE ? OR _life.life = ? OR _life.who = ? RETURNING life, max(1, (SELECT min(due) FROM _calls WHERE state = 4))"), v, 4, me, 0)) op_refused(me);
}
static void open_now(struct actor *a) { // the start is over
    u start = a->table->start;
    a->table->start = 0;
    if (start) rk_reply_unit(rt, start, 0), started(a);
}
void calls_opening(struct actor *a, u reply) {
    if (!a->table) a->table = calloc(1, sizeof *a->table), a->table->a = a, arc4random_buf(a->table->who, 16);
    a->table->start = reply, a->table->seen.ok = true;
    rk_buffer *id = 0;
    if ((set.watcher || letter_ready()) && !a->table->id && !rk_actor_ctx_actor_id(rt, a->h, &id, 0)) a->table->id = strndup((const char *)rk_buffer_bytes(id).ptr, rk_buffer_bytes(id).len);
    if (id) rk_buffer_free(id);
    opening(a, 0);
}
static void tell_late(struct table *t) { for (struct want *w; (w = want_take(&t->late, 0, 0));) unknown(w); }
void calls_closing(struct actor *a) { if (a->table) shut(a), tell_late(a->table), free(a->table->id), a->table->id = 0, free(a->table->others.p), a->table->others = (struct buf){0}; }
int calls_open(struct actor *a) {
    struct table *t = a->table;
    return t && (t->phase != READY || t->wants.n || t->flying || t->d->alarm != NO_ALARM || (t->first && t->first <= (int64_t)wallclock())); // `first` stays while its row is on the way
}
static void pump(struct actor *);
static void told_stays(struct kept *e) { static u n; fprintf(stderr, "one: saved call %s refused: %s; it stays as it is (%llu so far)%s\n", in_log(e->number), e->stays, (unsigned long long)++n, row_keys.n || strcmp(e->stays, "other_key") ? "" : ". No FROZEN_KEY is set here"); }
// ---- planned calls (planned.h)
// Rows of another actor, in a copy of its database, are not ours to start. But `owner = ?` in a query would also hide a row of ours whose
// owner is damaged, and nobody would ever hear of it. So the first such row is read and judged, and if it is right its owner is noted:
// `others`, 32 bytes each. From then on the queries leave out those, and nothing else.
#define NOT_OTHERS "NOT (length(owner) = 32 AND instr(?, owner) > 0)"
static rk_sql_value others(struct table *t) { return (rk_sql_value){.kind = RK_SQL_BLOB, .bytes = {(const uint8_t *)(t->others.p ? t->others.p : ""), t->others.n}}; }
static void other_owner(struct table *t, struct line *l) {
    for (size_t i = 0; i < t->others.n; i += 32) if (!memcmp(t->others.p + i, l->text[C_OWNER].p, 32)) return;
    raw(&t->others, l->text[C_OWNER].p, 32);
}
// Reads the rows that are due, and the next one after them, if the first is due by now. Otherwise the timer waits for it. A row stays
// as it is until the call saves something, so a stop before that only means that another life reads it.
static void planned_look(struct actor *a) {
    struct table *t = a->table;
    if (t->phase != READY || t->reading || !t->first || a->leaving) return;
    if (t->timer.slot) not_later(&t->timer);
    int64_t now = wallclock();
    if (a->t->turns && t->first <= now && !turn_free(a)) return; // calls_turn shows it
    if (t->first > now) {
        static struct kept clock; // tells calls_due whose time it is
        t->timer.a = a, t->timer.kept = &clock, t->timer.wake = t->first, later(&t->timer);
        return;
    }
    t->reading = 1, t->read = now, t->asked = t->begun, t->added = 0;
    rk_sql_value v[4] = {others(t), count_(now), count_(now), others(t)};
    u me = op_new(a, O_PLANNED, 0);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE state = 4 AND " NOT_OTHERS " AND due <= max(?, coalesce((SELECT min(due) FROM _calls WHERE state = 4 AND due > ? AND " NOT_OTHERS "), 0)) ORDER BY due, number"), v, 4, me, 0)) op_refused(me);
}
static void planned_came(struct actor *a, const rk_sql_result *q) {
    struct table *t = a->table;
    if (a->leaving) return; // nothing starts here any more. `reading` stays, so the repeating job does too
    t->reading = 0;
    // Rivet keeps no order between two requests, so the answer may be older than what is known here. A call that has saved something since,
    // and perhaps ended, may still wait in it, and would start twice. Then the rows are read again; each time a call has made progress.
    if (t->begun != t->asked) { planned_look(a); return; }
    t->first = t->added; // planned since then, so the answer may not know it
    a->calls++;
    int64_t epoch = t->epoch;
    for (size_t i = 0; i < q->row_count && epoch == t->epoch; i++) {
        const rk_sql_value *v = q->cells + i * C_ALL;
        if (v[C_DUE].kind == RK_SQL_INTEGER && v[C_DUE].integer > t->read) { if (!t->first || v[C_DUE].integer < t->first) t->first = v[C_DUE].integer; continue; }
        if (a->t->turns && !turn_free(a)) { if (!t->first || v[C_DUE].integer < t->first) t->first = v[C_DUE].integer; break; } // the others are due later, and wait for their turn
        char *number = line_name(v), input[65];
        if (!kept_find(t, number)) { // or it has started already and has not saved anything yet
            struct kept *e = kept_new(t, number);
            line_read(&e->row, v);
            struct entry r = known(a, e, input);
            kept_counts(t, e);
            if (!r.mine) { other_owner(t, &e->row), kept_drop(t, e), free(number); continue; } // a copy leaves it alone
            if (e->stays) told_stays(e);
            else if (r.state != DAMAGED) put(&e->row.text[C_BUILD], place_build(), 16), r.runnable = 1; // it has only its input so far: it starts on this server's own image
            on_planned(t->d, r), pump(a); // one that stays keeps the job, like an open one
        }
        free(number);
    }
    if (epoch == t->epoch) planned_look(a);
    a->calls--, actor_gone(a);
}
void planned_saved(struct actor *a, int64_t due) {
    struct table *t = a->table;
    due = due < 1 ? 1 : due;
    if (!t->first || due < t->first) t->first = due;
    if (t->reading && (!t->added || due < t->added)) t->added = due;
    planned_look(a);
}
int64_t planned_next(struct actor *a) { return a->table && a->table->phase == READY ? a->table->first : 0; }
void planned_number(const struct owner *o, const char *call, u own, u counter, char out[PLANNED_NUMBER + 1]) {
    struct buf b = {0};
    uint8_t h[32];
    raw(&b, o, sizeof *o), txt(&b, call, call ? strlen(call) : 0);
    if (!call || !*call) num(&b, own);
    num(&b, counter), sha256(b.p, b.n, h), free(b.p);
    memcpy(out, DUE, 4), hex(h, out + 4), out[PLANNED_NUMBER] = 0;
}
const char *planned_add(struct call *k, const struct planned *p, u user_data) {
    struct actor *a = k->a;
    struct table *t = a->table;
    const uint8_t *args = (const uint8_t *)p->args.ptr;
    if (p->number.len != PLANNED_NUMBER || memcmp(p->number.ptr, DUE, 4)) return "bad_number";
    if (!p->action.len || p->action.len > 200 || *p->action.ptr == '_' || !p->args.len || args[0] >> 5 != 4 || cbor_skip(args, p->args.len, 0) != p->args.len) return "bad_action";
    struct line n = {0};
    struct buf h = {0};
    uint8_t d[32];
    if (!place_start(a, p->action, p->args, 1, &n.text[C_PLACE])) { line_free(&n); return "too_large"; }
    txt(&h, p->action.ptr, p->action.len), raw(&h, p->args.ptr, p->args.len), sha256(h.p, h.n, d), free(h.p);
    put(&n.text[C_NUMBER], p->number.ptr, p->number.len), put(&n.text[C_INPUT], d, 32), put(&n.text[C_OWNER], &a->owner, 32), put(&n.text[C_BUILD], place_build(), 16);
    n.n[C_STATE] = ROW_PLANNED, n.n[C_DUE] = p->due < 1 ? 1 : p->due, n.n[C_LIFE] = t->life, n.n[C_ACCEPTED] = n.n[C_SAVED] = wallclock();
    seal_line(&n);
    rk_sql_value v[C_ALL];
    for (int i = 0; i < C_ALL; i++) v[i] = cell(&n, i);
    rk_status bad = rk_sql_tx_execute(rt, k->tx, S("INSERT INTO _calls (" COLS ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                                                   "ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING number"), v, C_ALL, user_data, 0);
    line_free(&n);
    return bad ? "storage" : 0;
}
bool planned_page(struct actor *a, int64_t after_due, rk_str after_number, int limit, u user_data) {
    int ready = a->table && a->table->phase == READY; // before that nobody knows the other owners, and a start looks at our own rows only. The table looks at the rest
    rk_sql_value mine = {.kind = RK_SQL_BLOB, .bytes = {(const uint8_t *)&a->owner, 32}}, v[5] = {ready ? others(a->table) : mine, count_(after_due), count_(after_due), {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)(after_number.len ? after_number.ptr : ""), after_number.len}}, count_(limit)};
    rk_str q = ready ? S("SELECT number, due FROM _calls WHERE state = 4 AND " NOT_OTHERS " AND (due > ? OR (due = ? AND number > ?)) ORDER BY due, number LIMIT ?")
                     : S("SELECT number, due FROM _calls WHERE state = 4 AND owner = ? AND (due > ? OR (due = ? AND number > ?)) ORDER BY due, number LIMIT ?");
    return !rk_sql_execute(rt, a->h, q, v, 5, user_data, 0);
}
bool planned_cancel(struct call *k, rk_str number, u user_data) { // a row that was read to start it counts as started, though it looks the same until the call saves something
    struct table *t = k->a->table;
    rk_sql_value v[4] = {count_(wallclock()), {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)number.ptr, number.len}}, count_(t->read), count_(t->life)};
    rk_str q = S("UPDATE _calls SET state = 3, step = step + 1, due = 0, place = NULL, seal = NULL, ended = ? WHERE number = ? AND state = 4 AND due > ? AND (SELECT life FROM _life) = ? RETURNING number");
    return !(k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, 4, user_data, 0) : rk_sql_execute(rt, k->a->h, q, v, 4, user_data, 0));
}
void calls_leave(struct actor *a) { // decide.c says when nothing computes and no commit is on its way: then A_EMPTY
    struct table *t = a->table;
    if (!t || t->pumping) return;
    for (struct want *w; (w = want_take(&t->turns, 0, 0));) want_add(&t->late, w); // nothing of them is written: they ask the next server
    if (t->phase == READY && !t->d->draining) t->cut = 0, on_drain(t->d, set.finish_ns), pump(a);
    else if (t->phase == READY && !t->cut && now() - a->leaving >= set.finish_ns) t->cut = 1, on_cut(t->d), pump(a);
    if (t->phase != CLOSED) return; // also a start under way is finished first
    if (a->calls == a->resting + (int)t->late.n) tell_late(t);
}
// Whether a call that was left for its image can go on now. It is checked like a row that was just read. If it turns out to be
// damaged, the table is read once more: a start is where such calls end.
static void images_back(struct actor *a) {
    struct table *t = a->table;
    int looked = 0, damaged = 0;
    for (struct name *n = t->kept.first, *after; n; n = after) {
        struct kept *e = KEPT(n);
        struct entry *r = decide_find(t->d, e->number);
        char input[65];
        after = n->next;
        if (!r || r->runnable || !r->mine || (r->state != OPEN && r->state != WAITING && r->state != ASKING)) continue;
        if (!looked++) images_look_again();
        struct entry new = known(a, e, input);
        if (new.state == DAMAGED) damaged = 1;
        else if (new.runnable) on_image_back(t->d, e->number);
    }
    if (damaged) shut(a), opening(a, 1);
    else pump(a);
}
void calls_woken(struct actor *a) { // open calls must not wait for a visitor
    if (!a->table || a->stopping || a->ended || a->leaving) return;
    if (a->table->phase == CLOSED) opening(a, 1);
    else if (a->table->phase == READY && !a->table->pumping) images_back(a);
}
// Limits for the records of failed and crashed calls without a number, a few at a time, so that no commit gets large. Without a limit nothing is sent.
static int limited(void) { return set.failed_ns || set.failed || set.crashed_ns || set.crashed; }
enum { CLEANS = 4 };
#define OLD(t, most) "DELETE FROM " t " WHERE id IN (SELECT id FROM " t " WHERE at <= ? ORDER BY at LIMIT " most ") AND (SELECT life FROM _life) = ?"
#define MANY(t, most) "DELETE FROM " t " WHERE id IN (SELECT id FROM " t " ORDER BY at DESC, id DESC LIMIT " most " OFFSET ?) AND (SELECT life FROM _life) = ?"
static int cleans(rk_sql_statement *s, rk_sql_value (*v)[2], u now, u life) {
    int n = 0;
    if (set.failed_ns && now > set.failed_ns) v[n][0] = count_(now - set.failed_ns), s[n++].sql = S(OLD("_frozen_failed", "500"));
    if (set.failed) v[n][0] = count_(set.failed), s[n++].sql = S(MANY("_frozen_failed", "500"));
    if (set.crashed_ns && now > set.crashed_ns) v[n][0] = count_(now - set.crashed_ns), s[n++].sql = S(OLD("_frozen_crashed", "10"));
    if (set.crashed) v[n][0] = count_(set.crashed), s[n++].sql = S(MANY("_frozen_crashed", "10")); // the setting may have been higher
    for (int i = 0; i < n; i++) v[i][1] = count_(life), s[i].params = v[i], s[i].param_count = 2;
    return n;
}
static int sweep(struct actor *a) { // answers that were kept long enough go; their numbers stay. 0: not now. Those for other actors stay until these have said thanks: whoever has not is asked
    struct table *t = a->table;
    u w = wallclock();
    if ((w <= keep_ns() && !limited()) || (t->swept && w - t->swept < 60000000000ull)) return 0;
    t->swept = w;
    int64_t ms = w / 1000000;
    uint8_t ids[SEAL_KEYS * SEAL_ID];
    rk_sql_value v[4] = {count_(w > keep_ns() ? w - keep_ns() : 0), count_(t->life), count_(!row_keys.n || row_unsealed), key_ids(ids)}, x[4] = {count_(ms), count_(NEEDED_MOST_MS), count_(set.asks ? ms : 0), count_(t->life)}, life = count_(t->life);
    rk_sql_statement s[CLEANS + 3];
    rk_sql_value old[CLEANS][2];
    int n = cleans(s, old, w, t->life);
    memcpy(s + n, (rk_sql_statement[]){{S("UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                   "WHERE state IN (1, 2) AND ended <= ? AND number NOT GLOB '" ASKED "*' AND (SELECT life FROM _life) = ? AND " JUDGED), v, 4}, {S(OLD_KNOWN), &life, 1},
                                   {S("UPDATE _askers SET again = ? + pause, pause = min(2 * pause, ?) WHERE number IN (SELECT number FROM _askers JOIN _calls USING (number) "
                                      "WHERE state IN (1, 2) AND again <= ? ORDER BY again LIMIT 20) AND (SELECT life FROM _life) = ? RETURNING number, whom, call"), x, 4}}, 3 * sizeof *s);
    u me = op_new(a, O_SWEEP, 0);
    if (rk_sql_execute_batch(rt, a->h, s, n + 3, me, 0)) op_refused(me); // what the last one returns is read
    return 1;
}
void calls_clean(struct actor *a) { if (limited() && a->table && a->table->phase == READY && !a->stopping && !a->ended && !a->leaving) sweep(a); }
static void ask_needed(struct actor *a, const rk_sql_result *q) { // is an old answer still needed? [its number, the call that asked, who has it]
    for (size_t i = 0; q && i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + 3 * i;
        struct buf b = {0};
        raw(&b, "\x83", 1), cbor_text(&b, (const char *)v[0].bytes.ptr, v[0].bytes.len), cbor_text(&b, (const char *)v[2].bytes.ptr, v[2].bytes.len), cbor_text(&b, a->table->id, strlen(a->table->id));
        letter_send(&a->owner, TO_ACTOR, (rk_str){(const char *)v[1].bytes.ptr, v[1].bytes.len}, "_needed", &b, 0, 0, 0, 0);
    }
}
static void thank(struct actor *a, enum post_to to, rk_str whom, const char *child) { // its answer is not needed here any more
    struct buf b = {0};
    raw(&b, "\x81", 1), cbor_text(&b, child, strlen(child)), letter_send(&a->owner, to, whom, "_thanks", &b, 0, 0, 0, 0);
}
// ---- the watcher's knowledge of this actor (watch.h decides). An alarm counts only when the watcher has our name.
static void ask_watcher(struct actor *, u);
enum { VISIT_AFTER_MS = 30000, ASK_AGAIN_MS = 2000, NOT_READY_MS = 1000 };
static void seen_do(struct actor *, struct watched_do);
static int nothing_open(struct table *t) { return t->phase == READY && t->d->alarm == NO_ALARM; }
static void answered(void *me, int ok, const uint8_t *p, size_t n) { // the row's number; 0: the watcher does not take actors yet
    struct asking *q = me;
    struct actor *a = q->a;
    rk_str body;
    int64_t nr = a && ok > 0 && letter_answered((rk_str){(const char *)p, n}, &q->letter, &a->owner, &body) ? cbor_number((const uint8_t *)body.ptr, body.len) : -1;
    free(q);
    if (!a) return;
    a->busy++, a->table->asking = 0;
    if (nr > 0) seen_do(a, watched_stored(&a->table->seen, nr, nothing_open(a->table)));
    // Still not stored: also after an answer that a visit has overtaken. It carries no newer number then, and does not count.
    if (!a->table->asking && watched_again(&a->table->seen).store) ask_watcher(a, nr > 0 ? 0 : nr ? ASK_AGAIN_MS : NOT_READY_MS + arc4random() % NOT_READY_MS);
    settled(a);
}
static void to_watcher(struct actor *a, const char *action, int64_t x, u after_ms, struct asking *q) { // [our name, a number]
    struct buf b = {0}, whom = {0};
    raw(&b, "\x82", 1), cbor_text(&b, a->table->id, strlen(a->table->id)), cbor_count(&b, x), post_watcher(&whom);
    letter_send(&a->owner, TO_WATCHER, (rk_str){whom.p, whom.n}, action, &b, after_ms, q ? answered : 0, q, q ? &q->letter : 0), free(whom.p);
}
static void ask_watcher(struct actor *a, u after_ms) {
    struct table *t = a->table;
    forget_asking(t);
    *(t->asking = malloc(sizeof *t->asking)) = (struct asking){a};
    to_watcher(a, "_store", VISIT_AFTER_MS, after_ms, t->asking);
}
static void seen_do(struct actor *a, struct watched_do d) {
    struct table *t = a->table;
    if (d.store) ask_watcher(a, 0);
    if (d.remove) to_watcher(a, "_remove", d.remove, 0, 0);
    if (d.set) on_alarm_set(t->d), pump(a);
}
static void visited(struct actor *a) { // once the rows are read it is known whether anything is open
    struct table *t = a->table;
    if (!t->visit || t->phase != READY) return;
    int64_t nr = t->visit;
    t->visit = 0, seen_do(a, watched_visit(&t->seen, nr, nothing_open(t)));
}
// ---- requests to other actors. What is sent is read from the committed row, each time
struct sending { struct actor *a; struct kept *e; int tries; struct letter letter; }; // the actor may not sleep meanwhile: every request has a deadline, so the call has a computer that waits for it. letter: of the last attempt; a reply to an earlier one does not count
static void heard(void *, int, const uint8_t *, size_t);
static const char *whom_of(struct kept *e, const char *child) { return e->whom && !memcmp(e->whose, child, CHILD) ? e->whom : 0; }
static void know(struct kept *e, rk_str child, rk_str id) {
    free(e->whom), e->whom = strndup(id.ptr, id.len);
    snprintf(e->whose, sizeof e->whose, "%.*s", CHILD, child.ptr);
}
// A name and a key outlive an actor. If it is destroyed and created again, the new one's empty table would run the request a second
// time. So whoever knows the ID asks only that, also after a start.
static void learn(struct sending *s, rk_str reply) {
    struct actor *a = s->a;
    struct asked x;
    rk_str v, id;
    if (!cbor_field((const uint8_t *)reply.ptr, reply.len, "frozen_id", &v) || !cbor_text_at((const uint8_t *)v.ptr, v.len, &id) || !id.len || id.len > 200 || memchr(id.ptr, 0, id.len)) return;
    if (!asked_read(&s->e->row.text[C_PLACE], &x) || whom_of(s->e, x.child.ptr)) return;
    know(s->e, x.child, id);
    rk_sql_value p[4] = {text_(s->e->number), text_(s->e->whose), text_(s->e->whom), count_(a->table->life)};
    u me = op_new(a, O_KNOWN, 0); // if this is lost, the next life has to learn it again
    if (rk_sql_execute(rt, a->h, S("INSERT INTO _known (call, child, whom) SELECT ?, ?, ? WHERE (SELECT life FROM _life) = ? ON CONFLICT (call) DO UPDATE SET child = excluded.child, whom = excluded.whom"), p, 4, me, 0)) op_refused(me);
}
static void send_request(struct sending *s, u after_ms) {
    struct asked x;
    struct request q;
    if (!asked_read(&s->e->row.text[C_PLACE], &x) || request_read(x.request, &q)) return; // does not happen: it was checked when it was read
    struct buf b = {0};
    request_body(&b, &q, x.child, S(s->a->table->id), S(s->e->number));
    char *action = strndup(q.action.ptr, q.action.len);
    const char *id = whom_of(s->e, x.child.ptr);
    letter_send(&s->a->owner, id ? TO_ACTOR : TO_NAMED, id ? S(id) : q.whom, action, &b, after_ms, heard, s, &s->letter), free(action);
}
static void stop_sending(struct kept *e) { if (e->sending) post_drop(e->sending), free(e->sending), e->sending = 0; }
static void heard(void *me, int ok, const uint8_t *p, size_t n) {
    struct sending *s = me;
    struct actor *a = s->a;
    struct kept *e = s->e;
    struct buf b = {0};
    rk_str body;
    static int told;
    int good = ok > 0 && letter_answered((rk_str){(const char *)p, n}, &s->letter, &a->owner, &body), how = good ? reply_read((const uint8_t *)body.ptr, body.len, &b) : 0;
    if (ok > 0 && !good && !told++) fprintf(stderr, "one: another actor's reply has no right seal; it does not count, and the request is sent again\n");
    a->busy++;
    if (how) {
        struct asked x;
        if (asked_read(&e->row.text[C_PLACE], &x)) {
            char child[CHILD + 1] = "";
            memcpy(child, x.child.ptr, CHILD);
            free(e->said.p), e->said = b, b = (struct buf){0}, kept_counts(s->a->table, e);
            on_answer(a->table->d, e->number, child, how == 1 ? "v" : 0, how == 2 ? "f" : 0), pump(a);
        }
    } else {
        if (good) learn(s, body);
        send_request(s, (100ull << (s->tries < 7 ? s->tries++ : 7)) + arc4random() % 100); // silence is no failure: the same request again, under a new seal
    }
    free(b.p), settled(a);
}
static void send_commit(struct actor *a, int what, struct want *asker) { // a transaction for the step, or its row alone. asker: who brings a new call
    struct table *t = a->table;
    struct kept *e = t->flying;
    u me = op_new(a, what, asker);
    if (what == O_BEGIN ? rk_sql_begin_transaction(rt, a->h, 0, S("step"), me, 0) : asker ? insert(t, a, e, asker, me) : update(t, a, e, 0, me)) op_refused(me);
}
static void commit(struct actor *a, struct todo *x) {
    struct table *t = a->table;
    struct change *c = &x->c;
    struct kept *e = kept_find(t, c->call);
    struct want *asker = 0;
    t->ticket = x->n;
    if (e) look_at(t, e);
    if (c->kind == ACCEPTED) {
        struct name *i = names_find(&t->wants, c->call);
        while (i && !(WANT(i)->kind == SEND && WANT(i)->start.n && !strcmp(WANT(i)->input, c->input))) i = names_again(i);
        struct want *w = WANT(i);
        if (!w) { on_unknown(t->d, x->n); return; } // does not happen: an accept is only asked for by a waiting caller
        if (!e) e = kept_new(t, c->call);
        asker = w;
        struct line *n = &e->next;
        uint8_t h[32];
        for (int i = 0; i < 32; i++) sscanf(w->input + 2 * i, "%2hhx", h + i);
        put(&n->text[C_NUMBER], e->number, strlen(e->number)), put(&n->text[C_INPUT], h, 32), put(&n->text[C_OWNER], &a->owner, 32), put(&n->text[C_BUILD], place_build(), 16);
        free(n->text[C_PLACE].p), n->text[C_PLACE] = w->start, w->start = (struct buf){0}, want_counts(w); // the start of a computer, before its first save
        n->n[C_LIFE] = t->life, n->n[C_ACCEPTED] = n->n[C_SAVED] = wallclock();
        finish_line(e);
    } else if (c->kind == END) {
        if (e->early) { // it is in the database since the last write
            e->early = 0;
            on_committed(t->d, x->n, 0);
            return;
        }
        e->rests = 0; // cancelled before it began to wait: this end is not there yet
        if (!strcmp(c->fault ? c->fault : "", DAMAGED_FAULT)) e->failed = 1, put(&e->out[1], "call", 4), put(&e->out[2], "damaged", 7), put(&e->out[3], "the saved call was damaged; its earlier writes stay", 51);
        int cancelled = !strcmp(c->fault ? c->fault : "", CANCELLED_FAULT);
        if (cancelled && !e->by_operator) e->failed = 1, put(&e->out[1], "call", 4), put(&e->out[2], "cancelled", 9), put(&e->out[3], "somebody cancelled this call; its earlier writes stay", 53);
        struct line *n = after(t, e, 1);
        if (!strcmp(c->fault ? c->fault : "", DAMAGED_FAULT)) { // any column can be the damaged one, also cut to nothing. Whose it is and who ends it is known here
            put(&n->text[C_OWNER], &a->owner, 32);
            if (n->text[C_BUILD].n != 16) put(&n->text[C_BUILD], place_build(), 16);
        }
        if (cancelled && e->by_operator) end_by_operator(t, a, e);
        end_line(e), finish_line(e);
    } else if (c->kind == WAIT) {
        if (e->rests) { // it is in the database since the last write
            e->rests = 0;
            on_committed(t->d, x->n, e->k->due);
            return;
        }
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
        if (too_large(k, place_size(k, 1))) // the other actor has done it already, so the program hears why it gets no answer
            failure(&k->pend, "wall", LARGE, "the other actor has answered, but this call would then be larger than this server saves");
        struct line *n = after(t, e, 1);
        place_save(k, n->n[C_STEP], 0, 1, &n->text[C_PLACE]);
        finish_line(e);
    }
    int event = c->kind == SAVED && e->event;
    if (event) {
        struct line *n = after(t, e, 1);
        struct buf place = {0};
        char number[CHILD + 1];
        child_number(&a->owner, e->number, n->n[C_STEP], number);
        place_save(e->k, n->n[C_STEP], 0, 0, &place);
        event_write(&n->text[C_PLACE], number, &e->request, &place), free(place.p);
        finish_line(e), e->event = 0, e->k->pend.n = 0;
    }
    kept_counts(t, e);
    t->flying = e, send_commit(a, c->kind == SAVED && !event ? O_BEGIN : O_ONE, asker);
}
// The event that the row holds goes out whenever the call is taken up from that row: after the commit, and again after a start. What
// Rivet says to it is what the program gets.
static void send_event(struct actor *a, struct kept *e) {
    struct event_ v;
    rk_error *bad = 0;
    if (!event_read(&e->row.text[C_PLACE], &v)) return;
    ans.n = 0, num(&ans, 0);
    if (rk_actor_ctx_broadcast(rt, a->h, v.name, (rk_bytes){(const uint8_t *)v.args.ptr, v.args.len}, &bad)) deny_with(bad);
    put(&e->in, ans.p, ans.n);
}
static void end_unknown(struct actor *, struct want *);
// A call can only be ended when no commit is on its way: that commit may be its end. If the end is in the
// database already, together with the last write, and decide.c does not know it yet (`early`), commit() writes nothing and the callers
// hear that end. If it is the wait that is there already (`rests`), the call is ended like any other that waits.
static void end_calls(struct actor *a) { // only the first: each of them is a commit. Whose call ends in the meantime is asked after there (pump)
    struct table *t = a->table;
    while (t->ends.n && !t->d->over && (t->d->draining || !(t->d->ticket || t->d->queue.n || t->d->alarm != SET))) {
        struct want *w = want_take(&t->ends, 0, 0);
        struct kept *e = kept_find(t, w->number);
        if (w->kind == ENDING && (!e || e->row.n[C_STEP] != w->step)) { reply_word(w, "changed", 0), want_done(w); continue; }
        if (e) e->by_operator = w->kind == ENDING;
        want_add(&t->wants, w), on_cancel(t->d, w->conn, w->number);
    }
}
static void reopen(struct actor *a) { // in doubt: the rows say more. From the second doubt in a row on after a pause, or all tries are over before the storage has had a moment
    struct table *t = a->table;
    if (t->doubts < 2) opening(a, 1);
    else t->phase = OPENING, a->calls++, put_off((struct op_){O_LIFE, a, t->epoch, 0}, longer(t->doubts - 2));
}
static void pump(struct actor *a) {
    struct table *t = a->table;
    if (!t || t->pumping || !t->d) return;
    t->pumping = 1, a->calls++;
    int left = 0;
    for (struct todo *x; !left && !t->closing && (end_calls(a), x = decide_next(t->d)); decide_done(x)) {
        struct kept *e = x->call ? kept_find(t, x->call) : 0;
        struct want *w = x->conn ? want_take(&t->wants, x->call, x->conn) : 0;
        switch (x->what) {
        case A_COMMIT: commit(a, x); break;
        case A_RUN: {
            if (e->rests) { e->run = x->n, on_effect(t->d, e->number, e->run, (struct change){WAIT, .payload = "p"}); break; } // its computer is at the wait already
            struct call *k = computer(a, e);
            place_back(t, e);
            send_event(a, e);
            struct buf in = e->in;
            e->in = (struct buf){0}, e->run = x->n, kept_counts(t, e);
            if (e->early) on_effect(t->d, e->number, e->run, e->failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
            else go(k, in.p, in.n); // may end the call, and `k` with it
            free(in.p);
            break;
        }
        case A_KILL: if (e) drop_call(e); break;
        case A_REPLY:
            if (!w) break;
            if (x->value || (x->fault && (!strcmp(x->fault, "f") || !strcmp(x->fault, DAMAGED_FAULT) || !strcmp(x->fault, CANCELLED_FAULT)))) outcome(w, e->failed, e->out);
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
            place_lend(t, e);
            frozen(k, 1), later(k);
            break;
        }
        case A_REQUEST:
            if (e && !e->sending) *(e->sending = malloc(sizeof *e->sending)) = (struct sending){a, e}, send_request(e->sending, 0);
            break;
        case A_REQUEST_DONE:
            if (e && e->sending) {
                struct asked q;
                if (!asked_read(&e->row.text[C_PLACE], &q) || !memcmp(q.child.ptr, x->child, CHILD)) stop_sending(e);
            }
            break;
        case A_THANKS: { // once. If it is lost, the other side asks later (_needed)
            struct buf whom = {0};
            const char *id = e ? whom_of(e, x->child) : 0;
            if (id) thank(a, TO_ACTOR, S(id), x->child);
            else if (from_text(&whom, x->to)) thank(a, TO_NAMED, (rk_str){whom.p, whom.n}, x->child);
            free(whom.p);
            break;
        }
        case A_REFUSE_ROW: if (!e || !e->stays) fprintf(stderr, "one: saved call %s refused: damaged\n", in_log(x->call)); break;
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
        if (left == A_EMPTY) count.handed_on += t->d->open;
        shut(a);
        if (left == A_REOPEN && !a->stopping && !a->leaving) reopen(a);
    } else if (t->d) {
        struct names gone_ = {0};
        for (struct kept *e = t->look, *n; e; e = n) { // what has ended is in the database; memory is for open calls. Only a commit ends one, or a row that was read
            struct entry *r = decide_find(t->d, e->number);
            n = e->look;
            if (e == t->flying) continue;
            if (r && !over(r) && r->mine) { not_look(t, e); continue; }
            for (struct name *w; (w = names_find(&t->ends, e->number));) names_drop(&t->ends, w), want_add(&gone_, WANT(w));
            decide_drop(t->d, e->number), kept_drop(t, e);
        }
        for (struct want *w; (w = want_take(&gone_, 0, 0));) w->kind == ENDING ? gone(w) : t->phase == READY && !t->d->over ? end_unknown(a, w) : unknown(w); // they fetch its outcome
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
static int may_look(struct actor *a, struct want *w) { // now, or it stands in the line
    struct table *t = a->table;
    if (t->looking < MOST_LOOK) { t->looking++; return 1; }
    want_add(&t->looks, w), be_patient(a, w);
    return 0;
}
static void begin(struct actor *, struct want *);
static void looked_one(struct actor *a) { // one place is free
    struct table *t = a->table;
    t->looking--;
    if (t->lining) return;
    t->lining = 1;
    while (t->looks.n && t->looking < MOST_LOOK && t->phase == READY) begin(a, want_take(&t->looks, 0, 0)); // it may be open by now
    t->lining = 0;
}
// This call is not open here. Looking and writing are one statement: a row that is there comes back as it is. A number that nobody has
// used gets a row that has ended, or a request that is still on its way would run later.
static void end_unknown(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (!may_look(a, w)) return;
    struct kept e = {.number = w->number, .failed = 1};
    struct line *n = &e.next;
    put(&n->text[C_NUMBER], w->number, strlen(w->number)), put(&n->text[C_OWNER], &a->owner, 32), put(&n->text[C_BUILD], place_build(), 16);
    n->n[C_STATE] = ROW_FAILED, n->n[C_STEP] = 1, n->n[C_LIFE] = t->life, n->n[C_ACCEPTED] = n->n[C_SAVED] = n->n[C_ENDED] = wallclock();
    put(&n->text[C_GROUP], "call", 4), put(&n->text[C_CODE], "cancelled", 9), put(&n->text[C_MESSAGE], "somebody cancelled this call before it came", 43);
    finish_line(&e);
    u me = op_new(a, O_LOOK, w);
    if (insert(t, a, &e, w, me)) op_refused(me);
    line_free(n);
}
static void look(struct actor *a, struct want *w) {
    if (!may_look(a, w)) return;
    rk_sql_value v = {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)w->number, strlen(w->number)}};
    u me = op_new(a, O_LOOK, w);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE number = ?"), &v, 1, me, 0)) op_refused(me);
}
static void begin(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (w->kind == THANKS) { // the asker has saved this answer: it goes, the number stays
        uint8_t ids[SEAL_KEYS * SEAL_ID];
        rk_sql_value v[4] = {text_(w->number), count_(t->life), count_(!row_keys.n || row_unsealed), key_ids(ids)}, x[1] = {text_(w->number)};
        u me = op_new(a, O_THANKS, w);
        if (rk_sql_execute_batch(rt, a->h, (rk_sql_statement[]){{S("UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                       "WHERE number = ? AND state IN (1, 2) AND (SELECT life FROM _life) = ? AND " JUDGED), v, 4},
                                       {S("DELETE FROM _askers WHERE number = ? AND (SELECT state FROM _calls WHERE number = _askers.number) = 3"), x, 1}}, 2, me, 0)) op_refused(me);
        return;
    }
    struct kept *e = kept_find(t, w->number);
    if (e && e->stays && w->kind != NEEDED) { unknown(w); return; }
    struct entry *r = w->kind == NEEDED ? 0 : decide_find(t->d, w->number);
    if (w->kind == CANCEL) {
        if (t->d->over || (r && !over(r))) want_add(&t->ends, w), pump(a);
        else end_unknown(a, w);
        return;
    }
    if (w->kind == SEND && a->t->turns && !w->turn && !r && (w->looks_first || calls_turn(a) != ~0ull || a->turn_first || !turn_free(a))) {
        // It has to wait, but only if its number is new: who asks again for an answer gets it at once.
        if (!w->looks_first) w->looks_first = 1, t->turn_looks++;
        look(a, w);
        return;
    }
    turn_looked(w);
    if (w->kind == SEND || (r && !over(r))) {
        if (w->kind == PEEK) { reply_word(w, "running", "this call has not ended yet"), want_done(w); return; }
        if (crowded(t, w->number)) { too_many(w); return; }
        if (r && !over(r)) start_done(w);
        want_add(&t->wants, w), be_patient(a, w);
        sweep(a);
        on_ask(t->d, w->conn, w->number, w->kind == SEND ? w->input : r->input, from_actor(w->number) ? w->number : 0);
        pump(a);
        return;
    }
    look(a, w);
}
int calls_busy(struct actor *a) {
    struct table *t = a->table;
    if (!t || t->phase == CLOSED) return t && !t->all_ended;
    struct decide *d = t->d;
    return t->phase != READY || t->turn_looks || t->reading || t->flying || d->open || d->ticket || d->queue.n || d->held.n;
}
u calls_turn(struct actor *a) {
    struct table *t = a->table;
    if (!t || t->phase != READY) return ~0ull;
    u first = t->turns.first ? WANT(t->turns.first)->came : ~0ull;
    return t->first && !a->leaving && (u)t->first <= wallclock() && (u)t->first < first ? (u)t->first : first;
}
void calls_take_turn(struct actor *a) {
    struct table *t = a->table;
    struct want *w = t->turns.first ? WANT(t->turns.first) : 0;
    if (!w || calls_turn(a) != w->came) { planned_look(a); return; }
    struct names same = {0}; // who waits for the same call waits at it from here on
    for (struct name *n; (n = names_find(&t->turns, w->number));) names_drop(&t->turns, n), want_add(&same, WANT(n));
    for (struct want *s; (s = want_take(&same, 0, 0));) s->turn = 1, begin(a, s);
}
static void needed(struct actor *a, struct want *w, const rk_completion *c) { // does our call `number` still need the answer that `from` keeps?
    const rk_sql_result *q = c->status ? 0 : ((const rk_op_result *)c->payload)->sql;
    if (q && q->row_count) {
        struct kept e = {.number = w->number};
        char input[65];
        line_read(&e.row, q->cells);
        struct entry r = known(a, &e, input);
        // Only a call that is over needs nothing. That it does not wait for this one says nothing: another server may know more by now.
        if (over(&r) && r.mine) thank(a, TO_ACTOR, S(w->from), w->call);
        line_free(&e.row), free(e.to.p);
        for (int i = 0; i < 4; i++) free(e.out[i].p);
    }
    reply_null(w->reply, seal_of(w), a), want_done(w);
}
static void looked(struct actor *a, struct want *w, const rk_completion *c) { // for those who only fetch
    struct table *t = a->table;
    if (w->kind == NEEDED) { needed(a, w, c); return; }
    if (c->status || t->phase != READY) { unknown(w); return; }
    const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
    struct entry *now = decide_find(t->d, w->number);
    if (w->kind == SEND) { // it asked only whether its number is new
        turn_looked(w);
        if (now || q->row_count) w->turn = 1, begin(a, w);
        else if (a->leaving) want_add(&t->late, w);
        else want_add(&t->turns, w), be_patient(a, w);
        return;
    }
    if (now && (w->kind != CANCEL || !over(now))) { begin(a, w); return; } // it was accepted meanwhile
    if (!q->row_count && w->kind == CANCEL) { unknown(w); return; } // a newer start has this actor
    if (!q->row_count) { reply_word(w, "not_found", "no call with this number was accepted here"), want_done(w); return; }
    struct kept e = {.number = w->number};
    char input[65];
    line_read(&e.row, q->cells);
    struct entry r = known(a, &e, input);
    if (e.stays) told_stays(&e), unknown(w);
    else if (r.state == FORGOTTEN) gone(w);
    else if (r.state == DAMAGED) fprintf(stderr, "one: saved call %s refused: damaged\n", in_log(w->number)), unknown(w);
    else if (!r.mine) reply_word(w, "refused", "this actor is a copy and does not have this call; nothing was run"), want_done(w);
    else if (r.state == ENDED) outcome(w, e.failed, e.out);
    else unknown(w);
    line_free(&e.row);
    for (int i = 0; i < 4; i++) free(e.out[i].p);
}
static void opened(struct actor *a, const rk_sql_result *q) {
    struct table *t = a->table;
    t->d = decide_new(), t->phase = READY;
    images_look_again(); // an actor that sleeps between its jobs has no other moment for it
    for (size_t i = 0; i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * (C_ALL + 2), *child = v + C_ALL;
        char *number = line_name(v), input[65];
        struct kept *e = kept_new(t, number);
        free(number);
        line_read(&e->row, v);
        if (child->bytes.len == CHILD) know(e, (rk_str){(const char *)child->bytes.ptr, CHILD}, (rk_str){(const char *)child[1].bytes.ptr, child[1].bytes.len});
        struct entry r = known(a, e, input);
        kept_counts(t, e);
        int planned = e->row.n[C_STATE] == ROW_PLANNED;
        if (!r.mine && planned) other_owner(t, &e->row);
        if (!r.mine || (planned && r.state != DAMAGED)) { kept_drop(t, e); continue; } // a copy stands still for what it inherited, and a planned row waits for its time
        if (e->stays) told_stays(e);
        else if (r.state != DAMAGED && !r.runnable) fprintf(stderr, "one: saved call %s refused: build %.16s, this server runs %s\n", in_log(e->number), e->row.text[C_BUILD].p, place_build());
        decide_row(t->d, r);
    }
    open_now(a);
    on_opened(t->d), pump(a);
    if (t->phase == READY) planned_look(a);
    if (t->phase == READY) visited(a);
    for (struct want *w; t->phase == READY && (w = want_take(&t->early, 0, 0));) begin(a, w);
}
static void enter(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (!t || a->stopping || a->ended || (a->leaving && t->phase == CLOSED)) { unknown(w); return; }
    snprintf(w->conn, sizeof w->conn, "%llu", (unsigned long long)++t->conns);
    w->came = came_now(a);
    if (t->phase == READY) { begin(a, w); return; }
    want_add(&t->early, w);
    if (t->phase == CLOSED && !a->stopping) opening(a, 1);
}

// ---- for an operator (runner/admin.h)
rk_status calls_page(struct actor *a, int64_t after, int64_t most, u user_data) { // the inner question needs only the index, so rows that have ended are not read
    rk_sql_value v[2] = {count_(after), count_(most)};
    return rk_sql_execute(rt, a->h, S("SELECT rowid, " COLS " FROM _calls WHERE rowid IN (SELECT rowid FROM _calls WHERE state NOT IN (1, 2, 3) AND rowid > ? ORDER BY rowid LIMIT ?) ORDER BY rowid"), v, 2, user_data, 0);
}
static const char *judge(struct actor *a, const rk_sql_value *v, struct line *l, uint8_t state[32], uint8_t number[32]) {
    struct piece t = sealed_text(l);
    struct buf b = {0};
    raw(&b, t.p, t.n), raw(&b, l->text[C_SEAL].p, l->text[C_SEAL].n), sha256(b.p, b.n, state), free(b.p); // whether a row is still the one that was shown
    sha256(l->text[C_NUMBER].p, l->text[C_NUMBER].n, number); // whoever has the number itself can fetch the answer
    struct kept e = {.number = line_name(v), .row = *l};
    char input[65];
    struct entry r = known(a, &e, input);
    const char *stays = e.stays, *word = !r.mine ? "other_actor" : stays ? (!strcmp(stays, "state") || !strcmp(stays, "kind_of_seal") || !strcmp(stays, "place") ? "format" : stays)
                                         : r.state == DAMAGED ? "damaged" : r.runnable || l->n[C_STATE] == ROW_PLANNED ? "yes" : "other_build"; // a planned call starts on the program that is here
    free(e.number), free(e.to.p);
    for (int i = 0; i < 4; i++) free(e.out[i].p);
    return word;
}
const char *calls_judge(struct actor *a, const rk_sql_value *v, uint8_t state[32], uint8_t number[32]) {
    struct line l = {0};
    line_read(&l, v + 1);
    const char *word = judge(a, v + 1, &l, state, number);
    line_free(&l);
    return word;
}
void calls_say(struct actor *a, struct buf *b, const rk_sql_value *v) {
    struct line l = {0};
    uint8_t state[32], number[32];
    char build[17] = "";
    line_read(&l, v + 1);
    const char *word = judge(a, v + 1, &l, state, number);
    for (size_t i = 0; i < 16 && i < l.text[C_BUILD].n && l.text[C_BUILD].p[i] > 32 && l.text[C_BUILD].p[i] < 127; i++) build[i] = l.text[C_BUILD].p[i];
    raw(b, "\xaa", 1), said_time(b, "id", v[0].integer), said_hex(b, "number", number, 32);
    said_time(b, "started", l.n[C_ACCEPTED]), said_time(b, "saved", l.n[C_SAVED]), said_time(b, "due", l.n[C_DUE]), said_text(b, "build", build);
    cbor_text(b, "size", 4), cbor_count(b, l.text[C_PLACE].n), cbor_text(b, "planned", 7), raw(b, l.n[C_STATE] == ROW_PLANNED ? "\xf5" : "\xf4", 1);
    said_hex(b, "state", state, STATE_BYTES), said_text(b, "here", word);
    line_free(&l);
}
// Its row was judged and compared a moment ago. A call in memory ends like a cancelled one, but only from the same step (end_calls), and
// also one that nobody can judge here. A planned one that is not due yet is only in its row. One whose time is near is left alone: it may
// have been read to start it already, and Rivet keeps no order between that question and this end.
enum { NEAR_NS = 60000000000 };
void calls_end(struct actor *a, const rk_sql_value *v, struct ask *ender) {
    struct table *t = a->table;
    if (!t || t->phase != READY || t->d->over || a->leaving || a->stopping || a->ended) { admin_ended(ender, "busy"); return; }
    struct want *w = calloc(1, sizeof *w);
    w->a = a, a->calls++, w->kind = ENDING, w->ender = ender, w->number = line_name(v + 1), w->step = v[1 + C_STEP].kind == RK_SQL_INTEGER ? v[1 + C_STEP].integer : 0; // as line_read has it
    snprintf(w->conn, sizeof w->conn, "%llu", (unsigned long long)++t->conns);
    fprintf(stderr, "one: an operator ends saved call %s\n", in_log(w->number));
    if (kept_find(t, w->number)) { want_add(&t->ends, w), pump(a); return; }
    struct kept e = {.number = w->number};
    int64_t from = wallclock() + NEAR_NS;
    line_read(&e.row, v + 1);
    if (e.row.n[C_STATE] != ROW_PLANNED || e.row.n[C_DUE] <= from) reply_word(w, "busy", 0), want_done(w);
    else {
        after(t, &e, 1), end_by_operator(t, a, &e), end_line(&e), finish_line(&e);
        u me = op_new(a, O_ENDING, w);
        if (update_once(t, a, &e, 0, me, from)) op_refused(me);
    }
    line_free(&e.row), line_free(&e.next);
    for (int i = 0; i < 4; i++) free(e.out[i].p);
}

// ---- the number in a request: the second argument of the action, {"frozen_call": "the number"}
static int option(const uint8_t *p, size_t n, const char *name, rk_str *out) { // is there `name`, and which text (empty: none)
    rk_str v;
    if (!cbor_field(p, n, name, &v)) return 0;
    if (!cbor_text_at((const uint8_t *)v.ptr, v.len, out)) out->len = 0;
    return 1;
}
static int is_text(rk_str s) { // Rivet's library refuses a request with any other, each time (docs/rivet-errors.md)
    size_t n = 1;
    for (size_t i = 0; i < s.len && n; i += n) n = utf8_letter((const uint8_t *)s.ptr + i, s.len - i);
    return n > 0;
}
static int good_number(rk_str s) { return s.len && s.len <= 200 && !memchr(s.ptr, 0, s.len) && is_text(s); }
static void let_go(const rk_completion *c) {
    if (c->invocation) rk_actor_ctx_release(rt, c->invocation, 0);
    if (c->cancel) rk_cancel_token_release(rt, c->cancel, 0);
}
static void not_allowed(const rk_completion *c) { // without a mark: between servers it can mean that one does not have the new key yet
    rk_reply_error(rt, c->reply, S("wall"), S("not_allowed"), S("only a server of this namespace may send this"), (rk_str){0}, 0), let_go(c);
}
static int open_here(struct table *t, rk_str number) {
    char s[201] = {0};
    memcpy(s, number.ptr, number.len);
    struct entry *r = t && t->phase == READY ? decide_find(t->d, s) : 0;
    return r && !over(r);
}
int calls_action(const rk_completion *c, struct actor *a, const rk_ev_action *v) {
    struct letter letter;
    rk_str args = v->args.ptr ? (rk_str){(const char *)v->args.ptr, v->args.len} : (rk_str){0}, body;
    int visit = cbor_is(v->name, "_visit"), how = letter_read(args, v->name, &a->owner, a->named, &letter, &body), sealed = how == GOOD_LETTER;
    if (how == BAD_LETTER || (!sealed && (visit || cbor_is(v->name, "_thanks") || cbor_is(v->name, "_needed")))) { not_allowed(c); return 1; }
    if (sealed) args = body; // from here on it is like any other request, but may do more
    const uint8_t *p = (const uint8_t *)args.ptr;
    size_t n = args.len;
    if (visit) { // that it has started is most of it. The number says which row the watcher may drop
        int64_t nr = n && p[0] == 0x81 ? cbor_number(p + 1, n - 1) : -1;
        reply_null(c->reply, &letter, a), let_go(c);
        if (set.watcher && nr > 0 && a->table && !a->stopping) a->table->visit = nr, calls_woken(a), visited(a);
        return 1;
    }
    int kind = cbor_is(v->name, "_attach") ? ATTACH : cbor_is(v->name, "_peek") ? PEEK : cbor_is(v->name, "_thanks") ? THANKS : cbor_is(v->name, "_needed") ? NEEDED : cbor_is(v->name, "_cancel") ? CANCEL : SEND, count = 0;
    rk_str number = {0};
    const uint8_t *arg[3] = {0};
    size_t len[3] = {0};
    if (n && p[0] >> 5 == 4) { // the arguments: an array
        int endless = p[0] == 0x9f;
        size_t all = cbor_skip(p, n, 0), at = 1;
        if (all && (p[0] & 31) >= 24 && !endless) at += 1u << ((p[0] & 31) - 24);
        while (all && count < 3 && at < all && !(endless && p[at] == 0xff)) arg[count] = p + at, at += len[count] = cbor_skip(p + at, n - at, 0), count++;
    }
    if (kind != SEND) {
        if (!count || !cbor_text_at(arg[0], len[0], &number)) number.len = 0;
    } else if (count < 2 || !option(arg[1], len[1], "frozen_call", &number)) { // an ordinary call
        if (sealed) not_allowed(c); // no program ever sees a sealed message
        return sealed;
    }
    rk_str word = {0}, from = {0}, call = {0};
    int value = sealed || count >= 2 && option(arg[1], len[1], "frozen_reply", &word) && cbor_is(word, "value");
    int between = number.len >= 4 && !memcmp(number.ptr, ASKED, 4), later = number.len >= 4 && !memcmp(number.ptr, DUE, 4); // the number of a request between actors. A caller could else take it before it comes
    if (sealed && kind == SEND) option(arg[1], len[1], "frozen_from", &from), option(arg[1], len[1], "frozen_for", &call);
    if (sealed && kind == NEEDED && count == 3) call = number, cbor_text_at(arg[1], len[1], &number), cbor_text_at(arg[2], len[2], &from), between = 1;
    rk_str child = kind == NEEDED ? call : number;
    if (sealed && (!between || child.len != CHILD || ((kind == SEND || kind == NEEDED) && !(good_number(from) && good_number(call))))) { not_allowed(c); return 1; }
    if (!good_number(number) || later || (between && !sealed)) {
        reply_marked(c->reply, 0, value, S("call"), S("bad_number"), S("a call number is a text (UTF-8) of 1 to 200 bytes that does not begin with ask: or due:; nothing was run"), "bad_number");
        let_go(c);
        return 1;
    }
    int cancels = kind == CANCEL && a->table && a->table->cancels < MOST_CANCEL; // a few always get in: they make room
    if (!cancels && a->calls > set.actor_calls) { // without a mark: it says nothing about this number, and asking again is right
        rk_reply_error(rt, c->reply, S("wall"), S("too_many_calls"), S("this actor has as many calls as this server allows; ask again with this number"), (rk_str){0}, 0);
        let_go(c);
        return 1;
    }
    if (kind == SEND && a->bytes > (long)set.actor_bytes && !open_here(a->table, number)) { // the same. Who only asks for an outcome brings nothing that stays
        rk_reply_error(rt, c->reply, S("wall"), S("too_much_memory"), S("this actor's calls hold as much memory as this server allows; ask again with this number"), (rk_str){0}, 0);
        let_go(c);
        return 1;
    }
    struct want *w = calloc(1, sizeof *w);
    w->a = a, a->calls++;
    if (a->t->action_ms) w->until = wallclock() + a->t->action_ms * 1000000;
    if (kind == CANCEL && a->table) a->table->cancels++;
    w->kind = kind, w->value = value, w->number = strndup(number.ptr, number.len), w->reply = c->reply, w->inv = c->invocation, w->cancel = c->cancel, w->sealed = sealed, w->letter = letter;
    if (from.len) w->from = strndup(from.ptr, from.len), w->call = strndup(call.ptr, call.len);
    if (kind == SEND) {
        struct buf h = {0}, one = {0};
        uint8_t d[32];
        txt(&h, v->name.ptr, v->name.len), raw(&h, arg[0], len[0]); // the same bytes are the same input
        sha256(h.p, h.n, d), hex(d, w->input), free(h.p);
        raw(&one, "\x81", 1), raw(&one, arg[0], len[0]); // the program does not see the number
        bool fits = place_start(a, v->name, (rk_str){one.p, one.n}, v->has_scheduled_fire, &w->start);
        free(one.p);
        trim(&w->start);
        if (!fits) {
            reply_word(w, "too_large", "a call's input can have at most 65472 bytes with its names; nothing was run"), want_done(w);
            return 1;
        }
    }
    want_counts(w);
    enter(a, w);
    return 1;
}

// ---- a call computes
void calls_write(struct call *k) { on_effect(k->a->table->d, k->kept->number, k->kept->run, (struct change){SAVED, .payload = "p"}), pump(k->a); }
// Whether the place that the call is about to save, with `more` bytes beside it, is over the limit. Then the call has ended.
static int ends_large(struct call *k, size_t more) {
    size_t size = place_size(k, 0) + more;
    if (!too_large(k, size)) return 0;
    fprintf(stderr, "one: call %s ends: %s\n", in_log(k->kept->number), large_said(size));
    end_large(k, size);
    return 1;
}
void calls_wait(struct call *k) {
    if (ends_large(k, 0)) return;
    on_effect(k->a->table->d, k->kept->number, k->kept->run, (struct change){WAIT, .payload = "p"}), pump(k->a);
}
// It asks another actor: `bytes` as door 28 has them. Returns what is wrong with that; then nothing was asked.
const char *calls_ask(struct call *k, rk_str bytes) {
    struct kept *e = k->kept;
    struct table *t = k->a->table;
    struct request q;
    const char *bad = request_read(bytes, &q);
    if (bad) return bad;
    if (ends_large(k, 24 + CHILD + bytes.len)) return 0;
    char child[CHILD + 1];
    struct buf to = {0};
    child_number(&k->a->owner, e->number, e->row.n[C_STEP] + 1, child), to_text(&to, q.whom);
    e->request.n = 0, raw(&e->request, bytes.ptr, bytes.len);
    on_effect(t->d, e->number, e->run, (struct change){OUTGOING, .payload = "p", .child = child, .to = to.p, .input = "i", .dated = 1, .wait = (q.deadline_ms > 0 ? q.deadline_ms : (int64_t)set.ask_ms) * 1000000});
    free(to.p), pump(k->a);
    return 0;
}
const char *calls_step(struct call *k, u *step) { return *step = k->kept->row.n[C_STEP] + 1, k->kept->number; }
static void once_more(struct full *);
void calls_due(struct call *k) {
    if (k->kept == &full) { once_more((struct full *)k); return; }
    if (k->kept == &patience) { let_wait_no_longer(k->a); return; }
    if (k == &k->a->table->timer) { planned_look(k->a); return; }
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
    fprintf(stderr, "one: a computer failed; saved call %s goes on from its row\n", in_log(e->number));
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
    for (int i = 1; i < 4; i++) { rk_str s = rt_(&r); e->out[i].n = 0, utf8_raw(&e->out[i], s); } // here they leave the program: what is saved and what is told are the same
}
void calls_said(struct call *k, rk_str why) { fprintf(stderr, "one: call %s crashed: %.*s\n", in_log(k->kept->number), (int)why.len, why.ptr); }
void calls_over(struct call *k) {
    struct kept *e = k->kept;
    struct actor *a = k->a;
    take_outcome(e, k->failed, &k->pend);
    on_effect(a->table->d, e->number, e->run, k->failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
    pump(a);
}
// Does the call end right after this write, or come to a wait that has to be saved? Then its outcome, or its place at the wait, belongs into the
// same transaction. A copy of the computer runs on for one turn. If it does neither, the copy is thrown away and the call goes on after the commit.
static int goes_to(struct call *k, struct kept *e) {
    int how = place_ahead(k);
    if (how == ENDS || how == FAILS) take_outcome(e, how == FAILS, &k->end);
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
    int how = k->tx ? goes_to(k, e) : 0;
    if (how == RESTS && too_large(k, place_size_ahead(k))) ahead_drop(k), how = 0; // the write may still fit without the wait
    size_t size = how ? 0 : place_size(k, 1);
    if (too_large(k, size)) { // the write is undone, and the row alone says how the call ended
        leave_tx(k, 1);
        fprintf(stderr, "one: call %s ends: %s\n", in_log(e->number), large_said(size));
        k->end.n = 0, txt(&k->end, "wall", 4), txt(&k->end, LARGE, strlen(LARGE)), txt(&k->end, large_said(size), strlen(large_said(size)));
        take_outcome(e, 1, &k->end), how = FAILS;
    }
    e->rests = how == RESTS, e->early = how && how != RESTS;
    struct line *n = after(t, e, how ? 2 : 1); // decide.c hears of both steps, one after the other
    if (e->early) end_line(e);
    else if (e->rests) n->n[C_DUE] = k->due, place_save_ahead(k, n->n[C_STEP], &n->text[C_PLACE]);
    else place_save(k, n->n[C_STEP], n->n[C_DUE], 1, &n->text[C_PLACE]);
    finish_line(e), kept_counts(t, e);
    u me = op_new(k->a, k->tx ? O_SAVE : O_ONE, 0); // a statement that failed is a step too: the program gets the same error again after a stop
    if (update(t, k->a, e, k->tx, me)) op_refused(me);
}
const char *calls_event(struct call *k, rk_str name, rk_str args) { // like a write, but the row alone is the step
    struct kept *e = k->kept;
    char number[CHILD + 1];
    child_number(&k->a->owner, e->number, e->row.n[C_STEP] + 1, number);
    if (!event_make(&e->request, name, args, number)) return "the arguments of an event have to be a CBOR array of a known length";
    if (ends_large(k, 16 + CHILD + e->request.n)) return 0;
    e->event = 1;
    calls_write(k);
    return 0;
}
void calls_written(struct call *k, const rk_completion *c) {
    if (not_done(k->a, c)) { // not even tried: the whole step again
        struct table *t = k->a->table;
        leave_tx(k, 1), k->a->calls++, put_off((struct op_){O_BEGIN, k->a, t->epoch, 0}, longer(t->refusals++));
        return;
    }
    if (store_event(c, AT_STATEMENT) == EV_BROKEN) { leave_tx(k, 1), failed(k->a); return; } // not the statement's fault
    if (k->plan && !c->status) {
        if (plan_answer(k, c) == EV_BROKEN) { leave_tx(k, 1), failed(k->a); return; }
    } else if (read_answer(c)) leave_tx(k, 1); // nothing of this transaction stays, also when its answer does not fit
    save(k);
}
static void begun(struct actor *a, const rk_op_result *r) { // the transaction is open: now the statement
    struct call *k = a->table->flying->k;
    k->tx = r->handle, k->at = AT_STATEMENT, k->plan = 0;
    enum event e = *(u *)k->c.box == PLAN ? plan_send(k) : send_statement(k);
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
    free(e->next.text[C_PLACE].p), e->next.text[C_PLACE] = (struct buf){0}, trim(&e->row.text[C_PLACE]); // the old one may be the whole input, and the places after it are small
    if (!e->row.n[C_STEP]) for (struct name *w = names_find(&t->wants, e->number); w; w = names_again(w)) start_done(WANT(w));
    if (l.n[C_STATE] == ROW_PLANNED) t->begun++;
    if (e->rests) ahead_joined(e->k);
    if (e->k && !e->row.n[C_DUE]) put(&e->in, e->k->pend.p, e->k->pend.n);
    else if (e->k) e->in.n = 0, num(&e->in, 0);
    kept_counts(t, e);
    on_committed(t->d, t->ticket, e->rests ? 0 : e->row.n[C_DUE]), pump(a); // it hears of the wait when it has it saved
}
static void written(struct actor *a, int what, const rk_completion *c, const rk_op_result *r, const rk_sql_result *q) { // q: what its last statement returned
    int rows = q ? q->row_count : 0;
    struct table *t = a->table;
    struct kept *e = t->flying;
    struct call *k = e->k;
    if (what == O_SAVE && r && rows) {
        u me = op_new(a, O_COMMIT, 0);
        if (k->plan) a->planned++; // from here on an answer about the earliest row may not know this one
        if (rk_sql_tx_commit(rt, k->tx, me, 0)) op_refused(me);
        return;
    }
    if (what == O_COMMIT && r && k) planned_now(k); // if nobody knows whether it happened, the table is read again anyway
    leave_tx(k, what == O_SAVE);
    // The database refused this commit, and Rivet has rolled it back. It would be refused each time, so this is no doubt: the program hears
    // why. The row that says so is written only from the step before the write, so it also proves that nothing of it is there.
    const char *why = !r && (what == O_COMMIT || what == O_SAVE && k && store_event(c, AT_SAVE) == EV_EXPIRED) ? commit_refused(c) : 0;
    if (why) {
        deny(S("wall"), S("not_committed"), S(why));
        ahead_drop(k), save(k);
        return;
    }
    if (!r) {
        if (what != O_SAVE || store_event(c, AT_SAVE) != EV_WRONG) { failed(a); return; }
        ahead_drop(k), read_answer(c), save(k); // the transaction is too large: the program hears it like any wrong statement
        return;
    }
    if (what != O_COMMIT && !rows) { t->flying = 0, on_fenced(t->d, t->ticket), pump(a); return; }
    int fresh = rows && q->column_count == C_ALL; // an accept gives the row back, every other write only its step
    if (fresh && !(q->cells[C_LIFE].integer == t->life && q->cells[C_STATE].integer == ROW_OPEN && !q->cells[C_STEP].integer)) {
        char input[65]; // the number is taken: this is its row
        line_read(&e->row, q->cells), t->flying = 0;
        struct entry r = known(a, e, input);
        kept_counts(t, e);
        if (e->stays) told_stays(e), r.state = DAMAGED; // who asked hears "unknown", and nothing is written
        on_found(t->d, t->ticket, r), pump(a);
    } else committed(a);
}
static void again(struct actor *a) { // the start of a life is in doubt. Those who wait stay
    if (++a->table->doubts < MANY_DOUBTS && !a->ended && !a->stopping) reopen(a);
    else stop(a, "the storage does not answer");
}
// The open rows, and of the planned ones the one that is due last: a damaged time may lie years ahead, and nobody would look at the row
// before. In a copy it also tells who the other owner is, long before the first of its rows is due. One that is right is dropped again
// and waits for its time (opened).
static void read_rows(struct actor *a) {
    a->table->others.n = 0;
    u me = op_new(a, O_ROWS, 0);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS ", child, whom FROM _calls LEFT JOIN _known ON call = number WHERE _calls.rowid IN (SELECT rowid FROM _calls WHERE state NOT IN (1, 2, 3) AND state <> 4 "
                                   "UNION ALL SELECT rowid FROM (SELECT rowid FROM _calls WHERE state = 4 ORDER BY due DESC, number DESC LIMIT 1)) ORDER BY saved, number"), 0, 0, me, 0)) op_refused(me);
}
static void once_more(struct full *f) {
    struct op_ o = f->o;
    struct actor *a = o.a;
    free(f);
    if (o.what == O_LOOK) a->table->looking--, enter(a, o.w), a->table->looking++, looked_one(a); // it may be open by now, or the rows are being read again, or the actor has ended
    else if (o.epoch != a->table->epoch) ; // that life of the table is over, and this commit did not happen
    else if (o.what == O_LIFE) opening(a, 1);
    else if (o.what == O_ROWS) read_rows(a);
    else if (o.what == O_PLANNED) a->table->reading = 0, planned_look(a);
    else send_commit(a, o.what, o.w); // the asker still waits: only this commit's answer sends anybody away
    a->calls--, actor_gone(a);
}
struct actor *calls_actor(u user_data) { return ((struct op_ *)(user_data & ~1ull))->a; }
void calls_done(const rk_completion *c) {
    struct op_ *p = (struct op_ *)(c->user_data & ~1ull), o = *p;
    free(p);
    struct actor *a = o.a;
    struct table *t = a->table;
    int full_ = not_taken(c);
    if (!c->status) t->refusals = 0;
    else if (full_ || not_done(a, c)) {
        if ((o.what == O_SAVE || o.what == O_COMMIT) && o.epoch == t->epoch) leave_tx(t->flying->k, o.what == O_SAVE), o.what = O_BEGIN; // the whole step again
        if (put_off(o, full_ ? 25 : longer(t->refusals++))) return;
    } else if (o.what == O_PLANNED && o.epoch == t->epoch && ++t->doubts < MANY_DOUBTS && put_off(o, longer(t->doubts - 1))) return; // only a read failed: nothing in memory is wrong
    const rk_op_result *r = c->status ? 0 : c->payload;
    const rk_sql_result *q = !r ? 0 : r->kind == RK_OP_SQL_RESULTS && r->sql_count ? r->sql + r->sql_count - 1 : r->kind == RK_OP_SQL_RESULT ? r->sql : 0;
    int rows = q ? q->row_count : 0;
    if (o.what == O_LOOK) looked(a, o.w, c), looked_one(a);
    else if (o.what == O_ENDING) reply_word(o.w, !r ? "unknown" : rows ? "ended" : "changed", 0), want_done(o.w);
    else if (o.what == O_THANKS) reply_null(o.w->reply, seal_of(o.w), a), want_done(o.w);
    else if (o.epoch != t->epoch) {
        if (o.what == O_BEGIN && r) {
            if (!a->ended) rk_sql_tx_rollback(rt, r->handle, 0, 0);
            rk_sql_tx_release(rt, r->handle, 0);
        }
    } else if (o.what == O_LIFE) {
        if (!r) again(a);
        else if (!rows) open_now(a), shut(a); // a newer start of the actor has it
        else {
            t->life = r->sql->cells[0].integer, t->first = rows && r->sql->cells[1].kind == RK_SQL_INTEGER ? r->sql->cells[1].integer : 0, t->read = 0;
            if (!sweep(a)) read_rows(a);
        }
    } else if (o.what == O_ROWS) {
        if (r) opened(a, r->sql);
        else again(a);
    } else if (o.what == O_BEGIN) {
        if (r) begun(a, r);
        else failed(a);
    } else if (o.what == O_SWEEP) {
        ask_needed(a, q);
        if (t->phase == OPENING) read_rows(a); // as part of the start, so that the job's action finds nothing under way
    } else if (o.what == O_KNOWN) {
    } else if (o.what == O_PLANNED) {
        if (r) planned_came(a, r->sql);
        else shut(a), again(a);
    } else written(a, o.what, c, r, q);
    a->calls--, actor_gone(a);
}
