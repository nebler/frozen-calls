// Between the server, which is not changed, and Rivet: writes the history of history/FORMAT.md.
//   POOL_SERVER=name  this process in the history     POOL_RUN=id   POOL_SEED=n     one JSON line per event on descriptor POOL_OUT (3)
//   POOL_STOP=n       this process stands still just before it sends its n-th commit, until somebody lets it go on
//   POOL_KILL=n       kill this process when Rivet confirms its n-th commit, before the server hears of it
//
// Two places of a saved call are read here, as runner/row.c writes them: its build at byte 40, answered or not at byte 64, frame or memory at byte 6.
// The journal in the actor's database is written by SQLite triggers on the tables of the server and of the test program.
// So every line is in the same transaction as the change it reports, and the server's own requests stay as they are.
#define JOURNAL
#define _GNU_SOURCE
#include "journal.h"
#include "../../history/history.h"
#include <signal.h>
#include <stdlib.h>
typedef struct rk_runtime RT;
typedef struct rk_error ER;
extern uint64_t wall_image;
rk_bytes server_outcome(uint64_t); // outcome.c
#define NOW "CAST((julianday('now') - 2440587.5) * 86400000 AS INTEGER)"
#define LIFE "(SELECT MAX(life) FROM _journal), (SELECT server FROM _journal WHERE event = 'woke' ORDER BY pos DESC LIMIT 1)"
#define WRITE(table, name, more) "CREATE TRIGGER IF NOT EXISTS _j_" table " AFTER INSERT ON " table " BEGIN DELETE FROM _wrote; " \
    "INSERT INTO _wrote VALUES ('" table "|' || NEW.id || '|' || " more ", CASE WHEN " name " LIKE '#%#' THEN trim(" name ", '#') END); END"
#define PLACE "INSERT INTO _journal (event, row, number, step, life, server, build, value, due, ms, kind, bytes) SELECT " \
    "CASE WHEN substr(NEW.computer, 65, 1) = x'01' THEN 'saved' ELSE 'waiting' END, NEW.id, (SELECT number FROM _wrote), " \
    "(SELECT MAX(step) + 1 FROM _journal WHERE row = NEW.id), " LIFE ", hex(substr(NEW.computer, 41, 8)), (SELECT value FROM _wrote), NEW.due, " NOW ", " \
    "CASE WHEN substr(NEW.computer, 7, 1) = x'01' THEN 'frame' ELSE 'memory' END, length(NEW.computer); DELETE FROM _wrote; END"
