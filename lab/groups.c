// A server for lab/groups.py that does with Rivet's own transactions what it is told, step by step, and writes down what it hears. No runner, no Blood.
// Actor "groups". Action "do" with a text: NAME;STEP;STEP;... The steps run one after the other; other actions of the actor run beside them. A step that fails is noted, and the next one runs all the same.
//   begin MS       rk_sql_begin_transaction with that limit (0: Rivet's own)      commit, rollback, release      of the transaction that this action has opened
//   x SQL          a statement in the transaction                                 r SQL    a statement outside it
//   many N BYTES   N inserts of BYTES in the transaction, up to the first that fails; each says nothing, the end says how many
//   par N SQL      N statements outside it, sent at once; the end says what they heard
//   wait MS        cron MS   the repeating job "beat", which writes a row (beats) outside of any transaction        uncron
//   stop           asks Rivet to end the actor with an error
//   reply          the caller gets its answer now, not at the end                 die      the process kills itself
// Every step is a line of JSON on stdout: at (ms, this machine's clock), job, step, what, ms (how long), status, error (group.code), text, rows, changes.
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "rivetkit.h"
#define S(x) ((rk_str){x, strlen(x)})
#define CK(x) do { rk_error *e = 0; rk_status s_ = (x); if (s_) { rk_str m = e ? rk_error_message(e) : S(""); fprintf(stderr, "line %d: status %d %.*s\n", __LINE__, s_, (int)m.len, m.ptr); exit(1); } } while (0)
struct job { uint64_t actor, ctx, inv, reply, cancel, conn, tx; char *text, *at, name[64], what[200]; int step, left, sent, bad; double t, until, t0; char first[300]; struct job *next; };
struct beat { uint64_t reply, inv, cancel, conn; double t; };
static rk_runtime *rt;
static struct job *resting;
static volatile sig_atomic_t leave;
static void on_term(int s) { leave = 1; }
static double now(void) { struct timespec t; clock_gettime(CLOCK_REALTIME, &t); return t.tv_sec * 1e3 + t.tv_nsec / 1e6; }

