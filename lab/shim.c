// Between the server (runner/server.files) and Rivet: writes the history (docs/contract.md, section 6) and carries out faults.
//   LAB_LOG=file        one line of JSON per event          LAB_SERVER=name   this process in the history
//   LAB_RUN=id
//   LAB_HOLD=point:n:how   at the n-th time a numbered call reaches the point here, do this to the process:
//       point  before_commit | after_commit (Rivet confirmed, the server has not seen it) | before_reply (the end is stored) | before_end (the end is not stored) |
//              before_send | after_send (an event) | woke (the start of an actor is stored) | armed (Rivet confirmed a schedule or cron job) | before_remove | removed | saved_again (a commit after a removal; the server's repeating job)
//       how    stop (SIGSTOP, everything stands still) | kill (SIGKILL) |
//              stuck (only the server's own thread waits until the file LAB_GO exists; Rivet's threads go on)
//   LAB_WAKE=how:ms     what is left behind at each save so that the actor is woken later:
//       raw (rk_actor_ctx_set_alarm) | schedule (rk_schedule_at) | cron (rk_cron_every, once per start) |
//       cronfirst (the same, but already when the actor starts, before any call is saved) |
//       run (rk_actor_ctx_set_run_wake_at, needs lab/patches/rivet-run-wake.patch) | run-clobber (the same, then a schedule one
//       hour ahead) | run-clear (set, then cleared at once) |
//       clobber (raw, then a schedule one hour ahead, as an actor's own code could make)
//   LAB_OWN_WAKE=how    the server's own repeating job (FROZEN_WAKE_MS):
//       off (the server believes it has one: what Rivet does without it) |
//       keep (a remedy: instead of removing the job, make it come every 12 s) |
//       early (wrong on purpose: removed when any call ends) | late (wrong on purpose: made after the first save) |
//       waits (wrong on purpose: removed as soon as a call waits)
//   LAB_BEGINS=1        each begin of a step is a line `begins`: with `saved` and `waiting` it says how long a call has waited
//   LAB_SAFE=how        no step of a call begins, so nothing is saved, before somebody outside this server will start the actor again:
//       stored (the engine has the actor's alarm; needs lab/patches/rivet-alarm-stored.patch) |
//       stored-order | stored-order-wrong (the same, but first twenty alarms at once, an hour ahead and in 5 s in turn; the last
//       one is in 5 s, or wrong on purpose an hour ahead: does the engine keep the last?) |
//       watcher (the actor "watch" knows it; it visits every actor that it knows, see `watcher` below) |
//       watcher-late (wrong on purpose: the call does not wait for that)
//   LAB_ENGINE_TIME=1   twice a second, write down the engine's time as Rivet's library tells it (lab/patches/rivet-engine-time.patch)
//   FROZEN_WATCHER=1    requests between actors go through the server's own calls/post.c, or lab/post.c if it has none. Points for LAB_HOLD then: row_sent (a commit of a numbered
//       call is with Rivet, its result unknown), row (it is confirmed), watcher_ready (the watcher has stored that the engine has its alarm). Numbered calls are not in the journal: the
//       line "row" says what the server's own table holds
//   LAB_ALSO=at|named   an actor that broadcasts also asks for a scheduled job `lab_fire` in LAB_ALSO_MS: with rk_schedule_after, or with
//       rk_cron_every under a name that is the same each time. The server has no such request of its own yet
//   action lab_every, "EVERY:60000,20000;;": sets the repeating job "beat" (action `lab_fire`) to these periods, one right after the other without
//       waiting for the answers. Each answer is a line `every_stored`; the caller hears the last one
//   action lab_sql whose text begins with "SELECT 'r": when it is handed to Rivet and what the server hears are lines `read_asked` and `read_told`. The caller's own answer can be held up elsewhere
//   action lab_tx, "SQL:...;;commit" (or rollback, or nothing): opens a transaction, runs this statement in it, leaves it open for a second and ends it so, or not at all. One at a time in a server
//   LAB_READ_WOKE=1     as soon as Rivet has confirmed the lab's write at the start of an actor, read it outside a transaction: `read_told` with the tag "woke"
//   LAB_JOB_BAD=n:count the n-th request of an actor's start for the server's repeating job, and the ones after it up to `count`, ask for a
//       period of 1 s instead, which Rivet refuses
//   LAB_PLANNED=1       makes the two tables that tests/everypoint/planned.c expects, for a server that is built with it
//   LAB_FIRE=lose       a scheduled job that Rivet hands over is written down and then neither done nor answered
//   LAB_LOSE=n          every call's commit of its n-th step happens, and the server is told that the storage failed: the reply is lost. Calls without a number of their caller only
//   LAB_LATE=plan|end   the answer to an actor's read of planned rows that are due comes late (once for each actor; Rivet keeps no order between two requests):
//       plan   the first answer with rows waits until the server knows of the next commit that plans a call, and 0.3 s more
//       end    the first call that is started so may not begin its first commit until the next such read is answered, and that answer waits until this call has ended
//   more points for LAB_HOLD, each also without a number (with LAB_LOSE only after a reply was lost): asks_next, told_next (which planned row is the earliest? the
//       repeating job asks it) | asks_due, told_due (the rows that are due, to start them) | job (the repeating job comes)
//   LAB_ALL=1           LAB_HOLD also stops at calls without a number
//   LAB_ONLY=name       this server registers only the actors with this name, so it can serve no others
//   LAB_LEAVE=whole     hide RK_REGISTRY_SHUTDOWN_DONE from the server, so that it leaves only when serving has ended
//   LAB_CLOCK=ms        the server's time of day is wrong by this much (lab/clock.c)
//   LAB_PROBE=1         after an actor's first storage error, keep trying to read and write its database
#define LAB_SHIM
#include <arpa/inet.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "shim.h"
typedef struct rk_runtime RT;
typedef struct rk_error ER;
static rk_str S(const char *s) { return (rk_str){s, strlen(s)}; }
uint64_t lab_true_ns(clockid_t);    // lab/clock.c: the history has the right time, also when LAB_CLOCK gives the server a wrong one
static int64_t wall_ms(void) { return lab_true_ns(CLOCK_REALTIME) / 1000000; }

struct actor { int plain; uint64_t h; char id[80], key[120], life[80]; int probing, cron, job, jobs, gone, open, safe; _Atomic int known; struct begin *held; int64_t probe_at; int late; int64_t late_at; char late_call[80]; struct late *kept; struct actor *next; };
struct begin { uint64_t ctx, ms, k; rk_str name; struct begin *next; };    // a step that has to wait
struct call { uint64_t tx; int64_t due, ended; uint64_t k; struct actor *a; int64_t id; char number[80], value[400], args[400]; int op, step, joined, end, plans, rests, waits; struct call *next; };    // joined: the commit on its way holds the call's end too, as step `end` (docs/ending.md); rests: or the wait after it (docs/join-wait.md)
struct inv { uint64_t inv, reply; struct actor *a; char number[80], args[400]; struct inv *next; };
struct own { int what; int64_t id, at; uint64_t k, tx, reply, inv, cancel; struct actor *a; struct own *next; };
enum { O_NONE, O_LOAD, O_WAIT, O_BEGIN, O_WRITE, O_SAVE, O_COMMIT, O_BACK, O_ROW, O_PROOF, O_DUE, O_NEXT };
enum { W_ACCEPT, W_ROW, W_SQL, W_ARM, W_READ, W_POKE, W_QUIET, W_WOKE, W_END, W_SET, W_REMOVE, W_TABLES, W_STORED, W_ROUND, W_OPEN, W_PUT, W_GET, W_JOB, W_FIRE, W_EVERY, W_JOIN, W_TX, W_TX_SQL, W_TX_END, W_LATE };
void lab_outcome(uint64_t, char *, size_t);    // lab/peek.c
int lab_rests(uint64_t);
static struct actor *actors;
static struct call *calls;
static struct inv *invs;
__attribute__((weak)) _Atomic int lab_posting;    // lab/post.c
static struct own *owns;
static uint64_t open_tx;    // of the action lab_tx
static char *tx_sql, tx_end;    // c, r or 0
static int64_t tx_end_at;
static struct actor *tx_actor;
static int nstarts;

