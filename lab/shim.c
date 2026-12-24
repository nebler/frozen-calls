// Between the server and Rivet: writes the history (docs/contract.md, section 6) and carries out faults.
//   LAB_LOG=file        one line of JSON per event          LAB_SERVER=name   this process in the history
//   LAB_RUN=id
//   LAB_HOLD=point:n:how   at the n-th time a numbered call reaches the point here, do this to the process:
//       point  before_commit | after_commit (Rivet confirmed, the server has not seen it) | before_reply |
//              armed (Rivet confirmed a schedule or cron job)
//       how    stop (SIGSTOP, everything stands still) | kill (SIGKILL) |
//              stuck (only the server's own thread waits until the file LAB_GO exists; Rivet's threads go on)
//   LAB_WAKE=how:ms     what is left behind at each save so that the actor is woken later:
//       raw (rk_actor_ctx_set_alarm) | schedule (rk_schedule_at) | cron (rk_cron_every, once per start) |
//       cronfirst (the same, but already when the actor starts, before any call is saved) |
//       clobber (raw, then a schedule one hour ahead, as an actor's own code could make)
//   LAB_OWN_WAKE=off    the runner's own repeating job is not made: what Rivet does without it
//   LAB_PROBE=1         after an actor's first storage error, keep trying to read and write its database
#define LAB_SHIM
#include <fcntl.h>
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
static int64_t wall_ms(void) { return clock_gettime_nsec_np(CLOCK_REALTIME) / 1000000; }

struct actor { uint64_t h; char id[80], key[120], life[80]; int probing, cron; int64_t probe_at; struct actor *next; };
struct call { uint64_t k; struct actor *a; int64_t id; char number[80]; int op; struct call *next; };
struct inv { uint64_t inv, reply; struct actor *a; char number[80]; struct inv *next; };
struct own { int what; uint64_t k, tx, reply, inv, cancel; struct actor *a; struct own *next; };
enum { O_NONE, O_LOAD, O_WAIT, O_BEGIN, O_WRITE, O_SAVE, O_COMMIT, O_END };
enum { W_TABLE, W_ROW, W_SQL, W_ARM, W_READ, W_POKE };
static struct actor *actors;
static struct call *calls;
static struct inv *invs;
static struct own *owns;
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
                     "\"event\":\"%s\",\"actor\":\"%s\",\"key\":\"%s\",\"life\":\"%s\",\"row\":\"%lld\",\"call\":\"%s\"%s%s}\n",
                     run, ++seq, clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW), clock_gettime_nsec_np(CLOCK_REALTIME), me,
                     event, a ? a->id : "", key, a ? a->life : "", c ? c->id : 0, num, *x ? "," : "", x);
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

// ---- faults
static void reach(const char *point, struct actor *a, struct call *c) {
    static char at[40], how[20];
    static int left = -1;
    if (left < 0) {
        left = 0;
        char *h = getenv("LAB_HOLD");
        if (h && sscanf(h, "%39[^:]:%d:%19s", at, &left, how) != 3) abort();
    }
    if (!left || strcmp(at, point) || !strcmp(c->number, "visit") || --left) return;
    say("fault", a, c, "\"fault\":\"%s\",\"point\":\"%s\"", how, point);
    if (!strcmp(how, "kill")) kill(getpid(), SIGKILL);
    if (!strcmp(how, "stop")) kill(getpid(), SIGSTOP);
    if (!strcmp(how, "stuck"))
        while (access(getenv("LAB_GO"), F_OK)) usleep(2000);
    say("released", a, c, "\"point\":\"%s\"", point);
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
    for (struct inv *i = invs; i; i = i->next) if (i->inv == ctx) { strcpy(c->number, i->number); break; }
    return c;
}
static struct own *own(int what, struct actor *a) {
    struct own *o = calloc(1, sizeof *o);
    o->what = what, o->a = a, o->next = owns;
    return owns = o;
}
static int starts(rk_str s, const char *p) { return s.len >= strlen(p) && !memcmp(s.ptr, p, strlen(p)); }

