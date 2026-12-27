// The stand-in for Rivet of tests/everypoint, with callers that carry call numbers, commits whose reply is lost, and Rivet's
// repeating jobs. It uses tests/everypoint/rivet.c as it is and replaces its callers, its order of events and its jobs.
//   DB, KILL, NOTX, LOG   as in rivet.c
//   SCRIPT=file   one request per line: WHEN KIND CALL ATTEMPT ACTION ARGS NUMBER   (fields separated by a tab)
//                 WHEN: a moment (0: at the start), or "+N": N milliseconds after the actor is awake
//                 KIND: send | attach | peek;  ARGS: the action's input as hex of CBOR;  NUMBER: "-" for none
//   HIST=file     lines of the driver and the server for the history (history/FORMAT.md); run.py adds what is missing
//   SERVER=name   this process in the history        CLOCK=ns  where the clock starts
//   LOSE=n:how    the reply to the n-th commit is an error. how: lost (it happened) | refused (it did not) |
//                 disk (it did not, and the error is that of an old owner) | wrong (it happened, and the error is that of a refusal) | big (it did not, because it changes more than one commit can hold) | lostdead, refuseddead (and the database is closed from then on, as Rivet does)
//   FULL=n[:ms]   from moment n on, for so many ms (1000), Rivet's queue is full: whatever the table of calls asks outside a transaction is
//                 not taken, and it hears that at once. LOG: "full" and the beginning of the statement, of a SELECT from its FROM on
//                 FULL=n:ms:slow   the storage has too much to do instead: it carries out nothing of that, also inside a transaction
//   LOOKFAIL=n[:times]   from the n-th question for the due rows on, so many (1) fail
//   NOTEXT=word   a text with this word in it is no text for Rivet: whoever binds it hears INVALID_ARG at once
//   GONE=n        at moment n Rivet ends the actor without a word before (somebody destroyed it). The server lives on. LOG: after_end, if it still asks for something
//   JOBFAIL=n     the first n repeating jobs are not set
//   RETRY=1       a caller that hears "unknown" asks again, up to 8 times
//   SETTLE=1      go on until no repeating job is left, at most ten minutes of the actor's time, or SETTLE=n seconds
//   MEDDLE=n      at the first moment from n on without an open transaction, somebody else runs MEDDLE_SQL in the database
//   ARRIVE=n      at the first moment from n on the file ARRIVE_FROM is renamed to ARRIVE_AS, as if somebody else had brought it
//   LEAVE=n       SIGTERM at moment n, as in rivet.c: Rivet waits GRACE ms (15000) for the actor's calls, then cuts them off
//   SLEEP=n       from moment n on (or "idle": once nothing is open) Rivet puts the actor to sleep: it asks, and ends the actor after the answer
//   WALL=n[:times]   as in rivet.c: the machine under the computers fails
//   ROUGH=n       from the n-th run of a computer on, three of every four fail: a call goes on, but slowly
//   ALARMLOST=1   jobs are confirmed, but this server dies before the engine has heard of any of them, or of a wish to sleep
//   TAKEN=1       with ALARMLOST: the engine sends the actor to sleep by itself, just when that asks for it
//   An actor that asks to sleep: the engine reads that after everything the actor said before, and only then answers with a stop
//   WATCHER=how   somebody plays the pool's watcher, with a database of its own (DB.watch) that outlives this server: it keeps
//                 names, and visits after the time it was told. how: ok | deaf:N (the first N requests get lost) |
//                 mute:N (they are carried out, but the answer gets lost) | shy:N (it does not take actors yet)
//   ACTOR=_frozen_watcher   the pool's watcher itself (tests/calls/watcher.py). KIND raw: ACTION with ARGS as they are; NUMBER "last" or
//                 "first": ARGS is only the name, and the number is the last or first one that this name was told
//   POST=file     there is a post office for requests to other actors. Each letter goes to this file: CHILD NAME KEY ACTION ARGS(hex)
//   ANSWERS=file  what the others have replied so far, without its seal: CHILD REPLY(hex). It is sealed here for the attempt that asks, but not with a ! before it. A letter whose answer is not there meets silence
//   ODD=n:how     the n-th letter is: lost (nobody gets it) | mute (it arrives, the reply is lost) | error (an error comes back) | broken (half a reply)
//                 KIND letter in SCRIPT: ACTION with ARGS as they are; the reply goes to HEARD=file: CALL REPLY(hex), or "-" for an error
//   FOR=ms        the server ends after this time
//   FORGE=1       what comes to the server is not sealed with the key: the messages of KIND raw, and the answers from ANSWERS
//   ABSENT=id     there is no actor with this ID: whoever sends to it hears that
//   DENY=1        Rivet refuses every event
//   VISIT=n       the watcher visits at moment n, whatever time it is
//   PLAN=ms[,ms]  the scheduling of the runner, played here: the first write of an `order` plans one more `order` for each of these times, in
//                 its own transaction, through calls/planned.h. While a row waits the repeating job is only made slower, never removed
//   PROBE=n       at moment n the page of the waiting rows is asked, as somebody does who wants to remove the job
//   PHANTOM=n:ms  from moment n on the table is told once of a row in so many ms that nobody has written
//   FORGET=1      the first answer to the question for the rows that are due comes back empty, and the server forgets that anything is planned: its memory has lost the row
//   ANSWERLATE=n:end | n:ms  the n-th answer with rows that are due is read at once and comes late: when one of its calls has ended, or after so many ms. LOG: answer late
//   EARLY=1       the earliest waiting row is asked for before the table of calls has begun its start. LOG: early NUMBER | early none
//   UNPLAN=n[:i]  at the first moment from n on with a planned row, the i-th planned row is cancelled. LOG: unplanned 1 | 0
//   TURNDOWN=n    the statement that writes the n-th planned row fails: the database says no to it
//   COMMIT_MS=n   every commit of a transaction takes n ms
//   LARGE=n       the n-th row that is saved in a transaction makes it too large: Rivet refuses it. LOG: large
//   NOJOBS=1      a control: repeating jobs are confirmed and then forgotten
#define test_run base_test_run
#define rk_cq_wait base_cq_wait
#define rk_sql_execute base_sql_execute
#define rk_sql_tx_execute base_sql_tx_execute
#define rk_reply_unit base_reply_unit
#define rk_reply_bytes base_reply_bytes
#define rk_reply_error base_reply_error
#define rk_runtime_new base_runtime_new
#define rk_cron_every base_cron_every
#define rk_cron_delete base_cron_delete
#define rk_actor_ctx_stop_with_error base_stop
#define rk_actor_ctx_sleep base_sleep
#define rk_actor_factory_new base_factory_new
#define rk_actor_ctx_broadcast base_broadcast
#define cbor_text base_cbor_text
#include "../everypoint/rivet.c"
#undef rk_sql_execute
#undef rk_sql_tx_execute
#undef cbor_text
#undef test_run
int test_run(uint64_t c) {
    static long runs, from = -1;
    if (from < 0) from = atol(getenv("ROUGH") ?: "0");
    if (!from || ++runs < from || (runs - from) % 4 == 3) return base_test_run(c);
    if (lg) fprintf(lg, "fault the wall\n"), fflush(lg);
    return 1;
}
int sqlite3_close(sqlite3 *);
#undef rk_cq_wait
#undef rk_reply_unit
#undef rk_reply_bytes
#undef rk_reply_error
#undef rk_runtime_new
#undef rk_cron_every
#undef rk_cron_delete
#undef rk_actor_ctx_stop_with_error
#undef rk_actor_ctx_sleep
#undef rk_actor_factory_new
#undef rk_actor_ctx_broadcast
#include <stdarg.h>
#include "walls/sha256.h"
#define wall_slice_ns wall_slice_ns_ // rivet.c declares it with another word for the same type
#include "../calls/calls.h"
#include "life.h"
#include "../calls/planned.h"
#undef wall_slice_ns

// ---- the history
static FILE *hist;
static const char *server;
static const char *hash(const void *p, size_t n) {
    static char out[4][20];
    static int at;
    uint8_t h[32];
    sha256(p, n, h);
    char *o = out[at++ & 3];
    for (int i = 0; i < 8; i++) sprintf(o + 2 * i, "%02x", h[i]);
    return o;
}
static const char *esc(const char *s) { // one text field; quotes and control characters become '?'
    static char out[4][400];
    static int at;
    char *o = out[at++ & 3];
    int i = 0;
    for (; s && s[i] && i < 399; i++) o[i] = (uint8_t)s[i] < 32 || s[i] == '"' || s[i] == '\\' ? '?' : s[i];
    o[i] = 0;
    return o;
}
static void say(const char *writer, const char *event, const char *f, ...) {
    if (!hist) return;
    char b[2048];
    int n = snprintf(b, sizeof b, "{\"writer\":\"%s\",\"event\":\"%s\",\"server\":\"%s\",\"wall_ns\":%llu", writer, event, server, sim_clock(0));
    va_list v;
    va_start(v, f);
    n += vsnprintf(b + n, sizeof b - n, f, v);
    va_end(v);
    fprintf(hist, "%s}\n", b);
    fflush(hist);
}
static void sql_hash(sqlite3_context *c, int n, sqlite3_value **v) {
    sqlite3_result_text(c, hash(sqlite3_value_blob(v[0]), sqlite3_value_bytes(v[0])), -1, SQLITE_TRANSIENT);
}
#define wall_slice_ns wall_slice_ns_ // rivet.c has a declaration of its own
#include "../../calls/cbor.h"
#undef wall_slice_ns
#include "../../calls/other.h"
#include "../../calls/letter.h"
static void sql_reply(sqlite3_context *c, int n, sqlite3_value **v) { // the reply that a place holds: its hash, or as a fault
    const char *p = sqlite3_value_blob(v[0]);
    uint64_t place, len;
    struct rd r = {0};
    if (sqlite3_value_bytes(v[0]) >= 112) { // as in runner/row.c: a frame counts bytes, memory counts changes of 12 bytes
        memcpy(&place, p + 96, 8), place *= p[6] & 1 ? 1 : 12;
        memcpy(&len, p + 104 + place, 8), r = (struct rd){p + 112 + place, 0, len};
    }
    int fault = rn(&r) != 0;
    rk_str a = rt_(&r), b = rt_(&r), m = rt_(&r);
    char x[600];
    if (fault != sqlite3_value_int64(v[1])) return;
    if (fault) snprintf(x, sizeof x, "%.*s.%.*s: %.*s", (int)a.len, a.ptr, (int)b.len, b.ptr, (int)m.len, m.ptr);
    sqlite3_result_text(c, fault ? x : hash(a.ptr, a.len), -1, SQLITE_TRANSIENT);
}
static void sql_asked(sqlite3_context *c, int n, sqlite3_value **v) { // the hash of the saved request's input
    struct buf row = {(char *)sqlite3_value_blob(v[0]), sqlite3_value_bytes(v[0])};
    struct asked x;
    struct request q;
    char h[65];
    must(asked_read(&row, &x) && !request_read(x.request, &q), "a saved request that cannot be read");
    request_input(&q, h), sqlite3_result_text(c, h, 16, SQLITE_TRANSIENT);
}
static void sql_event(sqlite3_context *c, int n, sqlite3_value **v) { // of the event that a place holds: 1 its name, 0 the hash of the bytes that everybody hears
    struct buf row = {(char *)sqlite3_value_blob(v[0]), sqlite3_value_bytes(v[0])};
    struct event_ x;
    must(event_read(&row, &x), "a saved event that cannot be read");
    if (sqlite3_value_int64(v[1])) sqlite3_result_text(c, x.name.ptr, x.name.len, SQLITE_TRANSIENT);
    else sqlite3_result_text(c, hash(x.args.ptr, x.args.len), -1, SQLITE_TRANSIENT);
}
static void sql_plays(sqlite3_context *c, int n, sqlite3_value **v) { sqlite3_result_int64(c, getenv("PLAN") != 0); } // the planning is played here, and not a step of its own
static void sql_now(sqlite3_context *c, int n, sqlite3_value **v) { sqlite3_result_int64(c, sim_clock(0)); }
// The journal is written by triggers, so inside the transaction of the commit it tells about, and the server knows nothing
// of it. A write of the actor belongs to the call whose place is saved in the same transaction.
static const char *journal =
    "CREATE TABLE IF NOT EXISTS _sim_journal (pos INTEGER PRIMARY KEY, event, call, step, life, build, input_hash, value_hash, fault, wall_ns, due_ns, elapsed_ns, parent_call, effect, kind, dest);"
    "CREATE TABLE IF NOT EXISTS _sim_plans (number, input_hash, due_ns);" // rows for later whose commit is not complete yet
    "CREATE TABLE IF NOT EXISTS _sim_sent (child TEXT PRIMARY KEY, args BLOB);"
    "CREATE TABLE IF NOT EXISTS _sim_events (n INTEGER PRIMARY KEY, number TEXT, name TEXT, args BLOB);"
    "CREATE TABLE IF NOT EXISTS _sim_data (n INTEGER PRIMARY KEY, call, step, value_hash);"
    "CREATE TABLE IF NOT EXISTS _sim_told (whom, nr);"
    "CREATE INDEX IF NOT EXISTS _sim_of ON _sim_journal (coalesce(parent_call, call)); CREATE INDEX IF NOT EXISTS _sim_new ON _sim_data (call);" // with many calls the stand-in must not be what takes the time
    "CREATE TABLE IF NOT EXISTS _sim_jobs (name TEXT PRIMARY KEY, action, every, next, known);";