// ---- the history
static int fd = -1;
static const char *me, *run;
static void esc(char *o, size_t cap, const char *p, size_t n) {
    size_t j = 0;
    for (size_t i = 0; i < n && j + 7 < cap; i++) {
        unsigned char c = p[i];
        if (c == '"' || c == '\\') o[j++] = '\\', o[j++] = c;
        else if (c < 32 || c > 126) j += snprintf(o + j, cap - j, "\\u%04x", c);
        else o[j++] = c;
    }
    o[j] = 0;
}
static void say(const char *event, struct actor *a, struct call *c, const char *f, ...) {
    static int seq;
    if (fd < 0) {
        me = getenv("LAB_SERVER") ?: "server", run = getenv("LAB_RUN") ?: "";
        if ((fd = open(getenv("LAB_LOG") ?: "/dev/stderr", O_WRONLY | O_APPEND | O_CREAT, 0644)) < 0) abort();
    }
    char b[4096], x[2048] = "", num[200], key[300];
    if (f) {
        va_list v;
        va_start(v, f);
        vsnprintf(x, sizeof x, f, v);
        va_end(v);
    }
    esc(num, sizeof num, c ? c->number : "", c ? strlen(c->number) : 0);
    esc(key, sizeof key, a ? a->key : "", a ? strlen(a->key) : 0);
    int n = snprintf(b, sizeof b,
                     "{\"run\":\"%s\",\"writer\":\"server\",\"seq\":%d,\"mono_ns\":%llu,\"wall_ns\":%llu,\"server\":\"%s\","
                     "\"event\":\"%s\",\"actor\":\"%s\",\"key\":\"%s\",\"life\":\"%s\",\"row\":\"%lld\",\"call\":\"%s\",\"step\":%d%s%s}\n",
                     run, ++seq, lab_true_ns(CLOCK_MONOTONIC_RAW), lab_true_ns(CLOCK_REALTIME), me,
                     event, a ? a->id : "", key, a ? a->life : "", c ? c->id : 0, num, c ? c->step : 0, *x ? "," : "", x);
    if (write(fd, b, n) != n) abort();
}
// The error of a completion or of a refused submission, for the history.
static const char *why(int status, const ER *e) {
    static char b[1200];
    char m[900] = "";
    if (e) {
        rk_str s = rk_error_message(e);
        esc(m, sizeof m, s.ptr, s.len);
    }
    rk_str g = e ? rk_error_group(e) : S(""), c = e ? rk_error_code(e) : S("");
    snprintf(b, sizeof b, "\"status\":%d,\"group\":\"%.*s\",\"code\":\"%.*s\",\"message\":\"%s\"", status, (int)g.len, g.ptr,
             (int)c.len, c.ptr, m);
    return b;
}

void lab_posted(const char *action, const char *path, int code, const char *t) {
    char b[900], p[600];
    esc(b, sizeof b, t, strlen(t) > 120 ? 120 : strlen(t)), esc(p, sizeof p, path, strlen(path));
    say("posted", 0, 0, "\"action\":\"%s\",\"path\":\"%s\",\"http\":%d,\"said\":\"%s\"", action, p, code, b);
}
// ---- faults
static void reach(const char *point, struct actor *a, struct call *c) {
    static char at[40], how[20];
    static int left = -1;
    if (left < 0) {
        left = 0;
        char *h = getenv("LAB_HOLD");
        if (h && sscanf(h, "%39[^:]:%d:%19s", at, &left, how) != 3) abort();
    }
    if (a && strstr(a->key, "-load")) return;    // actors that are only there to fill a server
    if (!left || strcmp(at, point) || !strcmp(c->number, "visit") && !getenv("LAB_ALL") || --left) return;
    say("fault", a, c, "\"fault\":\"%s\",\"point\":\"%s\"", how, point);
    if (!strcmp(how, "kill")) kill(getpid(), SIGKILL);
    if (!strcmp(how, "stop")) kill(getpid(), SIGSTOP);
    if (!strcmp(how, "stuck"))
        while (access(getenv("LAB_GO"), F_OK)) usleep(2000);
    say("released", a, c, "\"point\":\"%s\"", point);
}

static int lost;    // LAB_LOSE has taken a reply
static void at_job(const char *point, struct actor *a) {
    struct call none = {0};
    if (a && (lost || !getenv("LAB_LOSE"))) reach(point, a, &none);
}

// ---- who is who
static struct actor *actor_of(uint64_t ctx) {
    for (struct inv *i = invs; i; i = i->next) if (i->inv == ctx) return i->a;
    for (struct actor *a = actors; a; a = a->next) if (a->h == ctx) return a;
    return 0;
}
static struct call *call_of(uint64_t k) {
    struct call *c = calls;
    while (c && c->k != k) c = c->next;
    if (!c) c = calloc(1, sizeof *c), c->k = k, c->next = calls, calls = c;
    return c;
}
static struct call *begun(uint64_t k, uint64_t ctx) {
    struct call *c = call_of(k);
    c->a = actor_of(ctx), c->id = 0, *c->number = 0;
    for (struct inv *i = invs; i; i = i->next) if (i->inv == ctx) { strcpy(c->number, i->number), strcpy(c->args, i->args); break; }
    return c;
}
static struct own *own(int what, struct actor *a) {
    struct own *o = calloc(1, sizeof *o);
    o->what = what, o->a = a, o->next = owns;
    return owns = o;
}
static void hex(char *o, size_t cap, const void *p, size_t n) {
    *o = 0;
    for (size_t i = 0; i < n && 2 * i + 3 < cap; i++) sprintf(o + 2 * i, "%02x", ((const uint8_t *)p)[i]);
}
static rk_sql_value T(const char *s) { return (rk_sql_value){.kind = RK_SQL_TEXT, .bytes = {(const void *)s, strlen(s)}}; }
static rk_sql_value I(int64_t i) { return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = i}; }
static int64_t wall_ns(void) { return lab_true_ns(CLOCK_REALTIME); }
static int starts(rk_str s, const char *p) { return s.len >= strlen(p) && !memcmp(s.ptr, p, strlen(p)); }

// ---- nothing is saved before somebody outside will start the actor again
extern enum rk_status rk_actor_ctx_wait_alarm_stored(RT *, uint64_t, uint64_t, ER **) __attribute__((weak_import));
static int safe_by(const char *how) { char *w = getenv("LAB_SAFE"); return w && !strncmp(w, how, strlen(how)); }
static _Atomic int asking;    // requests of the lab's own threads that a step waits for
// One action of an actor of this pool, over the engine's gateway, as any caller does it. Returns 1 and the answer's text, or 0.
static int act(const char *key, const char *action, const char *arg, char *out, size_t cap) {
    char q[1500], body[900];
    const char *port = strrchr(getenv("RIVET_ENDPOINT"), ':') + 1;
    int s = socket(AF_INET, SOCK_STREAM, 0), n = snprintf(body, sizeof body, "{\"args\":[\"%s\"]}", arg);
    struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons(atoi(port)), .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    struct timeval limit = {.tv_sec = 5};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, sizeof limit);
    n = snprintf(q, sizeof q, "POST /gateway/waiter/action/%s?rvt-namespace=default&rvt-method=getOrCreate&rvt-key=%s&rvt-pool=%s HTTP/1.1\r\nHost: x\r\n"
                 "Connection: close\r\nx-rivet-token: %s\r\nAuthorization: Bearer %s\r\nContent-Type: application/json\r\n"
                 "Content-Length: %d\r\n\r\n%s", action, key, getenv("RIVET_POOL"), getenv("RIVET_TOKEN"), getenv("RIVET_TOKEN"), n, body);
    size_t have = 0;
    ssize_t r = -1;
    if (!connect(s, (void *)&to, sizeof to) && write(s, q, n) == n)
        while (have + 1 < cap && (r = read(s, out + have, cap - 1 - have)) > 0) have += r;
    out[have] = 0;
    close(s);
    return r == 0 && !strncmp(out, "HTTP/1.1 200", 12) && strstr(out, "output") && !strstr(out, "error");
}
static void name_of(struct actor *a, char *o) { sscanf(a->key, "[\"%79[^\"]", o); }
struct errand { struct actor *a; char key[80]; long long seq; };
static _Atomic int visiting;
// Tells the watcher about this actor. Only when it has stored that may the actor save a call.
static void *tell(void *p) {
    struct errand *e = p;
    char sql[300], watch[100], out[4000];
    snprintf(watch, sizeof watch, "%s-watch", getenv("LAB_RUN"));
    snprintf(sql, sizeof sql, "SQL:INSERT INTO _watch (key, seq) VALUES ('%s', %lld) ON CONFLICT (key) DO UPDATE SET seq = excluded.seq;;", e->key, e->seq);
    if (safe_by("watcher-late")) usleep(3000000);    // the planted mistake is a save before this; without a pause the two race
    while (!act(watch, "lab_sql", sql, out, sizeof out)) usleep(100000);
    e->a->known = 1;
    free(e);
    return 0;
}
// The watcher asks one actor whether it still has open calls. The question starts the actor, and that is all its calls need.
// "free" comes from the actor's server at a moment when nothing is open, and the next call registers again under a later number.
static void *visit(void *p) {
    struct errand *e = p;
    char sql[300], watch[100], out[4000];
    snprintf(watch, sizeof watch, "%s-watch", getenv("LAB_RUN"));
    snprintf(sql, sizeof sql, "SQL:DELETE FROM _watch WHERE key = '%s' AND seq = %lld;;", e->key, e->seq);
    if (act(e->key, "lab_open", "", out, sizeof out) && strstr(out, "free")) act(watch, "lab_sql", sql, out, sizeof out);
    visiting--;
    free(e);
    return 0;
}
static void errand(void *(*f)(void *), struct actor *a, const char *key, long long seq) {
    struct errand *e = calloc(1, sizeof *e);
    pthread_t t;
    e->a = a, e->seq = seq, snprintf(e->key, sizeof e->key, "%s", key);
    if (pthread_create(&t, 0, f, e)) abort();
    pthread_detach(t);
}
static struct own *own(int what, struct actor *a);
static void begin_held(RT *rt, struct actor *a);
static void make_safe(RT *rt, struct actor *a) {
    char key[80];
    if (a->safe) return;
    a->safe = 1;    // asked
    say("safe_ask", a, 0, 0);
    if (safe_by("stored")) {
        if (!rk_actor_ctx_wait_alarm_stored) say("lab_failed", a, 0, "\"message\":\"this kit has no rk_actor_ctx_wait_alarm_stored\""), abort();
        if (safe_by("stored-order")) for (int i = 1; i < (safe_by("stored-order-wrong") ? 20 : 21); i++) rk_actor_ctx_set_alarm(rt, a->h, wall_ms() + (i & 1 ? 3600000 : 5000), 0);
        rk_actor_ctx_wait_alarm_stored(rt, a->h, (uint64_t)own(W_STORED, a), 0);
    } else a->known = 0, asking++, name_of(a, key), errand(tell, a, key, lab_true_ns(CLOCK_REALTIME));
}
static void is_safe(RT *rt, struct actor *a) {
    say("safe", a, 0, 0);
    a->safe = 2;
    begin_held(rt, a);
}
static void begin_held(RT *rt, struct actor *a) {
    struct begin *b = a->held;
    for (a->held = 0; b;) {
        struct begin *n = b->next;
        rk_sql_begin_transaction(rt, b->ctx, b->ms, b->name, b->k, 0);
        free(b), b = n;
    }
}