// Calls with a number (calls/) are rows of `_calls`, which count their steps and keep their outcome. They have rows below 0 here.
#define ROW_ "INSERT INTO _journal (event, row, number, step, life, server, build, value, due, ms) "
#define TWO(n) "substr(NEW.build, " #n ", 2)"
#define BUILD "upper(" TWO(15) "||" TWO(13) "||" TWO(11) "||" TWO(9) "||" TWO(7) "||" TWO(5) "||" TWO(3) "||" TWO(1) ")" // as in a place
#define OUTCOME(r) "CASE WHEN " r "state = 1 THEN 'answer ' || hex(" r "answer) ELSE 'fault ' || " r "fault_group || '.' || " r "fault_code END"
static const char *SETUP[] = {
    "CREATE TABLE IF NOT EXISTS _journal (pos INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, row INTEGER, number TEXT, step INTEGER, "
        "life INTEGER, server TEXT, build TEXT, value TEXT, due INTEGER, ms INTEGER, kind TEXT, bytes INTEGER)",
    "CREATE TABLE IF NOT EXISTS _wrote (value TEXT, number TEXT)",
    WRITE("started", "NEW.name", "NEW.name"),
    WRITE("finished", "NEW.name", "NEW.name || '|' || NEW.first"),
    WRITE("steps", "NEW.name", "NEW.name || '|' || NEW.step || '|' || NEW.total"),
    // The server has no commit of its own for "accepted" yet: the first commit of a call stands for it.
    "CREATE TRIGGER IF NOT EXISTS _j_first AFTER INSERT ON _frozen BEGIN INSERT INTO _journal (event, row, number, step, life, server, build, ms) "
        "SELECT 'accepted', NEW.id, (SELECT number FROM _wrote), 0, " LIFE ", hex(substr(NEW.computer, 41, 8)), " NOW "; " PLACE,
    // The same row once more, after a confirmation that was lost, is no new place.
    "CREATE TRIGGER IF NOT EXISTS _j_place AFTER UPDATE ON _frozen WHEN NOT (NEW.computer IS OLD.computer AND NEW.due IS OLD.due) BEGIN " PLACE,
    "CREATE TRIGGER IF NOT EXISTS _j_end AFTER DELETE ON _frozen BEGIN INSERT INTO _journal (event, row, step, life, server, build, ms) "
        "SELECT 'ended', OLD.id, (SELECT MAX(step) + 1 FROM _journal WHERE row = OLD.id), " LIFE ", "
        "(SELECT build FROM _journal WHERE event = 'woke' ORDER BY pos DESC LIMIT 1), " NOW "; END",
#ifdef NUMBERS
    "CREATE TRIGGER IF NOT EXISTS _j_accept AFTER INSERT ON _calls BEGIN " ROW_ "VALUES ('accepted', -NEW.rowid, NEW.number, 0, " LIFE ", " BUILD ", NULL, 0, " NOW "); END",
    "CREATE TRIGGER IF NOT EXISTS _j_step AFTER UPDATE ON _calls WHEN NEW.step > OLD.step AND NEW.state IN (0, 1, 2) BEGIN "
        ROW_ "SELECT CASE WHEN NEW.due > 0 THEN 'waiting' ELSE 'saved' END, -NEW.rowid, NEW.number, OLD.step + 1, " LIFE ", " BUILD ", (SELECT value FROM _wrote), NEW.due, " NOW
        " WHERE NEW.state = 0 OR NEW.step = OLD.step + 2; " // the last write and the end can be one commit
        ROW_ "SELECT 'ended', -NEW.rowid, NEW.number, NEW.step, " LIFE ", " BUILD ", " OUTCOME("NEW.") ", 0, " NOW " WHERE NEW.state > 0; DELETE FROM _wrote; END",
#endif
    "INSERT INTO _journal (event, life, server, build, ms) SELECT 'woke', COALESCE(MAX(life), 0) + 1, ?, ?, " NOW " FROM _journal RETURNING life",
    "SELECT row, MAX(number), MAX(step) FROM _journal WHERE row IN (SELECT id FROM _frozen) GROUP BY row",
};
#ifdef NUMBERS // after which of the server's own statements all its tables are there
#define LAST_TABLE "CREATE INDEX IF NOT EXISTS _calls_kept"
#else
#define LAST_TABLE "CREATE TABLE IF NOT EXISTS _frozen ("
#endif
enum { LAST = sizeof SETUP / sizeof *SETUP - 1 };
struct actor { uint64_t h; char id[100]; int64_t life; int open, gone, empty; struct actor *next; }; // open: commits on their way
struct call { uint64_t k; struct actor *a; char number[80], value[600], table[40]; int64_t row; int op; uint64_t tx; struct call *next; }; // a request on its way
struct row { int64_t id, step; char number[80]; struct actor *a; struct row *next; };                                          // a saved call
struct inv { uint64_t inv, reply; struct actor *a; char number[80]; struct inv *next; };
struct numbered { uint64_t k, tx; struct actor *a; char number[80], value[600], out[600], fault[200]; int64_t from, step; int state, waits, accept; struct numbered *next; }; // a commit of a call with a number
struct own { int what, at; struct actor *a; uint64_t k, reply, inv, cancel; struct row *r; char value[600], fault[200]; struct own *next; };
enum { NOTHING, WRITE_, SAVE, COMMIT, WAITING, LOOK, BEGUN };
enum { SET_UP, ENDED, READ, STEP };
static struct actor *actors; static struct call *calls; static struct row *rows; static struct inv *invs; static struct own *owns; static struct numbered *steps;
static char said[600], said_fault[200], build[17];
static History H;