#define NEXT "(SELECT coalesce(max(step), 0) + 1 FROM _sim_journal WHERE coalesce(parent_call, call) = NEW.number AND kind IS NULL)" // a request shares the step of the line behind it
#define ASKS(row) "(" row ".state = 0 AND substr(" row ".place, 1, 8) = X'46525A4EE8030000')"
#define CRIES(row) "(" row ".state = 0 AND substr(" row ".place, 1, 8) = X'46525A4EE9030000')" // it is about to send an event
#define CHILD_OF(row) "CAST(substr(" row ".place, 17, 68) AS TEXT)"
#define NEVER "(NEW.state = 2 AND NEW.fault_code = 'damaged')"
#define ENDED "SELECT 'ended', NEW.number, " NEXT ", NEW.life, NEW.build, CASE NEW.state WHEN 1 THEN sim_hash(NEW.answer) END, " \
    "CASE NEW.state WHEN 2 THEN NEW.fault_group || '.' || NEW.fault_code || ': ' || NEW.fault_message END, sim_now(), NULL"
static const char *triggers[] = {
    "_calls", "CREATE TEMP TRIGGER sim_never AFTER INSERT ON _calls WHEN NEW.state = 2 BEGIN " // cancelled before it came. history/check.py knows only calls that were accepted
    "INSERT INTO _sim_journal (event, call, step, life, build, wall_ns) VALUES ('accepted', NEW.number, 0, NEW.life, NEW.build, sim_now()); "
    "INSERT INTO _sim_journal (event, call, step, life, build, value_hash, fault, wall_ns, elapsed_ns) " ENDED "; END",
    "_calls", "CREATE TEMP TRIGGER sim_accept AFTER INSERT ON _calls WHEN NEW.state = 0 BEGIN "
    "INSERT INTO _sim_journal (event, call, step, life, build, input_hash, wall_ns, elapsed_ns) VALUES ('accepted', NEW.number, 0, NEW.life, NEW.build, lower(substr(hex(NEW.input), 1, 16)), sim_now(), NULL); END",
    "_calls", "CREATE TEMP TRIGGER sim_save AFTER UPDATE ON _calls WHEN NEW.step > OLD.step OR NEW.state <> OLD.state BEGIN "
    "INSERT INTO _sim_data (value_hash) SELECT sim_hash('refused') WHERE NEW.state = 0 AND NEW.due = 0 AND OLD.state IN (0, 4) AND NOT " ASKS("OLD") " AND NOT " ASKS("NEW") " AND NOT " CRIES("NEW") " AND NOT EXISTS (SELECT 1 FROM _sim_data WHERE call IS NULL); " // a statement that failed: its error is the step
    "INSERT INTO _sim_journal (event, call, step, life, build, input_hash, wall_ns) SELECT 'accepted', NEW.number, 0, NEW.life, NEW.build, lower(substr(hex(NEW.input), 1, 16)), sim_now() WHERE OLD.state = 4 AND NOT " NEVER "; " // a planned call counts from the moment it runs, or is cancelled. A damaged row never does
    "INSERT INTO _sim_journal (event, call, step, life, build, fault, wall_ns) SELECT 'ended', NEW.number, 1, NEW.life, NEW.build, 'call.cancelled: ', sim_now() WHERE OLD.state = 4 AND NEW.state = 3; " // the row keeps only that the number is used up
    "INSERT INTO _sim_journal (event, call, step, life, build, wall_ns) SELECT 'forgotten', NEW.number, 2, NEW.life, NEW.build, sim_now() WHERE OLD.state = 4 AND NEW.state = 3; "
    "INSERT INTO _sim_journal (event, call, step, life, build, effect, kind, wall_ns) SELECT 'effect_done', NEW.number, " NEXT ", NEW.life, NEW.build, " CHILD_OF("OLD") ", 'broadcast', sim_now() WHERE " CRIES("OLD") " AND NOT (NEW.state = 2 AND NEW.fault_code IN ('cancelled', 'damaged')); "
    "INSERT INTO _sim_journal (event, call, step, life, build, effect, kind, dest, input_hash, wall_ns) SELECT 'effect', NEW.number, " NEXT ", NEW.life, NEW.build, " CHILD_OF("NEW") ", 'broadcast', sim_event(NEW.place, 1), sim_event(NEW.place, 0), sim_now() WHERE " CRIES("NEW") "; "
    "INSERT INTO _sim_journal (event, call, step, life, build, effect, kind, input_hash, wall_ns, due_ns) SELECT 'effect', NEW.number, " NEXT ", NEW.life, NEW.build, number, 'schedule', input_hash, sim_now(), due_ns FROM _sim_plans; "
    "DELETE FROM _sim_plans; "
    "INSERT INTO _sim_data (value_hash) SELECT sim_hash('event ' || NEW.number || NEW.step) WHERE " CRIES("NEW") "; "
    "INSERT INTO _sim_journal (event, call, step, life, build, wall_ns, elapsed_ns, due_ns) SELECT 'waiting', NEW.number, " NEXT ", NEW.life, NEW.build, sim_now(), NULL, NEW.due "
    "WHERE NEW.state = 0 AND NOT " ASKS("NEW") " AND NOT " ASKS("OLD") " AND NOT EXISTS (SELECT 1 FROM _sim_data WHERE call IS NULL); "
    "INSERT INTO _sim_journal (event, call, parent_call, step, life, build, value_hash, fault, wall_ns) SELECT 'incoming', " CHILD_OF("OLD") ", NEW.number, " NEXT ", NEW.life, NEW.build, sim_reply(NEW.place, 0), sim_reply(NEW.place, 1), sim_now() WHERE NEW.state = 0 AND " ASKS("OLD") "; "
    "INSERT INTO _sim_journal (event, call, parent_call, step, life, build, input_hash, wall_ns, due_ns) SELECT 'outgoing', " CHILD_OF("NEW") ", NEW.number, " NEXT ", NEW.life, NEW.build, sim_asked(NEW.place), sim_now(), CASE WHEN NEW.due > 0 THEN NEW.due END WHERE " ASKS("NEW") "; "
    "INSERT INTO _sim_journal (event, call, step, life, build, value_hash, wall_ns, elapsed_ns) SELECT 'saved', NEW.number, " NEXT ", NEW.life, NEW.build, value_hash, sim_now(), NULL FROM _sim_data WHERE call IS NULL; "
    "UPDATE _sim_data SET call = NEW.number, step = " NEXT " - 1 WHERE call IS NULL; "
    "INSERT INTO _sim_journal (event, call, step, life, build, wall_ns, elapsed_ns, due_ns) SELECT 'waiting', NEW.number, " NEXT ", NEW.life, NEW.build, sim_now(), NULL, NEW.due " // the wait after that write, in one commit with it
    "WHERE NEW.state = 0 AND NEW.due > 0 AND NOT " ASKS("NEW") " AND (SELECT event || call FROM _sim_journal ORDER BY pos DESC LIMIT 1) = 'saved' || NEW.number; "
    "INSERT INTO _sim_journal (event, call, step, life, build, value_hash, fault, wall_ns, elapsed_ns) " ENDED " WHERE NEW.state IN (1, 2) AND OLD.state <> NEW.state AND NOT (OLD.state = 4 AND " NEVER "); "
    "INSERT INTO _sim_journal (event, call, step, life, build, wall_ns) SELECT 'forgotten', NEW.number, " NEXT ", (SELECT life FROM _life), NEW.build, sim_now() WHERE NEW.state = 3 AND OLD.state <> 4; END",
    "_calls", "CREATE TEMP TRIGGER sim_plan AFTER INSERT ON _calls WHEN NEW.state = 4 AND NOT sim_plays() BEGIN INSERT INTO _sim_data (value_hash) SELECT sim_hash('planned ' || NEW.number); END",
    "_calls", "CREATE TEMP TRIGGER sim_later AFTER INSERT ON _calls WHEN NEW.state = 4 BEGIN INSERT INTO _sim_plans VALUES (NEW.number, lower(substr(hex(NEW.input), 1, 16)), NEW.due); END",
    "_life", "CREATE TEMP TRIGGER sim_life AFTER INSERT ON _life BEGIN INSERT INTO _sim_journal (event, life, wall_ns) VALUES ('woke', NEW.life, sim_now()); END",
    "_life", "CREATE TEMP TRIGGER sim_life2 AFTER UPDATE ON _life BEGIN INSERT INTO _sim_journal (event, life, wall_ns) VALUES ('woke', NEW.life, sim_now()); END",
    "started", "CREATE TEMP TRIGGER sim_started AFTER INSERT ON started BEGIN INSERT INTO _sim_data (value_hash) VALUES (sim_hash('started ' || NEW.name)); END",
    "finished", "CREATE TEMP TRIGGER sim_finished AFTER INSERT ON finished BEGIN INSERT INTO _sim_data (value_hash) VALUES (sim_hash('finished ' || NEW.name)); END",
    "steps", "CREATE TEMP TRIGGER sim_steps AFTER INSERT ON steps BEGIN INSERT INTO _sim_data (value_hash) VALUES (sim_hash('step ' || NEW.name || NEW.step)); END",
    "done", "CREATE TEMP TRIGGER sim_done AFTER INSERT ON done BEGIN INSERT INTO _sim_data (value_hash) VALUES (sim_hash('done ' || NEW.name || NEW.step)); END",
    0};