// ---- an answer that comes late (LAB_LATE). It is copied, and put in the place of the answer to a question of the lab's own when its time has come
struct late { rk_completion c; rk_op_result r; rk_sql_result q; };
static int late_by(const char *how) { char *w = getenv("LAB_LATE"); return w && !strcmp(w, how); }
static int late_open;
static void keep_answer(struct actor *a, const rk_completion *c) {
    struct late *l = calloc(1, sizeof *l);
    l->c = *c, l->r = *(const rk_op_result *)c->payload, l->q = *l->r.sql;
    size_t n = l->q.row_count * l->q.column_count;
    rk_sql_value *v = calloc(n + 1, sizeof *v);
    for (size_t i = 0; i < n; i++) {
        v[i] = l->q.cells[i];
        if (v[i].kind != RK_SQL_TEXT && v[i].kind != RK_SQL_BLOB) continue;
        uint8_t *p = malloc(v[i].bytes.len + 1);
        memcpy(p, v[i].bytes.ptr, v[i].bytes.len), v[i].bytes.ptr = p;
    }
    l->q.cells = v, l->r.sql = &l->q, l->c.payload = &l->r, a->kept = l, late_open++;
    say("due_held", a, 0, "\"rows\":%zu", l->q.row_count);
}
static void late_answers(RT *rt) {
    for (struct actor *a = actors; a; a = a->next)
        if (a->kept && a->late_at && wall_ms() >= a->late_at) a->late_at = 0, rk_sql_execute(rt, a->h, S("SELECT 1"), 0, 0, (uint64_t)own(W_LATE, a), 0);
}

// ---- large values: PUT:bytes,parts;; replaces everything by `parts` values of `bytes` each, in one transaction. GET reads them all back.
static void fill(uint8_t *p, size_t n, uint64_t x) { for (size_t i = 0; i < n; i++) p[i] = (x = x * 6364136223846793005ull + 1442695040888963407ull) >> 56; } // nothing to compress
static int put(RT *rt, struct actor *a, struct own *o, const char *arg) {
    size_t n = 0, parts = 0;
    if (sscanf(arg, "PUT:%zu,%zu", &n, &parts) != 2 || parts > 200) return 1;
    rk_sql_statement *s = calloc(parts + 2, sizeof *s);
    rk_sql_value *v = calloc(2 * parts, sizeof *v);
    uint8_t *b = malloc(n * parts);
    s[0].sql = S("CREATE TABLE IF NOT EXISTS _big (id INTEGER PRIMARY KEY, data BLOB)"), s[1].sql = S("DELETE FROM _big");
    for (size_t i = 0; i < parts; i++) {
        fill(b + i * n, n, i + 1);
        v[2 * i] = I(i + 1), v[2 * i + 1] = (rk_sql_value){.kind = RK_SQL_BLOB, .bytes = {b + i * n, n}};
        s[i + 2] = (rk_sql_statement){S("INSERT INTO _big (id, data) VALUES (?, ?)"), v + 2 * i, 2};
    }
    ER *e = 0;
    o->what = W_PUT, o->at = lab_true_ns(CLOCK_MONOTONIC_RAW);
    int r = rk_sql_execute_batch(rt, a->h, s, parts + 2, (uint64_t)o, &e);
    if (r) say("big_refused", a, 0, "%s", why(r, e));
    free(s), free(v), free(b);
    return r;
}
static void big(RT *rt, struct own *o, const rk_completion *c);
// ---- the engine's time
extern enum rk_status rk_registry_engine_time(RT *, uint64_t, int64_t *, uint64_t *, ER **) __attribute__((weak_import));
static uint64_t registry;
enum rk_status lab_register(RT *rt, uint64_t r, rk_str name, uint64_t f, ER **e) {
    const char *only = getenv("LAB_ONLY");
    return only && (strlen(only) != name.len || memcmp(only, name.ptr, name.len)) ? RK_STATUS_OK : rk_registry_register(rt, r, name, f, e);
}
enum rk_status lab_serve(RT *rt, uint64_t r, const struct rk_serve_config *c, uint64_t k, ER **e) { return registry = r, rk_registry_serve(rt, r, c, k, e); }
static void engine_time(RT *rt) {
    static int64_t next;
    int64_t t = lab_true_ns(CLOCK_MONOTONIC_RAW), ms = 0;
    if (tx_end_at && t > tx_end_at) {
        uint64_t o = (uint64_t)own(W_TX_END, tx_actor);
        tx_end_at = 0;
        if (tx_end == 'c' ? rk_sql_tx_commit(rt, open_tx, o, 0) : rk_sql_tx_rollback(rt, open_tx, o, 0)) say("lab_failed", 0, 0, 0), abort();
    }
    uint64_t age = 0;
    if (!registry || t < next || !getenv("LAB_ENGINE_TIME")) return;
    next = t + 500000000;
    if (!rk_registry_engine_time) say("lab_failed", 0, 0, "\"message\":\"this kit has no rk_registry_engine_time\""), abort();
    int s = rk_registry_engine_time(rt, registry, &ms, &age, 0);
    struct timespec own;
    clock_gettime(CLOCK_REALTIME, &own);    // the server's, which LAB_CLOCK makes wrong
    if (!s && ms) say("engine_clock", 0, 0, "\"off_ms\":%.2f,\"age_ms\":%.1f,\"own_off_ms\":%.1f", ms + age / 1e6 - lab_true_ns(CLOCK_REALTIME) / 1e6,
                      age / 1e6, own.tv_sec * 1e3 + own.tv_nsec / 1e6 - lab_true_ns(CLOCK_REALTIME) / 1e6);
}

