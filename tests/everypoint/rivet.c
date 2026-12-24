// A stand-in for Rivet, for testing runner/server.c: one actor, a real SQLite file, time that jumps, and a chosen
// moment at which the process dies. Everything happens in a fixed order, so every run can be repeated.
//   DB=file        the actor's database            KILL=n   die at the n-th moment (0: never)
//   CALLS=a,b      actions to send, in order: action:text, action:text*n for a text of n bytes, action:n for risky
//   LOG=file       what callers were told, and the number of moments; LOG.n holds the answer to the n-th action
//   ACTOR=name     which actor of the image gets the actions: waiter (default), risky, or probe (guest.c)
//   PAD=n          the first answer to a statement of an actor has one more column, with n bytes in it
//   SLICE=ns       how long a computer may run before it has to let others go first
//   NOTX=1         breaks the promise on purpose: a write and its save are no longer one transaction
#include <sqlite3.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "rivetkit.h"
static sqlite3 *db;
static FILE *lg;
static long moment, die, clock_ns;
static int notx;
static void point(void) {
    if (++moment == die)
        _exit(137);
}
unsigned long long sim_clock(int which) {
    return 1800000000000000000ull + clock_ns;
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
    char g[32], c[48], m[256];
};
static rk_error err;
static void set_err(const char *g, const char *c, const char *m) {
    snprintf(err.g, sizeof err.g, "%s", g), snprintf(err.c, sizeof err.c, "%s", c);
    snprintf(err.m, sizeof err.m, "%s", m);
}
// Requests to the database, worked off one at a time. An open transaction keeps the others waiting.
enum { RUN, BEGIN, COMMIT, ROLLBACK };
struct op {
    int what;
    uint64_t tx, user;
    char *sql;
    size_t len, n;
    rk_sql_value *v;
    struct op *next;
};
static struct op *ops;
static uint64_t open_tx, last_tx;
static void push(int what, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t user) {
    struct op *o = calloc(1, sizeof *o), **e = &ops;
    o->what = what, o->tx = tx, o->user = user, o->sql = dup_(q.ptr, q.len), o->len = q.len, o->n = n;
    o->v = calloc(n + 1, sizeof *v);
    for (size_t i = 0; i < n; i++) {
        o->v[i] = v[i];
        if (v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB)
            o->v[i].bytes.ptr = (uint8_t *)dup_(v[i].bytes.ptr, v[i].bytes.len);
    }
    while (*e)
        e = &(*e)->next;
    *e = o;
}
static rk_sql_result res;
static rk_op_result out;
static long pad;
// What the actor's own code sends, as opposed to the server's own statements.
static int of_actor(struct op *o) {
    return o->what == RUN && !strstr(o->sql, "_frozen") && !strstr(o->sql, "CREATE TABLE");
}
static int execute(struct op *o) {
    memset(&res, 0, sizeof res);
    sqlite3_stmt *s;
    if (sqlite3_prepare_v2(db, o->sql, o->len, &s, 0)) {
        set_err("sqlite", "remote_execution_failed", sqlite3_errmsg(db));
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
        set_err("sqlite", "remote_execution_failed", sqlite3_errmsg(db));
    return r != SQLITE_DONE;
}
static int sql(const char *q) {
    if (notx || !sqlite3_exec(db, q, 0, 0, 0))
        return 0;
    set_err("sqlite", "remote_execution_failed", sqlite3_errmsg(db));
    return 1;
}
// What the actor's life looks like: it starts, moves its tables forward, wakes, and gets its calls.
enum { READY, START, MIGRATE, WAKE, SEND, REST };
static int phase = -1, answered = 1, asked, open_replies, regions;
static char *calls;
static char names[64][64];
static uint8_t args[200000]; // the longest text a test may ask for
static const char *actor;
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
rk_status rk_cq_wait(rk_runtime *r, uint64_t q, rk_completion *c, size_t cap, uint64_t ms, size_t *n, uint64_t *id,
                     rk_error **e) {
    memset(c, 0, sizeof *c);
    *n = 1;
    c->actor = 7;
    if (phase == READY) {
        phase = START;
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_READY, c->payload = &ev_reg;
        return 0;
    }
    if (phase == START) {
        phase = MIGRATE;
        c->kind = RK_EV_ACTOR_STARTING, ev_start.name = (rk_str){actor, strlen(actor)}, c->payload = &ev_start;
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
    if (phase == SEND && answered) {
        char *s = strsep(&calls, ",");
        if (s && *s) {
            // "action:name" with a wait of 150 ms, long enough to be saved
            char *text = strchr(s, ':');
            *text++ = 0;
            size_t k = 0;
            args[k++] = 0x81, args[k++] = 0xa2;
            strcpy(names[asked], text);
            if (!strcmp(actor, "probe")) {
                char *star = strchr(text, '*');
                k = star ? atol(star + 1) : strlen(text);
                memset(args, 'z', k), memcpy(args, text, star ? 0 : k);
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
            c->kind = RK_EV_ACTION, c->reply = 100 + asked++, open_replies++;
            ev_act = (rk_ev_action){.name = {s, strlen(s)}, .args = {args, k}};
            c->payload = &ev_act;
            point();
            return 0;
        }
        phase = REST;
    }
    for (struct op **p = &ops; *p; p = &(*p)->next) {
        struct op *o = *p;
        if (open_tx && o->tx != open_tx)
            continue;
        *p = o->next;
        memset(&out, 0, sizeof out);
        point();
        int bad = 0;
        if (o->what == RUN)
            bad = execute(o);
        else if (o->what == BEGIN)
            bad = sql("BEGIN IMMEDIATE"), out.kind = RK_OP_HANDLE, out.handle = open_tx = ++last_tx;
        else {
            bad = sql(o->what == COMMIT ? "COMMIT" : "ROLLBACK");
            open_tx = 0;
        }
        if (bad)
            c->status = RK_STATUS_ERROR, c->error = &err;
        point();
        c->kind = RK_EV_OP_COMPLETE, c->user_data = o->user, c->payload = &out;
        return 0;
    }
    if (phase == REST && !open_replies && !regions) {
        fprintf(lg, "moments %ld\n", moment);
        fflush(lg);
        c->kind = RK_EV_REGISTRY, ev_reg.event = RK_REGISTRY_SHUTDOWN_DONE, c->payload = &ev_reg;
        return 0;
    }
    clock_ns += ms * 1000000;
    must(clock_ns < 3600000000000, "a call never finished");
    *n = 0;
    return 0;
}
static rk_status told(uint64_t reply, const char *how, const char *why) {
    if (reply < 100) {
        answered = 1;
        return 0;
    }
    point();
    fprintf(lg, "%s %s%s%s\n", how, names[reply - 100], *why ? " " : "", why);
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
    FILE *a = reply < 100 ? 0 : fopen(f, "wb");
    if (a)
        fwrite(b.ptr, 1, b.len, a), fclose(a);
    return told(reply, "ok", "");
}
rk_status rk_reply_error(rk_runtime *r, uint64_t reply, rk_str g, rk_str c, rk_str m, rk_str x, rk_error **e) {
    fprintf(stderr, "error reply: %.*s.%.*s %.*s\n", (int)g.len, g.ptr, (int)c.len, c.ptr, (int)m.len, m.ptr);
    char why[200];
    snprintf(why, sizeof why, "%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    return told(reply, "error", why);
}
rk_status rk_sql_execute(rk_runtime *r, uint64_t a, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                         rk_error **e) {
    push(RUN, 0, q, v, n, u);
    return 0;
}
rk_status rk_sql_tx_execute(rk_runtime *r, uint64_t tx, rk_str q, const rk_sql_value *v, size_t n, uint64_t u,
                            rk_error **e) {
    push(RUN, tx, q, v, n, u);
    return 0;
}
rk_status rk_sql_begin_transaction(rk_runtime *r, uint64_t a, uint64_t ms, rk_str name, uint64_t u, rk_error **e) {
    push(BEGIN, 0, name, 0, 0, u);
    return 0;
}
rk_status rk_sql_tx_commit(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    push(COMMIT, tx, (rk_str){"commit", 6}, 0, 0, u);
    return 0;
}
rk_status rk_sql_tx_rollback(rk_runtime *r, uint64_t tx, uint64_t u, rk_error **e) {
    push(ROLLBACK, tx, (rk_str){"rollback", 8}, 0, 0, u);
    return 0;
}
extern unsigned long long wall_slice_ns;
rk_status rk_runtime_new(size_t w, size_t b, rk_runtime **o, rk_error **e) {
    if (getenv("SLICE"))
        wall_slice_ns = atol(getenv("SLICE"));
    char *k = getenv("KILL");
    die = k ? atol(k) : 0;
    notx = getenv("NOTX") != 0;
    actor = getenv("ACTOR") ?: "waiter";
    pad = atol(getenv("PAD") ?: "0");
    calls = getenv("CALLS") ?: "";
    calls = strdup(calls);
    must((lg = fopen(getenv("LOG"), "a")) != 0, "no LOG");
    must(!sqlite3_open(getenv("DB"), &db), "no DB");
    sqlite3_exec(db, "PRAGMA synchronous=OFF", 0, 0, 0);
    return 0;
}
rk_status rk_actor_ctx_keep_awake_begin(rk_runtime *r, uint64_t a, uint64_t *o, rk_error **e) {
    *o = 1;
    regions++;
    return 0;
}
rk_status rk_region_end(rk_runtime *r, uint64_t g, rk_error **e) {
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
    return 0;
}
rk_status rk_actor_factory_release(rk_runtime *r, uint64_t f, rk_error **e) {
    return 0;
}
rk_status rk_actor_ctx_release(rk_runtime *r, uint64_t a, rk_error **e) {
    return 0;
}
rk_status rk_actor_ctx_broadcast(rk_runtime *r, uint64_t a, rk_str n, rk_bytes b, rk_error **e) {
    return 0;
}
rk_status rk_cancel_token_release(rk_runtime *r, uint64_t t, rk_error **e) {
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
void rk_error_free(rk_error *e) {
}
rk_status rk_sql_tx_release(rk_runtime *r, uint64_t tx, rk_error **e) {
    return 0;
}