static sqlite3_stmt *ask(const char *q) {
    sqlite3_stmt *s;
    must(!sqlite3_prepare_v2(db, q, -1, &s, 0), q);
    return s;
}
static long long number(const char *q) {
    sqlite3_stmt *s = ask(q);
    long long n = sqlite3_step(s) == SQLITE_ROW ? sqlite3_column_int64(s, 0) : -1;
    sqlite3_finalize(s);
    return n;
}
static void watch(void) { // puts the triggers on every table that exists by now
    static char on[20];
    for (int i = 0; triggers[2 * i]; i++) {
        char q[200];
        snprintf(q, sizeof q, "SELECT count(*) FROM main.sqlite_master WHERE type = 'table' AND name = '%s'", triggers[2 * i]);
        if (!on[i] && number(q) == 1) {
            // sim_save uses both tables; a server without a life number gets no journal
            if (!strcmp(triggers[2 * i], "_calls") && number("SELECT count(*) FROM main.sqlite_master WHERE name = '_life'") != 1) continue;
            must(!sqlite3_exec(db, triggers[2 * i + 1], 0, 0, 0), triggers[2 * i + 1]);
            on[i] = 1;
        }
    }
}
static long long seen_to; // journal rows up to here were told to the server
static void lines(const char *event) { // the server's lines for the commits it is about to make, or was just told about
    sqlite3_stmt *s = ask("SELECT event, coalesce(call, ''), coalesce(step, -1), life, coalesce(build, ''), input_hash, value_hash, fault, coalesce(due_ns, -1), coalesce(elapsed_ns, -1), parent_call, effect, kind FROM _sim_journal WHERE pos > ? ORDER BY pos");
    sqlite3_bind_int64(s, 1, seen_to);
    while (sqlite3_step(s) == SQLITE_ROW) {
        const char *e = (const char *)sqlite3_column_text(s, 0), *call = (const char *)sqlite3_column_text(s, 1), *build = (const char *)sqlite3_column_text(s, 4);
        char x[900];
        if (sqlite3_column_type(s, 12) != 5) { // an outward request, which shares its commit with the next line
            if (!event && strcmp((const char *)sqlite3_column_text(s, 12), "schedule"))
                say("server", e, ",\"life\":%lld,\"call\":\"%s\",\"step\":%lld,\"effect\":\"%s\"", sqlite3_column_int64(s, 3), esc(call), sqlite3_column_int64(s, 2), esc((const char *)sqlite3_column_text(s, 11)));
            continue;
        }
        int n = 0;
        *x = 0;
        if (*call) n += snprintf(x + n, sizeof x - n, ",\"call\":\"%s\",\"step\":%lld,\"build\":\"%s\"", esc(call), sqlite3_column_int64(s, 2), esc(build));
        if (sqlite3_column_type(s, 5) != 5) n += snprintf(x + n, sizeof x - n, ",\"input_hash\":\"%s\"", esc((const char *)sqlite3_column_text(s, 5)));
        if (sqlite3_column_type(s, 6) != 5) n += snprintf(x + n, sizeof x - n, ",\"value_hash\":\"%s\"", esc((const char *)sqlite3_column_text(s, 6)));
        if (sqlite3_column_type(s, 7) != 5) n += snprintf(x + n, sizeof x - n, ",\"fault\":\"%s\"", esc((const char *)sqlite3_column_text(s, 7)));
        if (sqlite3_column_int64(s, 8) >= 0) n += snprintf(x + n, sizeof x - n, ",\"due_ns\":%lld", sqlite3_column_int64(s, 8));
        if (sqlite3_column_int64(s, 9) >= 0) n += snprintf(x + n, sizeof x - n, ",\"elapsed_ns\":%lld", sqlite3_column_int64(s, 9));
        if (sqlite3_column_type(s, 10) != 5) n += snprintf(x + n, sizeof x - n, ",\"parent_call\":\"%s\"", esc((const char *)sqlite3_column_text(s, 10)));
        if (event && !*call) continue;
        say("server", event ? (!strcmp(event, "try") ? (!strcmp(e, "accepted") ? "accepting" : "saving") : event) : e, ",\"life\":%lld%s", sqlite3_column_int64(s, 3), x);
    }
    sqlite3_finalize(s);
}
static void told_all(void) { seen_to = number("SELECT coalesce(max(pos), 0) FROM _sim_journal"); }
static long long newest_life(void) { return number("SELECT count(*) FROM main.sqlite_master WHERE name = '_life'") == 1 ? number("SELECT max(life) FROM _life") : 0; }
// A row of a call that has ended, read by the server: it knows the outcome from now on.
static void loaded(void) {
    int at[7] = {-1, -1, -1, -1, -1, -1, -1};
    const char *want[7] = {"number", "state", "answer", "fault_group", "fault_code", "fault_message", "step"};
    for (size_t i = 0; i < res.column_count; i++)
        for (int j = 0; j < 7; j++) if (!strcmp(res.columns[i].ptr, want[j])) at[j] = i;
    if (at[0] < 0 || at[1] < 0 || at[2] < 0) return;
    for (size_t r = 0; r < res.row_count; r++) {
        const rk_sql_value *v = res.cells + r * res.column_count;
        if (v[at[1]].integer == 1)
            say("server", "loaded", ",\"call\":\"%s\",\"life\":%lld,\"value_hash\":\"%s\"", esc((char *)v[at[0]].bytes.ptr), newest_life(), hash(v[at[2]].bytes.ptr, v[at[2]].bytes.len));
        if (v[at[1]].integer == 2)
            say("server", "loaded", ",\"call\":\"%s\",\"life\":%lld,\"fault\":\"%s.%s: %s\"", esc((char *)v[at[0]].bytes.ptr), newest_life(), esc((char *)v[at[3]].bytes.ptr), esc((char *)v[at[4]].bytes.ptr), esc((char *)v[at[5]].bytes.ptr));
    }
}