// ---- waking
// Only in a kit with our patch. Without it the address is 0 and the run does not count.
extern enum rk_status rk_actor_ctx_set_run_wake_at(RT *, uint64_t, bool, int64_t, uint64_t, ER **) __attribute__((weak_import));
static void arm(RT *rt, struct actor *a, int starting) {
    static char how[20];
    static long long ms = -1;
    if (ms < 0) {
        ms = 0;
        char *w = getenv("LAB_WAKE");
        if (w && sscanf(w, "%19[^:]:%lld", how, &ms) != 2) abort();
    }
    if (!ms || !a || starting != !strcmp(how, "cronfirst")) return;
    if (safe_by("watcher") && !strstr(a->key, "-watch\"")) return;    // only the watcher has a job then
    ER *e = 0;
    rk_bytes none = {(void *)"\x80", 1};    // an empty CBOR array
    int s = 0, clobber = !strcmp(how, "clobber");
    if (!strcmp(how, "raw") || clobber) s = rk_actor_ctx_set_alarm(rt, a->h, wall_ms() + ms, &e);
    if (!s && (!strcmp(how, "schedule") || clobber))
        s = rk_schedule_at(rt, a->h, wall_ms() + (clobber ? 3600000 : ms), S("lab_tick"), none, (uint64_t)own(W_ARM, a), &e);
    if (!strncmp(how, "run", 3)) {
        if (!rk_actor_ctx_set_run_wake_at) say("lab_failed", a, 0, "\"message\":\"this kit has no rk_actor_ctx_set_run_wake_at\""), abort();
        s = rk_actor_ctx_set_run_wake_at(rt, a->h, true, wall_ms() + ms, (uint64_t)own(strcmp(how, "run") ? W_QUIET : W_ARM, a), &e);
        if (!strcmp(how, "run-clear")) s = rk_actor_ctx_set_run_wake_at(rt, a->h, false, 0, (uint64_t)own(W_ARM, a), &e);
        if (!strcmp(how, "run-clobber")) s = rk_schedule_at(rt, a->h, wall_ms() + 3600000, S("lab_tick"), none, (uint64_t)own(W_ARM, a), &e);
    }
    if (!strncmp(how, "cron", 4) && !a->cron)
        a->cron = 1, s = rk_cron_every(rt, a->h, S("lab"), ms, S("lab_tick"), none, false, 0, (uint64_t)own(W_ARM, a), &e);
    say("armed", a, 0, "\"how\":\"%s\",\"ms\":%lld,%s", how, ms, why(s, e));
}
// ---- requests that leave the actor: events for its clients, and scheduled jobs
static void job(RT *rt, struct actor *a, const char *how, int64_t ms, struct own *o) {
    ER *e = 0;
    o->what = W_JOB;
    int s = strcmp(how, "named") ? rk_schedule_after(rt, a->h, ms, S("lab_fire"), (rk_bytes){(const void *)"\x80", 1}, (uint64_t)o, &e)
                                 : rk_cron_every(rt, a->h, S("call-1-request-1"), ms, S("lab_fire"), (rk_bytes){(const void *)"\x80", 1}, true, 0, (uint64_t)o, &e);
    say("job_asked", a, 0, "\"how\":\"%s\",%s", how, why(s, e));
}
enum rk_status lab_broadcast(RT *rt, uint64_t ctx, rk_str name, rk_bytes args, ER **e) {
    struct actor *a = actor_of(ctx);
    struct call none = {0};
    char all[1200], number[80] = "";
    const char *p = args.len > 68 ? (const char *)args.ptr + args.len - 68 : 0;    // FROZEN_EFFECTS: the number is the end of the last argument
    if (p && !memcmp(p, "ask:", 4)) snprintf(number, sizeof number, "%.68s", p);
    hex(all, sizeof all, args.ptr, args.len);
    reach("before_send", a, &none);
    int s = rk_actor_ctx_broadcast(rt, ctx, name, args, e);
    say("broadcast", a, 0, "\"name\":\"%.*s\",\"ask\":\"%s\",\"args\":\"%s\",%s", (int)name.len, name.ptr, number, all, why(s, e ? *e : 0));
    reach("after_send", a, &none);
    if (getenv("LAB_ALSO")) job(rt, a, getenv("LAB_ALSO"), atoll(getenv("LAB_ALSO_MS")), own(W_JOB, a));
    return s;
}
// ---- the server's own repeating job
static int mistake(const char *how) { char *w = getenv("LAB_OWN_WAKE"); return w && !strcmp(w, how); }
static int job_set(RT *rt, struct actor *a, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool has, int64_t history, uint64_t k, ER **e) {
    struct own *o = own(W_SET, a);
    o->k = k;
    int bad = 0, count = 0;
    a->jobs++;
    if (getenv("LAB_JOB_BAD") && sscanf(getenv("LAB_JOB_BAD"), "%d:%d", &bad, &count) == 2 && a->jobs >= bad && a->jobs < bad + count) ms = 1000;
    o->id = ms;
    int s = rk_cron_every(rt, a->h, name, ms, action, args, has, history, (uint64_t)o, e);
    say("job_set", a, 0, "\"ms\":%lld,%s", (long long)ms, why(s, e ? *e : 0));
    return s;
}
enum rk_status lab_cron_every(RT *rt, uint64_t ctx, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool has, int64_t history, uint64_t k, ER **e) {
    call_of(k)->op = O_NONE;
    // Something that is answered, so that the server goes on.
    if (mistake("off") || mistake("late")) return rk_sql_execute(rt, ctx, S("SELECT 1"), 0, 0, k, e);
    return job_set(rt, actor_of(ctx), name, ms, action, args, has, history, k, e);
}
enum rk_status lab_cron_delete(RT *rt, uint64_t ctx, rk_str name, uint64_t k, ER **e) {
    struct actor *a = actor_of(ctx);
    struct call none = {0};
    if (k) call_of(k)->op = O_NONE;
    if (safe_by("stored")) a->safe = 0;    // the next job is a new alarm
    reach("before_remove", a, &none);
    struct own *o = own(W_REMOVE, a);
    o->k = k;
    // "keep": the alarm is moved, not cleared, so that the engine never holds none while a new one is on its way
    int s = mistake("keep") ? rk_cron_every(rt, ctx, name, 12000, name, (rk_bytes){0}, true, 0, (uint64_t)o, e) : rk_cron_delete(rt, ctx, name, (uint64_t)o, e);
    say("job_remove", a, 0, "%s", why(s, 0));
    return s;
}
static void probe(RT *rt, struct actor *a) {
    ER *e = 0;
    a->probe_at = wall_ms() + 1000, a->probing--;
    int s = rk_sql_execute(rt, a->h, S("SELECT COUNT(*) FROM _journal"), 0, 0, (uint64_t)own(W_READ, a), &e);
    if (s) say("probe_read", a, 0, "\"submitted\":false,%s", why(s, e));
    e = 0;
    rk_sql_value v[] = {T(a->life), I(wall_ns())};
    s = rk_sql_execute(rt, a->h, S("INSERT INTO _journal (event, call, number, step, life, server, wall) SELECT 'saved', -1, 'probe', 1, "
                       "(SELECT life FROM _journal WHERE event = 'woke' AND server = ?1), ?1, ?2"), v, 2, (uint64_t)own(W_POKE, a), &e);
    if (s) say("probe_write", a, 0, "\"submitted\":false,%s", why(s, e));
}
static void trouble(struct actor *a) {
    if (a && getenv("LAB_PROBE") && !a->probe_at) a->probing = 12, a->probe_at = 1;
}

// ---- the calls of the server
// The journal's table comes just before the server's own. A row for a wait or an end changes _frozen by itself, so both happen or neither.
// One after the other: Rivet may run statements that were submitted together in any order.
static void tables(RT *rt, struct own *o) {
    static const char *q[] = {
        "CREATE TABLE IF NOT EXISTS _frozen (id INTEGER PRIMARY KEY, due INTEGER NOT NULL, computer BLOB NOT NULL)",
        "CREATE TABLE IF NOT EXISTS _journal (pos INTEGER PRIMARY KEY AUTOINCREMENT, event TEXT, call INTEGER, number TEXT, step INTEGER, "
        "life INTEGER, server TEXT, value TEXT, due INTEGER, computer BLOB, wall INTEGER)",
        "CREATE TRIGGER IF NOT EXISTS _journal_wait AFTER INSERT ON _journal WHEN NEW.event = 'waiting' BEGIN "
        "INSERT INTO _frozen (id, due, computer) VALUES (NEW.call, NEW.due, NEW.computer) ON CONFLICT (id) DO UPDATE SET due = excluded.due, "
        "computer = excluded.computer; UPDATE _journal SET computer = NULL WHERE pos = NEW.pos; END",
        "CREATE TRIGGER IF NOT EXISTS _journal_end AFTER INSERT ON _journal WHEN NEW.event = 'ended' BEGIN DELETE FROM _frozen WHERE id = NEW.call; END",
        "CREATE TABLE IF NOT EXISTS _planned (number TEXT PRIMARY KEY, due, action, args, sure, begun)", "CREATE TABLE IF NOT EXISTS _engine (alarm PRIMARY KEY)"};
    int many = getenv("LAB_PLANNED") ? 6 : 4;
    struct own *n = own(W_TABLES, o->a);
    n->id = o->id + 1, n->tx = o->tx, n->reply = o->reply;
    // The last statement is the server's own, a second time, so that the server goes on only now.
    if (o->id < many) rk_sql_execute(rt, n->tx, S(q[o->id]), 0, 0, (uint64_t)n, 0);
    else rk_sql_execute(rt, n->tx, S(q[0]), 0, 0, n->reply, 0);
}
#define LIFE "(SELECT life FROM _journal WHERE event = 'woke' AND server = ?2)"
// The end of a call: the journal's line, whose trigger deletes the row. The same life may try the same end again, and that adds nothing.
// An end in another life, or another end, is a second line: A2 has to see it.
static void the_end(uint64_t ctx, rk_sql_value id, uint64_t k, rk_sql_statement *s) {
    static char was[400];
    static rk_sql_value w[4];
    struct call z = {.id = id.integer};
    reach("before_end", actor_of(ctx), &z);
    struct own *o = own(W_END, actor_of(ctx));
    o->id = id.integer, o->k = k;
    lab_outcome(k, was, sizeof was);
    say("ending", o->a, &z, 0);
    w[0] = id, w[1] = T(o->a->life), w[2] = T(was), w[3] = I(wall_ns());
    *s = (rk_sql_statement){S("INSERT INTO _journal (event, call, number, step, life, server, value, wall) SELECT 'ended', call, number, "
        "(SELECT MAX(step) + 1 FROM _journal WHERE call = ?1), " LIFE ", ?2, ?3, ?4 FROM _journal WHERE call = ?1 AND NOT EXISTS "
        "(SELECT 1 FROM _journal WHERE call = ?1 AND event = 'ended' AND server = ?2 AND value = ?3) LIMIT 1 RETURNING step"), w, 4};
}
// A call that failed after a save: the server keeps the reason and deletes the row, in one transaction.
// A row of the server's table of numbered calls that is on its way. These operations have an odd user_data; the call `k` is not known here.
static int row_of(uint64_t k, uint64_t ctx, uint64_t tx, rk_str q, const rk_sql_value *v) {
    if (!(k & 1)) return 0;
    struct call *c = call_of(k);
    int fresh = starts(q, "INSERT INTO _calls");
    c->op = O_NONE, c->tx = 0;
    if ((k & 3) == 3 && starts(q, "UPDATE _watch_self SET ready")) c->op = O_PROOF, c->a = actor_of(ctx), c->id = 0, *c->number = 0;
    if ((k & 3) == 3 || !fresh && !starts(q, "UPDATE _calls SET state = ?")) return 1;
    int more = !fresh && starts(q, "UPDATE _calls SET state = ?, build = ?");    // since c6b17f5's table a planned call gets its build with its first commit
    if (more && memmem(q.ptr, q.len, "owner = ?, seal = ?", 19)) more = 2;    // since then the owner is written too
    const rk_sql_value *z = v + (fresh ? 0 : 12 + more);
    if (!tx) c->a = actor_of(ctx);
    snprintf(c->number, sizeof c->number, "%.*s", (int)z->bytes.len, z->bytes.ptr);
    c->op = tx ? O_NONE : O_ROW, c->tx = tx, c->id = 0, c->step = v[fresh ? 4 : 1 + !!more].integer, c->due = v[fresh ? 5 : 2 + !!more].integer, c->ended = v[fresh ? 3 : 0].integer;
    return 1;
}
// The commit with a call's row is with Rivet, and nobody knows yet what becomes of it.
static enum rk_status sent(enum rk_status s, struct call *c) {
    struct call none = {0};
    if (!s && c->op == O_ROW) reach("row_sent", c->a, &none);
    return s;
}
enum rk_status lab_batch(RT *rt, uint64_t ctx, const rk_sql_statement *s, size_t n, uint64_t k, ER **e) {
    if (k & 1) {    // of numbered calls and of the watcher: a call's row can be one of the statements
        struct call *c = call_of(k);
        c->op = O_NONE;
        for (size_t i = 0; i < n && c->op == O_NONE; i++) row_of(k, ctx, 0, s[i].sql, s[i].params);
        return sent(rk_sql_execute_batch(rt, ctx, s, n, k, e), c);
    }