// ---- waking
static void arm(RT *rt, struct actor *a, int starting) {
    static char how[20];
    static long long ms = -1;
    if (ms < 0) {
        ms = 0;
        char *w = getenv("LAB_WAKE");
        if (w && sscanf(w, "%19[^:]:%lld", how, &ms) != 2) abort();
    }
    if (!ms || !a || starting != !strcmp(how, "cronfirst")) return;
    ER *e = 0;
    rk_bytes none = {(void *)"\x80", 1};    // an empty CBOR array
    int s = 0, clobber = !strcmp(how, "clobber");
    if (!strcmp(how, "raw") || clobber) s = rk_actor_ctx_set_alarm(rt, a->h, wall_ms() + ms, &e);
    if (!s && (!strcmp(how, "schedule") || clobber))
        s = rk_schedule_at(rt, a->h, wall_ms() + (clobber ? 3600000 : ms), S("lab_tick"), none, (uint64_t)own(W_ARM, a), &e);
    if (!strncmp(how, "cron", 4) && !a->cron)
        a->cron = 1, s = rk_cron_every(rt, a->h, S("lab"), ms, S("lab_tick"), none, false, 0, (uint64_t)own(W_ARM, a), &e);
    say("armed", a, 0, "\"how\":\"%s\",\"ms\":%lld,%s", how, ms, why(s, e));
}
static void probe(RT *rt, struct actor *a) {
    ER *e = 0;
    a->probe_at = wall_ms() + 1000, a->probing--;
    int s = rk_sql_execute(rt, a->h, S("SELECT COUNT(*) FROM _journal"), 0, 0, (uint64_t)own(W_READ, a), &e);
    if (s) say("probe_read", a, 0, "\"submitted\":false,%s", why(s, e));
    e = 0;
    rk_sql_value v = {.kind = RK_SQL_TEXT, .bytes = {(void *)a->life, strlen(a->life)}};
    s = rk_sql_execute(rt, a->h, S("INSERT INTO _journal (call, number, step, life, server, wall_ms) VALUES (-1, 'probe', 0, -1, ?, 0)"),
                       &v, 1, (uint64_t)own(W_POKE, a), &e);
    if (s) say("probe_write", a, 0, "\"submitted\":false,%s", why(s, e));
}
static void trouble(struct actor *a) {
    if (a && getenv("LAB_PROBE") && !a->probe_at) a->probing = 12, a->probe_at = 1;
}