static rk_str S(const char *s) { return (rk_str){s, strlen(s)}; }
static int starts(rk_str s, const char *p) { return s.len >= strlen(p) && !memcmp(s.ptr, p, strlen(p)); }
static void say(const char *event, struct actor *a, const char *number, int64_t step, const char *value, const char *fault) {
    if (!H.run) {
        H = (History){.fd = atoi(getenv("POOL_OUT") ?: "3"), .run = getenv("POOL_RUN"), .writer = "server", .server = getenv("POOL_SERVER"), .seed = atoi(getenv("POOL_SEED") ?: "1")};
        for (int i = 0; i < 8; i++) sprintf(build + 2 * i, "%02X", (int)(wall_image >> 8 * i & 255));
    }
    if (number && !*number) return; // a call without a number is a visit, not part of the test
    HistoryLine l = history_line(event);
    l.namespace_ = "default", l.actor = a->id, l.life = a->life, l.build = build, l.call = number, l.value_hash = value, l.fault = fault;
    if (step >= 0) l.step = step;
    if (history_write(&H, l)) abort();
}
static struct actor *actor_of(uint64_t ctx) {
    for (struct inv *i = invs; i; i = i->next) if (i->inv == ctx) return i->a;
    for (struct actor *a = actors; a; a = a->next) if (a->h == ctx) return a;
    return 0;
}
// The server names its requests by addresses, which can come again. So whose a transaction is, is kept by its own handle.
static struct tx { uint64_t h; struct actor *a; struct tx *next; } *txs;
static struct actor *tx_actor(uint64_t h) {
    struct tx *x = txs;
    while (x && x->h != h) x = x->next;
    return x ? x->a : 0;
}
static struct call *call_of(uint64_t k) {
    struct call *c = calls;
    while (c && c->k != k) c = c->next;
    if (!c) c = calloc(1, sizeof *c), c->k = k, c->next = calls, calls = c;
    return c;
}
static struct row *row_of(int64_t id, struct actor *a) {
    struct row *r = rows;
    while (r && (r->id != id || r->a != a)) r = r->next;
    if (!r) r = calloc(1, sizeof *r), r->id = id, r->a = a, r->step = -1, r->next = rows, rows = r;
    return r;
}
// "Empty", only of a server that was told to leave: Rivet has ended the actor here and every commit is answered. Rivet can say
// the first while the second is not true yet. Before that order an actor may end and come back, for example when it sleeps.
static int leaving;
static void emptied(struct actor *a) {
    if (leaving && a && a->gone && !a->open && !a->empty) a->empty = 1, say("emptied", a, 0, -1, 0, 0);
}
rk_status j_shutdown(RT *rt, uint64_t registry, uint64_t k, ER **e) {
    leaving = 1;
    for (struct actor *a = actors; a; a = a->next) { // what is empty already; only the last life here counts
        struct actor *newer = actors;
        while (newer != a && strcmp(newer->id, a->id)) newer = newer->next;
        newer == a ? emptied(a) : (void)(a->empty = 1);
    }
    return rk_registry_shutdown(rt, registry, k, e);
}
static struct own *own(int what, struct actor *a) {
    struct own *o = calloc(1, sizeof *o);
    o->what = what, o->a = a, o->next = owns;
    return owns = o;
}
static rk_status set_up(RT *rt, struct own *o) {
    rk_sql_value v[2] = {{.kind = RK_SQL_TEXT, .bytes = {(void *)getenv("POOL_SERVER"), strlen(getenv("POOL_SERVER"))}},
                         {.kind = RK_SQL_TEXT, .bytes = {(void *)build, 16}}};
    return rk_sql_execute(rt, o->a->h, S(SETUP[o->at]), v, o->at == LAST - 1 ? 2 : 0, (uint64_t)o, 0);
}