    rk_sql_statement t[2] = {s[0]};
    if (n != 2 || !starts(s[1].sql, "DELETE FROM _frozen WHERE id =")) abort();
    call_of(k)->op = O_NONE;
    the_end(ctx, s[1].params[0], k, t + 1);
    return rk_sql_execute_batch(rt, ctx, t, 2, (uint64_t)owns, e);
}
enum rk_status lab_sql_execute(RT *rt, uint64_t ctx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    if (k && starts(q, "SELECT number, ") && memmem(q.ptr, q.len, "FROM _calls WHERE state = 4 AND", 31)) {
        struct call *c = call_of(k);
        int due = !!memmem(q.ptr, q.len, "due <= max(", 11);
        c->a = actor_of(ctx), c->id = 0, *c->number = 0, c->op = due ? O_DUE : O_NEXT;
        int s = rk_sql_execute(rt, ctx, q, v, n, k, e);
        if (!s) say(due ? "asks_due" : "asks_next", c->a, 0, 0), at_job(due ? "asks_due" : "asks_next", c->a);
        return s;
    }
    if (k && starts(q, "CREATE TABLE IF NOT EXISTS _frozen (")) {
        struct own o = {.a = actor_of(ctx), .tx = ctx, .reply = k};
        tables(rt, &o);
        return RK_STATUS_OK;
    }
    if (row_of(k, ctx, 0, q, v)) return sent(rk_sql_execute(rt, ctx, q, v, n, k, e), call_of(k));
    if (k) {
        struct call *c = call_of(k);
        c->op = O_NONE;
        if (starts(q, "SELECT id, due, computer FROM _frozen WHERE id >")) begun(k, ctx)->op = O_LOAD;
        if (starts(q, "SELECT id, due, computer FROM _frozen WHERE id =")) c->op = O_BACK, c->id = v[0].integer;
        if (starts(q, "INSERT INTO _frozen")) {
            c->op = O_WAIT, c->id = v[0].integer, c->a = actor_of(ctx);
            reach("before_wait", c->a, c);
            rk_sql_value w[] = {v[0], T(c->a->life), v[1], v[2], I(wall_ns())};
            return rk_sql_execute(rt, ctx, S("INSERT INTO _journal (event, call, number, step, life, server, due, computer, wall) SELECT 'waiting', ?1, "
                "(SELECT number FROM _journal WHERE call = ?1 LIMIT 1), (SELECT MAX(step) + 1 FROM _journal WHERE call = ?1), " LIFE ", ?2, ?3, ?4, ?5 "
                "WHERE NOT EXISTS (SELECT 1 FROM _journal WHERE call = ?1 AND event = 'waiting' AND due = ?3) RETURNING step"), w, 5, k, e);
        }
        if (starts(q, "DELETE FROM _frozen WHERE id =")) {
            rk_sql_statement end;
            return the_end(ctx, v[0], k, &end), rk_sql_execute(rt, ctx, end.sql, end.params, end.param_count, (uint64_t)owns, e);
        }
    }
    return rk_sql_execute(rt, ctx, q, v, n, k, e);
}
enum rk_status lab_begin(RT *rt, uint64_t ctx, uint64_t ms, rk_str name, uint64_t k, ER **e) {
    if (k & 1 && late_by("end") && actor_of(ctx) && actor_of(ctx)->late == 1) {    // the planned call that has just started
        struct actor *a = actor_of(ctx);
        struct begin *b = calloc(1, sizeof *b);
        call_of(k)->op = O_NONE, a->late = 2;
        *b = (struct begin){ctx, ms, k, name, a->held}, a->held = b;
        return say("begin_held", a, 0, 0), RK_STATUS_OK;
    }
    if (k & 1) return call_of(k)->op = O_NONE, rk_sql_begin_transaction(rt, ctx, ms, name, k, e);
    struct call *c = begun(k, ctx);
    c->op = O_BEGIN, *c->value = 0, c->joined = 0, c->plans = 0, c->rests = 0;
    if (getenv("LAB_BEGINS")) say("begins", c->a, c, 0);
    if (c->waits) c->waits = 0, reach("wait_over", c->a, c);
    if (getenv("LAB_SAFE") && c->a->safe != 2 && !strstr(c->a->key, "-watch\"")) {
        make_safe(rt, c->a);
        if (!safe_by("watcher-late")) {
            struct begin *b = calloc(1, sizeof *b);
            *b = (struct begin){ctx, ms, k, name, c->a->held}, c->a->held = b;
            return RK_STATUS_OK;
        }
    }
    return rk_sql_begin_transaction(rt, ctx, ms, name, k, e);
}
enum rk_status lab_tx_execute(RT *rt, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    if (row_of(k, 0, tx, q, v)) return rk_sql_tx_execute(rt, tx, q, v, n, k, e);
    struct call *c = call_of(k);
    c->op = O_WRITE;
    if (starts(q, "INSERT INTO _calls")) c->plans = 1;
    if (starts(q, "INSERT INTO _frozen")) c->op = O_SAVE, c->id = v[0].integer;
    else if (starts(q, "DELETE FROM _frozen WHERE id =")) c->op = O_SAVE, c->id = v[0].integer, c->joined = 1;    // its last write is also its end; the journal gets a line for each
    else {    // what this step writes, for the journal: its values, with | between them
        size_t j = 0;
        for (size_t i = 0; i < n && j + 90 < sizeof c->value; i++)
            j += v[i].kind == RK_SQL_BLOB ? snprintf(c->value + j, 80, "%sblob", i ? "|" : "")    // it is no text, and Rivet refuses text that is not UTF-8
               : v[i].kind == RK_SQL_INTEGER ? snprintf(c->value + j, 80, "%s%lld", i ? "|" : "", v[i].integer)
                                             : snprintf(c->value + j, 80, "%s%.*s", i ? "|" : "", (int)(v[i].bytes.len > 70 ? 70 : v[i].bytes.len), v[i].bytes.ptr);
    }
    return rk_sql_tx_execute(rt, tx, q, v, n, k, e);
}
// The journal's rows go into the same transaction, then the real commit.
enum rk_status lab_commit(RT *rt, uint64_t tx, uint64_t k, ER **e) {
    if (k & 1) {
        struct call *c = calls, *o = call_of(k);
        while (c && c->tx != tx) c = c->next;
        if (c && c != o) strcpy(o->number, c->number), o->step = c->step, o->due = c->due, o->ended = c->ended;
        if (c) c->tx = 0;
        o->a = 0, o->id = 0, o->op = c ? O_ROW : O_NONE;
        return sent(rk_sql_tx_commit(rt, tx, k, e), o);
    }
    struct call *c = call_of(k);
    struct own *o = own(W_ACCEPT, c->a);
    o->k = k, o->tx = tx;
    rk_sql_value v[] = {I(c->id), T(c->a->life), T(c->number), T(c->args), I(wall_ns())};
    return rk_sql_tx_execute(rt, tx, S("INSERT INTO _journal (event, call, number, step, life, server, value, wall) SELECT 'accepted', ?1, ?3, 0, " LIFE
                             ", ?2, ?4, ?5 WHERE NOT EXISTS (SELECT 1 FROM _journal WHERE call = ?1) RETURNING step"), v, 5, (uint64_t)o, e);
}
static struct call told(uint64_t reply, struct actor **a) {    // once for each reply
    struct call c = {0};
    for (struct inv *i = invs; i; i = i->next) if (i->reply == reply && reply) { strcpy(c.number, i->number); *a = i->a; i->a->open--; i->reply = 0; break; }
    return c;
}
enum rk_status lab_reply_bytes(RT *rt, uint64_t r, rk_bytes b, ER **e) {
    struct actor *a = 0;
    struct call c = told(r, &a);
    char last_reply[400];
    hex(last_reply, sizeof last_reply, b.ptr, b.len);
    if (a) reach("before_reply", a, &c);
    ER *x = 0;
    int s = rk_reply_bytes(rt, r, b, &x);
    if (a) say("replied", a, &c, "\"ok\":true,\"value\":\"%s\",%s", last_reply, why(s, x));
    if (e) *e = x;
    return s;
}
enum rk_status lab_reply_error(RT *rt, uint64_t r, rk_str g, rk_str c, rk_str m, rk_str j, ER **e) {
    struct actor *a = 0;
    struct call k = told(r, &a);
    if (a) say("replied", a, &k, "\"ok\":false,\"told\":\"%.*s.%.*s\"", (int)g.len, g.ptr, (int)c.len, c.ptr);
    return rk_reply_error(rt, r, g, c, m, j, e);
}

