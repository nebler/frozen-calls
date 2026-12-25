// A server for lab/commits.py that does nothing but save: how long does Rivet take for one commit? No runner, no Blood.
// Actor "commits". Action "run" with the text "MODE COUNT BYTES TOGETHER": COUNT saves of a row of BYTES, one after the other. The first starts when TOGETHER actions have arrived.
//   MODE 0: nothing is saved, the answer comes at once. 1: one statement, its own commit. 2: begin, two statements, commit, each a request of its own. 3: the same two statements as one batch.
// The answer is a text: for each save the microseconds of its steps, "a,b,c,d;", then the bytes read back.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "rivetkit.h"
#define S(x) ((rk_str){x, strlen(x)})
#define CK(x) do { rk_error *e = 0; rk_status s_ = (x); if (s_) { rk_str m = e ? rk_error_message(e) : S(""); fprintf(stderr, "line %d: status %d %.*s\n", __LINE__, s_, (int)m.len, m.ptr); exit(1); } } while (0)

struct job { uint64_t ctx, inv, reply, cancel, conn, tx; int mode, left, n, bytes, together, step; long t; char *out; size_t len; struct job *next; };
static rk_runtime *rt;
static struct job *waiting;
static int nwaiting;
static char blob[65536];
static const char *ROW = "INSERT INTO rows (id, body) VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET body = excluded.body", *EVENT = "UPDATE total SET n = n + 1";

static long us(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec * 1000000L + t.tv_nsec / 1000; }
static rk_sql_value body(struct job *j) { return (rk_sql_value){.kind = RK_SQL_BLOB, .bytes = {(uint8_t *)blob, j->bytes}}; }

static void answer(struct job *j) {
    uint8_t *b = malloc(j->len + 5);
    b[0] = 0x7a, b[1] = j->len >> 24, b[2] = j->len >> 16, b[3] = j->len >> 8, b[4] = j->len;    // CBOR: a text
    memcpy(b + 5, j->out, j->len);
    CK(rk_reply_bytes(rt, j->reply, (rk_bytes){b, j->len + 5}, &e));
    if (j->inv) CK(rk_actor_ctx_release(rt, j->inv, &e));
    if (j->cancel) CK(rk_cancel_token_release(rt, j->cancel, &e));
    if (j->conn) CK(rk_conn_release(rt, j->conn, &e));
    free(b), free(j->out), free(j);
}
static void save(struct job *j) {    // the next save, or the check at the end
    rk_sql_value v = body(j);
    j->t = us();
    if (!j->left) { j->step = 9; CK(rk_sql_execute(rt, j->ctx, S("SELECT (SELECT n FROM total), (SELECT count(*) FROM rows)"), 0, 0, (uint64_t)j, &e)); return; }
    j->left--, j->step = 0, memcpy(blob, &j->left, sizeof j->left);
    if (j->mode == 1) CK(rk_sql_execute(rt, j->ctx, S(EVENT), 0, 0, (uint64_t)j, &e));
    else if (j->mode == 2) CK(rk_sql_begin_transaction(rt, j->ctx, 0, S(""), (uint64_t)j, &e));
    else CK(rk_sql_execute_batch(rt, j->ctx, (rk_sql_statement[]){{S(EVENT)}, {S(ROW), &v, 1}}, 2, (uint64_t)j, &e));
}
static void done(struct job *j, const rk_completion *c) {
    if (c->status) {    // an error is an answer; the driver counts it
        rk_str m = rk_error_message(c->error);
        j->len = snprintf(j->out, 300, "error at step %d: %.*s", j->step, (int)(m.len > 200 ? 200 : m.len), m.ptr);
        answer(j);
        return;
    }
    const rk_op_result *r = c->payload;
    if (j->step == 9) {
        j->len += sprintf(j->out + j->len, "=%lld,%lld", (long long)r->sql->cells[0].integer, (long long)r->sql->cells[1].integer);
        answer(j);
        return;
    }
    long t = us();
    int last = j->mode == 2 ? 3 : 0;
    j->len += sprintf(j->out + j->len, "%ld%c", t - j->t, j->step == last ? ';' : ',');
    j->t = t;
    if (j->step++ == last) { save(j); return; }
    rk_sql_value v = body(j);
    if (j->step == 1) j->tx = r->handle, ({ CK(rk_sql_tx_execute(rt, j->tx, S(EVENT), 0, 0, (uint64_t)j, &e)); });
    else if (j->step == 2) CK(rk_sql_tx_execute(rt, j->tx, S(ROW), &v, 1, (uint64_t)j, &e));
    else CK(rk_sql_tx_commit(rt, j->tx, (uint64_t)j, &e));
}
static void action(const rk_completion *c) {
    const rk_ev_action *a = c->payload;
    struct job *j = calloc(1, sizeof *j);
    j->ctx = c->invocation ?: c->actor, j->inv = c->invocation, j->reply = c->reply, j->cancel = c->cancel, j->conn = a->conn;
    char t[128] = "";    // the arguments: a list with one text
    for (size_t i = 0, n = 0; i < a->args.len && n < sizeof t - 1; i++) if (a->args.ptr[i] == ' ' || (a->args.ptr[i] >= '0' && a->args.ptr[i] <= '9' && i > 1)) t[n++] = a->args.ptr[i];
    // the length of the text can look like a digit: the driver starts the text with a space and nothing before it counts
    char *p = strchr(t, ' ');
    if (!p || sscanf(p, "%d %d %d %d", &j->mode, &j->n, &j->bytes, &j->together) != 4 || j->n > 100000 || j->bytes < 8 || j->bytes > (int)sizeof blob) { fprintf(stderr, "arguments: %s\n", t); exit(1); }
    j->left = j->n, j->out = malloc(400 + 64 * (size_t)j->n), j->out[0] = 0;
    if (!j->mode) { answer(j); return; }
    j->next = waiting, waiting = j;
    if (++nwaiting < j->together) return;
    for (struct job *w = waiting, *n; w; w = n) n = w->next, save(w);
    waiting = 0, nwaiting = 0;
}