// ---- the callers
struct req { long at; double ms; char kind[8], call[80], action[32], num[256]; uint8_t *args; size_t nargs; int attempt, tries, sent, value; struct req *next; };
static int64_t most_incoming; // Rivet refuses a longer request, and the server never hears of it
rk_status rk_actor_factory_new(rk_runtime *r, uint64_t q, const rk_actor_config *c, uint64_t m, uint64_t *o, rk_error **e) {
    most_incoming = c->max_incoming_message_size < 0 ? 65536 : c->max_incoming_message_size;
    return base_factory_new(r, q, c, m, o, e);
}
#ifdef COUNT
static unsigned long long branches; // of the server's code, not of this file
void __sanitizer_cov_trace_pc(void) { branches++; }
#endif
enum { MOST_REQUESTS = 200000 };
static struct req *reqs, *open_req[MOST_REQUESTS];
static struct req *unsent(void) { // the first request that nobody has sent: with many of them the stand-in must not be what takes the time
    static struct req *from;
    if (!from) from = reqs;
    while (from && from->sent && from->next) from = from->next;
    return from;
}
static int slept; // 1: asked, 2: answered
static int nreq, stopped, retry, settle, nojobs, dead, awake;
#define IN_KEY "[k: FOREIGN KEY constraint failed\\\"}]" // the actor's key, which callers choose, is in the text of an error
static long lose, commits;
static char how_lost[20];
static long long awake_at;
static void script(const char *f) {
    FILE *o = fopen(f, "r");
    must(o != 0, "no SCRIPT");
    static char line[600000], *p;
    struct req **end = &reqs;
    while (fgets(line, sizeof line, o)) {
        struct req *r = calloc(1, sizeof *r);
        p = line;
        p[strcspn(p, "\n")] = 0;
        char *w = strsep(&p, "\t");
        if (*w == '+') r->at = -1, r->ms = atof(w + 1);
        else r->at = atol(w);
        strcpy(r->kind, strsep(&p, "\t")), strcpy(r->call, strsep(&p, "\t")), r->attempt = atoi(strsep(&p, "\t"));
        strcpy(r->action, strsep(&p, "\t"));
        char *h = strsep(&p, "\t");
        r->nargs = strcmp(h, "-") ? strlen(h) / 2 : 0, r->args = calloc(1, r->nargs + 1);
        for (size_t i = 0; i < r->nargs; i++) sscanf(h + 2 * i, "%2hhx", r->args + i);
        strcpy(r->num, p);
        *end = r, end = &r->next;
    }
    fclose(o);
}
static size_t text_(uint8_t *p, const char *s) {
    size_t n = strlen(s), k = 0;
    if (n < 24) p[k++] = 0x60 + n;
    else p[k++] = 0x78, p[k++] = n;
    memcpy(p + k, s, n);
    return k + n;
}
// What the input is hashed over: the action's name and its first argument. See calls/README.md.
static const char *input_hash(struct req *r) {
    static uint8_t b[300000];
    uint64_t n = strlen(r->action);
    memcpy(b, &n, 8), memcpy(b + 8, r->action, n), memcpy(b + 8 + n, r->args, r->nargs);
    return hash(b, 8 + n + r->nargs);
}
static long long number(const char *);
static uint64_t told_number(const char *whom, int first) { // what the watcher told about this name; kept in its database, but not by it
    char q[300];
    snprintf(q, sizeof q, "SELECT coalesce(%s(nr), 0) FROM _sim_told WHERE whom = '%s'", first ? "min" : "max", whom);
    return number(q);
}
void post_watcher(struct buf *);
static struct owner *myself(void) { static struct owner o; must(!owner_ask(0, LIFE + 1, &o), "no name"); return &o; }
static struct letter raw_sent[4096]; // of KIND raw, by reply
static void heard_raw(struct req *r, uint64_t reply, rk_bytes b, int ok) {
    point();
    uint64_t nr = 0;
    rk_str body;
    must(!ok || letter_answered((rk_str){(const char *)b.ptr, b.len}, &raw_sent[reply - 100], myself(), &body), "an answer of the watcher without a good seal");
    if (ok) nr = cbor_number((const uint8_t *)body.ptr, body.len);
    fprintf(lg, "answer %s %s %s %llu\n", r->action, r->call, ok ? "ok" : "error", (unsigned long long)nr), fflush(lg);
    if (ok && !strcmp(r->action, "_store") && nr) { // told means: it is in the database, and the engine has the watcher's alarm
        char q[300];
        snprintf(q, sizeof q, "SELECT count(*) FROM _watch WHERE whom = '%s' AND nr >= %llu", r->call, (unsigned long long)nr);
        must(number(q) == 1, "a watcher that said stored without a row");
        must(number("SELECT count(*) FROM _sim_jobs WHERE known = 1") == 1, "a watcher that takes actors before the engine has its alarm");
        snprintf(q, sizeof q, "INSERT INTO _sim_told VALUES ('%s', %llu)", r->call, (unsigned long long)nr);
        must(!sqlite3_exec(db, q, 0, 0, 0), q);
    }
    open_req[reply - 100] = 0, open_replies--;
    point();
}
// A message as another server of the namespace sends it.
static size_t as_letter(uint8_t *out, struct letter *l, enum post_to to, rk_str whom, const char *action, const void *p, size_t n) {
    struct buf body = {(char *)p, n}, b = {0};
    letter_to(to, whom, l->to), letter_write(&b, l, myself(), action, &body);
    if (getenv("FORGE")) b.p[b.n - 1] ^= 1;
    memcpy(out, b.p, n = b.n), free(b.p);
    return n;
}
static void opened_letter(enum post_to to, rk_str whom, const char *action, const uint8_t *p, size_t n, struct letter *l, rk_str *body) { // what this server sent, as its receiver opens it
    struct owner other = *myself();
    uint8_t named[16];
    letter_to(to, whom, named), memset(other.actor, 0xff, 16);
    must(letter_read((rk_str){(const char *)p, n}, S(action), &other, named, l, body) == GOOD_LETTER, "a message without a good seal");
}
static void deliver(struct req *r, rk_completion *c) {
    static uint8_t b[300000];
    size_t k = 0;
    if (!strcmp(r->kind, "raw")) {
        must(nreq < 4096, "too many requests");
        memcpy(b, r->args, k = r->nargs);
        if (*r->num != '-') { // the number
            b[k++] = 0x1b;
            uint64_t nr = told_number(r->call, *r->num == 'f');
            for (int i = 7; i >= 0; i--) b[k++] = nr >> 8 * i;
        }
        struct buf whom = {0};
        post_watcher(&whom), k = as_letter(b, &raw_sent[nreq], TO_WATCHER, (rk_str){whom.p, whom.n}, r->action, b, k), free(whom.p);
        fprintf(lg, "ask %s %s at %llu\n", r->action, r->call, sim_clock(0) / 1000000), fflush(lg);
        open_req[nreq] = r, r->sent = 1, open_replies++;
        c->kind = RK_EV_ACTION, c->reply = 100 + nreq++, ev_act = (rk_ev_action){.name = {r->action, strlen(r->action)}, .args = {b, k}}, c->payload = &ev_act;
        return;
    }
    if (!strcmp(r->kind, "letter")) {
        open_req[nreq] = r, r->sent = 1, open_replies++;
        c->kind = RK_EV_ACTION, c->reply = 100 + nreq++, ev_act = (rk_ev_action){.name = {r->action, strlen(r->action)}, .args = {r->args, r->nargs}}, c->payload = &ev_act;
        return;
    }
    int send = !strcmp(r->kind, "send"), numbered = strcmp(r->num, "-");
    r->value = numbered && nreq % 2; // every other caller asks for the outcome as a value, as calls/client.mjs does
    if (send) {
        b[k++] = numbered ? 0x82 : 0x81;
        memcpy(b + k, r->args, r->nargs), k += r->nargs;
        if (numbered) b[k++] = 0xa1 + r->value, k += text_(b + k, "frozen_call"), k += text_(b + k, r->num);
        if (numbered && r->value) k += text_(b + k, "frozen_reply"), k += text_(b + k, "value");
        say("driver", "sent", ",\"call\":\"%s\",\"attempt\":%d,\"input_hash\":\"%s\"", esc(r->call), r->attempt, input_hash(r));
    } else {
        b[k++] = 0x81 + r->value, k += text_(b + k, r->num);
        if (r->value) b[k++] = 0xa1, k += text_(b + k, "frozen_reply"), k += text_(b + k, "value");
        say("driver", "sent", ",\"call\":\"%s\",\"attempt\":%d", esc(r->call), r->attempt);
    }
    static char name[40];
    strcpy(name, send ? r->action : !strcmp(r->kind, "attach") ? "_attach" : !strcmp(r->kind, "cancel") ? "_cancel" : "_peek");
    must(nreq < MOST_REQUESTS, "too many requests");
    open_req[nreq] = r, r->sent = 1, open_replies++;
    c->kind = RK_EV_ACTION, c->reply = 100 + nreq++;
    ev_act = (rk_ev_action){.name = {name, strlen(name)}, .args = {b, k}};
    c->payload = &ev_act;
}
static int is_letter(uint64_t reply) { return reply >= 100 && open_req[reply - 100] && !strcmp(open_req[reply - 100]->kind, "letter"); }
static void letter_heard(uint64_t reply, rk_bytes b, rk_str code) {
    static FILE *o;
    if (!o) must((o = fopen(getenv("HEARD"), "a")) != 0, "HEARD");
    point();
    fprintf(o, "%s\t%s\t", open_req[reply - 100]->call, open_req[reply - 100]->action);
    for (size_t i = 0; i < b.len; i++) fprintf(o, "%02x", b.ptr[i]);
    fprintf(o, b.len ? "\n" : "-%.*s\n", (int)code.len, code.ptr), fflush(o);
    open_req[reply - 100] = 0, open_replies--;
    point();
}
static rk_status hear(uint64_t reply, const char *value, const char *fault) {
    if (reply < 100) {
        if (reply == 1) answered = 1;
        if (reply == 3) slept = 2;
        return 0;
    }
    struct req *r = open_req[reply - 100];
    must(r != 0, "a second reply to one request");
    point();
    if (fault) fprintf(lg, "told %s\n", fault), fflush(lg);
    const char *mine = 0;
    if (fault && !strncmp(fault, "call.", 5) && strncmp(fault, "call.damaged", 12) && strncmp(fault, "call.cancelled", 14)) // the words of the table of calls itself
        mine = !strncmp(fault, "call.conflict", 13) ? "conflict" : !strncmp(fault, "call.gone", 9) ? "gone" : !strncmp(fault, "call.unknown", 12) || !strncmp(fault, "call.running", 12) ? "" : "refused";
    if (fault && (!strncmp(fault, "wall.too_many_calls", 19) || !strncmp(fault, "wall.too_much_memory", 20))) mine = "busy";
    const char *w = mine ? mine : fault;
    if (!w || *w) {
        say("server", "replied", ",\"call\":\"%s\",\"attempt\":%d,\"life\":%lld,\"%s\":\"%s\"", esc(r->call), r->attempt, newest_life(), w ? "fault" : "value_hash", w ? esc(w) : value);
        say("driver", "heard", ",\"call\":\"%s\",\"attempt\":%d,\"%s\":\"%s\"", esc(r->call), r->attempt, w ? "fault" : "value_hash", w ? esc(w) : value);
    } else {
        say("driver", "gave_up", ",\"call\":\"%s\",\"attempt\":%d", esc(r->call), r->attempt);
        if (retry && r->tries < 8 && !dead) {
            struct req *n = calloc(1, sizeof *n), **e = &reqs;
            *n = *r, n->next = 0, n->sent = 0, n->tries++, n->attempt += 1000, n->at = -1, n->ms = (clock_ns - awake_at) / 1e6 + 20;
            while (*e) e = &(*e)->next;
            *e = n;
        }
    }
    open_req[reply - 100] = 0, open_replies--;
    point();
    return 0;
}
rk_status rk_reply_unit(rk_runtime *r, uint64_t reply, rk_error **e) { return hear(reply, "", 0); }
static rk_str told_text(const uint8_t **p, const uint8_t *end) { // one text of the reply
    size_t n = 0;
    must(*p < end && (**p >> 5) == 3, "a reply that is no map of texts");
    int low = *(*p)++ & 31, more = low < 24 ? 0 : 1 << (low - 24);
    must(low < 27 && *p + more <= end, "a reply that is cut off");
    for (n = more ? 0 : low; more--;) n = n << 8 | *(*p)++;
    must(n <= (size_t)(end - *p), "a reply that is cut off");
    *p += n;
    return (rk_str){(const char *)*p - n, n};
}
static int same_text(rk_str a, const char *b) { return a.len == strlen(b) && !memcmp(a.ptr, b, a.len); }
rk_status rk_reply_bytes(rk_runtime *r, uint64_t reply, rk_bytes b, rk_error **e) {
    if (is_letter(reply)) return letter_heard(reply, b, (rk_str){0}), 0;
    if (reply >= 100 && open_req[reply - 100] && !strcmp(open_req[reply - 100]->kind, "raw")) return heard_raw(open_req[reply - 100], reply, b, 1), 0;
    if (reply < 100 || !open_req[reply - 100]->value) return hear(reply, hash(b.ptr, b.len), 0);
    static char x[600];
    const uint8_t *p = b.ptr, *end = p + b.len;
    must(b.len && (*p == 0xa2 || *p == 0xa4), "an outcome that was asked for as a value comes without its word");
    int fault = *p++ == 0xa4;
    must(same_text(told_text(&p, end), "frozen_call"), "a reply without the table's word");
    rk_str word = told_text(&p, end), part[3];
    if (!fault) {
        must(same_text(word, "answered") && same_text(told_text(&p, end), "value"), "an answer with a wrong word");
        return hear(reply, hash(p, end - p), 0);
    }
    for (int i = 0; i < 3; i++) must(same_text(told_text(&p, end), (const char *[]){"group", "code", "message"}[i]), "an error with a wrong part"), part[i] = told_text(&p, end);
    must(p == end, "a reply with something behind it");
    int own = same_text(part[0], "call") && !same_text(part[1], "damaged") && !same_text(part[1], "cancelled");
    must(own ? word.len == part[1].len && !memcmp(word.ptr, part[1].ptr, word.len) : same_text(word, "failed"), "an error with a wrong word");
    snprintf(x, sizeof x, "%.*s.%.*s: %.*s", (int)part[0].len, part[0].ptr, (int)part[1].len, part[1].ptr, (int)part[2].len, part[2].ptr);
    return hear(reply, 0, x);
}
rk_status rk_reply_error(rk_runtime *r, uint64_t reply, rk_str g, rk_str c, rk_str m, rk_str x, rk_error **e) {
    if (is_letter(reply)) return letter_heard(reply, (rk_bytes){0}, c), 0;
    if (reply >= 100 && open_req[reply - 100] && !strcmp(open_req[reply - 100]->kind, "raw")) return heard_raw(open_req[reply - 100], reply, (rk_bytes){0}, 0), 0;
    if (reply < 100) stopped = 1; // a start that fails ends the actor
    if (reply >= 100 && newest_life() > 0 && strcmp(open_req[reply - 100]->num, "-")) { // a caller with a number must see what kind of error it is
        char want[60];
        int own = g.len == 4 && !memcmp(g.ptr, "call", 4) && !same_text(c, "damaged") && !same_text(c, "cancelled");
        snprintf(want, sizeof want, "{\"frozen_call\":\"%.*s\"}", own ? (int)c.len : 6, own ? c.ptr : "failed");
        must(!open_req[reply - 100]->value || same_text(g, "wall"), "an outcome that was asked for as a value comes as an error");
        must((same_text(g, "wall") && (same_text(c, "too_many_calls") || same_text(c, "too_much_memory"))) ? !x.len : x.len == strlen(want) && !memcmp(x.ptr, want, x.len), "an error without its mark"); // this one says nothing about the number
    }
    static char b[600];
    snprintf(b, sizeof b, "%.*s.%.*s: %.*s", (int)g.len, g.ptr, (int)c.len, c.ptr, (int)m.len, m.ptr);
    return hear(reply, 0, b);
}

// ---- Rivet's repeating jobs. A confirmed job is known to the engine only a moment later: when the next request to the
// database is worked off, or when time passes (tests/real/RESULTS.md: "confirmed is not yet known to the engine").
enum { JOB = 10, NOJOB };
static int fresh_job = 1; // a starting actor tells the engine its saved schedule again
rk_status rk_cron_every(rk_runtime *r, uint64_t a, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool h, int64_t mh, uint64_t u, rk_error **e) {
    rk_sql_value v[3] = {{.kind = RK_SQL_TEXT, .bytes = {(uint8_t *)name.ptr, name.len}}, {.kind = RK_SQL_TEXT, .bytes = {(uint8_t *)action.ptr, action.len}}, {.kind = RK_SQL_INTEGER, .integer = ms}};
    if (ms < 5000) return 1; // Rivet's shortest interval
    return push(JOB, a, 0, (rk_str){"job", 3}, v, 3, u);
}
rk_status rk_cron_delete(rk_runtime *r, uint64_t a, rk_str name, uint64_t u, rk_error **e) {
    rk_sql_value v[2] = {{.kind = RK_SQL_TEXT, .bytes = {(uint8_t *)name.ptr, name.len}}};
    int64_t next = getenv("PLAN") ? planned_next(*find(a)) : 0, ms = next / 1000000 - (int64_t)(sim_clock(0) / 1000000) + 1; // decided now, done later
    v[1] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = !next ? 0 : ms < 5000 ? 5000 : ms > 600000 ? 600000 : ms};
    return push(NOJOB, a, 0, (rk_str){"no job", 6}, v, 2, u);
}
rk_status rk_actor_ctx_stop_with_error(rk_runtime *r, uint64_t a, rk_str m, rk_error **e) { stopped = 1; return 0; }
static int said; // this life has set a job or run one, and so said its alarm
static void known_now(void) { // an alarm that was overdue at the start is said again only when its job has run or was set again
    char q[120];
    snprintf(q, sizeof q, "UPDATE _sim_jobs SET known = 1 WHERE %d OR next > %llu", said, sim_clock(0) / 1000000);
    must(!sqlite3_exec(db, q, 0, 0, 0), "jobs");
}
static void known(void) {
    if (getenv("ALARMLOST")) return;
    if (fresh_job) known_now();
    fresh_job = 0;
}
static int job(struct op *o) {
    char q[400];
    if (o->what == NOJOB && o->v[1].integer) snprintf(q, sizeof q, "UPDATE _sim_jobs SET every = %lld, next = %lld WHERE name = '%s'", (long long)o->v[1].integer, sim_clock(0) / 1000000 + (long long)o->v[1].integer, (char *)o->v[0].bytes.ptr), fprintf(lg, "slower\n"), fresh_job = said = 1;
    else if (o->what == NOJOB || nojobs) snprintf(q, sizeof q, "DELETE FROM _sim_jobs WHERE name = '%s'", (char *)o->v[0].bytes.ptr);
    else snprintf(q, sizeof q, "INSERT INTO _sim_jobs VALUES ('%s', '%s', %lld, %lld, 0) ON CONFLICT (name) DO UPDATE SET action = excluded.action, every = excluded.every, next = CASE WHEN every = excluded.every THEN next ELSE excluded.next END" /* as in Rivet: only another period counts from now. An alarm that the engine knows stays until the new one replaces it */, (char *)o->v[0].bytes.ptr, (char *)o->v[1].bytes.ptr, (long long)o->v[2].integer, sim_clock(0) / 1000000 + (long long)o->v[2].integer);
    if (o->what == JOB) fresh_job = said = 1;
    return sqlite3_exec(db, q, 0, 0, 0);
}
// An actor that is awake sees to its jobs by itself, also to one that the engine has not heard of. Only the tests of the watcher look at that.
static int is_watcher(void) { return !strcmp(getenv("ACTOR") ?: "", "_frozen_watcher"); }
static const char *fires(void) { return is_watcher() && phase == REST ? "1" : "known = 1"; }
static long long next_job(void) { char q[100]; snprintf(q, sizeof q, "SELECT coalesce(min(next), -1) FROM _sim_jobs WHERE %s", fires()); return number(q); }