// ---- what comes back
// Answers one of the lab's own actions with a CBOR text string.
static void answer(RT *rt, struct own *o, const char *p, size_t n) {
    char *b = malloc(n + 9);
    b[0] = 0x7b;
    for (int i = 0; i < 8; i++) b[1 + i] = (uint64_t)n >> (56 - 8 * i);
    memcpy(b + 9, p, n);
    rk_reply_bytes(rt, o->reply, (rk_bytes){(void *)b, n + 9}, 0);
    rk_actor_ctx_release(rt, o->inv, 0);
    if (o->cancel) rk_cancel_token_release(rt, o->cancel, 0);
    free(b);
}
static void rows(RT *rt, struct own *o, const rk_completion *c) {
    char *b = 0;
    size_t n = 0;
    FILE *f = open_memstream(&b, &n);
    if (c->status) fprintf(f, "{\"error\":{%s}}", why(c->status, c->error));
    else {
        const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
        fprintf(f, "[");
        for (size_t i = 0; i < q->row_count; i++) {
            fprintf(f, "%s[", i ? "," : "");
            for (size_t j = 0; j < q->column_count; j++) {
                const rk_sql_value *v = q->cells + i * q->column_count + j;
                if (j) fprintf(f, ",");
                if (v->kind == RK_SQL_INTEGER) fprintf(f, "%lld", v->integer);
                else if (v->kind == RK_SQL_FLOAT) fprintf(f, "%.17g", v->real);
                else if (v->kind == RK_SQL_TEXT) {
                    char t[1000];
                    esc(t, sizeof t, (const char *)v->bytes.ptr, v->bytes.len);
                    fprintf(f, "\"%s\"", t);
                } else fprintf(f, v->kind == RK_SQL_BLOB ? "\"blob\"" : "null");
            }
            fprintf(f, "]");
        }
        fprintf(f, "]");
    }
    fclose(f);
    if (o->id) {
        char t[1500];
        esc(t, sizeof t, b, n);
        say("read_told", o->a, 0, "\"told\":\"%s\"", t);
    }
    if (o->reply) answer(rt, o, b, n);
    free(b);
}
static void big(RT *rt, struct own *o, const rk_completion *c) {
    char t[1600];
    double ms = (lab_true_ns(CLOCK_MONOTONIC_RAW) - o->at) / 1e6;
    const rk_sql_result *q = !c->status && c->payload && o->what == W_GET ? ((const rk_op_result *)c->payload)->sql : 0;
    size_t bytes = 0, wrong = 0;
    for (size_t i = 0; q && i < q->row_count; i++) {
        rk_bytes b = q->cells[2 * i + 1].bytes;
        uint8_t *w = malloc(b.len + 1);
        fill(w, b.len, q->cells[2 * i].integer), wrong += !!memcmp(w, b.ptr, b.len), bytes += b.len, free(w);
    }
    int n = snprintf(t, sizeof t, "{\"ms\":%.1f,\"rows\":%zu,\"bytes\":%zu,\"wrong\":%zu,%s}", ms, q ? q->row_count : 0, bytes, wrong, why(c->status, c->error));
    answer(rt, o, t, n);
}
static void joined_end(struct actor *a, struct call *k, const char *event, const char *f) {
    struct call z = {.id = k->id, .step = k->end};
    say(event, a, &z, "\"joined\":true,%s", f);
}
// Returns 1 if the server should see this completion, 0 if it was the lab's own.
static int mine(RT *rt, rk_completion *c, struct own *o) {
    struct call *k = o->k ? call_of(o->k) : 0;
    int pass = 0;
    const rk_sql_result *q = !c->status && c->payload ? ((const rk_op_result *)c->payload)->sql : 0;
    int step = q && q->row_count && q->column_count ? (int)q->cells[0].integer : -1;
    if (o->what == W_LATE) {
        if (c->status || !o->a->kept) return 0;
        say("due_told_late", o->a, 0, "\"rows\":%zu", o->a->kept->q.row_count);
        *c = o->a->kept->c, o->a->kept = 0, late_open--;
        return 1;
    }
    if (o->what == W_ACCEPT || o->what == W_ROW || o->what == W_JOIN) {
        ER *e = 0;
        int s = c->status;
        if (!s && o->what == W_ACCEPT) {
            struct own *n = own(W_ROW, o->a);
            n->k = o->k, n->tx = o->tx, n->id = step == 0;
            rk_sql_value v[] = {I(k->id), T(o->a->life), T(k->value), I(wall_ns())};
            s = rk_sql_tx_execute(rt, o->tx, S("INSERT INTO _journal (event, call, number, step, life, server, value, wall) SELECT 'saved', ?1, "
                "(SELECT number FROM _journal WHERE call = ?1 LIMIT 1), (SELECT MAX(step) + 1 FROM _journal WHERE call = ?1), " LIFE ", ?2, ?3, ?4 "
                "RETURNING step"), v, 4, (uint64_t)n, &e);
        } else if (!s && o->what == W_ROW && k->joined) {
            char was[400];
            struct own *n = own(W_JOIN, o->a);
            n->k = o->k, n->tx = o->tx, n->id = o->id, k->step = step;
            lab_outcome(o->k, was, sizeof was);
            rk_sql_value v[] = {I(k->id), T(o->a->life), T(was), I(wall_ns())};
            s = rk_sql_tx_execute(rt, o->tx, S("INSERT INTO _journal (event, call, number, step, life, server, value, wall) SELECT 'ended', ?1, "
                "(SELECT number FROM _journal WHERE call = ?1 LIMIT 1), (SELECT MAX(step) + 1 FROM _journal WHERE call = ?1), " LIFE ", ?2, ?3, ?4 "
                "RETURNING step"), v, 4, (uint64_t)n, &e);
        } else if (!s && o->what == W_ROW && (k->rests = lab_rests(o->k))) {    // the row that is in this transaction already says until when
            struct own *n = own(W_JOIN, o->a);
            n->k = o->k, n->tx = o->tx, n->id = o->id, k->step = step;
            rk_sql_value v[] = {I(k->id), T(o->a->life), I(wall_ns())};
            s = rk_sql_tx_execute(rt, o->tx, S("INSERT INTO _journal (event, call, number, step, life, server, due, computer, wall) SELECT 'waiting', ?1, "
                "(SELECT number FROM _journal WHERE call = ?1 LIMIT 1), (SELECT MAX(step) + 1 FROM _journal WHERE call = ?1), " LIFE ", ?2, due, computer, ?3 "
                "FROM _frozen WHERE id = ?1 RETURNING step"), v, 3, (uint64_t)n, &e);
        } else if (!s) {
            if (o->what == W_JOIN) k->end = step;
            else k->step = step;
            say("saving", o->a, k, "\"first\":%s", o->id ? "true" : "false");
            reach("before_commit", o->a, k);
            if (k->joined) reach("before_end", o->a, k), say("ending", o->a, k, "\"joined\":true");
            k->op = O_COMMIT;
            s = rk_sql_tx_commit(rt, o->tx, o->k, &e);
        }
        if (s) {
            say("save_unknown", o->a, k, "\"during\":\"%s\",%s", c->status || o->what == W_ACCEPT ? "journal" : "commit call",
                c->status ? why(c->status, c->error) : why(s, e));
            if (k->op == O_COMMIT && k->joined) joined_end(o->a, k, "end_failed", why(s, e));
            trouble(o->a);
            c->user_data = o->k;    // the server hears that its commit failed
            c->status = s;
            pass = 1;
        }
    } else if (o->what == W_QUIET) {
        if (c->status) say("lab_failed", o->a, 0, "%s", why(c->status, c->error));
    } else if (o->what == W_TABLES) {
        if (c->status) say("lab_failed", o->a, 0, "%s", why(c->status, c->error));
        tables(rt, o);
    } else if (o->what == W_WOKE) {
        say("woke", o->a, 0, "%s", why(c->status, c->error));
        struct call none = {0};
        if (!c->status) reach("woke", o->a, &none);
        if (!c->status && getenv("LAB_READ_WOKE")) {
            struct own *n = own(W_SQL, o->a);
            n->id = 1;
            rk_sql_execute(rt, o->a->h, S("SELECT 'woke', count(*) FROM _journal"), 0, 0, (uint64_t)n, 0);
        }
    } else if (o->what == W_END) {
        struct call z = {.id = o->id, .step = step};
        say(c->status ? "end_failed" : "ended", o->a, &z, "%s", why(c->status, c->error));
        if (!c->status && mistake("early")) lab_cron_delete(rt, o->a->h, S("_frozen"), 0, 0);
        c->user_data = o->k, pass = 1;
    } else if (o->what == W_SET) {
        say(c->status ? "arm_failed" : "arm_confirmed", o->a, 0, "\"own\":true,\"ms\":%lld,%s", (long long)o->id, why(c->status, c->error));
        struct call none = {0};
        reach("armed", o->a, &none);
        c->user_data = o->k, pass = !!o->k;
    } else if (o->what == W_REMOVE) {
        say("job_removed", o->a, 0, "%s", why(c->status, c->error));
        o->a->gone = 1;
        struct call none = {0};
        reach("removed", o->a, &none);
        c->user_data = o->k, pass = !!o->k;
    } else if (o->what == W_STORED) {
        if (c->status) say("lab_failed", o->a, 0, "%s", why(c->status, c->error));
        else is_safe(rt, o->a);
    } else if (o->what == W_OPEN) {
        int open = !q || o->a->open || o->a->held || q->cells[0].integer;
        if (!open) o->a->safe = 0;    // the next call has to register again
        say("asked_open", o->a, 0, "\"open\":%d", open);
        answer(rt, o, open ? "open" : "free", 4);
    } else if (o->what == W_ROUND) {
        say("round", o->a, 0, "\"actors\":%zu", q ? q->row_count : 0);
        for (size_t i = 0; q && i < q->row_count; i++) {
            char key[80];
            snprintf(key, sizeof key, "%.*s", (int)q->cells[2 * i].bytes.len, q->cells[2 * i].bytes.ptr);
            visiting++, errand(visit, 0, key, q->cells[2 * i + 1].integer);
        }
    } else if (o->what == W_JOB) {
        const rk_op_result *r = c->payload;
        say("job_stored", o->a, 0, "\"id\":\"%.*s\",%s", !c->status && r ? (int)r->bytes.len : 0, r ? (const char *)r->bytes.ptr : "", why(c->status, c->error));
        if (o->reply) answer(rt, o, c->status ? "refused" : "stored", c->status ? 7 : 6);
    } else if (o->what == W_EVERY) {
        say("every_stored", o->a, 0, "\"ms\":%lld,%s", (long long)o->id, why(c->status, c->error));
        if (o->reply) answer(rt, o, c->status ? "refused" : "stored", c->status ? 7 : 6);
    } else if (o->what == W_FIRE) say("fire_done", o->a, 0, "%s", why(c->status, c->error)), answer(rt, o, "fired", 5);
    else if (o->what == W_PUT || o->what == W_GET) big(rt, o, c);
    else if (o->what == W_SQL) rows(rt, o, c);
    else if (o->what == W_TX && !c->status) {
        struct own *n = own(W_TX_SQL, o->a);
        n->reply = o->reply, n->inv = o->inv, n->cancel = o->cancel;
        open_tx = ((const rk_op_result *)c->payload)->handle;
        if (rk_sql_tx_execute(rt, open_tx, S(tx_sql), 0, 0, (uint64_t)n, 0)) say("lab_failed", o->a, 0, 0), abort();
    } else if (o->what == W_TX || o->what == W_TX_SQL) tx_actor = o->a, tx_end_at = !c->status && tx_end ? lab_true_ns(CLOCK_MONOTONIC_RAW) + 1000000000 : 0, say("tx_open", o->a, 0, "%s", why(c->status, c->error)), answer(rt, o, c->status ? "refused" : "open", c->status ? 7 : 4);
    else if (o->what == W_TX_END) say("tx_ended", o->a, 0, "%s", why(c->status, c->error)), rk_sql_tx_release(rt, open_tx, 0);
    else if (o->what == W_ARM) {
        say(c->status ? "arm_failed" : "arm_confirmed", o->a, 0, "%s", why(c->status, c->error));
        struct call none = {0};
        reach("armed", o->a, &none);
    }
    else if (o->what == W_READ) say("probe_read", o->a, 0, "\"submitted\":true,%s", why(c->status, c->error));
    else if (o->what == W_POKE) say("probe_write", o->a, 0, "\"submitted\":true,%s", why(c->status, c->error));
    for (struct own **p = &owns; *p; p = &(*p)->next) if (*p == o) { *p = o->next; break; }
    free(o);
    return pass;
}
static int seen(RT *rt, rk_completion *c) {
    struct actor *a = c->actor ? actor_of(c->actor) : 0;
    if (c->kind == RK_EV_OP_COMPLETE) {
        for (struct own *o = owns; o; o = o->next) if ((uint64_t)o == c->user_data) return mine(rt, c, o);
        if (!c->user_data) return 1;
        struct call *k = call_of(c->user_data);
        int op = k->op;
        k->op = O_NONE;
        if (c->status) trouble(k->a);
        const rk_sql_result *q = !c->status && c->payload ? ((const rk_op_result *)c->payload)->sql : 0;
        if (op == O_COMMIT && c->status) {
            say("save_unknown", k->a, k, "\"during\":\"commit\",%s", why(c->status, c->error));
            if (k->joined) joined_end(k->a, k, "end_failed", why(c->status, c->error));
        }
        else if (op == O_COMMIT) {
            reach("after_commit", k->a, k);
            if (k->a->gone) reach("saved_again", k->a, k);
            say("saved", k->a, k, 0);
            if (k->joined) joined_end(k->a, k, "ended", why(0, 0));
            if (k->joined && mistake("early")) lab_cron_delete(rt, k->a->h, S("_frozen"), 0, 0);
            if (k->rests) {
                struct call z = *k;
                z.step = k->end;
                say("waiting", k->a, &z, "\"joined\":true,%s", why(0, 0));
                reach("waiting", k->a, k), k->waits = 1;
                if (mistake("waits")) lab_cron_delete(rt, k->a->h, S("_frozen"), 0, 0);
            }
            arm(rt, k->a, 0);
            if (k->plans && k->a->kept && late_by("plan")) k->a->late_at = wall_ms() + 300;
            if (getenv("LAB_LOSE") && *k->number && k->step == atoi(getenv("LAB_LOSE"))) lost = 1, say("reply_lost", k->a, k, "\"joined\":%s", k->joined ? "true" : "false"), c->status = RK_STATUS_ERROR;    // without an error object: the server knows only that it failed
            if (mistake("late") && !k->a->job) k->a->job = 1, job_set(rt, k->a, S("_frozen"), atoll(getenv("FROZEN_WAKE_MS")), S("_frozen"), (rk_bytes){0}, true, 0, 0, 0);
        } else if (op == O_NEXT || op == O_DUE) {
            say(op == O_DUE ? "told_due" : "told_next", k->a, 0, "\"rows\":%zu,%s", q ? q->row_count : 0, why(c->status, c->error));
            at_job(op == O_DUE ? "told_due" : "told_next", k->a);
            struct actor *a = k->a;
            if (op == O_DUE && q && q->row_count && late_by("plan") && !a->late) return a->late = 3, keep_answer(a, c), 0;
            if (op == O_DUE && q && q->row_count && late_by("end")) {
                if (!a->late) a->late = 1, snprintf(a->late_call, sizeof a->late_call, "%.*s", (int)q->cells[0].bytes.len, q->cells[0].bytes.ptr);
                else if (a->late == 2) return a->late = 3, keep_answer(a, c), begin_held(rt, a), 0;
            }
        } else if (op == O_ROW || op == O_PROOF) {
            for (struct actor *x = late_open && late_by("end") && op == O_ROW && !c->status && k->ended > 0 && k->ended < 4 ? actors : 0; x; x = x->next)
                if (x->kept && !strcmp(k->number, x->late_call)) x->late_at = wall_ms() + 100;    // it has ended
            if (op == O_PROOF) say("watcher_ready", k->a, 0, "%s", why(c->status, c->error));
            else say("row", k->a, k, "\"state\":%lld,\"due_ns\":%lld,%s", k->ended, k->due, why(c->status, c->error));
            struct call none = {0};
            if (!c->status) reach(op == O_ROW ? "row" : "watcher_ready", k->a, &none);
        } else if (op == O_LOAD) {
            for (size_t i = 0; q && i < q->row_count; i++) {
                struct call z = {.id = q->cells[i * q->column_count].integer};
                say("loaded", k->a, &z, "\"rows\":%zu", q->row_count);
            }
            if (c->status) say("load_failed", k->a, 0, "%s", why(c->status, c->error));
            else if (!q->row_count) say("loaded_none", k->a, 0, 0);
        } else if (op == O_BACK) say("read_back", k->a, k, "\"rows\":%zu,%s", q ? q->row_count : 0, why(c->status, c->error));
        else if (op == O_WAIT) {
            if (q && q->row_count) k->step = q->cells[0].integer;
            say(c->status ? "refused" : "waiting", k->a, k, "\"during\":\"wait\",%s", why(c->status, c->error));
            if (!c->status) reach("waiting", k->a, k), arm(rt, k->a, 0), k->waits = 1;
            if (!c->status && mistake("waits")) lab_cron_delete(rt, k->a->h, S("_frozen"), 0, 0);
        } else if (op && c->status)
            say("refused", k->a, k, "\"during\":\"%s\",%s", op == O_BEGIN ? "begin" : op == O_SAVE ? "save" : "write", why(c->status, c->error));
        return 1;
    }
    if (c->kind == RK_EV_ACTOR_STARTING) {
        const rk_ev_actor_starting *s = c->payload;
        a = calloc(1, sizeof *a);
        a->h = c->actor, a->next = actors, actors = a;
        snprintf(a->id, sizeof a->id, "%.*s", (int)s->actor_id.len, s->actor_id.ptr);
        snprintf(a->key, sizeof a->key, "%.*s", (int)s->key_json.len, s->key_json.ptr);
        snprintf(a->life, sizeof a->life, "%s/%d/%d", getenv("LAB_SERVER") ?: "server", getpid(), ++nstarts);
        a->plain = starts(s->name, "_frozen_watcher");
        say("starting", a, 0, "\"new\":%s", s->is_new ? "true" : "false");
    } else if (c->kind == RK_EV_ACTOR_ENDED) {
        static const char *r[] = {"sleep", "destroy", "error", "panic"};
        say("actor_ended", a, 0, "\"reason\":\"%s\"", c->payload ? r[((const rk_ev_actor_ended *)c->payload)->reason & 3] : "");
    } else if (c->kind == RK_EV_ACTOR_ABORTED) say("actor_aborted", a, 0, 0);
    else if (c->kind == RK_EV_REGISTRY && c->payload) say("registry", 0, 0, "\"what\":%d", ((const rk_ev_registry *)c->payload)->event);
    if (c->kind == RK_EV_REGISTRY && c->payload && ((const rk_ev_registry *)c->payload)->event == RK_REGISTRY_SHUTDOWN_DONE && getenv("LAB_LEAVE")) return 0;
    if (c->kind == RK_EV_ON_SLEEP && a) say("put_to_sleep", a, 0, 0);
    if (c->kind == RK_EV_ON_MIGRATE && a) arm(rt, a, 1);
    else if (c->kind == RK_EV_ON_WAKE && a && !a->plain) {
        rk_sql_value v[] = {T(a->life), I(wall_ns())};
        rk_sql_execute(rt, a->h, S("INSERT INTO _journal (event, step, life, server, wall) SELECT 'woke', 0, COALESCE(MAX(life), 0) + 1, ?1, ?2 FROM _journal"),
                       v, 2, (uint64_t)own(W_WOKE, a), 0);
    }
    else if (c->kind == RK_EV_ACTION && a) {
        const rk_ev_action *v = c->payload;
        const char *p = (const char *)v->args.ptr;
        size_t n = v->args.len;
        if (starts(v->name, "lab_")) {    // the lab's own actions: read the database, or a wake-up that arrived
            struct own *o = own(W_SQL, a);
            o->reply = c->reply, o->inv = c->invocation, o->cancel = c->cancel;
            if (v->conn) rk_conn_release(rt, v->conn, 0);
            if (starts(v->name, "lab_sql")) {
                char *q = memmem(p, n, "SQL:", 4), *z = memmem(p, n, ";;", 2);
                if (q && z && !strncmp(q + 4, "SELECT 'r", 9)) o->id = 1, say("read_asked", a, 0, "\"tag\":\"%.*s\"", (int)strcspn(q + 12, "'"), q + 12);
                if (!q || !z || rk_sql_execute(rt, a->h, (rk_str){q + 4, z - q - 4}, 0, 0, (uint64_t)o, 0)) answer(rt, o, "null", 4);
            } else if (starts(v->name, "lab_tx")) {
                char *q = memmem(p, n, "SQL:", 4), *z = memmem(p, n, ";;", 2);
                o->what = W_TX, free(tx_sql), tx_sql = q && z ? strndup(q + 4, z - q - 4) : 0, tx_end = z && (z[2] == 'c' || z[2] == 'r') ? z[2] : 0;
                if (!tx_sql || rk_sql_begin_transaction(rt, a->h, 0, S("lab"), (uint64_t)o, 0)) answer(rt, o, "refused", 7);
            } else if (starts(v->name, "lab_put")) {
                char *q = memmem(p, n, "PUT:", 4);
                if (!q || put(rt, a, o, q)) answer(rt, o, "refused", 7);
            } else if (starts(v->name, "lab_get")) {
                o->what = W_GET, o->at = lab_true_ns(CLOCK_MONOTONIC_RAW);
                if (rk_sql_execute(rt, a->h, S("SELECT id, data FROM _big ORDER BY id"), 0, 0, (uint64_t)o, 0)) answer(rt, o, "refused", 7);
            } else if (starts(v->name, "lab_plan")) {
                char *q = memmem(p, n, "PLAN:", 5), how[20] = "";
                long long ms = 0;
                if (!q || sscanf(q, "PLAN:%lld,%19[a-z]", &ms, how) != 2) answer(rt, o, "refused", 7);
                else job(rt, a, how, ms, o);
            } else if (starts(v->name, "lab_every")) {
                char *q = memmem(p, n, "EVERY:", 6);
                if (!q || !memmem(q, n - (q - p), ";;", 2)) { answer(rt, o, "refused", 7); return 0; }
                o->what = W_EVERY;
                for (q += 5; *q != ';';) {
                    long long ms = strtoll(q + 1, &q, 10);
                    struct own *t = *q == ',' ? own(W_EVERY, a) : o;    // the last one answers the caller
                    if (*q != ',' && *q != ';') { answer(rt, o, "refused", 7); return 0; }
                    ER *e = 0;
                    t->id = ms;
                    int s = rk_cron_every(rt, a->h, S("beat"), ms, S("lab_fire"), (rk_bytes){(const void *)"\x80", 1}, true, 0, (uint64_t)t, &e);
                    say("every_asked", a, 0, "\"ms\":%lld,%s", ms, why(s, e));
                    if (s && t == o) answer(rt, o, "refused", 7);
                }
            } else if (starts(v->name, "lab_fire")) {
                char f[600];
                esc(f, sizeof f, v->scheduled_fire_json.ptr, v->scheduled_fire_json.len);
                say("fired", a, 0, "\"has\":%s,\"fire\":\"%s\"", v->has_scheduled_fire ? "true" : "false", f);
                if (getenv("LAB_FIRE") && v->has_scheduled_fire) return 0;
                rk_sql_value w[] = {I(wall_ns())};
                o->what = W_FIRE;
                rk_sql_execute(rt, a->h, S("INSERT INTO _fires (wall) VALUES (?1)"), w, 1, (uint64_t)o, 0);
            } else if (starts(v->name, "lab_open")) {
                o->what = W_OPEN;
                rk_sql_execute(rt, a->h, S("SELECT COUNT(*) FROM _frozen"), 0, 0, (uint64_t)o, 0);
            } else {
                say("tick", a, 0, 0);
                if (safe_by("watcher") && !visiting) rk_sql_execute(rt, a->h, S("SELECT key, seq FROM _watch"), 0, 0, (uint64_t)own(W_ROUND, a), 0);
                answer(rt, o, "tick", 4);
            }
            return 0;
        }
        if (v->has_scheduled_fire && v->name.len == 7 && starts(v->name, "_frozen")) {    // the server's own repeating job
            say("tick", a, 0, "\"own\":true"), at_job("job", a);
            return 1;
        }
        if (a->plain || starts(v->name, "_")) {    // the watcher's business, and questions about numbered calls
            char x[200];
            hex(x, sizeof x, p, n);
            say("asked", a, 0, "\"action\":\"%.*s\",\"args\":\"%s\"", (int)v->name.len, v->name.ptr, x);
            return 1;
        }
        struct inv *i = calloc(1, sizeof *i);
        i->inv = c->invocation, i->reply = c->reply, i->a = a, i->next = invs, invs = i;
        const char *t = memchr(p, '#', n);    // the caller's number is written #like-this#
        const char *z = t ? memchr(t + 1, '#', p + n - t - 1) : 0;
        hex(i->args, sizeof i->args, p, n);
        strcpy(i->number, "visit");
        a->open++;
        if (z) snprintf(i->number, sizeof i->number, "%.*s", (int)(z - t - 1), t + 1);
        struct call k = {0};
        strcpy(k.number, i->number);
        say("accepting", a, &k, "\"action\":\"%.*s\",\"value\":\"%s\",\"fire\":%s", (int)v->name.len, v->name.ptr, i->args, v->has_scheduled_fire ? "true" : "false");
    }
    return 1;
}
enum rk_status lab_cq_wait(RT *rt, uint64_t q, rk_completion *b, size_t cap, uint64_t ms, size_t *n, uint64_t *id, ER **e) {
    for (struct actor *a = actors; a; a = a->next)
        if (a->probing && wall_ms() >= a->probe_at) probe(rt, a);
        else if (a->known) a->known = 0, asking--, is_safe(rt, a);
    engine_time(rt);
    if ((asking || lab_posting) && (ms > 2 || !ms)) ms = 2;    // an answer to one of the lab's threads is looked for here
    if (late_open) late_answers(rt);
    if ((tx_end_at || late_open) && (ms > 20 || !ms)) ms = 20;
    int s = rk_cq_wait(rt, q, b, cap, ms, n, id, e);
    size_t j = 0;
    for (size_t i = 0; !s && i < *n; i++) if (seen(rt, b + i)) b[j++] = b[i];
    if (!s && *n && !j) rk_cq_release(rt, q, *id, 0);
    if (!s) *n = j;
    return s;
}