// The answers of the test program are {"text": string, "asked": number}; the history says "string|number".
static void read_answer(const uint8_t *p, size_t n) {
    *said = *said_fault = 0;
    size_t at = 6, len;
    if (n < 8 || p[0] != 0xa2 || memcmp(p + 1, "\x64text", 5)) return;
    uint8_t b = p[at++];
    if (b >> 5 != 3) return;
    len = b & 31;
    if (len == 24) len = p[at++]; else if (len > 24) return;
    if (at + len + 7 > n || len > 500 || memcmp(p + at + len, "\x65" "asked", 6)) return;
    const uint8_t *q = p + at + len + 6;
    int more = *q < 24 ? 0 : *q < 28 ? 1 << (*q - 24) : -1;
    uint64_t v = *q & 31;
    if (more < 0 || q + 1 + more > p + n) return;
    if (more) for (v = 0; more--;) v = v << 8 | *++q;
    snprintf(said, sizeof said, "%.*s|%llu", (int)len, (char *)p + at, (unsigned long long)v);
}
// ---- calls with a number
#define COLS_ "number, input, owner, state, step, due, place, answer, fault_group, fault_code"
enum { NUMBER, STATE = 3, STEP_, DUE, ANSWER = 7, GROUP, CODE };
static void copy(char *to, size_t cap, const rk_sql_value *v) {
    snprintf(to, cap, "%.*s", v->kind == RK_SQL_TEXT ? (int)v->bytes.len : 0, v->kind == RK_SQL_TEXT ? (char *)v->bytes.ptr : "");
}
static void outcome_of(int state, const rk_sql_value *v, char out[600], char fault[200]) { // v: answer, group, code
    *out = *fault = 0;
    if (state == 1) read_answer(v->bytes.ptr, v->bytes.len), strcpy(out, said);
    if (state == 2) snprintf(fault, 200, "%.*s.%.*s", (int)v[1].bytes.len, (char *)v[1].bytes.ptr, (int)v[2].bytes.len, (char *)v[2].bytes.ptr);
}
static struct numbered *numbered(uint64_t k, uint64_t tx) {
    struct numbered *s = steps;
    while (s && (k ? s->k != k : s->tx != tx)) s = s->next;
    return s;
}
static struct numbered *step_new(struct actor *a, rk_str q, const rk_sql_value *v, uint64_t k) { // 0: not a commit of such a call
    int accept = starts(q, "INSERT INTO _calls") || starts(q, "INSERT OR REPLACE INTO _calls"); // the second: a planted fault
    if (!accept && !starts(q, "UPDATE _calls SET state = ?")) return 0;
    struct numbered *s = calloc(1, sizeof *s);
    s->k = k, s->a = a, s->accept = accept, s->next = steps, steps = s;
    copy(s->number, sizeof s->number, v + (accept ? NUMBER : 12));
    if (accept) return s;
    s->state = v[0].integer, s->step = v[1].integer, s->waits = v[2].integer > 0, s->from = v[13].integer;
    outcome_of(s->state, v + 4, s->out, s->fault);
    return s;
}
static void step_free(struct numbered *s) {
    for (struct numbered **p = &steps; *p; p = &(*p)->next) if (*p == s) { *p = s->next; break; }
    free(s);
}
static void sending(struct numbered *s) { say("saving", s->a, s->number, s->accept ? 0 : s->from + 1, 0, 0); }
static void told(struct numbered *s, const rk_sql_result *q, int failed); // below: what became of it
static void rows_seen(struct actor *a, const rk_sql_result *q) { // rows that the server read, with all columns
    for (size_t i = 0; q && q->column_count > CODE && i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * q->column_count;
        char number[80], out[600], fault[200];
        copy(number, sizeof number, v), outcome_of(v[STATE].integer, v + ANSWER, out, fault);
        if (v[STATE].integer < 3) say("loaded", a, number, v[STEP_].integer, *out ? out : 0, *fault ? fault : 0);
    }
}
// ---- requests of the server
rk_status j_execute(RT *rt, uint64_t ctx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    struct actor *a = actor_of(ctx);
    struct numbered *s_ = step_new(a, q, v, k);
    if (s_) {
        sending(s_);
        rk_status s = rk_sql_execute(rt, ctx, q, v, n, k, e);
        s ? step_free(s_) : (void)a->open++;
        return s;
    }
    if (starts(q, "SELECT " COLS_)) {
        rk_status s = rk_sql_execute(rt, ctx, q, v, n, k, e);
        call_of(k)->op = LOOK, call_of(k)->a = a;
        return s;
    }
    if (starts(q, "INSERT INTO _frozen")) {
        struct call *c = call_of(k);
        c->op = WAITING, c->a = a, c->row = v[0].integer;
        rk_status s = rk_sql_execute(rt, ctx, q, v, n, k, e);
        if (!s) a->open++;
        return s;
    } else if (starts(q, "DELETE FROM _frozen")) {
        struct own *o = own(ENDED, a);
        rk_bytes b = server_outcome(k);
        o->r = row_of(v[0].integer, a), o->k = k, k = (uint64_t)o;
        read_answer(b.ptr, b.len), strcpy(o->value, said);
        rk_status s = rk_sql_execute(rt, ctx, q, v, n, k, e);
        if (!s) a->open++;
        return s;
    } else if (starts(q, "SELECT id, due, computer FROM _frozen WHERE id = ")) {
        // The server does not know whether its last commit happened. Neither does the journal: it asks its table first.
        struct own *o = own(STEP, a);
        o->r = row_of(v[0].integer, a);
        rk_sql_execute(rt, ctx, S("SELECT MAX(step) FROM _journal WHERE row = ?"), v, 1, (uint64_t)o, 0);
        call_of(k)->op = NOTHING;
    } else if (starts(q, LAST_TABLE)) {
        struct own *o = own(SET_UP, a);
        o->at = -1, o->k = k, k = (uint64_t)o;
    } else if (k) call_of(k)->op = NOTHING;
    return rk_sql_execute(rt, ctx, q, v, n, k, e);
}
rk_status j_batch(RT *rt, uint64_t ctx, const rk_sql_statement *s, size_t n, uint64_t k, ER **e) { // a call that failed ends like this
    if (n == 2 && starts(s[1].sql, "DELETE FROM _frozen")) {
        struct own *o = own(ENDED, actor_of(ctx));
        o->r = row_of(s[1].params[0].integer, o->a), o->k = k, k = (uint64_t)o;
        snprintf(o->fault, sizeof o->fault, "%.*s", (int)s[0].params[2].bytes.len, (char *)s[0].params[2].bytes.ptr);
        rk_status r = rk_sql_execute_batch(rt, ctx, s, n, k, e);
        if (!r) o->a->open++;
        return r;
    }
    return rk_sql_execute_batch(rt, ctx, s, n, k, e);
}
rk_status j_begin(RT *rt, uint64_t ctx, uint64_t ms, rk_str name, uint64_t k, ER **e) {
    struct call *c = call_of(k);
    c->op = BEGUN, c->a = actor_of(ctx), *c->number = *c->value = 0;
    for (struct inv *i = invs; i; i = i->next) if (i->inv == ctx) strcpy(c->number, i->number);
    return rk_sql_begin_transaction(rt, ctx, ms, name, k, e);
}
rk_status j_tx_execute(RT *rt, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    struct numbered *s = step_new(0, q, v, 0);
    if (s) {
        s->tx = tx;
        s->a = tx_actor(tx);
        for (struct call *c = calls; c; c = c->next) if (c->tx == tx) strcpy(s->value, c->value);
        return rk_sql_tx_execute(rt, tx, q, v, n, k, e);
    }
    struct call *c = call_of(k);
    c->tx = tx, c->a = tx_actor(tx);
    if (starts(q, "INSERT INTO _frozen")) c->op = SAVE, c->row = v[0].integer;
    else {
        c->op = WRITE_, *c->table = *c->value = 0;
        if (starts(q, "INSERT INTO ")) sscanf(q.ptr + 12, "%39[a-z]", c->table);
        for (size_t i = 0; i < n && !*c->number; i++) { // the call's number is also in what it writes: #like-this#
            const char *p = (const char *)v[i].bytes.ptr;
            size_t l = v[i].kind == RK_SQL_TEXT ? v[i].bytes.len : 0;
            if (l > 2 && l < sizeof c->number && p[0] == '#' && p[l - 1] == '#') memcpy(c->number, p + 1, l - 2), c->number[l - 2] = 0;
        }
        for (size_t i = 0, at = 0; i < n && at < 500; i++) // the row as the triggers write it, without its id
            at += v[i].kind == RK_SQL_TEXT ? snprintf(c->value + at, 500 - at, "|%.*s", (int)v[i].bytes.len, (char *)v[i].bytes.ptr)
                                           : snprintf(c->value + at, 500 - at, "|%lld", (long long)v[i].integer);
    }
    return rk_sql_tx_execute(rt, tx, q, v, n, k, e);
}
static void stand_still(void) {
    static int left = -1;
    if (left < 0) left = atoi(getenv("POOL_STOP") ?: "0");
    if (left && !--left) raise(SIGSTOP);
}
rk_status j_commit(RT *rt, uint64_t tx, uint64_t k, ER **e) {
    struct numbered *t = numbered(0, tx);
    if (t) {
        t->k = k, t->tx = 0, sending(t), stand_still();
        rk_status s = rk_sql_tx_commit(rt, tx, k, e);
        s ? step_free(t) : (void)t->a->open++;
        return s;
    }
    struct call *c = call_of(k);
    struct row *r = row_of(c->row, c->a);
    c->op = COMMIT;
    if (r->step < 0) strcpy(r->number, c->number);
    say("saving", c->a, r->number, r->step < 0 ? 1 : r->step + 1, 0, 0);
    stand_still();
    rk_status s = rk_sql_tx_commit(rt, tx, k, e);
    if (!s) c->a->open++;
    return s;
}
static struct inv *asked(uint64_t reply) {
    struct inv *i = invs;
    while (i && i->reply != reply) i = i->next;
    return reply ? i : 0;
}
// The table's outcome as a value, {"frozen_call": word, ...}: its texts all have a length of 4 bytes (calls/calls.c).
static size_t long_text(rk_bytes b, size_t at, char out[90]) { // returns where the next one begins, 0 if there is none
    if (at + 5 > b.len || b.ptr[at] != 0x7a) return 0;
    size_t n = (size_t)b.ptr[at + 1] << 24 | b.ptr[at + 2] << 16 | b.ptr[at + 3] << 8 | b.ptr[at + 4];
    if (n > b.len - at - 5) return 0;
    snprintf(out, 90, "%.*s", (int)n, (const char *)b.ptr + at + 5);
    return at + 5 + n;
}
rk_status j_reply_bytes(RT *rt, uint64_t r, rk_bytes b, ER **e) {
    struct inv *i = asked(r);
    char key[90], word[90], group[90], code[90];
    size_t at = long_text(b, 1, key);
    if (at && !strcmp(key, "frozen_call") && (at = long_text(b, at, word))) {
        int answered = !strcmp(word, "answered");
        *said = *said_fault = 0;
        at = long_text(b, at, key); // "value" or "group"
        if (at && answered) read_answer(b.ptr + at, b.len - at);
        else if (at && (at = long_text(b, at, group)) && (at = long_text(b, at, key)) && long_text(b, at, code)) snprintf(said_fault, sizeof said_fault, "%s.%s", group, code);
        if (!strcmp(word, "conflict") || !strcmp(word, "refused") || !strcmp(word, "gone")) strcpy(said_fault, word);
        else if (!answered && strcmp(word, "failed")) i = 0; // no outcome
        if (i) say("replied", i->a, i->number, -1, answered ? said : 0, answered ? 0 : said_fault);
        return rk_reply_bytes(rt, r, b, e);
    }
    read_answer(b.ptr, b.len);
    if (i) say("replied", i->a, i->number, -1, said, 0);
    return rk_reply_bytes(rt, r, b, e);
}
rk_status j_reply_error(RT *rt, uint64_t r, rk_str g, rk_str c, rk_str m, rk_str x, ER **e) {
    struct inv *i = asked(r);
    *said = 0, snprintf(said_fault, sizeof said_fault, "%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    // "Not saved" promises that nothing of the call was written. "Unknown" is no outcome: the caller has to ask again.
    if (!strcmp(said_fault, "wall.not_saved")) strcpy(said_fault, "refused");
    // The table of calls marks what it knows about a number. Any other error of a call with a number says nothing about it.
    for (int j = 0; j < 3; j++) if (x.len && memmem(x.ptr, x.len, (const char *[]){"\"conflict\"", "\"refused\"", "\"gone\""}[j], strlen((const char *[]){"\"conflict\"", "\"refused\"", "\"gone\""}[j]))) strcpy(said_fault, (const char *[]){"conflict", "refused", "gone"}[j]);
    int silent = x.len && (memmem(x.ptr, x.len, "\"unknown\"", 9) || memmem(x.ptr, x.len, "\"running\"", 9) || memmem(x.ptr, x.len, "\"not_found\"", 11));
    if (i && !silent && strcmp(said_fault, "wall.unknown") && strcmp(said_fault, "wall.too_many_calls")) say("replied", i->a, i->number, -1, 0, said_fault);
    return rk_reply_error(rt, r, g, c, m, x, e);
}

// ---- what comes back
static void answer(RT *rt, struct own *o, const char *p, size_t n) { // one CBOR text
    uint8_t *b = malloc(n + 9);
    b[0] = 0x7b;
    for (int i = 0; i < 8; i++) b[1 + i] = (uint64_t)n >> (56 - 8 * i);
    memcpy(b + 9, p, n);
    rk_reply_bytes(rt, o->reply, (rk_bytes){b, n + 9}, 0);
    rk_actor_ctx_release(rt, o->inv, 0);
    if (o->cancel) rk_cancel_token_release(rt, o->cancel, 0);
    free(b);
}
static void table(RT *rt, struct own *o, const rk_completion *c) {
    char *b = 0;
    size_t n = 0;
    FILE *f = open_memstream(&b, &n);
    const rk_sql_result *q = c->status ? 0 : ((const rk_op_result *)c->payload)->sql;
    fputs(q ? "[" : "null", f);
    for (size_t i = 0; q && i < q->row_count; i++)
        for (size_t j = 0; j < q->column_count; j++) {
            const rk_sql_value *v = q->cells + i * q->column_count + j;
            fputs(j ? "," : i ? ",[" : "[", f);
            if (v->kind == RK_SQL_INTEGER) fprintf(f, "%lld", (long long)v->integer);
            else if (v->kind == RK_SQL_TEXT) {
                fputc('"', f);
                for (size_t x = 0; x < v->bytes.len; x++) {
                    uint8_t y = v->bytes.ptr[x];
                    if (y == '"' || y == '\\') fputc('\\', f);
                    if (y < 32) fprintf(f, "\\u%04x", y); else fputc(y, f);
                }
                fputc('"', f);
            } else fputs("null", f);
            if (j + 1 == q->column_count) fputc(']', f);
        }
    if (q) fputc(']', f);
    fclose(f);
    answer(rt, o, b, n);
    free(b);
}
static void committed(void) {
    static int left = -1;
    if (left < 0) left = atoi(getenv("POOL_KILL") ?: "0");
    if (left && !--left) kill(getpid(), SIGKILL);
}
static void told(struct numbered *s, const rk_sql_result *q, int failed) {
    s->a->open--;
    if (failed) say("save_unknown", s->a, s->number, s->accept ? 0 : s->from + 1, 0, 0);
    else if (s->accept) { // a row that was there already comes back as it is; a new one is open and at step 0
        if (q->row_count && !q->cells[STATE].integer && !q->cells[STEP_].integer) committed(), say("accepted", s->a, s->number, 0, 0, 0);
        else rows_seen(s->a, q);
    } else if (q && !q->row_count) say("fenced", s->a, s->number, s->from + 1, 0, 0);
    else {
        committed();
        if (!s->state || s->step == s->from + 2) say(s->waits ? "waiting" : "saved", s->a, s->number, s->from + 1, s->waits || !*s->value ? 0 : s->value, 0);
        if (s->state) say("ended", s->a, s->number, s->step, *s->out ? s->out : 0, *s->fault ? s->fault : 0);
    }
    emptied(s->a), step_free(s);
}
// Returns 1 if the server should see this completion, 0 if it belongs to the journal.
static int mine(RT *rt, rk_completion *c, struct own *o) {
    const rk_sql_result *q = c->status ? 0 : ((const rk_op_result *)c->payload)->sql;
    if (o->what == SET_UP) {
        int ok = !c->status;
        if (ok && o->at == LAST - 1) o->a->life = q->cells[0].integer, say("woke", o->a, 0, -1, 0, 0);
        if (ok && o->at == LAST)
            for (size_t i = 0; i < q->row_count; i++) {
                const rk_sql_value *v = q->cells + i * 3;
                struct row *r = row_of(v[0].integer, o->a);
                r->step = v[2].integer, *r->number = 0;
                if (v[1].kind == RK_SQL_TEXT) snprintf(r->number, sizeof r->number, "%.*s", (int)v[1].bytes.len, (char *)v[1].bytes.ptr);
                say("loaded", o->a, r->number, r->step, 0, 0);
            }
        if (ok && ++o->at <= LAST && !set_up(rt, o)) return 0;
        if (!ok || o->at <= LAST) {
            rk_str m = c->error ? rk_error_message(c->error) : S("");
            fprintf(stderr, "journal: step %d failed: %.*s\n", o->at, (int)m.len, m.ptr);
            c->status = c->status ?: 1;
        }
        c->user_data = o->k; // the end of the server's own migration, a little later than it was
    } else if (o->what == ENDED) {
        o->a->open--;
        if (o->r->step >= 0 && c->status) say("save_unknown", o->a, o->r->number, o->r->step + 1, 0, 0);
        else if (o->r->step >= 0) say("ended", o->a, o->r->number, ++o->r->step, *o->value ? o->value : 0, *o->fault ? o->fault : 0);
        c->user_data = o->k;
    } else if (o->what == STEP) {
        if (q && q->row_count) o->r->step = q->cells[0].kind == RK_SQL_INTEGER ? q->cells[0].integer : -1;
    } else table(rt, o, c);
    int pass = o->what == SET_UP || o->what == ENDED;
    if (o->what == ENDED) emptied(o->a);
    for (struct own **p = &owns; *p; p = &(*p)->next) if (*p == o) { *p = o->next; break; }
    free(o);
    return pass;
}
static int seen(RT *rt, rk_completion *c) {
    struct actor *a = c->actor ? actor_of(c->actor) : 0;
    if (c->kind == RK_EV_OP_COMPLETE) {
        for (struct own *o = owns; o; o = o->next) if ((uint64_t)o == c->user_data) return mine(rt, c, o);
        if (!c->user_data) return 1;
        const rk_op_result *r_ = c->status ? 0 : c->payload;
        struct numbered *s_ = numbered(c->user_data, 0);
        if (s_) { told(s_, r_ && r_->kind == RK_OP_SQL_RESULT ? r_->sql : 0, !r_); return 1; }
        struct call *k = call_of(c->user_data);
        int op = k->op;
        k->op = NOTHING;
        if (op == LOOK && r_) rows_seen(k->a, r_->sql);
        if (op == BEGUN && r_) {
            for (struct call *o = calls; o; o = o->next) if (o->tx == r_->handle) o->tx = 0; // handles can come again
            struct tx *x = txs;
            while (x && x->h != r_->handle) x = x->next;
            if (!x) x = calloc(1, sizeof *x), x->h = r_->handle, x->next = txs, txs = x;
            x->a = k->a;
        }
        if (op == WRITE_ && !c->status) {
            const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
            char v[600];
            snprintf(v, sizeof v, "%s|%lld%s", k->table, q->row_count ? (long long)q->cells[0].integer : 0, k->value);
            strcpy(k->value, v);
        }
        if (op == COMMIT || op == WAITING) {
            struct row *r = row_of(k->row, k->a);
            k->a->open--;
            int first = r->step < 0;
            if (c->status) say("save_unknown", k->a, r->number, first ? 1 : r->step + 1, 0, 0);
            else {
                r->step = first ? 1 : r->step + 1;
                committed();
                if (first) say("accepted", k->a, r->number, 0, 0, 0);
                say(op == COMMIT ? "saved" : "waiting", k->a, r->number, r->step, op == COMMIT ? k->value : 0, 0);
            }
            emptied(k->a);
        }
        return 1;
    }
    if (c->kind == RK_EV_ACTOR_ENDED && a) a->gone = 1, emptied(a);
    if (c->kind == RK_EV_ACTOR_STARTING) {
        const rk_ev_actor_starting *s = c->payload;
        a = calloc(1, sizeof *a);
        a->h = c->actor, a->next = actors, actors = a;
        snprintf(a->id, sizeof a->id, "%.*s", (int)s->actor_id.len, s->actor_id.ptr);
        if (!H.run) say("none", a, "", 0, 0, 0); // fills in `build`
    } else if (c->kind == RK_EV_ACTION && a) {
        const rk_ev_action *v = c->payload;
        const char *p = (const char *)v->args.ptr, *end = p + v->args.len;
        if (starts(v->name, "pool_read")) { // the test's own action: one query
            const char *q = memmem(p, end - p, "SQL:", 4), *z = memmem(p, end - p, ";;", 2);
            struct own *o = own(READ, a);
            o->reply = c->reply, o->inv = c->invocation, o->cancel = c->cancel;
            if (v->conn) rk_conn_release(rt, v->conn, 0);
            if (!q || !z || rk_sql_execute(rt, a->h, (rk_str){q + 4, z - q - 4}, 0, 0, (uint64_t)o, 0)) answer(rt, o, "null", 4);
            return 0;
        }
        struct inv *i = calloc(1, sizeof *i);
        i->inv = c->invocation, i->reply = c->reply, i->a = a, i->next = invs, invs = i;
        if (starts(v->name, "_attach") || starts(v->name, "_peek")) { // [number]
            int l = end - p > 2 ? (p[1] & 31) == 24 ? 3 : 2 : 0, m = l == 3 ? (uint8_t)p[2] : l ? p[1] & 31 : 0;
            if (l && l + m <= end - p) snprintf(i->number, sizeof i->number, "%.*s", m, p + l);
        }
        const char *t = memchr(p, '#', end - p), *z = t ? memchr(t + 1, '#', end - t - 1) : 0; // the number is written #like-this#
        if (z) snprintf(i->number, sizeof i->number, "%.*s", (int)(z - t - 1), t + 1);
        say("accepting", a, i->number, 0, 0, 0);
    }
    return 1;
}
rk_status j_wait(RT *rt, uint64_t q, rk_completion *b, size_t cap, uint64_t ms, size_t *n, uint64_t *id, ER **e) {
    rk_status s = rk_cq_wait(rt, q, b, cap, ms, n, id, e);
    size_t j = 0;
    for (size_t i = 0; !s && i < *n; i++) if (seen(rt, b + i)) b[j++] = b[i];
    if (!s && *n && !j) rk_cq_release(rt, q, *id, 0);
    if (!s) *n = j;
    return s;
}
