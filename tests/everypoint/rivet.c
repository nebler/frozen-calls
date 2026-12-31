// A stand-in for Rivet, for testing runner/server.c: one actor, a real SQLite file, time that jumps, and a chosen
// moment at which the process dies. Everything happens in a fixed order, so every run can be repeated.
//   DB=file        the actor's database            KILL=n   die at the n-th moment (0: never)
//   CALLS=a,b      actions to send, in order: action:text, action:text*n for a text of n bytes, action:n for risky
//                  pass:N       N ms go by, and the repeating job fires when its time comes
//                  action:0xHEX the bytes of its arguments, exactly these. ~n~ between two digits: n spaces. In LOG its
//                  name is "arg" and its place in CALLS
//                  action:!COMMAND  the same, with what this command prints as 0xHEX when the action is sent
//                  sleep:idle   Rivet puts the actor to sleep once no call is open; sleep:now does it at once
//                  arrive:x     the file ARRIVE is renamed to ARRIVE_AS, as if somebody else had brought it
//   LOG=file       what callers were told, how many requests and commits there were, and the number of moments; LOG.n
//   holds the answer to the n-th action FAIL=what:n:how[:times]   the n-th request of a kind fails, and `times`-1 more
//   after it (0: all).
//                  what: job unjob stored plan earliest any begin statement save wait commit rollback load again end
//                  delete copy (an end that keeps the row of a crashed call) how: refuse (at once, not done), before (later, not done), after (done, but reported as
//                  failed)
//                  queue: not even taken, because Rivet's queue is full
//                  large: not done, because its transaction has got too large, so trying again is no use
//                  These are for a commit and say what the engine says (tests/real/RESULTS.md). In all of them nobody
//                  knows for sure: old: not done, another server has the actor. disk: done, with the same words.
//                  expired: not done, it took too long
//                  getpages: not done, the engine did not send a page of the database in time
//                  invalid: at once, not done, and never will be
//                  These are for any request (docs/rivet-errors.md): slow: not done, the storage has too much to do and
//                  names a pause. never: done, but the answer is lost, as when Rivet's queue of answers is full
//                  These two are for a limit on answers (docs/answer-limit-judged.md). late: done now, and the answer
//                  comes LATE_MS (300000) later, also after the end of the actor. held: carried out only HELD_MS
//                  (300000) later, and what was sent after it goes first; never, if the actor ends before that
//   A begin that is late or never answered holds up the others until Rivet ends it after 60 s; they hear "expired"
//   SQL=file       every request to the database: what it is, its text, and the kind and length of its values
//   NOEND=n        the server does not hear of the first n ends of the actor, which starts again as always
//   STOP=n         at the n-th moment only this actor is told to stop. It ends as soon as nothing of it is open. If that
//                  takes longer than GRACE ms, the next life starts beside the old one, and its end is never told
//   A life whose end was not told keeps its handle: what it asks for is answered with "closed"
//   PLAIN=1        a mistake in a statement has no name of its own, as with a database beside the server
//   REJECTED=x     the engine refuses this server when it registers, for the reason x
//   NOREPLY=n      Rivet does not accept the first n error answers
//   NOSTOP=n       the first n times Rivet does not let the actor stop itself: it says that the start is not over
//   QUEUE=n        how many requests outside a transaction may wait (128, as in Rivet)
//   CLOSED=1       after such a failure the database refuses everything until the actor starts again
//   END=n          at the n-th moment the actor ends here, and starts again a little later, in the same process
//   ENDFIRST=1     then the end is told first, and what was still asked for is answered after it
//   LEAVE=n        at the n-th moment this process gets SIGTERM. The actor may finish for GRACE ms (15000) and is then
//   cut
//                  off. "early": it was ready to go while the storage still owed it an answer
//   COMMIT_MS=n    every commit of a transaction takes n ms
//   READ_MS=n      every statement without a transaction that changes nothing takes n ms
//   DEAF=1         Rivet never says that serving has ended
//   WALL=n[:times]  the machine under the computers fails at the n-th run of one, and `times`-1 more after it
//   SPOIL=n        the n-th waiting call that comes back from its example (runner/example.c) has been damaged in between
//   SPOIL_REST=n   the same for what the rest of such a call was
//   UPTIME=s WALL_S=s   how long this machine has been running, and how far its time of day is off
//   NUMBERED=1     the actions of probe have a number of their caller: their text. NUMBERED=some: only those that begin
//                  with #
//   GAVE_UP=n      Rivet has told the caller of the n-th action already that its time is over
//   ACTOR=name     which actor of the image gets the actions: waiter (default), risky, or probe (guest.c)
//   PAD=n          the first answer to a statement of an actor has one more column, with n bytes in it
//   COUNTED=1      at each event LOG says how many bytes the server counts for the calls that do not run
//   HELD=1         LOG says how much memory the open calls take, and the whole process, whenever nothing is left to do but
//                  to wait, and the process also before the first call
//   LOOP=n LOOP_CALL=action:text   this call n times, one after the other, and LOG says how long all but the first tenth
//                  took. LOOP_AT=ms: it begins at this time of day. With FROZEN_PROCESSES each process does the same, with
//                  LOG.pid of its own, and then waits for SIGTERM. DB has to be :memory: then. LOOP_OPEN=1: each begins
//                  as soon as the one before waits, so in the end all of them wait. Each # in the text is another letter in every call
//   SLICE=ns       how long a computer may run before it has to let others go first
//   PAGES=n        a commit may make the database at most n pages larger (Rivet: change 32768 pages)
//   ACTOR_KEY=x    the key of the actor (default a1), which callers choose. Rivet puts it into the metadata of an error
//   KEY_JSON=[..] REGION=x   the actor's key (default ["a1"]) and where this server says that it runs
//   ACTOR_ID=x NAMESPACE=y   what Rivet calls this actor (default a1 in one). NAMELESS=n: it cannot say in the first n
//   lives NOTX=1         breaks the promise on purpose: a write and its save are no longer one transaction
#include <signal.h>
#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "rivetkit.h"
__attribute__((weak)) long counted_bytes(void) { // planned.c, where it is part of the program
    return 0;
}
__attribute__((weak)) long held_bytes(uint64_t actor) { // the same
    return 0;
}
static sqlite3 *db;
static FILE *lg;
static long requests, commits; // what the server sent to the database since it started
static long moment, die, end_at, leave_at, stop_at, clock_ns;
// Leaving: when the server was told, what it has not heard yet, and until when its actor may finish.
static long told_at, tell_done, tell_abort, grace_end;
static int must_end;
static void stop_actor(void) {
    tell_abort = 1, grace_end = clock_ns + atol(getenv("GRACE") ?: "15000") * 1000000;
}
static int notx;
int hv_vcpu_run(uint64_t);
void test_packed(uint8_t *p, size_t n) {
    static long calls_;
    if (n && getenv("SPOIL") && ++calls_ == atol(getenv("SPOIL")))
        p[n / 2] ^= 255;
}
void test_small(uint8_t *p, size_t n) {
    static long calls_;
    if (getenv("SPOIL_REST") && ++calls_ == atol(getenv("SPOIL_REST")))
        p[n / 2] ^= 255;
}
int test_run(uint64_t c) {
    static long runs, first, last;
    if (!runs++ && getenv("WALL"))
        last = sscanf(getenv("WALL"), "%ld:%ld", &first, &last) == 2 ? first + last : first + 1;
    if (runs < first || runs >= last)
        return hv_vcpu_run(c);
    if (lg)
        fprintf(lg, "fault the wall\n"), fflush(lg);
    return 1;
}
static void point(void) {
    if (++moment == die)
        _exit(137);
    if (moment == end_at)
        must_end = 1;
    if (moment == leave_at)
        raise(SIGTERM);
    if (moment == stop_at)
        stop_actor();
}
unsigned long long sim_clock(int which) {
    static long up = -1, wall;
    if (up < 0)
        up = atol(getenv("UPTIME") ?: "0"), wall = atol(getenv("WALL_S") ?: "0");
    return which == CLOCK_REALTIME ? 1800000000000000000ull + wall * 1000000000 + clock_ns
                                   : up * 1000000000 + 1000000000 + clock_ns;
}
// With SEED the server's call numbers are the same in every run, or two runs would read their saved calls in another
// order. The order still differs between seeds. Every life of the server needs a seed of its own.
void arc4random_buf(void *to, size_t n) {
    static uint64_t x;
    if (!x && getenv("SEED"))
        x = strtoull(getenv("SEED"), 0, 10) * 2 + 1;
    for (uint8_t *p = to; n--; p++)
        if (x) {
            x = x * 6364136223846793005 + 1442695040888963407;
            uint64_t v = (x ^ x >> 29) * 0xbf58476d1ce4e5b9;
            *p = v >> 56;
        } else
            *p = arc4random();
}
static void must(int ok, const char *m) {
    if (!ok) {
        fprintf(stderr, "stand-in: %s: %s\n", m, db ? sqlite3_errmsg(db) : "");
        _exit(3);
    }
}
static char *dup_(const void *p, size_t n) {
    char *d = calloc(1, n + 1);
    if (n)
        memcpy(d, p, n);
    return d;
}
struct rk_error {
    char g[32], c[48], m[500], why[1200]; // why: its metadata, as JSON (tests/calls/standin.c writes it too)
};
static rk_error err;
// What Rivet's library says when a commit changes too many pages. Read from the engine by others (3.1.4 and 3.1.5).
static const char TOO_MUCH[] =
    "sqlite transaction changes more than 32768 pages (128 MiB), the most one commit can hold, so the statement failed "
    "and its changes were rolled back; split the work into smaller transactions. VACUUM rewrites the whole database in "
    "one transaction, so it only runs while the database's in-use pages fit under this limit";