int main(void) {
    rk_error *e = 0;
    uint64_t cq, factory, reg;
    setvbuf(stdout, 0, _IOLBF, 0);
    rk_tracing_init(S("warn"), RK_TRACING_FORMAT_TEXT);
    for (size_t i = 0; i < sizeof blob; i++) blob[i] = i * 2654435761u >> 24;    // LZ4 finds little in it
    CK(rk_runtime_new(0, 0, &rt, &e));
    CK(rk_cq_new(rt, 8192, &cq, &e));
    rk_str names[] = {S("run")};
    rk_actor_config f = {.has_database = true, .state_save_interval_ms = -1, .create_state_timeout_ms = -1, .on_create_timeout_ms = -1, .create_vars_timeout_ms = -1, .create_conn_state_timeout_ms = -1,
        .on_before_connect_timeout_ms = -1, .on_connect_timeout_ms = -1, .on_migrate_timeout_ms = -1, .on_wake_timeout_ms = -1, .on_before_actor_start_timeout_ms = -1, .action_timeout_ms = 120000, .on_request_timeout_ms = -1,
        .sleep_timeout_ms = 600000, .sleep_grace_period_ms = -1, .connection_liveness_timeout_ms = -1, .connection_liveness_interval_ms = -1, .max_queue_size = -1, .max_schedules = -1, .max_queue_message_size = -1,
        .max_incoming_message_size = -1, .max_outgoing_message_size = -1, .actions = names, .action_count = 1, .tracing_sampler = -1};
    CK(rk_actor_factory_new(rt, cq, &f, RK_CALLBACK_ON_CREATE | RK_CALLBACK_ACTION, &factory, &e));
    CK(rk_registry_new(rt, cq, &reg, &e));
    CK(rk_registry_register(rt, reg, S("commits"), factory, &e));
    CK(rk_registry_serve(rt, reg, 0, 1, &e));
    CK(rk_registry_wait_ready(rt, reg, 2, &e));
    for (;;) {
        rk_completion b[64];
        size_t n = 0;
        uint64_t batch = 0;
        CK(rk_cq_wait(rt, cq, b, 64, 1000, &n, &batch, &e));
        if (!n) continue;
        for (size_t i = 0; i < n; i++) {
            rk_completion *c = b + i;
            if (c->kind == RK_EV_ON_CREATE) CK(rk_sql_exec(rt, c->actor, S("CREATE TABLE rows (id INTEGER PRIMARY KEY, body BLOB); CREATE TABLE total (n INTEGER); INSERT INTO total VALUES (0);"), c->reply << 1 | 1, &e));
            else if (c->kind == RK_EV_ACTION) action(c);
            else if (c->kind == RK_EV_OP_COMPLETE && c->user_data & 1) {    // the tables are there
                if (c->user_data >> 1) { CK(c->status); CK(rk_reply_unit(rt, c->user_data >> 1, &e)); }
            } else if (c->kind == RK_EV_OP_COMPLETE && c->user_data > 2) done((struct job *)c->user_data, c);
            else if (c->kind == RK_EV_REGISTRY) {
                const rk_ev_registry *r = c->payload;
                CK(c->status);
                if (r->event == RK_REGISTRY_READY) puts("ready");
                if (r->event == RK_REGISTRY_SERVE_ENDED) return 0;
            } else if (c->kind == RK_EV_ACTOR_ENDED) CK(rk_actor_ctx_release(rt, c->actor, &e));
            else if (c->reply) CK(rk_reply_unit(rt, c->reply, &e));
        }
        CK(rk_cq_release(rt, cq, batch, &e));
    }
}