static void esc(char *o, size_t cap, const char *s, size_t n) {
    size_t j = 0;
    for (size_t i = 0; i < n && j + 8 < cap; i++) { unsigned char c = s[i]; if (c == '"' || c == '\\') o[j++] = '\\', o[j++] = c; else if (c < 32 || c > 126) j += snprintf(o + j, cap - j, "\\u%04x", c); else o[j++] = c; }
    o[j] = 0;
}
static void line(const char *job, int step, const char *what, double t, int status, const rk_error *e, const char *rows, long changes) {
    char w[400], m[900] = "", d[4000] = "", r[900]; rk_str g = e ? rk_error_group(e) : S(""), c = e ? rk_error_code(e) : S("");
    esc(w, sizeof w, what, strlen(what)); esc(r, sizeof r, rows, strlen(rows)); if (e) { rk_str s = rk_error_message(e); esc(m, sizeof m, s.ptr, s.len); s = rk_error_metadata_json(e); esc(d, sizeof d, s.ptr, s.len); }
    printf("{\"at\":%.1f,\"job\":\"%s\",\"step\":%d,\"what\":\"%s\",\"ms\":%.1f,\"status\":%d,\"error\":\"%.*s%s%.*s\",\"text\":\"%s\",\"more\":\"%s\",\"rows\":\"%s\",\"changes\":%ld}\n", now(), job, step, w, now() - t, status, (int)g.len, g.ptr, g.len ? "." : "", (int)c.len, c.ptr, m, d, r, changes);
}
static void answer(struct job *j) {
    if (!j->reply) return;
    rk_error *e = 0;
    if (rk_reply_bytes(rt, j->reply, (rk_bytes){(uint8_t *)"\x64" "done", 5}, &e)) fprintf(stderr, "%s: the answer was refused\n", j->name);
    j->reply = 0;
}
static void next(struct job *j);
static void over(struct job *j) {
    answer(j);
    line(j->name, j->step, "end", j->t0, 0, 0, "", 0);
    rk_error *e = 0;
    if (j->tx) rk_sql_tx_release(rt, j->tx, &e);
    if (j->inv) rk_actor_ctx_release(rt, j->inv, &e);
    if (j->cancel) rk_cancel_token_release(rt, j->cancel, &e);
    if (j->conn) rk_conn_release(rt, j->conn, &e);
    free(j->text), free(j);
}
static rk_status insert(struct job *j, rk_error **e) {    // "many N BYTES": bytes that LZ4 cannot shorten
    static uint8_t b[1 << 20]; static uint64_t x = 88172645463325252ull; int n = 0; sscanf(j->what, "many %*d %d", &n); if (n > (int)sizeof b) n = sizeof b;
    for (int i = 0; i + 8 <= n; i += 8) x ^= x << 13, x ^= x >> 7, x ^= x << 17, memcpy(b + i, &x, 8);
    rk_sql_value v = {.kind = RK_SQL_BLOB, .bytes = {b, n}};
    return rk_sql_tx_execute(rt, j->tx, S("INSERT INTO big (body) VALUES (?)"), &v, 1, (uint64_t)j, e);
}
static void next(struct job *j) {
    for (;;) {
        if (!j->at) { over(j); return; }
        char *s = j->at, *end = strchr(s, ';'); j->at = end ? end + 1 : 0; if (end) *end = 0;
        snprintf(j->what, sizeof j->what, "%s", s); j->step++; j->t = now(); j->left = 0;
        rk_error *e = 0; rk_status r = 0; uint64_t u = (uint64_t)j; int n = 0;
        if (!strncmp(s, "begin ", 6)) r = rk_sql_begin_transaction(rt, j->ctx, atoi(s + 6), S("group"), u, &e);
        else if (!strncmp(s, "x ", 2)) r = rk_sql_tx_execute(rt, j->tx, S(s + 2), 0, 0, u, &e);
        else if (!strncmp(s, "r ", 2)) r = rk_sql_execute(rt, j->ctx, S(s + 2), 0, 0, u, &e);
        else if (!strncmp(s, "many ", 5)) j->left = atoi(s + 5), j->sent = 1, r = insert(j, &e);
        else if (sscanf(s, "par %d %n", &j->left, &n) == 1) {
            j->sent = j->left, j->bad = 0, *j->first = 0; int all = j->left; char *q = s + n;
            for (int i = 0; i < all; i++) if ((r = rk_sql_execute(rt, j->ctx, S(q), 0, 0, u, &e))) j->left--, j->bad++;
            if (j->left) return;
        } else if (!strcmp(s, "commit")) r = rk_sql_tx_commit(rt, j->tx, u, &e);
        else if (!strcmp(s, "rollback")) r = rk_sql_tx_rollback(rt, j->tx, u, &e);
        else if (!strncmp(s, "cron ", 5)) r = rk_cron_every(rt, j->actor, S("beat"), atoi(s + 5), S("beat"), (rk_bytes){0}, true, 0, u, &e);
        else if (!strcmp(s, "uncron")) r = rk_cron_delete(rt, j->actor, S("beat"), u, &e);
        else if (!strncmp(s, "wait ", 5)) { j->until = now() + atoi(s + 5); j->next = resting, resting = j; return; }
        else if (!strcmp(s, "release")) { r = rk_sql_tx_release(rt, j->tx, &e); j->tx = 0; line(j->name, j->step, j->what, j->t, r, e, "", 0); continue; }
        else if (!strcmp(s, "reply")) { answer(j); line(j->name, j->step, j->what, j->t, 0, 0, "", 0); continue; }
        else if (!strcmp(s, "stop")) { r = rk_actor_ctx_stop_with_error(rt, j->actor, S("asked to stop"), &e); line(j->name, j->step, j->what, j->t, r, e, "", 0); continue; }
        else if (!strcmp(s, "die")) { line(j->name, j->step, j->what, j->t, 0, 0, "", 0); kill(getpid(), SIGKILL); }
        else { line(j->name, j->step, "no such step", j->t, -1, 0, s, 0); continue; }
        if (!r) return;
        line(j->name, j->step, j->what, j->t, r, e, "refused at once", 0);    // and the next step
    }
}
static void done(struct job *j, const rk_completion *c) {
    char rows[800] = ""; size_t n = 0; long changes = 0; const rk_op_result *o = c->payload; rk_error *e = 0;
    if (!strncmp(j->what, "par ", 4)) {
        if (c->status) { j->bad++; if (!*j->first) { rk_str g = rk_error_group(c->error), d = rk_error_code(c->error); snprintf(j->first, sizeof j->first, "%.*s.%.*s after %.0f ms", (int)g.len, g.ptr, (int)d.len, d.ptr, now() - j->t); } }
        if (--j->left) return;
        snprintf(rows, sizeof rows, "%d sent, %d failed%s%s", j->sent, j->bad, j->bad ? ", the first: " : "", j->first); line(j->name, j->step, j->what, j->t, 0, 0, rows, 0); next(j); return;
    }
    if (!strncmp(j->what, "many ", 5)) {
        if (!c->status && j->sent < j->left && !insert(j, &e)) { j->sent++; return; }
        snprintf(rows, sizeof rows, "%d were sent, the last %s", j->sent, c->status ? "failed" : "worked"); line(j->name, j->step, j->what, j->t, c->status, c->error, rows, 0); next(j); return;
    }
    if (!c->status && !strncmp(j->what, "begin", 5)) j->tx = o->handle;
    if (!c->status && o && (*j->what == 'x' || *j->what == 'r' && j->what[1] == ' ') && o->sql) {
        const rk_sql_result *r = o->sql; changes = r->changes;
        for (size_t i = 0; i < r->row_count * r->column_count && n + 60 < sizeof rows; i++) {
            const rk_sql_value *v = r->cells + i;
            if (v->kind == RK_SQL_INTEGER) n += snprintf(rows + n, sizeof rows - n, "%lld ", (long long)v->integer); else if (v->kind == RK_SQL_TEXT) n += snprintf(rows + n, sizeof rows - n, "%.*s ", (int)(v->bytes.len > 40 ? 40 : v->bytes.len), v->bytes.ptr); else n += snprintf(rows + n, sizeof rows - n, "? ");
        }
    }
    line(j->name, j->step, j->what, j->t, c->status, c->error, rows, changes); next(j);
}
static void action(const rk_completion *c) {
    const rk_ev_action *a = c->payload;
    if (a->name.len == 4 && !memcmp(a->name.ptr, "beat", 4)) {
        struct beat *b = calloc(1, sizeof *b); *b = (struct beat){c->reply, c->invocation, c->cancel, a->conn, now()}; rk_error *e = 0;
        line("beat", 0, "fires", b->t, 0, 0, "", 0);
        if (rk_sql_execute(rt, c->actor, S("INSERT INTO beats (at) VALUES (CAST(unixepoch('subsec') * 1000 AS INTEGER))"), 0, 0, (uint64_t)b | 2, &e)) line("beat", 1, "write", b->t, -1, e, "refused at once", 0);
        return;
    }
    struct job *j = calloc(1, sizeof *j); const uint8_t *p = a->args.ptr; size_t i = 1, n = 0;    // [text]
    if (p[i] >= 0x60 && p[i] < 0x78) n = p[i++] - 0x60; else if (p[i] == 0x78) n = p[i + 1], i += 2; else if (p[i] == 0x79) n = p[i + 1] << 8 | p[i + 2], i += 3; else exit(9);
    j->actor = c->actor, j->ctx = c->invocation ?: c->actor, j->inv = c->invocation, j->reply = c->reply, j->cancel = c->cancel, j->conn = a->conn, j->t0 = now();
    j->text = malloc(n + 1), memcpy(j->text, p + i, n), j->text[n] = 0; j->at = strchr(j->text, ';'); if (j->at) *j->at++ = 0;
    snprintf(j->name, sizeof j->name, "%s", j->text); next(j);
}
int main(void) {
    rk_error *e = 0; uint64_t cq, factory, reg; int told = 0;
    setvbuf(stdout, 0, _IOLBF, 0); signal(SIGTERM, on_term); rk_tracing_init(S("warn"), RK_TRACING_FORMAT_TEXT);
    CK(rk_runtime_new(0, 0, &rt, &e)); CK(rk_cq_new(rt, 8192, &cq, &e));
    rk_str names[] = {S("do"), S("beat")};
    rk_actor_config f = {.has_database = true, .state_save_interval_ms = -1, .create_state_timeout_ms = -1, .on_create_timeout_ms = -1, .create_vars_timeout_ms = -1, .create_conn_state_timeout_ms = -1,
        .on_before_connect_timeout_ms = -1, .on_connect_timeout_ms = -1, .on_migrate_timeout_ms = -1, .on_wake_timeout_ms = -1, .on_before_actor_start_timeout_ms = -1, .action_timeout_ms = 180000, .on_request_timeout_ms = -1,
        .sleep_timeout_ms = atoi(getenv("SLEEP_MS") ?: "600000"), .sleep_grace_period_ms = -1, .connection_liveness_timeout_ms = -1, .connection_liveness_interval_ms = -1, .max_queue_size = -1, .max_schedules = -1, .max_queue_message_size = -1,
        .max_incoming_message_size = -1, .max_outgoing_message_size = -1, .actions = names, .action_count = 2, .tracing_sampler = -1};
    CK(rk_actor_factory_new(rt, cq, &f, RK_CALLBACK_ON_CREATE | RK_CALLBACK_ACTION, &factory, &e));
    CK(rk_registry_new(rt, cq, &reg, &e)); CK(rk_registry_register(rt, reg, S("groups"), factory, &e)); CK(rk_registry_serve(rt, reg, 0, 1, &e)); CK(rk_registry_wait_ready(rt, reg, 2, &e));
    for (;;) {
        rk_completion b[64]; size_t n = 0; uint64_t batch = 0;
        if (leave && !told) told = 1, line("server", 0, "is told to leave", now(), 0, 0, "", 0), rk_registry_shutdown(rt, reg, 4, 0);
        CK(rk_cq_wait(rt, cq, b, 64, 5, &n, &batch, &e));
        for (struct job **p = &resting; *p;) { struct job *j = *p; if (j->until > now()) { p = &j->next; continue; } *p = j->next; line(j->name, j->step, j->what, j->t, 0, 0, "", 0); next(j); p = &resting; }
        if (!n) continue;
        for (size_t i = 0; i < n; i++) {
            rk_completion *c = b + i;
            if (c->kind == RK_EV_ON_CREATE) { line("actor", 0, "is created", now(), 0, 0, "", 0); CK(rk_sql_exec(rt, c->actor, S("CREATE TABLE IF NOT EXISTS rows (n INTEGER PRIMARY KEY); CREATE TABLE IF NOT EXISTS beats (at INTEGER); CREATE TABLE IF NOT EXISTS big (body BLOB); CREATE TABLE IF NOT EXISTS parent (id INTEGER PRIMARY KEY); "
                "CREATE TABLE IF NOT EXISTS child (p INTEGER REFERENCES parent (id) DEFERRABLE INITIALLY DEFERRED); CREATE TABLE IF NOT EXISTS t (n INTEGER PRIMARY KEY); CREATE TRIGGER IF NOT EXISTS undo BEFORE INSERT ON t WHEN new.n = 666 BEGIN SELECT RAISE(ROLLBACK, 'undone by a trigger'); END;"), c->reply << 2 | 1, &e)); }
            else if (c->kind == RK_EV_ACTION) action(c);
            else if (c->kind == RK_EV_OP_COMPLETE && (c->user_data & 3) == 1) { CK(c->status); CK(rk_reply_unit(rt, c->user_data >> 2, &e)); }    // the tables are there
            else if (c->kind == RK_EV_OP_COMPLETE && (c->user_data & 3) == 2 && c->user_data > 4) {
                struct beat *t = (struct beat *)(c->user_data & ~3ull); line("beat", 1, "write", t->t, c->status, c->error, "", 0); rk_reply_bytes(rt, t->reply, (rk_bytes){(uint8_t *)"\x64" "done", 5}, &e);
                if (t->inv) rk_actor_ctx_release(rt, t->inv, &e); if (t->cancel) rk_cancel_token_release(rt, t->cancel, &e); if (t->conn) rk_conn_release(rt, t->conn, &e); free(t);
            } else if (c->kind == RK_EV_OP_COMPLETE && c->user_data > 4) done((struct job *)c->user_data, c);
            else if (c->kind == RK_EV_REGISTRY) {
                const rk_ev_registry *r = c->payload; CK(c->status);
                if (r->event == RK_REGISTRY_READY) puts("ready");
                if (r->event == RK_REGISTRY_SERVE_ENDED) { line("server", 0, "has left", now(), 0, 0, "", 0); return 0; }
            } else if (c->kind == RK_EV_ACTOR_STARTING || c->kind == RK_EV_ACTOR_ABORTED || c->kind == RK_EV_ACTOR_ENDED) {
                line("actor", 0, c->kind == RK_EV_ACTOR_STARTING ? "starts" : c->kind == RK_EV_ACTOR_ABORTED ? "is told to stop" : "has ended", now(), c->status, c->error, "", 0);
                if (c->kind == RK_EV_ACTOR_ENDED) rk_actor_ctx_release(rt, c->actor, &e); else if (c->reply) rk_reply_unit(rt, c->reply, &e);
            } else if (c->reply) CK(rk_reply_unit(rt, c->reply, &e));
        }
        CK(rk_cq_release(rt, cq, batch, &e));
    }
}