static int not_a_text(const rk_sql_value *v, size_t n) {
    const char *w = getenv("NOTEXT");
    for (size_t i = 0; w && i < n; i++) if (v[i].kind == RK_SQL_TEXT && memmem(v[i].bytes.ptr, v[i].bytes.len, w, strlen(w))) return fprintf(lg, "no text\n"), fflush(lg), 1;
    return 0;
}
rk_status rk_sql_execute(rk_runtime *r, uint64_t a, rk_str q, const rk_sql_value *v, size_t n, uint64_t u, rk_error **e) { return not_a_text(v, n) ? RK_STATUS_INVALID_ARG : base_sql_execute(r, a, q, v, n, u, e); }
rk_status rk_sql_tx_execute(rk_runtime *r, uint64_t t, rk_str q, const rk_sql_value *v, size_t n, uint64_t u, rk_error **e) { return not_a_text(v, n) ? RK_STATUS_INVALID_ARG : base_sql_tx_execute(r, t, q, v, n, u, e); }
static void watch_open(void);
rk_status rk_runtime_new(size_t w, size_t b, rk_runtime **o, rk_error **e) {
    rk_status s = base_runtime_new(w, b, o, e);
    if (getenv("CLOCK")) clock_ns = atoll(getenv("CLOCK")) - 1800000000000000000ll;
    must(getenv("SCRIPT") != 0, "no SCRIPT");
    life = 1, retry = getenv("RETRY") != 0, settle = getenv("SETTLE") != 0, nojobs = getenv("NOJOBS") != 0;
    server = getenv("SERVER") ?: "s1";
    must((hist = fopen(getenv("HIST"), "a")) != 0, "no HIST");
    char *l = getenv("LOSE");
    if (l) must(sscanf(l, "%ld:%19s", &lose, how_lost) == 2, "LOSE");
    script(getenv("SCRIPT"));
    sqlite3_create_function(db, "sim_hash", 1, SQLITE_UTF8, 0, sql_hash, 0, 0);
    sqlite3_create_function(db, "sim_reply", 2, SQLITE_UTF8, 0, sql_reply, 0, 0), sqlite3_create_function(db, "sim_asked", 1, SQLITE_UTF8, 0, sql_asked, 0, 0);
    sqlite3_create_function(db, "sim_plays", 0, SQLITE_UTF8, 0, sql_plays, 0, 0);
    sqlite3_create_function(db, "sim_event", 2, SQLITE_UTF8, 0, sql_event, 0, 0);
    sqlite3_create_function(db, "sim_now", 0, SQLITE_UTF8, 0, sql_now, 0, 0);
    must(!sqlite3_exec(db, journal, 0, 0, 0), "journal");
    watch(), told_all(), watch_open();
    return s;
}