// ---- the calls of the server
enum rk_status lab_sql_execute(RT *rt, uint64_t ctx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    if (k) {
        struct call *c = call_of(k);
        c->op = O_NONE;
        if (starts(q, "SELECT id, due, computer FROM _frozen WHERE id >")) begun(k, ctx)->op = O_LOAD;
        if (starts(q, "INSERT INTO _frozen")) c->op = O_WAIT, c->id = v[0].integer, c->a = actor_of(ctx);
        if (starts(q, "DELETE FROM _frozen")) c->op = O_END, c->id = v[0].integer, c->a = actor_of(ctx);
    }
    return rk_sql_execute(rt, ctx, q, v, n, k, e);
}
// A call that failed after a save: the reason is kept and the row goes.
enum rk_status lab_batch(RT *rt, uint64_t ctx, const rk_sql_statement *s, size_t n, uint64_t k, ER **e) {
    struct call *c = call_of(k);
    c->op = O_END, c->id = s[0].params[0].integer, c->a = actor_of(ctx);
    return rk_sql_execute_batch(rt, ctx, s, n, k, e);
}
enum rk_status lab_cron_every(RT *rt, uint64_t ctx, rk_str name, int64_t ms, rk_str action, rk_bytes args, bool has, int64_t history, uint64_t k,
                              ER **e) {
    const char *w = getenv("LAB_OWN_WAKE");
    if (w && !strcmp(w, "off")) return rk_sql_execute(rt, ctx, S("SELECT 1"), 0, 0, k, e); // something that is answered
    return rk_cron_every(rt, ctx, name, ms, action, args, has, history, k, e);
}
enum rk_status lab_begin(RT *rt, uint64_t ctx, uint64_t ms, rk_str name, uint64_t k, ER **e) {
    begun(k, ctx)->op = O_BEGIN;
    return rk_sql_begin_transaction(rt, ctx, ms, name, k, e);
}
enum rk_status lab_tx_execute(RT *rt, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t k, ER **e) {
    struct call *c = call_of(k);
    c->op = O_WRITE;
    if (starts(q, "INSERT INTO _frozen")) c->op = O_SAVE, c->id = v[0].integer;
    return rk_sql_tx_execute(rt, tx, q, v, n, k, e);
}
// One row of the journal goes into the same transaction, then the real commit.
enum rk_status lab_commit(RT *rt, uint64_t tx, uint64_t k, ER **e) {
    struct own *o = own(W_TABLE, call_of(k)->a);
    o->k = k, o->tx = tx;
    return rk_sql_tx_execute(rt, tx, S("CREATE TABLE IF NOT EXISTS _journal (pos INTEGER PRIMARY KEY AUTOINCREMENT, call INTEGER, number TEXT, "
                             "step INTEGER, life INTEGER, server TEXT, wall_ms INTEGER)"), 0, 0, (uint64_t)o, e);
}
static struct call told(uint64_t reply, struct actor **a) {
    struct call c = {0};
    for (struct inv *i = invs; i; i = i->next) if (i->reply == reply && reply) { strcpy(c.number, i->number); *a = i->a; break; }
    return c;
}
enum rk_status lab_reply_bytes(RT *rt, uint64_t r, rk_bytes b, ER **e) {
    struct actor *a = 0;
    struct call c = told(r, &a);
    if (a) reach("before_reply", a, &c);
    ER *x = 0;
    int s = rk_reply_bytes(rt, r, b, &x);
    if (a) say("replied", a, &c, "\"ok\":true,%s", why(s, x));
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
    answer(rt, o, b, n);
    free(b);
}
// Returns 1 if the server should see this completion, 0 if it was the lab's own.
static int mine(RT *rt, rk_completion *c, struct own *o) {
    struct call *k = o->k ? call_of(o->k) : 0;
    int pass = 0;
    if (o->what == W_TABLE || o->what == W_ROW) {
        ER *e = 0;
        int s = c->status;
        if (!s && o->what == W_TABLE) {
            struct own *n = own(W_ROW, o->a);
            n->k = o->k, n->tx = o->tx;
            const char *l = o->a ? o->a->life : "";
            rk_sql_value v[] = {{.kind = RK_SQL_INTEGER, .integer = k->id},
                                {.kind = *k->number ? RK_SQL_TEXT : RK_SQL_NULL, .bytes = {(void *)k->number, strlen(k->number)}},
                                {.kind = RK_SQL_TEXT, .bytes = {(void *)l, strlen(l)}},
                                {.kind = RK_SQL_INTEGER, .integer = wall_ms()}};
            s = rk_sql_tx_execute(rt, o->tx, S("INSERT INTO _journal (call, number, step, life, server, wall_ms) VALUES (?1, "
                "COALESCE(?2, (SELECT number FROM _journal WHERE call = ?1 LIMIT 1)), (SELECT COUNT(*) + 1 FROM _journal WHERE call = ?1), "
                "COALESCE((SELECT life FROM _journal WHERE server = ?3 LIMIT 1), (SELECT COALESCE(MAX(life), 0) + 1 FROM _journal)), ?3, ?4)"),
                v, 4, (uint64_t)n, &e);
        } else if (!s) {
            say("saving", o->a, k, 0);
            reach("before_commit", o->a, k);
            k->op = O_COMMIT;
            s = rk_sql_tx_commit(rt, o->tx, o->k, &e);
        }
        if (s) {
            say("save_unknown", o->a, k, "\"during\":\"%s\",%s", c->status || o->what == W_TABLE ? "journal" : "commit call",
                c->status ? why(c->status, c->error) : why(s, e));
            trouble(o->a);
            c->user_data = o->k;    // the server hears that its commit failed
            c->status = s;
            pass = 1;
        }
    } else if (o->what == W_SQL) rows(rt, o, c);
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
        if (op == O_COMMIT && c->status) say("save_unknown", k->a, k, "\"during\":\"commit\",%s", why(c->status, c->error));
        else if (op == O_COMMIT) {
            reach("after_commit", k->a, k);
            say("saved", k->a, k, 0);
            arm(rt, k->a, 0);
        } else if (op == O_LOAD)
            say("loaded", k->a, 0, "\"rows\":%zu,%s", c->status ? 0 : ((const rk_op_result *)c->payload)->sql->row_count, why(c->status, c->error));
        else if (op == O_WAIT) {
            say(c->status ? "refused" : "waiting", k->a, k, "\"during\":\"wait\",%s", why(c->status, c->error));
            if (!c->status) arm(rt, k->a, 0);
        } else if (op == O_END && !c->status)
            say("ended", k->a, k, 0);
        else if (op && c->status)
            say("refused", k->a, k, "\"during\":\"%s\",%s", op == O_BEGIN ? "begin" : op == O_SAVE ? "save" : op == O_END ? "end" : "write", why(c->status, c->error));
        return 1;
    }
    if (c->kind == RK_EV_ACTOR_STARTING) {
        const rk_ev_actor_starting *s = c->payload;
        a = calloc(1, sizeof *a);
        a->h = c->actor, a->next = actors, actors = a;
        snprintf(a->id, sizeof a->id, "%.*s", (int)s->actor_id.len, s->actor_id.ptr);
        snprintf(a->key, sizeof a->key, "%.*s", (int)s->key_json.len, s->key_json.ptr);
        snprintf(a->life, sizeof a->life, "%s/%d/%d", getenv("LAB_SERVER") ?: "server", getpid(), ++nstarts);
        say("woke", a, 0, "\"new\":%s", s->is_new ? "true" : "false");
    } else if (c->kind == RK_EV_ACTOR_ENDED) {
        static const char *r[] = {"sleep", "destroy", "error", "panic"};
        say("actor_ended", a, 0, "\"reason\":\"%s\"", c->payload ? r[((const rk_ev_actor_ended *)c->payload)->reason & 3] : "");
    } else if (c->kind == RK_EV_ACTOR_ABORTED) say("actor_aborted", a, 0, 0);
    else if (c->kind == RK_EV_REGISTRY && c->payload) say("registry", 0, 0, "\"what\":%d", ((const rk_ev_registry *)c->payload)->event);
    else if (c->kind == RK_EV_ON_MIGRATE && a) arm(rt, a, 1);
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
                if (!q || !z || rk_sql_execute(rt, a->h, (rk_str){q + 4, z - q - 4}, 0, 0, (uint64_t)o, 0)) answer(rt, o, "null", 4);
            } else {
                say("due", a, 0, 0);
                answer(rt, o, "tick", 4);
            }
            return 0;
        }
        if (v->name.len == 7 && starts(v->name, "_frozen")) {    // the runner's own wake-up
            say("due", a, 0, "\"own\":true");
            return 1;
        }
        struct inv *i = calloc(1, sizeof *i);
        i->inv = c->invocation, i->reply = c->reply, i->a = a, i->next = invs, invs = i;
        const char *t = memchr(p, '#', n);    // the caller's number is written #like-this#
        const char *z = t ? memchr(t + 1, '#', p + n - t - 1) : 0;
        strcpy(i->number, "visit");
        if (z) snprintf(i->number, sizeof i->number, "%.*s", (int)(z - t - 1), t + 1);
        struct call k = {0};
        strcpy(k.number, i->number);
        say("accepting", a, &k, "\"action\":\"%.*s\"", (int)v->name.len, v->name.ptr);
    }
    return 1;
}
enum rk_status lab_cq_wait(RT *rt, uint64_t q, rk_completion *b, size_t cap, uint64_t ms, size_t *n, uint64_t *id, ER **e) {
    for (struct actor *a = actors; a; a = a->next)
        if (a->probing && wall_ms() >= a->probe_at) probe(rt, a);
    int s = rk_cq_wait(rt, q, b, cap, ms, n, id, e);
    size_t j = 0;
    for (size_t i = 0; !s && i < *n; i++) if (seen(rt, b + i)) b[j++] = b[i];
    if (!s && *n && !j) rk_cq_release(rt, q, *id, 0);
    if (!s) *n = j;
    return s;
}