static int backtraces; // Rust's error library puts one behind the text of an error, if the environment asks for it
static void set_err(const char *g, const char *c, const char *m) {
    snprintf(err.g, sizeof err.g, "%s", g), snprintf(err.c, sizeof err.c, "%s", c);
    snprintf(err.m, sizeof err.m, "%s", m), err.why[0] = 0;
}
// An error without a name of its own, as Rivet's C interface hands it on: only the metadata says what it was, behind
// the actor.
static void set_plain_err(const char *why) {
    char key[400];
    size_t n = 0;
    for (const char *k = getenv("ACTOR_KEY") ?: "a1"; *k && n < sizeof key - 2; key[n++] = *k++)
        if (*k == '"' || *k == '\\')
            key[n++] = '\\';
    key[n] = 0;
    set_err("core", "internal_error", "An internal error occurred");
    snprintf(err.why, sizeof err.why, "{\"error\":\"actor %s generation 1 key %s\\n\\nCaused by:\\n    %s%s%s\"}",
             getenv("ACTOR_ID") ?: "a1", key, why == TOO_MUCH ? "" : "failed to step sqlite execute statement: ", why,
             backtraces ? "\\n\\nStack backtrace:\\n   0: anyhow::error::from" : "");
}
static void set_mistake(void) { // a statement of the program that SQLite does not accept
    if (getenv("PLAIN"))
        set_plain_err(sqlite3_errmsg(db));
    else
        set_err("sqlite", "remote_execution_failed", sqlite3_errmsg(db));
}
static void set_doubt(void) {
    set_err("sqlite", "remote_indeterminate_result", "it may have happened");
    snprintf(err.why, sizeof err.why, "{\"operation\":\"commit\"}");
}
// Requests to the database, worked off one at a time. An open transaction keeps the others waiting.
enum { RUN, BEGIN, COMMIT, ROLLBACK, BATCH };
struct op {
    int what;
    uint64_t tx, user;
    char *sql;
    size_t len, n;
    rk_sql_value *v;
    long life;
    rk_sql_result *early; // with EARLY: the answer as it was when the question came
    long since;           // when it was asked for
    long due;             // held: when it is carried out
    int fail; // 0, or the first letter of how: 'a' and 'd' are done and reported as failed, the others are not done
    struct op *more, *next; // more: the other statements of a batch
};
static struct op *ops, *put_off;
// An answer that is ready and comes later.
static struct answer {
    long due, life;
    uint64_t user, tx; // tx: of a begin
    int bad;
    rk_op_result out;
    rk_sql_result res;
    rk_error err;
    struct answer *next;
} *late;
static int lost_begin; // the open transaction is one that the server has not heard of
static sqlite3 *other; // sees only what is committed
static int execute(struct op *o);
static uint64_t open_tx, last_tx, released;
static long expires;
// Which life of the actor a handle belongs to: actors are LIFE + 1, + 2 ..., transactions count from TX(life).
#define LIFE 1000000
#define TX(l) ((uint64_t)(l) << 32)
static long life, fail_n, fail_times, failed_ops, seen;
static char untold[64]; // the lives whose end the server has not heard of
static struct { int handle, awake, tx, lost, over, ours; } holds[64] = {[1] = {.handle = 1}}; // what the server still has of each life, its lost answers, whether its end was told, and whether it began here and not in tests/calls/standin.c
static int overdue; // its time to finish was over before it had finished
static int closed, fail_how, ending, gone; // gone: the server was told that this life is over
static char fail_what[20];
static int is_kind(const struct op *o, const char *w) {
    const char *k = o->what == RUN && strstr(o->sql, "INTO _engine") ? "stored"
                    : o->what == RUN && strstr(o->sql, " _job")      ? (*o->sql == 'D' ? "unjob" : "job")
                    : o->what == RUN && strstr(o->sql, " _planned")  ? (*o->sql == 'S' ? "earliest" : "plan")
                    : o->what == BEGIN                               ? "begin"
                    : o->what == COMMIT                              ? "commit"
                    : o->what == ROLLBACK                            ? "rollback"
                    : o->what == BATCH                               ? (strstr(o->sql, "copy") ? "copy" : "end")
                    : !strncmp(o->sql, "INSERT INTO _frozen ", 20)   ? (o->tx ? "save" : "wait")
                    : !strncmp(o->sql, "DELETE FROM _frozen", 19)    ? "delete"
                    : strstr(o->sql, "FROM _frozen WHERE id =")      ? "again"
                    : strstr(o->sql, "FROM _frozen")                 ? "load"
                    : strstr(o->sql, "CREATE TABLE")                 ? "table"
                                                                     : "statement";
    if (!strcmp(w, "read")) // of guest.c, outside a transaction
        return o->what == RUN && !o->tx && strstr(o->sql, "AS n FROM log");
    return !strcmp(w, "any") ? strcmp(k, "table") != 0 : !strcmp(w, k);
}
static rk_sql_result res;
static rk_op_result out;
static long next_due(void) { // of what comes later, or 0
    long t = lost_begin ? expires : 0;
    for (struct answer *a = late; a; a = a->next)
        t = !t || a->due < t ? a->due : t;
    for (struct op *o = put_off; o; o = o->next)
        t = !t || o->due < t ? o->due : t;
    return t;
}
static int open_calls(void) {
    static const char *q[] = {"SELECT count(*) FROM _frozen", "SELECT count(*) FROM _calls WHERE state NOT IN (1, 2, 3)"};
    int n = 0;
    for (int i = 0; i < 2; i++) { // a table may be missing
        sqlite3_stmt *s;
        if (!sqlite3_prepare_v2(db, q[i], -1, &s, 0) && sqlite3_step(s) == SQLITE_ROW)
            n += sqlite3_column_int64(s, 0);
        sqlite3_finalize(s);
    }
    return n;
}
static void answer_later(const struct op *o, int bad) {
    struct answer *a = calloc(1, sizeof *a), **e = &late;
    *a = (struct answer){.due = clock_ns + atol(getenv("LATE_MS") ?: "300000") * 1000000, .life = o->life, .user = o->user,
                         .bad = bad, .out = out, .res = res, .err = err, .tx = o->what == BEGIN && !bad ? out.handle : 0};
    while (*e)
        e = &(*e)->next;
    *e = a;
}
static void start_planned(void) {
    sqlite3_stmt *s;
    must(!sqlite3_prepare_v2(db, "UPDATE _planned SET begun = 1 WHERE due <= ?", -1, &s, 0), "no planned calls");
    sqlite3_bind_int64(s, 1, sim_clock(CLOCK_REALTIME));
    sqlite3_step(s), sqlite3_finalize(s);
}
static int is_job(const struct op *o) {
    return is_kind(o, "job") || is_kind(o, "unjob");
}
// With STORY: what the server did, for story.py. What happens in the database is written by triggers, in the same
// transaction; the rest goes to DB.story, each line behind the last line of `_trace` that is committed by then.
static void story(const char *what, const void *a, size_t na, const void *b, size_t nb) {
    if (!getenv("STORY"))
        return;
    char path[1000];
    snprintf(path, sizeof path, "%s.story", getenv("DB"));
    sqlite3_stmt *s;
    long long mark = 0;
    if (!sqlite3_prepare_v2(other, "SELECT max(seq) FROM _trace", -1, &s, 0)) {
        if (sqlite3_step(s) == SQLITE_ROW)
            mark = sqlite3_column_int64(s, 0);
        sqlite3_finalize(s);
    }
    FILE *f = fopen(path, "a");
    fprintf(f, "%lld %s ", mark, what);
    for (size_t i = 0; i < na; i++)
        fprintf(f, "%02x", ((const uint8_t *)a)[i]);
    fprintf(f, " ");
    for (size_t i = 0; i < nb; i++)
        fprintf(f, "%02x", ((const uint8_t *)b)[i]);
    fprintf(f, "\n");
    fclose(f);
}
static void sql_wall(sqlite3_context *c, int n, sqlite3_value **v) {
    sqlite3_result_int64(c, sim_clock(CLOCK_REALTIME));
}
static void watch_tables(void) { // some of them are not there yet: then the next time
#define TRACE(what) " BEGIN INSERT INTO _trace VALUES (NULL, " what ", sim_wall()); END"
    static const char *t[] = {
        "CREATE TRIGGER IF NOT EXISTS _t1 AFTER INSERT ON _frozen" TRACE("'save', NEW.id, NEW.computer, NEW.due"),
        "CREATE TRIGGER IF NOT EXISTS _t2 AFTER UPDATE ON _frozen" TRACE("'save', NEW.id, NEW.computer, NEW.due"),
        "CREATE TRIGGER IF NOT EXISTS _t3 AFTER DELETE ON _frozen" TRACE("'delete', OLD.id, NULL, 0"),
        "CREATE TRIGGER IF NOT EXISTS _t4 AFTER INSERT ON log" TRACE("'log', NEW.what, NULL, 0"),
        "CREATE TRIGGER IF NOT EXISTS _t5 AFTER INSERT ON _planned" TRACE(
            "'plan', NEW.number, CAST(NEW.action || x'00' || NEW.args AS BLOB), NEW.due")};
    for (int i = 0; getenv("STORY") && i < 5; i++)
        sqlite3_exec(db, t[i], 0, 0, 0);
}
// Rivet's library takes only texts that are UTF-8. Anything else is refused at once.
static int is_text(const void *t, size_t n) {
    const uint8_t *p = t;
    for (size_t i = 0; i < n;) {
        int more = p[i] < 0x80                   ? 0
                   : p[i] >= 0xc2 && p[i] < 0xe0 ? 1
                   : p[i] >> 4 == 14             ? 2
                   : p[i] >= 0xf0 && p[i] < 0xf5 ? 3
                                                 : -1;
        uint32_t c = more < 1 ? p[i] : p[i] & 0x3f >> more;
        if (more < 0 || more >= n - i)
            return 0;
        for (int k = 1; k <= more; k++) {
            if (p[i + k] >> 6 != 2)
                return 0;
            c = c << 6 | p[i + k] & 63;
        }
        if (more == 2 && (c < 0x800 || c >> 11 == 27) || more == 3 && (c < 0x10000 || c > 0x10ffff))
            return 0;
        i += more + 1;
    }
    return 1;
}
static int good_texts(rk_str q, const rk_sql_value *v, size_t n) {
    for (size_t i = 0; i < n; i++)
        if (v[i].kind == RK_SQL_TEXT && !is_text(v[i].bytes.ptr, v[i].bytes.len))
            return 0;
    return is_text(q.ptr, q.len);
}
static rk_status no_text(void) {
    fprintf(lg, "not UTF-8\n"), fflush(lg);
    set_err("core", "internal_error", "An internal error occurred");
    return RK_STATUS_INVALID_ARG;
}
// Takes a request. Returns the status of a request that is refused at once.
static rk_status push(int what, uint64_t ctx, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t user) {
    if (!good_texts(q, v, n))
        return no_text();
    if (getenv("SQL")) {
        FILE *f = fopen(getenv("SQL"), "a");
        fprintf(f, "%d%s %.*s |", what, tx ? " tx" : "", (int)q.len, q.ptr);
        for (size_t i = 0; i < n; i++)
            fprintf(f, " %d:%zu", (int)v[i].kind,
                    v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB ? (size_t)v[i].bytes.len : 0);
        fprintf(f, "\n"), fclose(f);
    }
    struct op *o = calloc(1, sizeof *o), **e = &ops;
    must(tx || ctx > LIFE && ctx <= LIFE + life && holds[ctx - LIFE].handle, "a handle is used that is given back");
    o->life = tx ? tx >> 32 : ctx - LIFE;
    if (ending) // the end is on its way, but the server has not heard of it yet
        return RK_STATUS_INVALID_STATE;
    if (o->life != life || gone) {
        fprintf(lg, "after_end %.*s\n", (int)(q.len < 40 ? q.len : 40), q.ptr);
        fflush(lg);
        if (!untold[o->life % 64])
            return RK_STATUS_INVALID_ARG;
        o->user = user, o->fail = 'c'; // the handle is still good, the database is closed
        while (*e)
            e = &(*e)->next;
        *e = o;
        return 0;
    }
    o->since = clock_ns, o->what = what, o->tx = tx, o->user = user, o->sql = dup_(q.ptr, q.len), o->len = q.len,
    o->n = n;
    o->v = calloc(n + 1, sizeof *v);
    for (size_t i = 0; i < n; i++) {
        o->v[i] = v[i];
        if (v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB)
            o->v[i].bytes.ptr = (uint8_t *)dup_(v[i].bytes.ptr, v[i].bytes.len);
    }
    if (is_kind(o, fail_what) && ++seen >= fail_n && (!fail_times || failed_ops < fail_times)) {
        failed_ops++;
        fprintf(lg, "fault %s\n", o->what == RUN ? o->sql : q.ptr);
        fflush(lg);
        if (fail_how == 'i')
            return RK_STATUS_INVALID_ARG;
        if (fail_how == 'r')
            return RK_STATUS_OVERLOADED;
        o->fail = fail_how;
    }
    // Outside a transaction QUEUE requests (128) can wait. Rivet refuses the next, and does not let it wait for that.
    size_t waiting = 0;
    for (struct op *i = ops; i && !tx && user; i = i->next) // without `user` it is a part of a batch
        waiting += !i->tx && i->fail != 'q';
    if (waiting >= (size_t)atol(getenv("QUEUE") ?: "128")) {
        fprintf(lg, "queue full\n"), fflush(lg);
        o->fail = 'q';
    }
    // Rivet may read before a commit and answer after it.
    if (getenv("EARLY") && is_kind(o, "earliest")) {
        sqlite3 *d = db;
        db = other, must(!execute(o), "EARLY"), db = d;
        *(o->early = malloc(sizeof res)) = res;
    }
    while (*e)
        e = &(*e)->next;
    *e = o;
    return 0;
}
static long pad;
// What the actor's own code sends, as opposed to the server's own statements.
static int of_actor(struct op *o) {
    return o->what == RUN && !strstr(o->sql, "_frozen") && !strstr(o->sql, " _job") &&
           !strstr(o->sql, "CREATE TABLE") && !strstr(o->sql, " _life") && !strstr(o->sql, " _calls") &&
           !strstr(o->sql, " _planned");
}
static int execute(struct op *o) {
    memset(&res, 0, sizeof res);
    if (o->early) {
        res = *o->early, out.kind = RK_OP_SQL_RESULT, out.sql = &res;
        return 0;
    }
    sqlite3_stmt *s;
    if (sqlite3_prepare_v2(db, o->sql, o->len, &s, 0)) {
        set_mistake();
        return 1;
    }
    for (size_t i = 0; i < o->n; i++) {
        rk_sql_value *v = o->v + i;
        if (v->kind == RK_SQL_INTEGER)
            sqlite3_bind_int64(s, i + 1, v->integer);
        else if (v->kind == RK_SQL_FLOAT)
            sqlite3_bind_double(s, i + 1, v->real);
        else if (v->kind == RK_SQL_TEXT)
            sqlite3_bind_text(s, i + 1, (char *)v->bytes.ptr, v->bytes.len, SQLITE_STATIC);
        else if (v->kind == RK_SQL_BLOB)
            sqlite3_bind_blob(s, i + 1, v->bytes.ptr, v->bytes.len, SQLITE_STATIC);
    }
    int c = sqlite3_column_count(s), r;
    long more = of_actor(o) ? pad : 0;
    int cols = c + (more > 0);
    rk_str *names = calloc(cols + 1, sizeof *names);
    names[c] = (rk_str){"pad", 3};
    for (int i = 0; i < c; i++)
        names[i].ptr = strdup(sqlite3_column_name(s, i)), names[i].len = strlen(names[i].ptr);
    rk_sql_value *cells = 0;
    size_t rows = 0;
    while ((r = sqlite3_step(s)) == SQLITE_ROW) {
        cells = realloc(cells, (rows + 1) * cols * sizeof *cells);
        if (more) {
            pad = 0;
            char *x = malloc(more);
            memset(x, 'x', more);
            cells[rows * cols + c] = (rk_sql_value){.kind = RK_SQL_TEXT, .bytes = {(uint8_t *)x, more}};
        }
        for (int i = 0; i < c; i++) {
            rk_sql_value *v = cells + rows * cols + i;
            memset(v, 0, sizeof *v);
            int t = sqlite3_column_type(s, i);
            v->kind = t == SQLITE_INTEGER ? RK_SQL_INTEGER
                      : t == SQLITE_FLOAT ? RK_SQL_FLOAT
                      : t == SQLITE_TEXT  ? RK_SQL_TEXT
                      : t == SQLITE_BLOB  ? RK_SQL_BLOB
                                          : RK_SQL_NULL;
            v->integer = sqlite3_column_int64(s, i), v->real = sqlite3_column_double(s, i);
            if (t == SQLITE_TEXT || t == SQLITE_BLOB) {
                const void *p = sqlite3_column_blob(s, i);
                v->bytes.len = sqlite3_column_bytes(s, i), v->bytes.ptr = (uint8_t *)dup_(p, v->bytes.len);
            }
        }
        rows++;
    }
    sqlite3_finalize(s);
    res = (rk_sql_result){.columns = names, .column_count = cols, .cells = cells, .row_count = rows};
    out.kind = RK_OP_SQL_RESULT, out.sql = &res;
    if (r != SQLITE_DONE)
        set_mistake();
    return r != SQLITE_DONE;
}
static int sql(const char *q) {
    if (notx || !sqlite3_exec(db, q, 0, 0, 0))
        return 0;
    set_err("sqlite", "remote_execution_failed", sqlite3_errmsg(db));
    return 1;
}
// The end of a transaction, as Rivet's library does it (finish_transaction_inner in rivetkit-core): one that SQLite
// refuses to commit is taken back, and one that is over already, as after INSERT OR ROLLBACK, is no error when it is
// taken back.
static long pages_before, pages_most;
static long pages(void) {
    sqlite3_stmt *s;
    must(!sqlite3_prepare_v2(db, "PRAGMA page_count", -1, &s, 0) && sqlite3_step(s) == SQLITE_ROW, "no page count");
    long n = sqlite3_column_int64(s, 0);
    sqlite3_finalize(s);
    return n;
}
static int finish(int commit) {
    int much = commit && pages_most && pages() - pages_before > pages_most, bad = much || commit && sql("COMMIT");
    char said[sizeof err.m];
    snprintf(said, sizeof said, "%s", err.m);
    const char *why = much ? TOO_MUCH : said;
    if (bad)
        fprintf(lg, "refused %.40s\n", why), fflush(lg);
    if ((bad || !commit) && !sqlite3_get_autocommit(db)) {
        must(!sql("ROLLBACK"), "a transaction cannot be taken back");
    }
    if (bad)
        set_plain_err(why), fprintf(lg, "metadata %s\n", err.why), fflush(lg);
    return bad;
}
// What the actor's life looks like: it starts, moves its tables forward, wakes, and gets its calls.
enum { READY, START, MIGRATE, WAKE, SEND, REST };
enum { SLEEP_REPLY = 2 };
static int phase = -1, answered = 1, asked, open_replies, regions, sleeping, hears_sleep;
static char *calls;
static char names[1 << 20][64], waits[1 << 20];
static uint8_t args[200000]; // the longest text a test may ask for
// The same call again and again, for measuring (tests/computer): real time, and nothing is written for each call.
static long loop, looped, loop_began;
static long real_clock(clockid_t id) {
    struct timespec t;
    clock_gettime(id, &t);
    return t.tv_sec * 1000000000 + t.tv_nsec;
}
#ifdef __APPLE__
#include <mach/mach.h>
#include <malloc/malloc.h>
static void held(long bytes) {
    task_vm_info_data_t t;
    mach_msg_type_number_t n = TASK_VM_INFO_COUNT;
    if (getenv("HELD") && !task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&t, &n))
        fprintf(lg, "held %d calls, %ld bytes, process %llu, in use %zu\n", open_replies, bytes, t.phys_footprint, mstats().bytes_used), fflush(lg);
}
#else
static void held(long bytes) {
}
#endif
static char *loop_call(void) {
    static char s[300];
    const char *at = getenv("LOOP_AT");
    if (!looped && at)
        while (real_clock(CLOCK_REALTIME) / 1000000 < atol(at))
            usleep(1000);
    if (looped == loop / 10) // the first ones warm it up
        loop_began = real_clock(CLOCK_MONOTONIC);
    if (!asked)
        held(0);
    static unsigned seed = 1;
    snprintf(s, sizeof s, "%s", getenv("LOOP_CALL"));
    for (char *p = s; *p; p++)
        if (*p == '#')
            *p = 'a' + rand_r(&seed) % 26;
    return s;
}
#ifdef FEED
static void feed_end(void);
#endif
static void loop_done(int ok) {
    static long bad;
    bad += !ok;
    if (++looped < loop)
        return;
#ifdef FEED
    feed_end();
#endif
    fprintf(lg, "looped %ld calls in %ld ns, %ld failed\n", loop - loop / 10,
            real_clock(CLOCK_MONOTONIC) - loop_began, bad);
    fflush(lg);
    if (getenv("FROZEN_PARENT")) // else the first process would start this one again
        pause();
}
static const char *actor;
static rk_str as_str(const char *s) {
    return (rk_str){s, strlen(s)};
}
static rk_ev_registry ev_reg;
static rk_ev_actor_starting ev_start;
static rk_ev_action ev_act;
static size_t cbor_text(uint8_t *p, const char *s) {
    size_t n = strlen(s), k = 0;
    if (n < 24)
        p[k++] = 0x60 + n;
    else if (n < 256)
        p[k++] = 0x78, p[k++] = n;
    else {
        p[k++] = 0x7a;
        for (int i = 24; i >= 0; i -= 8)
            p[k++] = n >> i;
    }
    memcpy(p + k, s, n);
    return n + k;
}
#ifdef FEED // a demo sends the calls of LOOP itself, each with arguments of its own, and gets every answer (demo/every-point)
#include FEED
#endif
// A request and its answer, once the server has read them. Only with LOOP: a test may want to see them later.
static struct op *spent;
static void let_go(void) {
    for (struct op *o = spent, *next; o; o = next) {
        next = o == spent ? o->more : o->next; // a batch, and then its parts
        for (size_t i = 0; i < o->n; i++)
            if (o->v[i].kind == RK_SQL_TEXT || o->v[i].kind == RK_SQL_BLOB)
                free((void *)o->v[i].bytes.ptr);
        free(o->v), free(o->sql), free(o);
    }
    for (size_t i = 0; spent && i < res.column_count; i++)
        free((void *)res.columns[i].ptr);
    for (size_t i = 0; spent && i < res.column_count * res.row_count; i++)
        if (res.cells[i].kind == RK_SQL_TEXT || res.cells[i].kind == RK_SQL_BLOB)
            free((void *)res.cells[i].bytes.ptr);
    if (spent)
        free((void *)res.columns), free((void *)res.cells), memset(&res, 0, sizeof res);
    spent = 0;
}
rk_status rk_cq_wait(rk_runtime *r, uint64_t q, rk_completion *c, size_t cap, uint64_t ms, size_t *n, uint64_t *id,
                     rk_error **e) {
    let_go();
    memset(c, 0, sizeof *c);
    *n = 1;
    c->actor = LIFE + life;
    if (open_tx && open_tx == released && clock_ns >= expires) {
        sql("ROLLBACK"), open_tx = 0;
        for (struct op *o = ops; o && lost_begin; o = o->next)
            o->fail = o->fail ?: 'e';
        lost_begin = 0;
    }
    for (struct answer **p = &late; *p; p = &(*p)->next) {
        static struct answer a;
        if ((*p)->due > clock_ns)
            continue;
        a = **p, free(*p), *p = a.next;
        fprintf(lg, "late answer%s\n", a.life != life ? " to an earlier life" : gone ? " after the end" : ""), fflush(lg);
        if (a.tx && a.tx == open_tx)
            released = lost_begin = 0;
        if (a.out.kind == RK_OP_SQL_RESULT)
            a.out.sql = &a.res;
        holds[a.life].tx += a.tx != 0;
        c->actor = LIFE + a.life, c->kind = RK_EV_OP_COMPLETE, c->user_data = a.user, c->payload = &a.out;
        if (a.bad)
            c->status = RK_STATUS_ERROR, c->error = &a.err;
        return 0;
    }
    for (struct op **p = &put_off, *o; (o = *p);) {
        if (!ending && !must_end && o->due > clock_ns) {
            p = &o->next;
            continue;
        }
        *p = o->next, o->next = ops, ops = o, o->fail = 0; // if the actor ends, it hears so with the others
        fprintf(lg, "held until now\n"), fflush(lg);
    }
    if (tell_done) { // comes at once, long before the actors are gone
        tell_done = 0;
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SHUTDOWN_DONE, c->payload = &ev_reg;
        return 0;
    }
    if (tell_abort) {
        tell_abort = 0;
        c->kind = RK_EV_ACTOR_ABORTED;
        return 0;
    }
    if (told_at && phase == START) {
        if (getenv("DEAF")) {
            *n = 0;
            clock_ns += ms * 1000000;
            must(clock_ns < 3600000000000, "the server never ends");
            return 0;
        }
        fprintf(lg, "left %ld\nmoments %ld\n", (clock_ns - told_at) / 1000000, moment);
        fflush(lg);
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SERVE_ENDED, c->payload = &ev_reg;
        return 0;
    }
    if (grace_end && !ending && phase > START) {
        int free = answered && !open_replies && !regions;
        if (free && ops)
            fprintf(lg, "early %s\n", ops->sql);
        if (!free && clock_ns > grace_end)
            fprintf(lg, "cut\n");
        fflush(lg);
        if (free || clock_ns > grace_end)
            ending = 1, overdue = stop_at && !free, grace_end = 0;
    }
    // The actor ends: what it asked for and was not done yet comes back as an error, then the end itself.
    if (must_end && phase > START)
        must_end = 0, ending = 1;
    if (ending && ops && !getenv("ENDFIRST") || gone && ops) {
        struct op *o = ops;
        ops = o->next;
        set_err("sqlite", "closed", "the actor has ended");
        c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err;
        return 0;
    }
    if (ending) {
        if (open_tx)
            sql("ROLLBACK");
        for (int i = 0; i < asked; i++)
            if (waits[i])
                fprintf(lg, "unanswered %s\n", names[i]), waits[i] = 0;
        fflush(lg);
        open_tx = ending = closed = open_replies = regions = sleeping = 0, answered = 1, phase = START, gone = 1;
        lost_begin = 0;
        static int unheard;
        if (overdue || unheard < atol(getenv("NOEND") ?: "0")) {
            unheard += !overdue, overdue = 0, *n = 0;
            untold[life] = 1;
            fprintf(lg, "the end is not reported\n"), fflush(lg);
            return 0;
        }
        c->kind = RK_EV_ACTOR_ENDED, holds[life].over = 1, fprintf(lg, "over\n"), fflush(lg);
        return 0;
    }
    if (phase == READY) {
        static int rejected; // both waits hear it, the one for the start first
        phase = getenv("REJECTED") ? READY : START;
        c->kind = RK_EV_REGISTRY, c->payload = &ev_reg;
        ev_reg.event = rejected++ ? RK_REGISTRY_SERVE_ENDED : RK_REGISTRY_READY;
        if (phase == READY) {
            set_err("core", "internal_error", "An internal error occurred");
            snprintf(err.why, sizeof err.why, "{\"error\":\"the engine refused this server: %s\"}", getenv("REJECTED"));
            c->status = RK_STATUS_ERROR, c->error = &err;
        }
        return 0;
    }
    if (phase == START) {
        phase = MIGRATE;
        holds[life].over |= life && untold[life]; // the new life says so
        c->actor = LIFE + ++life, gone = 0, holds[life].handle = holds[life].ours = 1;
        must(life < 50, "the actor never stays up");
        c->kind = RK_EV_ACTOR_STARTING, ev_start.name = as_str(actor), c->payload = &ev_start;
        ev_start.actor_id = as_str(getenv("ACTOR_ID") ?: "a1"), ev_start.region = as_str(getenv("REGION") ?: "here");
        static char *key; // exactly as long as it is, so that the address checker sees whoever reads on
        ev_start.key_json = as_str(getenv("KEY_JSON") ?: "[\"a1\"]");
        free(key), key = malloc(ev_start.key_json.len), memcpy(key, ev_start.key_json.ptr, ev_start.key_json.len);
        ev_start.key_json.ptr = key;
        return 0;
    }
    if (phase == MIGRATE && answered) {
        phase = WAKE, answered = 0;
        c->kind = RK_EV_ON_MIGRATE, c->reply = 1;
        return 0;
    }
    if (phase == WAKE && answered) {
        phase = SEND, answered = 0;
        c->kind = RK_EV_ON_WAKE, c->reply = 1;
        return 0;
    }
    // An actor falls asleep: it is told, and calls may still come before it has answered.
    int sleep_next = phase == SEND && answered && calls && !strncmp(calls, "sleep:", 6);
    if (sleep_next && (!open_replies && !regions || !strncmp(calls, "sleep:now", 9))) {
        strsep(&calls, ",");
        if (hears_sleep) {
            must(!sleeping, "asleep twice");
            sleeping = 1, c->kind = RK_EV_ON_SLEEP, c->reply = SLEEP_REPLY;
            point();
            return 0;
        }
        sleep_next = 0;
    }
    if (phase == SEND && answered && calls && !strncmp(calls, "arrive:", 7)) {
        strsep(&calls, ",");
        must(!rename(getenv("ARRIVE"), getenv("ARRIVE_AS")), "nothing arrived");
    }
    // The table starts the planned calls that are due when the actor starts and whenever the job fires.
    static int begun;
    if (phase == SEND && answered && !begun)
        begun = 1, start_planned();
    // `pass:N` lets N ms go by once the server asks for nothing more, and the job fires in that time as in Rivet.
    static char beat[10]; // the server reads the name after this function has returned
    char *fired = 0;
    strcpy(beat, "_frozen:x");
    if (phase == SEND && answered && calls && !strncmp(calls, "pass:", 5) && !ops && !sleeping) {
        static long long until;
        long long now = sim_clock(CLOCK_REALTIME) / 1000000, at = 0;
        if (!until)
            until = now + atol(calls + 5);
        sqlite3_stmt *q;
        must(!sqlite3_prepare_v2(db, "SELECT at FROM _job", -1, &q, 0), "no jobs");
        if (sqlite3_step(q) == SQLITE_ROW)
            at = sqlite3_column_int64(q, 0);
        sqlite3_finalize(q);
        long long to = at && at <= until ? at : until;
        if (next_due() && next_due() < clock_ns + (to - now) * 1000000) {
            clock_ns = next_due(), *n = 0;
            return 0;
        }
        clock_ns += to > now ? (to - now) * 1000000 : 0;
        if (at && at <= until) {
            fprintf(lg, "beat %lld\n", to - 1800000000000), fflush(lg);
            sql("UPDATE _job SET at = at + every_ms"), start_planned();
            fired = beat;
        } else
            until = 0, strsep(&calls, ",");
    }
    // `quiet:` holds the calls after it back until the server has asked for nothing more.
    int quiet = phase == SEND && answered && calls && !strncmp(calls, "quiet:", 6);
    if (quiet && !ops && !sleeping)
        strsep(&calls, ","), quiet = 0;
    int at_once = getenv("LOOP_OPEN") != 0;
    if (loop && phase == SEND && answered && (at_once ? !ops : !open_replies) && asked < loop)
        calls = loop_call();
    if (loop && phase == SEND && open_replies && !(at_once && calls))
        ;
    else if (fired || phase == SEND && answered && !sleep_next && !quiet && (!calls || strncmp(calls, "pass:", 5))) {
        char *s = fired ? fired : strsep(&calls, ",");
        if (s && *s) {
            // "action:name" with a wait of 150 ms, long enough to be saved
            char *text = strchr(s, ':');
            *text++ = 0;
            size_t k = 0;
            if (*text == '!') {
                static char said[20000];
                FILE *p = popen(text + 1, "r");
                must(p && fgets(said, sizeof said, p) && !pclose(p), "a command in CALLS");
                said[strcspn(said, "\n")] = 0, text = said;
            }
            args[k++] = 0x81, args[k++] = 0xa2;
            int exact = !strncmp(text, "0x", 2);
            k = exact ? 0 : k;
#ifdef FEED
            if (loop)
                k = feed_call(asked, args);
            else
#endif
            if (exact)
                snprintf(names[asked], sizeof names[0], "arg%d", asked);
            else
                snprintf(names[asked], sizeof names[0], "%s", text);
            if (exact) {
                for (char *x = text + 2; *x;) {
                    unsigned b;
                    if (*x == '~') {
                        size_t many = strtoul(x + 1, &x, 10);
                        must(*x++ == '~' && many < sizeof args - k, "bad spaces in CALLS");
                        memset(args + k, ' ', many), k += many;
                        continue;
                    }
                    must(k < sizeof args && x[1] && sscanf(x, "%2x", &b) == 1, "bad bytes in CALLS");
                    args[k++] = b, x += 2;
                }
            } else if (!strcmp(actor, "probe")) {
                char *star = strchr(text, '*');
                k = star ? atol(star + 1) : strlen(text);
                memset(args, 'z', k), memcpy(args, text, star ? 0 : k);
                char *some = getenv("NUMBERED");
                if (some && (strcmp(some, "some") || *text == '#')) { // [text, {frozen_call: text}]
                    args[0] = 0x82, k = 1 + cbor_text(args + 1, text), args[k++] = 0xa1;
                    k += cbor_text(args + k, "frozen_call"), k += cbor_text(args + k, text);
                }
            } else if (!strcmp(actor, "risky")) {
                k += cbor_text(args + k, "total"), args[k++] = 10;
                k += cbor_text(args + k, "people"), args[k++] = atoi(text);
            } else {
                char *star = strchr(text, '*');
                if (star) {
                    long want = atol(star + 1);
                    *star = 0;
                    char *big = malloc(want + 1);
                    for (long i = 0, l = strlen(text); i < want; i++)
                        big[i] = i < l ? text[i] : 'a' + i % 26;
                    big[want] = 0, text = big;
                }
                k += cbor_text(args + k, "text"), k += cbor_text(args + k, text);
                k += cbor_text(args + k, "wait_ms"), args[k++] = 0x18, args[k++] = 150;
            }
            c->kind = RK_EV_ACTION, c->reply = 100 + asked++, open_replies++, waits[asked - 1] = 1;
            ev_act = (rk_ev_action){.name = {s, strlen(s)}, .args = {args, k}};
            ev_act.has_scheduled_fire = !strcmp(s, "_frozen") && strcmp(text, "outside");
            c->payload = &ev_act;
            c->cancel = getenv("GAVE_UP") && atoi(getenv("GAVE_UP")) == asked ? 2 : 0;
            point();
            return 0;
        }
        phase = REST;
    }
    for (struct op **p = &ops; *p; p = &(*p)->next) { // told at once, whatever the others wait for
        struct op *o = *p;
        if (o->fail == 'c') {
            *p = o->next;
            set_err("sqlite", "closed", "the actor has ended");
            c->actor = LIFE + o->life, c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user;
            c->status = RK_STATUS_ERROR, c->error = &err;
            return 0;
        }
        if (o->fail == 'q') {
            *p = o->next;
            set_err("sqlite", "transaction_queue_full",
                    "SQLite transaction coordinator queue is full. Limit is 128 operations.");
            c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err;
            return 0;
        }
    }
    for (struct op **p = &ops; *p; p = &(*p)->next) {
        struct op *o = *p;
        if (open_tx && o->tx != open_tx)
            continue;
        // A BEGIN that an actor sent as text: Rivet's own transactions wait for its end, for 60 s. Everything else goes
        // on inside it.
        int held = o->what == BEGIN && !open_tx && !sqlite3_get_autocommit(db);
        if (held && clock_ns - o->since < 60000000000)
            continue;
        // Rivet gives two changes of the job no order if the second is sent before the first is answered. With SWAP the
        // later one is carried out first.
        for (struct op **q = &o->next; is_job(o) && *q; q = &(*q)->next)
            if (is_job(*q)) {
                fprintf(lg, "two changes of the job\n"), fflush(lg);
                if (getenv("SWAP")) {
                    p = q, o = *q;
                    break;
                }
            }
        *p = o->next;
        if (o->fail == 'h') {
            o->due = clock_ns + atol(getenv("HELD_MS") ?: "300000") * 1000000, o->next = put_off, put_off = o;
            *n = 0;
            return 0;
        }
        memset(&out, 0, sizeof out);
        point();
        int bad = 0;
        long wrote = sqlite3_total_changes(db);
        requests++;
        if (closed || o->tx && o->tx != open_tx || o->fail && !strchr("adnL", o->fail)) {
            bad = 1;
            set_err("sqlite",
                    !closed && o->fail == 'l' ? "transaction_too_large"
                    : closed || o->fail       ? "remote_unavailable"
                                              : "transaction_terminal",
                    "not done");
            if (o->fail == 'g')
                set_plain_err("sqlite storage get_pages timed out before storage answered");
            else if (o->fail == 'o')
                set_plain_err("disk I/O error");
            else if (o->fail == 's')
                set_err("sqlite", "storage_overloaded",
                        "SQLite storage refused the request before running it; retry after 100 ms");
            else if (o->fail == 'e')
                set_err("sqlite", "transaction_expired", "SQLite transaction expired.");
            else if (o->fail == 'b' && o->what == COMMIT && !closed)
                set_doubt();
            if (o->fail && o->what == COMMIT) // it is over either way
                sql("ROLLBACK"), open_tx = 0;
        } else if (o->what == RUN) {
            int alone = pages_most && !o->tx; // outside a transaction the statement itself hears that it is too much
            if (alone)
                must(!sql("BEGIN"), "no transaction"), pages_before = pages();
            bad = execute(o);
            if (alone && finish(!bad))
                bad = 1;
            if (strstr(o->sql, "CREATE TABLE"))
                watch_tables();
        } else if (o->what == BATCH) {
            bad = sql("BEGIN IMMEDIATE"), pages_before = pages();
            for (struct op *i = o->more; i && !bad; i = i->next)
                bad = execute(i);
            if (finish(!bad))
                bad = 1;
        } else if (held) {
            bad = 1, set_err("sqlite", "manual_transaction_open", "Waited 60000 ms for a manual SQLite transaction");
        } else if (o->what == BEGIN) {
            bad = sql("BEGIN IMMEDIATE"), pages_before = pages();
            if (!bad && (!o->fail || o->fail == 'n' || o->fail == 'L')) {
                out.kind = RK_OP_HANDLE, out.handle = open_tx = TX(life) + ++last_tx;
                if (o->fail) // nobody has its handle, and it ends by itself
                    lost_begin = 1, released = open_tx, expires = clock_ns + 60000000000;
            } else if (!bad)
                sql("ROLLBACK");
        } else {
            bad = finish(o->what == COMMIT);
            open_tx = 0;
        }
        if (!bad &&
            (o->what == COMMIT || o->what == BATCH || o->what == RUN && !o->tx && sqlite3_total_changes(db) > wrote))
            commits++, clock_ns += o->what == COMMIT ? atol(getenv("COMMIT_MS") ?: "0") * 1000000 : 0;
        if (o->what == RUN && !o->tx && sqlite3_total_changes(db) == wrote)
            clock_ns += atol(getenv("READ_MS") ?: "0") * 1000000;
        if (o->fail == 'a')
            bad = 1, set_doubt();
        if (o->fail == 'L')
            answer_later(o, bad);
        if (o->fail == 'n')
            holds[o->life].lost++, fprintf(lg, "lost\n"), fflush(lg);
        if (o->fail == 'n' || o->fail == 'L') {
            point(), *n = 0;
            return 0;
        }
        if (o->fail == 'd')
            bad = 1, set_plain_err("disk I/O error");
        if (o->fail && getenv("CLOSED")) {
            closed = 1;
            if (open_tx)
                sql("ROLLBACK"), open_tx = 0;
        }
        if (bad)
            c->status = RK_STATUS_ERROR, c->error = &err;
        point();
        if (!bad)
            story("known", 0, 0, 0, 0);
        if (is_kind(o, "unjob") && o->due && open_calls())
            fprintf(lg, "a job is deleted under an open call\n"), fflush(lg);
        holds[o->life].tx += o->what == BEGIN && !bad;
        c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->payload = &out;
        spent = loop ? o : 0;
        return 0;
    }
    if (phase == REST && !open_replies && !regions && !sleeping && !late && !put_off) {
        int handles = 0, awake = 0, txs = 0, lost = 0;
        for (int i = 0; i <= life; i++)
            if (holds[i].over)
                handles += holds[i].handle, awake += holds[i].awake, txs += holds[i].tx, lost += holds[i].lost;
        fprintf(lg, "kept %d actors %d regions %d transactions, lost %d\n", handles, awake, txs, lost);
        fprintf(lg, "sent %ld\ncommitted %ld\nmoments %ld\n", requests, commits, moment);
        fflush(lg);
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SERVE_ENDED, c->payload = &ev_reg;
        return 0;
    }
    if (getenv("HELD") && open_replies)
        held(held_bytes(LIFE + life));
    long due = next_due();
    must(ms || due, "the server waits for ever"); // that is what 0 means to Rivet
    clock_ns = due && (!ms || due < clock_ns + ms * 1000000) ? due : clock_ns + ms * 1000000;
    must(clock_ns < atol(getenv("HOURS") ?: "1") * 3600000000000, "a call never finished");
    *n = 0;
    return 0;
}
static rk_status told(uint64_t reply, const char *how, const char *why) {
    if (!reply)
        return RK_STATUS_INVALID_ARG;
    if (reply == SLEEP_REPLY) {
        must(sleeping || gone, "answered a sleep nobody asked for");
        sleeping = 0;
        return 0;
    }
    if (reply < 100) {
        answered = 1;
        if (*how == 'e') // a start that failed: the actor ends and is tried again
            must_end = 1;
        return 0;
    }
    if (!waits[reply - 100]) {
        fprintf(lg, "after_end reply\n");
        return RK_STATUS_STALE_REPLY;
    }
    waits[reply - 100] = 0;
    if (loop)
        return open_replies--, loop_done(*how == 'o'), 0;
    point();
    char said[40];
    snprintf(said, sizeof said, "told %s", how);
    story(said, 0, 0, 0, 0);
    fprintf(lg, "%s %s%s%s\n", how, names[reply - 100], *why ? " " : "", why);
    fprintf(lg, "heard_at %ld\n", clock_ns / 1000000);
    fflush(lg);
    open_replies--;
    point();
    return 0;
}
rk_status rk_reply_unit(rk_runtime *r, uint64_t reply, rk_error **e) {
    return told(reply, "ok", "");
}
rk_status rk_reply_bytes(rk_runtime *r, uint64_t reply, rk_bytes b, rk_error **e) {
    char f[999];
    snprintf(f, sizeof f, "%s.%d", getenv("LOG"), (int)(reply - 100));
    FILE *a = reply < 100 || loop ? 0 : fopen(f, "wb");
    if (a)
        fwrite(b.ptr, 1, b.len, a), fclose(a);
#ifdef FEED
    if (reply >= 100 && loop)
        feed_told(reply - 100, b.ptr, b.len, 0);
#endif
    return told(reply, "ok", "");
}
rk_status rk_reply_error(rk_runtime *r, uint64_t reply, rk_str g, rk_str c, rk_str m, rk_str x, rk_error **e) {
#ifdef FEED
    if (reply >= 100 && loop) {
        char all[120];
        snprintf(all, sizeof all, "%.*s.%.*s: %.*s", (int)g.len, g.ptr, (int)c.len, c.ptr, (int)m.len, m.ptr);
        feed_told(reply - 100, 0, 0, all);
        return told(reply, "error", "");
    }
#endif
    fprintf(stderr, "error reply: %.*s.%.*s %.*s\n", (int)g.len, g.ptr, (int)c.len, c.ptr, (int)m.len, m.ptr);
    char why[200];
    static int refused;
    if (refused < atoi(getenv("NOREPLY") ?: "0")) {
        refused++;
        return no_text();
    }
    if (!is_text(g.ptr, g.len) || !is_text(c.ptr, c.len) || !is_text(m.ptr, m.len)) // and the caller waits on
        return no_text();
    snprintf(why, sizeof why, "%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    return told(reply, "error", why);
}
rk_status rk_sql_execute(rk_runtime *r, uint64_t a, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                         rk_error **e) {
    return push(RUN, a, 0, q, v, n, u);
}
rk_status rk_sql_tx_execute(rk_runtime *r, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                            rk_error **e) {
    return push(RUN, 0, tx, q, v, n, u);
}
rk_status rk_sql_begin_transaction(rk_runtime *r, uint64_t a, uint64_t ms, rk_str name, uint64_t u, rk_error **e) {
    return push(BEGIN, a, 0, name, 0, 0, u);
}
rk_status rk_sql_tx_commit(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    return push(COMMIT, 0, tx, (rk_str){"commit", 6}, 0, 0, u);
}
rk_status rk_sql_tx_rollback(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    return push(ROLLBACK, 0, tx, (rk_str){"rollback", 8}, 0, 0, u);
}
rk_status rk_sql_execute_batch(rk_runtime *r, uint64_t a, const rk_sql_statement *s, size_t count, uint64_t u,
                               rk_error **e) {
    for (size_t i = 0; i < count; i++) // Rivet reads all of them before it takes any
        if (!good_texts(s[i].sql, s[i].params, s[i].param_count))
            return no_text();
    int copy = 0;
    for (size_t i = 0; i < count; i++)
        copy |= s[i].sql.len > 27 && !memcmp(s[i].sql.ptr, "INSERT INTO _frozen_crashed", 27);
    rk_status st = push(BATCH, a, 0, copy ? (rk_str){"batch copy", 10} : (rk_str){"batch", 5}, 0, 0, u);
    if (st)
        return st;
    struct op *b = ops, **keep = &b->more;
    while (b->next)
        b = b->next;
    keep = &b->more;
    // The statements are copied like single ones, then moved into the batch.
    for (size_t i = 0; i < count; i++) {
        long s0 = seen, t0 = fail_times;
        seen = -LIFE, fail_times = t0;
        push(RUN, a, 0, s[i].sql, s[i].params, s[i].param_count, 0);
        seen = s0;
        struct op *o = b->next;
        b->next = 0, *keep = o, keep = &o->next;
    }
    return 0;
}
// Repeating jobs, as a table. They never fire by themselves here: a test sends the action.
rk_status rk_cron_every(rk_runtime *r, uint64_t a, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool h,
                        int64_t history, uint64_t u, rk_error **e) {
    rk_sql_value v[4] = {{.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)name.ptr, name.len}},
                         {.kind = RK_SQL_INTEGER, .integer = ms},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)action.ptr, action.len}},
                         {.kind = RK_SQL_INTEGER, .integer = (int64_t)(sim_clock(CLOCK_REALTIME) / 1000000)}};
    // With EARLY: whether it now fires later than a planned call needs that was committed before this request.
    sqlite3_stmt *s;
    if (getenv("EARLY") &&
        !sqlite3_prepare_v2(other, "SELECT min(due) / 1000000 - ?1 FROM _planned WHERE due > ?1 * 1000000", -1, &s,
                            0)) {
        sqlite3_bind_int64(s, 1, v[3].integer);
        if (sqlite3_step(s) == SQLITE_ROW && sqlite3_column_type(s, 0) != SQLITE_NULL && ms > 5000 &&
            ms > sqlite3_column_int64(s, 0) + 5)
            fprintf(lg, "a change of the job past a planned call\n"), fflush(lg);
        sqlite3_finalize(s);
    }
    // `at` is when it fires next. As in Rivet: the same period keeps it, another one counts from now.
    const char *q = "INSERT INTO _job (name, every_ms, action, at) VALUES (?1, ?2, ?3, ?4 + ?2) ON CONFLICT (name) DO "
                    "UPDATE SET at = CASE WHEN every_ms = excluded.every_ms THEN at ELSE excluded.at END, every_ms = "
                    "excluded.every_ms, action = excluded.action";
    return push(RUN, a, 0, (rk_str){q, strlen(q)}, v, 4, u);
}
rk_status rk_cron_delete(rk_runtime *r, uint64_t a, rk_str name, uint64_t u, rk_error **e) {
    rk_sql_value v = {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)name.ptr, name.len}};
    const char *q = "DELETE FROM _job WHERE name = ?";
    return push(RUN, a, 0, (rk_str){q, strlen(q)}, &v, 1, u);
}
// The engine has the alarms of this actor: an answer like any other, at a moment of its own. The worst case: it did not
// have the alarm of a new job before (`_engine`), and forgets it as soon as the job is removed.
rk_status rk_actor_ctx_wait_alarm_stored(rk_runtime *r, uint64_t a, uint64_t u, rk_error **e) {
    const char *q = "INSERT OR REPLACE INTO _engine SELECT 'alarm' FROM _job";
    return push(RUN, a, 0, (rk_str){q, strlen(q)}, 0, 0, u);
}
rk_status rk_actor_ctx_sleep(rk_runtime *r, uint64_t a, rk_error **e) {
    return 0;
} // only the watcher of calls/ asks for it, and it is not here
rk_status rk_actor_ctx_stop_with_error(rk_runtime *r, uint64_t a, rk_str m, rk_error **e) {
    static int asked;
    if (a != LIFE + life || gone) { // it would hit the life after it
        fprintf(lg, "after_end stop\n"), fflush(lg);
        set_err("actor", "stopping", "Actor is stopping.");
        return RK_STATUS_ERROR;
    }
    if (asked++ < atol(getenv("NOSTOP") ?: "0")) {
        fprintf(lg, "stop refused\n"), fflush(lg);
        set_err("actor", "starting", "Actor is starting.");
        return RK_STATUS_ERROR;
    }
    fprintf(lg, "stopped\n");
    fflush(lg);
    must_end = 1;
    return 0;
}
extern unsigned long long wall_slice_ns;
rk_status rk_runtime_new(size_t w, size_t b, rk_runtime **o, rk_error **e) {
    const char *t = getenv("RUST_LIB_BACKTRACE") ?: getenv("RUST_BACKTRACE"); // the first one that is set decides
    pages_most = atol(getenv("PAGES") ?: "0");
    backtraces = t && strcmp(t, "0");
    if (getenv("SLICE"))
        wall_slice_ns = atol(getenv("SLICE"));
    char *k = getenv("KILL");
    die = k ? atol(k) : 0;
    notx = getenv("NOTX") != 0;
    end_at = atol(getenv("END") ?: "0");
    leave_at = atol(getenv("LEAVE") ?: "0");
    stop_at = atol(getenv("STOP") ?: "0");
    char how[20] = "";
    fail_times = 1;
    if (getenv("FAIL"))
        sscanf(getenv("FAIL"), "%19[^:]:%ld:%19[^:]:%ld", fail_what, &fail_n, how, &fail_times);
    fail_how = strcmp(how, "late") ? *how : 'L';
    actor = getenv("ACTOR") ?: "waiter";
    pad = atol(getenv("PAD") ?: "0");
    calls = getenv("CALLS") ?: "";
    calls = strdup(calls);
    loop = atol(getenv("LOOP") ?: "0");
#ifdef FEED
    feed_open(); // it says how many
#endif
    must(loop <= (long)sizeof waits, "LOOP is too large");
    if (loop && getenv("FROZEN_PARENT")) { // one of several server processes: a database and a LOG of its own
        char path[1000];
        snprintf(path, sizeof path, "%s.%d", getenv("LOG"), (int)getpid()), setenv("LOG", path, 1);
    }
    must((lg = fopen(getenv("LOG"), "a")) != 0, "no LOG");
    must(!sqlite3_open(getenv("DB"), &db) && !sqlite3_open(getenv("DB"), &other), "no DB");
    must(!sql("PRAGMA foreign_keys = ON"), "no foreign keys"); // Rivet's library is built with them switched on
    sqlite3_exec(db, "PRAGMA synchronous=OFF", 0, 0, 0);
    sqlite3_exec(db,
                 "CREATE TABLE IF NOT EXISTS _job (name TEXT PRIMARY KEY, every_ms, action, at);"
                 "CREATE TABLE IF NOT EXISTS _planned (number TEXT PRIMARY KEY, due, action, args, sure, begun);"
                 "CREATE TABLE IF NOT EXISTS _trace (seq INTEGER PRIMARY KEY, what, key, row, due, wall);"
                 "CREATE TABLE IF NOT EXISTS _engine (alarm PRIMARY KEY);"
                 "CREATE TRIGGER IF NOT EXISTS _gone AFTER DELETE ON _job BEGIN DELETE FROM _engine; END",
                 0, 0, 0);
    sqlite3_create_function(db, "sim_wall", 0, SQLITE_UTF8, 0, sql_wall, 0, 0);
    watch_tables();
    char at[40];
    snprintf(at, sizeof at, "start %llu", sim_clock(CLOCK_REALTIME));
    story(at, 0, 0, 0, 0);
    return 0;
}
rk_status rk_actor_ctx_keep_awake_begin(rk_runtime *r, uint64_t a, uint64_t *o, rk_error **e) {
    *o = life;
    regions++, holds[life].awake++;
    return 0;
}
rk_status rk_region_end(rk_runtime *r, uint64_t g, rk_error **e) {
    holds[g].awake--;
    if (g == life && !gone) // those of an earlier life ended with it
        regions--;
    return 0;
}
rk_status rk_registry_wait_ready(rk_runtime *r, uint64_t g, uint64_t u, rk_error **e) {
    phase = READY;
    return 0;
}
rk_status rk_registry_serve(rk_runtime *r, uint64_t g, const rk_serve_config *c, uint64_t u, rk_error **e) {
    return 0;
}
rk_status rk_registry_shutdown(rk_runtime *r, uint64_t g, uint64_t u, rk_error **e) {
    told_at = clock_ns + 1, tell_done = 1;
    if (phase > START)
        stop_actor();
    return 0;
}
rk_status rk_registry_new(rk_runtime *r, uint64_t q, uint64_t *o, rk_error **e) {
    return 0;
}
rk_status rk_registry_register(rk_runtime *r, uint64_t g, rk_str n, uint64_t f, rk_error **e) {
    return 0;
}
rk_status rk_cq_new(rk_runtime *r, size_t c, uint64_t *o, rk_error **e) {
    return 0;
}
rk_status rk_cq_release(rk_runtime *r, uint64_t q, uint64_t b, rk_error **e) {
    return 0;
}
rk_status rk_actor_factory_new(rk_runtime *r, uint64_t q, const rk_actor_config *c, uint64_t m, uint64_t *o,
                               rk_error **e) {
    hears_sleep = (m & RK_CALLBACK_ON_SLEEP) != 0;
    return 0;
}
rk_status rk_actor_factory_release(rk_runtime *r, uint64_t f, rk_error **e) {
    return 0;
}
rk_status rk_actor_ctx_release(rk_runtime *r, uint64_t a, rk_error **e) {
    if (a > LIFE && a <= LIFE + life)
        must(holds[a - LIFE].handle-- == 1, "the handle of an actor is given back twice");
    return 0;
}
struct rk_buffer {
    char b[500];
};
static rk_status named(uint64_t a, rk_buffer **o, rk_error **e, const char *before, const char *name,
                       const char *after) {
    if (a - LIFE != life || life <= atol(getenv("NAMELESS") ?: "0")) {
        set_err("actor", "not_configured", "not yet");
        if (e)
            *e = &err;
        return RK_STATUS_ERROR;
    }
    *o = calloc(1, sizeof **o);
    snprintf((*o)->b, sizeof(*o)->b, "%s%s%s", before, name, after);
    return 0;
}
rk_status rk_actor_ctx_actor_id(rk_runtime *r, uint64_t a, rk_buffer **o, rk_error **e) {
    return named(a, o, e, "", getenv("ACTOR_ID") ?: "a1", "");
}
rk_status rk_actor_ctx_client_config_json(rk_runtime *r, uint64_t a, rk_buffer **o, rk_error **e) {
    return named(a, o, e, "{\"endpoint\":\"http://x/\\\"namespace\\\":\\\"decoy\\\"\",\"namespace\":\"",
                 getenv("NAMESPACE") ?: "one", "\",\"poolName\":\"default\",\"token\":\"SECRET\"}");
}
rk_bytes rk_buffer_bytes(const rk_buffer *b) {
    return (rk_bytes){(const uint8_t *)b->b, strlen(b->b)};
}
void rk_buffer_free(rk_buffer *b) {
    free(b);
}
// Every attempt is a line in DB.sent: the name and the arguments in hexadecimal. The server can die before and after
// it.
rk_status rk_actor_ctx_broadcast(rk_runtime *r, uint64_t a, rk_str n, rk_bytes b, rk_error **e) {
    if (!is_text(n.ptr, n.len)) {
        *e = &err;
        return no_text();
    }
    char path[1000];
    snprintf(path, sizeof path, "%s.sent", getenv("DB"));
    story("sending", n.ptr, n.len, b.ptr, b.len);
    if (getenv("COUNTED") && counted_bytes())
        fprintf(lg, "counted %ld\n", counted_bytes()), fflush(lg);
    point();
    if (loop)
        return 0;
    FILE *f = fopen(path, "a");
    fprintf(f, "%.*s ", (int)n.len, n.ptr);
    for (size_t i = 0; i < b.len; i++)
        fprintf(f, "%02x", b.ptr[i]);
    fprintf(f, "\n");
    fclose(f);
    story("performed", n.ptr, n.len, b.ptr, b.len); // the client that hears everything
    point();
    return 0;
}
rk_status rk_cancel_token_release(rk_runtime *r, uint64_t t, rk_error **e) {
    return 0;
}
rk_status rk_cancel_token_is_cancelled(rk_runtime *r, uint64_t t, bool *o, rk_error **e) {
    *o = t == 2;
    return 0;
}
rk_status rk_conn_release(rk_runtime *r, uint64_t c, rk_error **e) {
    return 0;
}
rk_status rk_tracing_init(rk_str f, rk_tracing_format o) {
    return 0;
}
rk_str rk_error_group(const rk_error *e) {
    return (rk_str){e->g, strlen(e->g)};
}
rk_str rk_error_code(const rk_error *e) {
    return (rk_str){e->c, strlen(e->c)};
}
rk_str rk_error_message(const rk_error *e) {
    return (rk_str){e->m, strlen(e->m)};
}
rk_str rk_error_metadata_json(const rk_error *e) {
    return (rk_str){e->why, strlen(e->why)};
}
void rk_error_free(rk_error *e) {}
// One that is still open then expires on Rivet's timeout: here after 1 s.
rk_status rk_sql_tx_release(rk_runtime *r, uint64_t tx, rk_error **e) {
    must(holds[tx >> 32].tx-- > 0 || !holds[tx >> 32].ours, "a transaction's handle is given back twice");
    released = tx, expires = clock_ns + 1000000000;
    return 0;
}