// ---- the pool's watcher, as an actor sees it: calls/post.h, carried out by this program
#include "../../calls/post.h"
static sqlite3 *watch_db;
static struct mail { enum post_to to; char action[16], whom[80]; int64_t x; char child[80]; uint8_t *reply; size_t len; double at; int stage; void (*then)(void *, int, const uint8_t *, size_t); void *me; struct letter letter; struct mail *next; } *letters;
static long watch_said, visits;
static long long watch_number(const char *q, const char *whom) {
    sqlite3_stmt *s;
    must(!sqlite3_prepare_v2(watch_db, q, -1, &s, 0), q);
    if (whom) sqlite3_bind_text(s, 1, whom, -1, SQLITE_TRANSIENT);
    long long n = sqlite3_step(s) == SQLITE_ROW ? sqlite3_column_int64(s, 0) : -1;
    sqlite3_finalize(s);
    return n;
}
// An event for everybody who is connected. One that has a number must be saved with it, and is the same each time.
rk_status rk_actor_ctx_broadcast(rk_runtime *r, uint64_t a, rk_str name, rk_bytes b, rk_error **e) {
    const char *at = b.len > 82 ? (const char *)b.ptr + b.len - 82 : 0;
    char q[400], number_[69] = "";
    if (at && !memcmp(at, "\xa1\x6a" "frozen_ask\x78\x44" "ask:", 18)) {
        snprintf(number_, sizeof number_, "%.68s", at + 14);
        snprintf(q, sizeof q, "SELECT count(*) FROM _calls WHERE state = 0 AND substr(place, 1, 8) = X'46525A4EE9030000' AND CAST(substr(place, 17, 68) AS TEXT) = '%s'", number_);
        must(getenv("JUDGED") || !open_tx && number(q) == 1, "an event that is sent before it is saved"); // JUDGED: history/check.py has to say it
        snprintf(q, sizeof q, "SELECT call FROM _sim_journal WHERE event = 'effect' AND effect = '%s'", number_);
        sqlite3_stmt *c = ask(q);
        say("server", "sending", ",\"call\":\"%s\",\"life\":%lld,\"effect\":\"%s\",\"to\":\"%.*s\",\"input_hash\":\"%s\"", sqlite3_step(c) == SQLITE_ROW ? esc((const char *)sqlite3_column_text(c, 0)) : "?", newest_life(), number_, (int)name.len, name.ptr, hash(b.ptr, b.len));
        sqlite3_finalize(c);
        if (!getenv("DENY")) say("receiver", "performed", ",\"receiver\":\"everybody\",\"effect\":\"%s\",\"input_hash\":\"%s\"", number_, hash(b.ptr, b.len));
    }
    sqlite3_stmt *s = ask("INSERT INTO _sim_events (number, name, args) VALUES (?, ?, ?)");
    sqlite3_bind_text(s, 1, number_, -1, SQLITE_TRANSIENT), sqlite3_bind_text(s, 2, name.ptr, name.len, SQLITE_TRANSIENT), sqlite3_bind_blob(s, 3, b.ptr, b.len, SQLITE_TRANSIENT);
    must(sqlite3_step(s) == SQLITE_DONE, "an event"), sqlite3_finalize(s);
    point();
    if (!getenv("DENY")) return 0;
    set_err("actor", "no_events", "refused"), *e = &err;
    return RK_STATUS_ERROR;
}
const char *post_ready(void) { return getenv("WATCHER") || getenv("POST") ? 0 : "the test has no post office"; }
uint64_t post_wait(void) { return ~0ull; }
void post_drop(void *me) {
    for (struct mail **e = &letters, *l; (l = *e);) if (l->then && l->me == me) *e = l->next, free(l->reply), free(l); else e = &l->next;
}
// A letter to another actor. What it says must be in the committed row, and the same each time.
static void letter(enum post_to to, rk_str whom, const char *action, const uint8_t *args, size_t nargs, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {
    static long said;
    static FILE *out;
    struct mail *l = calloc(1, sizeof *l), **e = &letters;
    struct rd r = {whom.ptr, 0, whom.len};
    rk_str name = to == TO_ACTOR ? S("-") : rt_(&r), child, v, key = whom, body;
    if (to != TO_ACTOR) must(rn(&r) == 1, "a key of one part"), key = rt_(&r); // that is what the tests use
    int thanks = !strcmp(action, "_thanks"), needed = !strcmp(action, "_needed");
    opened_letter(to, whom, action, args, nargs, &l->letter, &body);
    const uint8_t *p = (const uint8_t *)body.ptr;
    size_t n = body.len;
    size_t first = 1 + cbor_skip(p + 1, n - 1, 0);
    must(*p == (thanks ? 0x81 : needed ? 0x83 : 0x82) && cbor_skip(p, n, 0) == n, "a letter with a wrong body");
    if (thanks || needed) must(cbor_text_at(p + 1, first - 1, &child), "thanks for nothing");
    else must(cbor_field(p + first, n - first, "frozen_call", &v) && cbor_text_at((uint8_t *)v.ptr, v.len, &child), "a request without a number");
    must(child.len == CHILD && !open_tx, "a letter in the middle of a commit");
    snprintf(l->child, sizeof l->child, "%.*s", CHILD, child.ptr);
    char q[400];
    snprintf(q, sizeof q, "SELECT count(*) FROM _calls WHERE state = 0 AND substr(place, 1, 8) = X'46525A4EE8030000' AND CAST(substr(place, 17, 68) AS TEXT) = '%s'", l->child);
    if (needed) snprintf(q, sizeof q, "SELECT count(*) FROM _calls WHERE state IN (1, 2) AND number = '%s'", l->child);
    must(number(q) == !thanks, needed ? "a question about an answer that is not kept" : thanks ? "thanks for a reply that is not saved" : "a request that is sent before it is saved");
    if (!thanks && !needed) {
        sqlite3_stmt *s = ask("INSERT INTO _sim_sent VALUES (?, ?) ON CONFLICT (child) DO UPDATE SET args = CASE WHEN args = excluded.args THEN args END RETURNING args IS NULL");
        sqlite3_bind_text(s, 1, l->child, -1, SQLITE_TRANSIENT), sqlite3_bind_blob(s, 2, p, n, SQLITE_TRANSIENT);
        must(sqlite3_step(s) == SQLITE_ROW && !sqlite3_column_int64(s, 0), "another request under the same number"), sqlite3_finalize(s);
    }
    long at = 0;
    char how[20] = "";
    if (getenv("ODD")) sscanf(getenv("ODD"), "%ld:%19s", &at, how);
    int odd = ++said == at;
    if (!out) must((out = fopen(getenv("POST"), "a")) != 0, "POST");
    if (!odd || *how != 'l') {
        fprintf(out, "%s\t%.*s\t%.*s\t%s\t", l->child, (int)name.len, name.ptr, (int)key.len, key.ptr, action);
        for (size_t i = 0; i < nargs; i++) fprintf(out, "%02x", args[i]);
        fprintf(out, "\n"), fflush(out);
    }
    fprintf(lg, "letter %s %s\n", action, l->child), fflush(lg);
    l->to = to, l->then = then, l->me = me, l->stage = 3, l->at = clock_ns + after_ms * 1e6 + 5e9;
    static char line[600000];
    FILE *a = getenv("ANSWERS") ? fopen(getenv("ANSWERS"), "r") : 0;
    while (a && !thanks && !needed && fgets(line, sizeof line, a)) if (!strncmp(line, l->child, CHILD) && line[CHILD] == '\t') {
        char *h = line + CHILD + 1;
        int as_it_is = *h == '!'; // a stranger's, or for another attempt
        h += as_it_is;
        l->len = strcspn(h, "\n") / 2, free(l->reply), l->reply = calloc(1, l->len + 1);
        for (size_t i = 0; i < l->len; i++) sscanf(h + 2 * i, "%2hhx", l->reply + i);
        struct buf plain = {(char *)l->reply, l->len}, sealed = {0};
        if (!as_it_is) letter_answer(&sealed, &l->letter, myself(), &plain), free(plain.p), l->reply = (uint8_t *)sealed.p, l->len = sealed.n;
        if (getenv("FORGE")) l->reply[l->len - 1] ^= 1;
        l->stage = 4, l->at = clock_ns + after_ms * 1e6 + 2e7;
    }
    if (a) fclose(a);
    if (odd && *how == 'b') l->len /= 2;
    if (odd && *how != 'b') l->stage = 3, l->at = clock_ns + (*how == 'e' ? 2e7 : 5e9);
    while (*e) e = &(*e)->next;
    *e = l;
}
static void watch_open(void) {
    char p[400];
    if (watch_db || !getenv("WATCHER")) return;
    snprintf(p, sizeof p, "%s.watch", getenv("DB"));
    must(!sqlite3_open(p, &watch_db) && !sqlite3_exec(watch_db, "PRAGMA synchronous = OFF; CREATE TABLE IF NOT EXISTS w (whom PRIMARY KEY, nr, due); CREATE TABLE IF NOT EXISTS last (nr); INSERT INTO last SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM last)", 0, 0, 0), "the watcher");
}
void post_watcher(struct buf *b) { txt(b, "_frozen_watcher", 15), num(b, 1), txt(b, "default", 7), txt(b, 0, 0), num(b, 1); }
void post(enum post_to to, rk_str whom, const char *action, const uint8_t *p, size_t n, uint64_t after_ms, void (*then)(void *, int, const uint8_t *, size_t), void *me) {
    struct mail *l = calloc(1, sizeof *l), **e = &letters;
    if (to == TO_NAMED || (to == TO_ACTOR && !is_watcher())) { free(l), letter(to, whom, action, p, n, after_ms, then, me); return; }
    rk_str body;
    opened_letter(to, whom, action, p, n, &l->letter, &body), p = (const uint8_t *)body.ptr, n = body.len;
    const uint8_t *end = p + n;
    if (to == TO_ACTOR) { // the watcher visits
        int64_t nr = cbor_number(p + 1, n - 1);
        must(*p == 0x81 && nr > 0 && !strcmp(action, "_visit"), "a visit without a number");
        fprintf(lg, "visits %.*s %lld at %llu\n", (int)whom.len, whom.ptr, (long long)nr, sim_clock(0) / 1000000), fflush(lg);
        l->to = to, l->then = then, l->me = me, l->at = clock_ns + 1e7, l->stage = same_text(whom, getenv("ABSENT") ?: "") ? 5 : 3;
        while (*e) e = &(*e)->next;
        *e = l;
        return;
    }
    must(to == TO_WATCHER && *p++ == 0x82, "a request to the watcher that is not two things");
    rk_str name = told_text(&p, end);
    must(name.len < sizeof l->whom && name.len == strlen(getenv("ACTOR_ID") ?: "a1") && !memcmp(name.ptr, getenv("ACTOR_ID") ?: "a1", name.len), "a wrong name for the watcher");
    must(end - p == 9 && *p == 0x1b, "a count that is none");
    if (!strcmp(action, "_remove")) must(number("SELECT count(*) FROM _calls WHERE state = 0") == 0, "an actor that says nothing is open, and something is");
    for (int i = 1; i < 9; i++) l->x = l->x << 8 | p[i];
    memcpy(l->whom, name.ptr, name.len), strcpy(l->action, action), l->then = then, l->me = me, l->at = clock_ns + after_ms * 1e6 + 1e6;
    while (*e) e = &(*e)->next;
    *e = l;
}
void post_run(void) { // a request arrives, and its answer comes back a little later: a server can die before, between and after
    for (struct mail **e = &letters, *l; (l = *e);) {
        if (l->at > clock_ns) { e = &l->next; continue; }
        const char *how = getenv("WATCHER") ?: "ok";
        long first = strchr(how, ':') ? atol(strchr(how, ':') + 1) : 0;
        char q[300];
        if (l->stage > 2) { // a letter
            *e = l->next, point();
            if (l->then) l->then(l->me, l->stage == 5 ? -1 : l->stage == 4, l->reply, l->len);
            free(l->reply), free(l), point();
            e = &letters;
            continue;
        }
        if (!l->stage) {
            point();
            static double shy = -1; // when it said that it takes no actors yet
            must(shy < 0 || strcmp(l->action, "_store") || clock_ns - shy >= 1e9, "an actor that asks again at once");
            int store = !strcmp(l->action, "_store"), odd = store && ++watch_said <= first;
            l->stage = 1, l->at = clock_ns + 1e6;
            if (odd && *how == 'd') l->stage = 2, l->at = clock_ns + 1e9;
            else if (odd && *how == 's') l->x = 0, shy = clock_ns;
            else {
                if (store) snprintf(q, sizeof q, "BEGIN; UPDATE last SET nr = nr + 1; INSERT OR REPLACE INTO w SELECT '%s', nr, %lld FROM last; COMMIT", l->whom, (long long)sim_clock(0) / 1000000 + (long long)l->x);
                else snprintf(q, sizeof q, "DELETE FROM w WHERE whom = '%s' AND nr = %lld", l->whom, (long long)l->x);
                must(!sqlite3_exec(watch_db, q, 0, 0, 0), q);
                l->x = watch_number("SELECT nr FROM last", 0);
                if (odd && *how == 'm') l->stage = 2, l->at = clock_ns + 1e9;
            }
            point();
            e = &l->next;
            continue;
        }
        uint8_t b[9] = {0x1b};
        for (int i = 0; i < 8; i++) b[8 - i] = l->x >> 8 * i;
        *e = l->next;
        struct buf plain = {(char *)b, 9}, sealed = {0};
        letter_answer(&sealed, &l->letter, myself(), &plain);
        if (l->then) l->then(l->me, l->stage == 1, (uint8_t *)sealed.p, l->stage == 1 ? sealed.n : 0);
        free(sealed.p);
        free(l);
        point();
        e = &letters;
    }
}
static long long next_visit(void) {
    static int early;
    if (!early && getenv("VISIT") && moment >= atol(getenv("VISIT")) && phase == REST && watch_number("SELECT count(*) FROM w", 0) > 0) {
        char q[80];
        snprintf(q, sizeof q, "UPDATE w SET due = %llu", sim_clock(0) / 1000000);
        early = 1, must(!sqlite3_exec(watch_db, q, 0, 0, 0), "an early visit");
    }
    return watch_db ? watch_number("SELECT coalesce(min(due), -1) FROM w", 0) : -1; }
static double intent; // the actor has asked to sleep, and the engine reads it at this time
rk_status rk_actor_ctx_sleep(rk_runtime *r, uint64_t a, rk_error **e) {
    if (phase < SEND) return RK_STATUS_ERROR; // Rivet: "cannot request sleep before actor startup completes"
    if (!intent) fprintf(lg, "asks to sleep\n"), fflush(lg), intent = clock_ns ?: 1; // at once: before answers that are still on their way
    return 0;
}
static int fire(rk_completion *c) { // a job is due: its action
    long long j = next_job();
    if (j < 0 || j * 1000000 > (long long)sim_clock(0) || dead || open_tx) return 0;
    static char action[64];
    char q[200];
    snprintf(q, sizeof q, "SELECT action FROM _sim_jobs WHERE %s ORDER BY next LIMIT 1", fires());
    sqlite3_stmt *s = ask(q);
    sqlite3_step(s), strcpy(action, (const char *)sqlite3_column_text(s, 0)), sqlite3_finalize(s);
    snprintf(q, sizeof q, "UPDATE _sim_jobs SET next = next + every * ((%llu - next) / every + 1) WHERE %s AND next <= %llu", sim_clock(0) / 1000000, fires(), sim_clock(0) / 1000000);
    must(!sqlite3_exec(db, q, 0, 0, 0), "jobs");
    static uint8_t none[] = {0x80};
    c->kind = RK_EV_ACTION, c->reply = 2, ev_act = (rk_ev_action){.name = {action, strlen(action)}, .args = {none, 1}, .has_scheduled_fire = true}, c->payload = &ev_act;
    fresh_job = said = 1, fprintf(lg, "tick\n"), fflush(lg);
    return 1;
}
static int is_commit(struct op *o) { return o->what == COMMIT || o->what == BATCH || (o->what == RUN && !o->tx && strncmp(o->sql, "SELECT", 6) && strncmp(o->sql, "CREATE", 6)); }
// ---- planned calls (calls/planned.h): what the runner does for them
enum { EARLY = 0x6d, ADDED = 0x71, PAGE = 0x75, UNPLANNED = 0x79 };
static int64_t new_due[8];
static int nnew, unplanned, probed;
static struct actor *awake_actor(void) { struct actor *a = *find(LIFE + 1); return a && a->table && !a->ended && !a->stopping ? a : 0; }
static void op_free(struct op *o) {
    for (struct op *more; o; o = more) {
        more = o->more;
        for (size_t i = 0; i < o->n; i++) if (o->v[i].kind == RK_SQL_TEXT || o->v[i].kind == RK_SQL_BLOB) free((void *)o->v[i].bytes.ptr);
        free(o->sql), free(o->v), free(o);
    }
}
static struct op *last_op(void) { // takes the request that was sent just now out of the queue
    struct op **p = &ops, *o;
    while ((*p)->next) p = &(*p)->next;
    return o = *p, *p = 0, o;
}
static long long number_(const char *q) { return number(q); } // `number` is a text below
static void plan(struct op *w) { // `w`: a write of the actor that was done in the open transaction
    struct call *k = *find(LIFE + 1) ? (*find(LIFE + 1))->all : 0;
    while (k && k->tx != w->tx) k = k->sister;
    if (!getenv("PLAN") || !k || strncmp(w->sql, "INSERT INTO started", 19)) return;
    char me[310], name[300], *ms = getenv("PLAN"); // the callers name a call after its text
    snprintf(name, sizeof name, "%.*s", (int)w->v[0].bytes.len, (char *)w->v[0].bytes.ptr);
    if (strstr(name, " later")) return; // a planned one plans nothing
    snprintf(me, sizeof me, "n-%s", name);
    for (int i = 1; ms; i++, ms = strchr(ms, ',') ? strchr(ms, ',') + 1 : 0) {
        char number[PLANNED_NUMBER + 1], text[320];
        uint8_t in[400] = {0x81, 0xa2};
        size_t n = 2;
        snprintf(text, sizeof text, "%s later%d", name, i);
        n += text_(in + n, "text"), n += text_(in + n, text), n += text_(in + n, "wait_ms"), in[n++] = 0x18, in[n++] = 150;
        planned_number(&k->a->owner, me, 0, i, number);
        struct planned p = {S(number), .due = sim_clock(0) + atoll(ms) * 1000000, .action = S("order"), .args = {(char *)in, n}};
        if (i == 1) { // what is refused sends nothing
            static char large[3 << 20], long_[201];
            memset(long_, 'x', 201), memcpy(large, (uint8_t[]){0x81, 0x5a, 0, 0x2f, 0, 0}, 6);
            struct { rk_str number, action, args; const char *want; } wrong[] = {
                {S("n-x"), p.action, p.args, "bad_number"}, {{number, PLANNED_NUMBER - 1}, p.action, p.args, "bad_number"}, {S("ask:0123456789012345678901234567890123456789012345678901234567890123"), p.action, p.args, "bad_number"},
                {p.number, S(""), p.args, "bad_action"}, {p.number, S("_cancel"), p.args, "bad_action"}, {p.number, {long_, 201}, p.args, "bad_action"},
                {p.number, p.action, S(""), "bad_action"}, {p.number, p.action, {p.args.ptr + 1, p.args.len - 1}, "bad_action"}, {p.number, p.action, {p.args.ptr, p.args.len - 1}, "bad_action"}, {p.number, p.action, {p.args.ptr, p.args.len + 1}, "bad_action"},
                {p.number, p.action, {large, 6 + 0x2f0000}, "too_large"}};
            for (size_t j = 0; j < sizeof wrong / sizeof *wrong; j++) {
                struct planned x = {wrong[j].number, p.due, wrong[j].action, wrong[j].args};
                struct op *was = ops;
                const char *said = planned_add(k, &x, ADDED);
                must(said && !strcmp(said, wrong[j].want) && ops == was, "a wrong plan is not refused with its word");
            }
        }
        for (int twice = 0; twice < 2; twice++) {
            const char *bad = planned_add(k, &p, ADDED);
            must(!bad, bad ?: "");
            struct op *o = last_op();
            point(), must(!execute(o), "planned_add"), must(res.row_count == 1, "a planned row was not taken");
            p.due += 1000; // the first one stays as it is
        }
        new_due[nnew++] = p.due - 2000;
        char q[200];
        snprintf(q, sizeof q, "SELECT due FROM _calls WHERE number = '%s'", number);
        must(number_(q) == p.due - 2000, "a row that is planned twice was changed");
    }
}
// Before each event: the server has finished its turn, and nothing that waits may be in neither of its two answers.
static void planned_turn(void) {
    struct actor *a = awake_actor();
    static int told, asked_early;
    struct actor *starting = *find(LIFE + 1);
    if (getenv("EARLY") && !asked_early && phase == SEND && !answered && starting && !starting->table) asked_early = 1, must(planned_page(starting, 0, S(""), 1, EARLY), "planned_page at a start");
    if (!a || phase < REST || dead || open_tx) return;
    for (int i = 0; i < nnew; i++) planned_saved(a, new_due[i]);
    nnew = 0;
    if (getenv("PLAN") && !told && !calls_open(a) && !planned_next(a) && number("SELECT count(*) FROM _calls WHERE state = 4") > 0) told = 1, fprintf(lg, "stranded row\n"), fflush(lg);
    char due_now[120];
    snprintf(due_now, sizeof due_now, "SELECT count(*) FROM _calls WHERE state = 4 AND due <= %llu", sim_clock(0));
    if (getenv("PLAN") && !told && !calls_open(a) && newest_life() && number(due_now) > 0) told = 1, fprintf(lg, "stranded due\n"), fflush(lg);
    static int phantom;
    long from = 0, in = 0;
    if (!phantom && getenv("PHANTOM") && sscanf(getenv("PHANTOM"), "%ld:%ld", &from, &in) == 2 && moment >= from) phantom = 1, fprintf(lg, "phantom\n"), planned_saved(a, sim_clock(0) + in * 1000000);
    if (getenv("PROBE") && !probed && moment >= atol(getenv("PROBE")) && number("SELECT count(*) FROM _calls WHERE state = 4") > 0) probed = 1, must(planned_page(a, 0, S(""), 1, PAGE), "planned_page");
    if (getenv("UNPLAN") && !unplanned && moment >= atol(getenv("UNPLAN"))) {
        sqlite3_stmt *s = ask("SELECT number FROM _calls WHERE number GLOB 'due:*' AND state IN (0, 4) ORDER BY due DESC, number LIMIT 1");
        if (sqlite3_step(s) == SQLITE_ROW) {
            struct call k = {.a = a};
            rk_str which = {(const char *)sqlite3_column_text(s, 0), PLANNED_NUMBER};
            unplanned = 1, fprintf(lg, "which %s\n", which.ptr), must(planned_cancel(&k, which, UNPLANNED), "planned_cancel");
        }
        sqlite3_finalize(s);
    }
}
static int mine(struct op *o) { // the answer to a request of the lines above
    struct actor *a = awake_actor();
    if (o->user == UNPLANNED) fprintf(lg, "unplanned %d\n", (int)res.row_count);
    else if (o->user == EARLY) fprintf(lg, "early %s\n", res.row_count ? (char *)res.cells[0].bytes.ptr : "none");
    else if (o->user == PAGE) {
        fprintf(lg, "page %d\n", (int)res.row_count);
        if (!res.row_count && a && !calls_open(a) && number("SELECT count(*) FROM _calls WHERE state = 4") > 0) fprintf(lg, "stranded page\n");
    } else return 0;
    return fflush(lg), 1;
}
rk_status rk_cq_wait(rk_runtime *r, uint64_t q, rk_completion *c, size_t cap, uint64_t ms, size_t *n, uint64_t *id, rk_error **e) {
    if (stopped) { // the server gave the actor up: what is on its way fails, and this life is over
        struct op *o = ops;
        *n = 1;
        if (!o) { memset(c, 0, sizeof *c); goto over; }
        ops = o->next, memset(c, 0, sizeof *c), set_err("sqlite", "closed", "the actor has ended");
        c->actor = LIFE + 1, c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err, *n = 1;
        return 0;
    }
    planned_turn();
    static int meddled;
    static int arrived;
    if (getenv("ARRIVE") && !arrived && phase >= SEND && moment >= atol(getenv("ARRIVE"))) arrived = 1, must(!rename(getenv("ARRIVE_FROM"), getenv("ARRIVE_AS")), "nothing arrived");
    if (getenv("MEDDLE") && !meddled && phase >= SEND && !open_tx && moment >= atol(getenv("MEDDLE"))) {
        sqlite3 *other; // its own connection, as another server has: the triggers of this one do not see it
        meddled = 1;
        must(!sqlite3_open(getenv("DB"), &other) && !sqlite3_exec(other, getenv("MEDDLE_SQL"), 0, 0, 0), "MEDDLE_SQL"), sqlite3_close(other);
    }
    static long long limit;
    static int ticking, going; // going: the actor ends because the server was told to stop
    if (tell_done) { // comes at once, long before the actors are gone
        memset(c, 0, sizeof *c), tell_done = 0, *n = 1;
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SHUTDOWN_DONE, c->payload = &ev_reg;
        return 0;
    }
    if (tell_abort) {
        memset(c, 0, sizeof *c), tell_abort = 0, *n = 1;
        c->actor = LIFE + 1, c->kind = RK_EV_ACTOR_ABORTED;
        return 0;
    }
    if (getenv("FOR") && phase == REST && !going && clock_ns - awake_at > atof(getenv("FOR")) * 1e6) { memset(c, 0, sizeof *c), *n = 1; goto over; }
    if (slept == 2 && !going) {
        fprintf(lg, "slept\n"), fflush(lg), going = 1;
        if (open_tx) sql("ROLLBACK"), open_tx = 0;
    }
    if (intent && clock_ns >= intent && !slept && !going && !told_at && !open_tx && (!getenv("ALARMLOST") || getenv("TAKEN"))) { // first what was said before it
        point();
        if (!getenv("TAKEN")) known_now();
        point(), slept = 3;
        c->actor = LIFE + 1, *n = 1, c->kind = RK_EV_ACTOR_ABORTED;
        return 0;
    }
    if (slept == 3) {
        memset(c, 0, sizeof *c), slept = 1, *n = 1;
        c->actor = LIFE + 1, c->kind = RK_EV_ON_SLEEP, c->reply = 3;
        return 0;
    }
    if (told_at && !going && (phase <= START || (answered && !open_replies && !regions) || clock_ns > grace_end)) {
        if (phase > START && (!answered || open_replies || regions)) fprintf(lg, "cut\n");
        else if (ops) fprintf(lg, "early %s\n", ops->sql ? ops->sql : "a transaction");
        fprintf(lg, "left %ld\n", (clock_ns - told_at) / 1000000), fflush(lg);
        going = phase > START ? 1 : 2;
        if (open_tx) sql("ROLLBACK"), open_tx = 0;
    }
    if (getenv("GONE") && !going && phase == REST && moment >= atol(getenv("GONE"))) {
        fprintf(lg, "destroyed\n"), fflush(lg), going = 1;
        if (open_tx) sql("ROLLBACK"), open_tx = 0;
    }
    if (going) { // what the actor asked for and was not done comes back as an error, then its end, then the server's
        memset(c, 0, sizeof *c), *n = 1;
        static int later_;
        if (going == 2 && (getenv("PLAN") || getenv("GONE")) && !later_++) return clock_ns += 40000000000ll, *n = 0, 0; // the server lives on without the actor, past the time of its planned calls
        if (going == 2) goto over;
        c->actor = LIFE + 1;
        struct op *o = ops;
        if (o) {
            ops = o->next, set_err("sqlite", "closed", "the actor has ended");
            c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err;
        } else going = 2, gone = getenv("GONE") != 0, c->kind = RK_EV_ACTOR_ENDED;
        return 0;
    }
    if (!limit) limit = clock_ns + (atoll(getenv("SETTLE") ?: "0") > 1 ? atoll(getenv("SETTLE")) : 600) * 1000000000ll + atoll(getenv("FOR") ?: "0") * 1000000;
    memset(c, 0, sizeof *c);
    *n = 1, c->actor = LIFE + 1;
    if (phase == READY) {
        phase = START;
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_READY, c->payload = &ev_reg;
        return 0;
    }
    if (phase == START) {
        // An actor starts when somebody asks for it, or when a job that the engine knows is due.
        if (!reqs) {
            long long j = next_job(), w = next_visit();
            if (j < 0 || (w >= 0 && w < j)) j = w;
            if (j < 0) goto over;
            if (j * 1000000 > (long long)sim_clock(0)) clock_ns += j * 1000000 - sim_clock(0);
        }
        phase = MIGRATE;
        c->kind = RK_EV_ACTOR_STARTING, ev_start.name = (rk_str){getenv("ACTOR") ?: "waiter", 0}, ev_start.name.len = strlen(ev_start.name.ptr), c->payload = &ev_start;
        static char key[200];
        snprintf(key, sizeof key, "[\"%s\"]", is_watcher() ? "default" : getenv("ACTOR_KEY") ?: getenv("ACTOR_ID") ?: "a1"), ev_start.key_json = S(key);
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
    if (phase >= SEND && answered) {
        if (phase == SEND) phase = REST, awake_at = clock_ns;
        const char *z = getenv("SLEEP");
        int left = 0;
        for (struct req *q = unsent(); q && !left; q = q->next) left = !q->sent;
        if (z && !slept && !intent && (*z == 'i' ? !left && !open_replies && !regions && !ops : moment >= atol(z))) {
            slept = is_watcher() ? 3 : 1;
            if (slept == 3) c->kind = RK_EV_ACTOR_ABORTED;
            else c->kind = RK_EV_ON_SLEEP, c->reply = 3;
            return 0;
        }
        if (is_watcher() && !slept && fire(c)) return 0; // an overdue job runs at every start, and before the request that caused it (tests/real/RESULTS.md)
        for (struct req *q = unsent(); q; q = q->next)
            if (!q->sent && !(slept && is_watcher()) && (q->at >= 0 ? moment >= q->at : clock_ns - awake_at >= q->ms * 1e6)) {
                deliver(q, c);
                if ((int64_t)ev_act.args.len + 60 > most_incoming) { // with the request's own fields around it
                    fprintf(lg, "rivet refuses %s\n", q->call), fflush(lg);
                    say("driver", "gave_up", ",\"call\":\"%s\",\"attempt\":%d", esc(q->call), q->attempt);
                    open_req[c->reply - 100] = 0, open_replies--, *n = 0;
                    return 0;
                }
                point();
                return 0;
            }
        long long w = next_visit();
        if (w >= 0 && w * 1000000 <= (long long)sim_clock(0) && !dead) {
            static uint8_t b[300];
            uint8_t body[10] = {0x81, 0x1b};
            struct letter l;
            uint64_t nr = watch_number("SELECT nr FROM w ORDER BY due LIMIT 1", 0);
            for (int i = 0; i < 8; i++) body[9 - i] = nr >> 8 * i;
            size_t bn = as_letter(b, &l, TO_ACTOR, S(getenv("ACTOR_ID") ?: "a1"), "_visit", body, 10);
            must(!sqlite3_exec(watch_db, "UPDATE w SET due = due + 10000 WHERE due = (SELECT min(due) FROM w)", 0, 0, 0), "a visit");
            c->kind = RK_EV_ACTION, c->reply = 2, ev_act = (rk_ev_action){.name = {"_visit", 6}, .args = {b, bn}}, c->payload = &ev_act;
            fprintf(lg, "visit\n"), fflush(lg);
            return 0;
        }
        if (fire(c)) return 0;
    }
    // Rivet keeps no order between two requests, so an answer can be older than what the server has heard since.
    static struct { int on, seen; rk_completion c; rk_op_result out; rk_sql_result res; long long until; } old;
    if (old.on && !dead) {
        int go = clock_ns >= old.until;
        for (size_t r = 0; r < old.res.row_count && strstr(getenv("ANSWERLATE"), ":end"); r++) {
            char q[300];
            snprintf(q, sizeof q, "SELECT count(*) FROM _calls WHERE state IN (1, 2) AND number = '%.*s'", (int)old.res.cells[r * old.res.column_count].bytes.len, old.res.cells[r * old.res.column_count].bytes.ptr);
            go |= !open_tx && !ops && number(q) > 0;
        }
        if (go) {
            old.on = 0, *c = old.c, old.out.sql = &old.res, c->payload = &old.out;
            fprintf(lg, "answer late\n"), fflush(lg);
            return 0;
        }
    }
    for (struct op **p = &ops; *p; p = &(*p)->next) {
        struct op *o = *p;
        if (open_tx && o->tx != open_tx) continue;
        // PAGELATE: Rivet keeps no order between two requests (docs/rivet-assumptions.md). A question for the earliest planned row that was
        // sent while no call was open is carried out only when that row has started and saved something.
        static struct op *held;
        static long long least; // with LATER, when the first of them has: the others wait for much later
        if (getenv("PAGELATE") && !dead && o->what == RUN && !strncmp(o->sql, "SELECT number, due FROM _calls WHERE state = 4", 46) && awake_actor() && (held == o ? number("SELECT count(*) FROM _calls WHERE state = 4") > least : !calls_open(awake_actor()) && number("SELECT count(*) FROM _calls WHERE state = 4") > 0)) {
            if (held != o) fprintf(lg, "page late\n"), fflush(lg), least = number(getenv("LATER") ? "SELECT count(*) - 1 FROM _calls WHERE state = 4" : "SELECT 0");
            held = o;
            continue;
        }
        static long full_at = -1;
        static long long full_end;
        if (full_at < 0 && (full_at = atol(getenv("FULL") ?: "0"))) full_end = -1;
        if (full_at && full_end < 0 && moment >= full_at) full_end = clock_ns + atoll(strchr(getenv("FULL"), ':') ? strchr(getenv("FULL"), ':') + 1 : "1000") * 1000000;
        int slow = getenv("FULL") && strstr(getenv("FULL"), ":slow"), in_tx = slow && o->tx && o->user && o->what != ROLLBACK;
        if ((((o->user & 3) == 1 && !o->tx) || in_tx) && clock_ns < full_end && !dead) {
            *p = o->next, point();
            if (o->what == COMMIT) sql("ROLLBACK"), open_tx = 0;
            const char *q = o->what == COMMIT ? "COMMIT" : in_tx ? (o->user & 1) ? "the save" : "the statement" : o->what == BEGIN ? "BEGIN" : o->what == BATCH ? o->more->sql : o->sql, *f = strncmp(q, "SELECT", 6) ? 0 : strstr(q, "FROM");
            fprintf(lg, "full %.40s\n", f ? f : q), fflush(lg);
            if (slow) set_err("sqlite", "storage_overloaded", "the storage asks for a pause");
            else set_err("sqlite", "transaction_queue_full", "SQLite transaction coordinator queue is full. Limit is 128 operations.");
            c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err;
            return 0;
        }
        static int looks, jobs;
        int look1 = 0, times = 1;
        if (getenv("LOOKFAIL")) sscanf(getenv("LOOKFAIL"), "%d:%d", &look1, &times);
        int no_look = look1 && o->what == RUN && strstr(o->sql, "AND due <= max(") && ++looks >= look1 && looks < look1 + times;
        if (no_look || o->what == JOB && getenv("JOBFAIL") && jobs++ < atoi(getenv("JOBFAIL"))) {
            *p = o->next, point();
            fprintf(lg, no_look ? "look failed\n" : "job failed\n"), fflush(lg);
            set_err(no_look ? "sqlite" : "schedule", no_look ? "remote_unavailable" : "timeout", "not done");
            c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->status = RK_STATUS_ERROR, c->error = &err;
            return 0;
        }
        *p = o->next;
        static struct op *before; // nobody looks at it any more. With many calls the stand-in must not be what takes the memory
        op_free(before), before = o;
        if (getenv("PAGELATE") && o->what == NOJOB && !o->v[1].integer && number("SELECT count(*) FROM _calls WHERE state = 0") > 0) fprintf(lg, "gone while open\n"), fflush(lg);
        if (getenv("PAGELATE") && o->what == JOB && o->v[2].integer > 15000 && number("SELECT count(*) FROM _calls WHERE state = 0") > 0) fprintf(lg, "slow while open\n"), fflush(lg);
        memset(&out, 0, sizeof out);
        if (!open_tx && !slept) known(); // what an actor says while it ends may come late
        point();
        int refused = 0, bad = 0, fail = dead, commit = is_commit(o), wrong = 0;
        if (commit && !fail && ++commits == lose) {
            fail = 1;
            if (!strncmp(how_lost, "lost", 4) || !strcmp(how_lost, "wrong")) fail = 2; // it happens, and nobody hears it
            if (strstr(how_lost, "dead")) dead = 1;
        }
        static int turned;
        static int rows_;
        int large = o->what == RUN && o->tx && getenv("LARGE") && !strncmp(o->sql, "UPDATE _calls SET state = ?", 27) && ++rows_ == atoi(getenv("LARGE"));
        if (o->what == COMMIT) clock_ns += atol(getenv("COMMIT_MS") ?: "0") * 1000000;
        int no = o->what == RUN && o->tx && !strncmp(o->sql, "INSERT INTO _calls", 18) && getenv("TURNDOWN") && ++turned == atoi(getenv("TURNDOWN"));
        if (o->what == ROLLBACK && !open_tx) fail = 1; // its transaction is over already
        if (o->what == COMMIT && !dead) lines("try");
        if (no || large) ;
        else if (fail == 1) {
            if (o->what == COMMIT) lines("save_unknown"), bad = sql("ROLLBACK");
            else if (open_tx) bad = sql("ROLLBACK");
            if (o->what == COMMIT || o->what == ROLLBACK || dead) open_tx = 0;
        } else if (o->what == RUN) {
            bad = execute(o);
            if (bad && strstr(o->sql, "INTO nowhere")) wrong = 1, bad = 0; // the program's own mistake, made on purpose
            if (!strncmp(o->sql, "CREATE", 6)) watch();
            static int forgot;
            if (!bad && !forgot && getenv("FORGET") && strstr(o->sql, "AND due <= max(") && res.row_count && awake_actor()) forgot = 1, res.row_count = 0, awake_actor()->plans = 0, awake_actor()->earliest = 0, fprintf(lg, "forgot\n"), fflush(lg);
            if (!bad && mine(o)) { point(); if (commit) lines(0), told_all(); *n = 0; return 0; }
            if (!bad) loaded();
            if (!bad && o->tx && of_actor(o)) { rk_op_result r1 = out; rk_sql_result r2 = res; plan(o), out = r1, res = r2; }
        } else if (o->what == BEGIN) bad = sql("BEGIN IMMEDIATE"), out.kind = RK_OP_HANDLE, out.handle = open_tx = TX(1) + ++last_tx;
        else if (o->what == BATCH) {
            bad = sql("BEGIN IMMEDIATE");
            for (struct op *i = o->more; i && !bad; i = i->next) bad = execute(i);
            bad |= sql(bad ? "ROLLBACK" : "COMMIT");
            if (!bad) loaded();
        } else if (o->what >= JOB) bad = job(o);
        else {
            bad = sql(o->what == COMMIT ? "COMMIT" : "ROLLBACK"), open_tx = 0;
            if (bad && o->what == COMMIT) bad = sql("ROLLBACK"), refused = 1, fprintf(lg, "refused\n"), fflush(lg); // as Rivet's library does
        }
        must(!bad, o->sql);
        point();
        if (commit && !fail && !refused) lines(0);
        if (fail == 2) lines("save_unknown");
        if (commit) told_all();
        if (o->what == ROLLBACK) nnew = 0; // after a commit in doubt the table is told all the same: the row may be there or not
        c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->payload = fail ? 0 : &out;
        if (fail) set_err("sqlite", dead ? "closed" : "remote_indeterminate_result", "the stand-in lost the reply"), c->status = RK_STATUS_ERROR, c->error = &err;
        if (wrong && !fail) set_err("sqlite", "remote_execution_failed", "no such table: nowhere"), c->payload = 0, c->status = RK_STATUS_ERROR, c->error = &err;
        if (getenv("ANSWERLATE") && !fail && !wrong && o->what == RUN && strstr(o->sql, "AND due <= max(") && res.row_count && ++old.seen == atoi(getenv("ANSWERLATE"))) {
            size_t n_ = res.row_count * res.column_count;
            rk_sql_value *v = malloc(n_ * sizeof *v);
            for (size_t i = 0; i < n_; i++) v[i] = res.cells[i], v[i].bytes.ptr = v[i].bytes.len ? memcpy(malloc(v[i].bytes.len), v[i].bytes.ptr, v[i].bytes.len) : 0;
            old.on = 1, old.c = *c, old.out = out, old.res = res, old.res.cells = v;
            old.until = clock_ns + (strstr(getenv("ANSWERLATE"), ":end") ? 5000 : atoll(strchr(getenv("ANSWERLATE"), ':') + 1)) * 1000000;
            *n = 0;
            return 0;
        }
        if (refused && !fail || fail == 2 && !refused && !strcmp(how_lost, "wrong")) set_err("core", "internal_error", "An internal error occurred"), c->status = RK_STATUS_ERROR, c->error = &err, c->payload = 0,
            snprintf(err.why, sizeof err.why, "{\"error\":\"actor x: %s: failed to step sqlite execute statement: FOREIGN KEY constraint failed\"}", IN_KEY); // as seen on engine 3.1.4 and 3.1.5
        if (fail == 1 && commit && !strcmp(how_lost, "disk")) set_err("core", "internal_error", "An internal error occurred"), // an old owner hears this
            snprintf(err.why, sizeof err.why, "{\"error\":\"actor x: %s: failed to step sqlite execute statement: disk I/O error\"}", IN_KEY);
        if (fail == 1 && commit && !strcmp(how_lost, "big")) fprintf(lg, "refused\n"), fflush(lg), set_err("core", "internal_error", "An internal error occurred"),
            snprintf(err.why, sizeof err.why, "{\"error\":\"actor x: %s: the write changes more than fits into one transaction, so it only runs while the database's in-use pages fit under this limit\"}", IN_KEY);
        if (large) fprintf(lg, "large\n"), fflush(lg), set_err("sqlite", "transaction_too_large", "the stand-in says that it is too large"), c->status = RK_STATUS_ERROR, c->error = &err, c->payload = 0;
        if (no) set_err("sqlite", "remote_execution_failed", "the stand-in says no"), c->status = RK_STATUS_ERROR, c->error = &err, c->payload = 0;
        return 0;
    }
    int left = 0;
    for (struct req *q = unsent(); q && !left; q = q->next) if (!q->sent && q->at < 0) left = 1;
    int wish = intent && !slept && !going && (!getenv("ALARMLOST") || getenv("TAKEN")); // the engine has not read it yet
    if (phase == REST && !left && !open_replies && !regions && !wish && (!settle || (number("SELECT count(*) FROM _sim_jobs") == 0 && next_visit() < 0 && !letters) || clock_ns > limit)) {
    over:
        if (getenv("FOR") && awake_actor()) fprintf(lg, "held %ld\n", awake_actor()->bytes); // what its calls count for, those that wait too
        fprintf(lg, "moments %ld\ncommits %ld\njobs %lld\n", moment, commits, number("SELECT count(*) FROM _sim_jobs")), fprintf(lg, "watched %d\n", next_visit() >= 0);
#ifdef COUNT
        fprintf(lg, "branches %llu\n", branches);
#endif
        fflush(lg);
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SERVE_ENDED, c->payload = &ev_reg;
        return 0;
    }
    // Nothing to do now: time passes, up to the next thing that is due.
    known();
    long long to = clock_ns + (ms ? ms : 1) * 1000000, j = next_job();
    if (j >= 0 && j * 1000000 - 1800000000000000000ll < to) to = j * 1000000 - 1800000000000000000ll;
    for (struct req *q = unsent(); q; q = q->next) if (!q->sent && q->at < 0 && awake_at + q->ms * 1e6 < to) to = awake_at + q->ms * 1e6;
    long long w = next_visit();
    if (w >= 0 && w * 1000000 - 1800000000000000000ll < to) to = w * 1000000 - 1800000000000000000ll;
    for (struct mail *l = letters; l; l = l->next) if (l->at < to) to = l->at;
    if (told_at && !going && clock_ns <= grace_end && to > grace_end) to = grace_end + 1; // Rivet cuts off then, also while the server waits to ask again

    clock_ns = to > clock_ns ? to : clock_ns + 1000000;
    if (dead && clock_ns > awake_at + 3000000000ll) goto over; // the database is closed for good: the server gives up
    if (clock_ns > limit + 60000000000ll) {
        fprintf(lg, "stuck\n");
        say("driver", "gave_up", ",\"call\":\"-\",\"attempt\":0");
        goto over;
    }
    *n = 0;
    return 0;
}
