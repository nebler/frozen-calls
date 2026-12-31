#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ahead.h"
#include "answer.h"
#include "clock.h"
#include "images.h"
#include "life.h"
#include "plan.h"
#include "query.h"
#include "row.h"
#include "settings.h"
#include "store.h"
static enum event sent(rk_status s) {
    return s == RK_STATUS_INVALID_ARG ? EV_NEVER : s ? EV_BROKEN : EV_DONE;
}
// The frozen computer as one row in its actor's own database.
static struct buf blob;
size_t large_size;
int too_large(const struct call *k, size_t size) {
    return set.save_most && size > set.save_most && !k->large;
}
const char *large_said(size_t size) {
    static char s[200];
    snprintf(s, sizeof s,
             "the call has to keep %zu bytes to be saved, and this server allows %llu; this step was undone, its earlier "
             "writes stay",
             size, set.save_most);
    return s;
}
void large_warn(size_t size) {
    static u last, more;
    if (!set.save_warn || size < set.save_warn)
        return;
    if (last && now() - last < 1000000000) {
        more++;
        return;
    }
    fprintf(stderr, "one: a call is saved with %zu bytes, and so were %llu large ones since the last such line\n", size,
            more);
    last = now();
    more = 0;
}
// `c`: its computer, or the copy of it that is at the wait already.
static enum event save(struct call *k, const struct comp *c, int answered) {
    struct row r = {k->a->owner,
                    k->id,
                    k->due,
                    c->cpu,
                    k->clock,
                    k->clock_at,
                    answered,
                    (char *)c->c,
                    c->n,
                    k->pend.p,
                    answered ? k->pend.n : 0,
                    c->image,
                    c->frame,
                    c->nframe,
                    .effects = k->effects};
    size_t size = row_size(&r);
    if (too_large(k, size)) {
        large_size = size;
        return EV_LARGE;
    }
    large_warn(size);
    blob.n = 0;
    room(&blob, size);
    row_write(&r, blob.p);
    blob.n = size;
    uint8_t times[NOTED];
    rk_sql_value v[4] = {{.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id},
                         {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->due},
                         {.kind = RK_SQL_BLOB, .bytes = {(const uint8_t *)blob.p, blob.n}},
                         {.kind = RK_SQL_BLOB, .bytes = {times, NOTED}}};
    rk_str q = S("INSERT INTO _frozen (id, due, computer) VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE SET due = "
                 "excluded.due, computer = excluded.computer");
    if (set.admin) {
        u at = wallclock();
        memcpy(times, &k->started, 8);
        memcpy(times + 8, &at, 8);
        memcpy(times + 16, blob.p + blob.n - 8, 8);
        q = S("INSERT INTO _frozen (id, due, computer, noted) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO UPDATE SET due = "
              "excluded.due, computer = excluded.computer, noted = excluded.noted");
    }
    count.saves++;
    count.saved_bytes += blob.n;
    int n = set.admin ? 4 : 3;
    return sent(k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, n, (u)k, 0)
                      : rk_sql_execute(rt, k->a->h, q, v, n, (u)k, 0));
}
#define GONE S("DELETE FROM _frozen WHERE id = ?")
// The call is over. Its row goes, and in the same transaction the reason stays, if it failed.
static rk_status record(struct call *k) {
    rk_sql_value id = {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id};
    if (!k->failed)
        return rk_sql_execute(rt, k->a->h, GONE, &id, 1, (u)k, 0);
    struct rd r = {k->pend.p, 0, k->pend.n};
    rk_str g = rt_(&r), c = rt_(&r), m = rt_(&r);
    char code[200 + 3]; // at most 199 bytes, and the rest of a letter that is cut there
    snprintf(code, sizeof code, "%.*s.%.*s", (int)g.len, g.ptr, (int)c.len, c.ptr);
    size_t n = strlen(code);
    if (n > 199)
        for (n = 199; (code[n] & 0xc0) == 0x80;)
            n--;
    rk_sql_value v[4] = {id,
                         {.kind = RK_SQL_INTEGER, .integer = (int64_t)wallclock()},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)code, n}},
                         {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)m.ptr, m.len}}};
    struct buf said = {0};
    if (k->why.n) {
        raw(&said, m.ptr, m.len);
        raw(&said, ": ", 2);
        raw(&said, k->why.p, k->why.n);
        v[3].bytes = (rk_bytes){(const uint8_t *)said.p, said.n};
    }
    rk_sql_value most = {.kind = RK_SQL_INTEGER, .integer = (int64_t)set.crashed}, copy[2] = {v[1], id};
    rk_sql_statement s[4] = {
        {S("INSERT INTO _frozen_failed (id, at, code, message) VALUES (?, ?, ?, ?) ON CONFLICT (id) DO NOTHING"), v, 4},
        {S("INSERT INTO _frozen_crashed (id, at, computer) SELECT id, ?, computer FROM _frozen WHERE id = ? ON "
           "CONFLICT (id) DO NOTHING"),
         copy, 2},
        {S("DELETE FROM _frozen_crashed WHERE id NOT IN (SELECT id FROM _frozen_crashed ORDER BY at DESC, id DESC "
           "LIMIT ?)"),
         &most, 1}};
    // The copy is worth less than the end: if the storage does not take both, the call ends without it.
    int before = set.crashed && k->crashed && k->failures < 3 ? 3 : 1;
    s[before] = (rk_sql_statement){GONE, &id, 1};
    rk_status bad = rk_sql_execute_batch(rt, k->a->h, s, before + 1, (u)k, 0);
    free(said.p);
    return bad;
}
#ifdef ALARM_STORED // Rivet's library with lab/patches/rivet-alarm-stored.patch
rk_status rk_actor_ctx_wait_alarm_stored(rk_runtime *, uint64_t, uint64_t, rk_error **);
#else
#define rk_actor_ctx_wait_alarm_stored(...) RK_STATUS_ERROR
#endif
enum { TOO_LARGE = 5 }; // packages/inside/door.blood, beside Rivet's own kinds: a number that SQLite has no room for
// The statement in the box, in the transaction of this step if there is one. An event other than EV_DONE means that it
// was not sent, and `ans` says why.
enum event send_statement(struct call *k) {
    struct rd r = {k->c.box, 8, k->c.len};
    rk_error *e = 0;
    rk_str q = rt_(&r);
    u n = rn(&r);
    // Saving a call writes on the same connection after each of its statements, and after a stop the connection is new.
    const char *code;
    char why[400];
    if (!k->id && !k->kept && query_is_transaction(q)) {
        deny(S("wall"), S("no_transactions"),
             S("a call cannot begin or end transactions by itself: the actor's other calls use the same connection, so "
               "their writes would land in it. Put what belongs together into one statement"));
        return EV_WRONG;
    }
    if ((k->id || k->kept) && query_refused(q, &code, why)) {
        deny(S("wall"), (rk_str){code, strlen(code)}, (rk_str){why, strlen(why)});
        return EV_WRONG;
    }
    if (n > 999) {
        deny(S("wall"), S("bad_query"), S("too many values"));
        return EV_WRONG;
    }
    rk_sql_value *v = calloc(n + 1, sizeof *v);
    for (u i = 0; i < n; i++) {
        v[i].kind = (rk_sql_value_kind)rn(&r);
        if (v[i].kind == RK_SQL_INTEGER)
            v[i].integer = rn(&r);
        else if (v[i].kind == RK_SQL_FLOAT) {
            u b = rn(&r);
            memcpy(&v[i].real, &b, 8);
        } else if (v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB) {
            rk_str s = rt_(&r);
            v[i].bytes = (rk_bytes){(const uint8_t *)s.ptr, s.len};
        } else if (v[i].kind != RK_SQL_NULL) { // it is never saved as something else: the program hears of it
            char large[100];
            snprintf(large, sizeof large, "%llu does not fit: SQLite integers end at 9223372036854775807", rn(&r));
            if (v[i].kind == TOO_LARGE) // the words of Rivet's kit
                deny(S("sql"), S("integer_too_large"), (rk_str){large, strlen(large)});
            else
                deny(S("wall"), S("bad_query"), S("a value of a kind that this server does not know"));
            free(v);
            return EV_WRONG;
        }
    }
    rk_status s = k->tx ? rk_sql_tx_execute(rt, k->tx, q, v, n, (u)k, &e)
                        : rk_sql_execute(rt, k->inv ? k->inv : k->a->h, q, v, n, (u)k, &e);
    free(v);
    if (!s)
        return EV_DONE;
    deny_with(e);
    return s == RK_STATUS_INVALID_ARG ? EV_WRONG : EV_BROKEN;
}
enum event store_send(struct call *k, enum place p) {
    enum event e = EV_DONE;
    rk_status s = 0;
    rk_sql_value id = {.kind = RK_SQL_INTEGER, .integer = (int64_t)k->id};
    if (p == AT_BEGIN)
        s = rk_sql_begin_transaction(rt, k->inv ? k->inv : k->a->h, 0, S("step"), (u)k, 0);
    else if (p == AT_STATEMENT || p == AT_DIRECT || p == AT_READ) {
        k->plan = 0;
        e = *(u *)k->c.box == PLAN ? plan_send(k) : send_statement(k);
        k->pend.n = 0;
        raw(&k->pend, ans.p, ans.n);
    } else if (p == AT_UNDO)
        s = rk_sql_tx_rollback(rt, k->tx, (u)k, 0);
    else if (p == AT_SAVE) {
        int ends = set.join_end && k->saved; // docs/ending.md
        k->ends = ends || set.join_wait ? look_ahead(k, ends, set.join_wait) : 0;
        if (k->ends == ENDS)
            s = rk_sql_tx_execute(rt, k->tx, GONE, &id, 1, (u)k, 0);
        else if (k->ends == RESTS) { // docs/join-wait.md
            frozen(k, 1);
            e = save(k, &k->ahead, 0);
            if (e == EV_LARGE) { // the write may still fit without the wait
                k->ends = 0;
                k->due = wallclock();
                ahead_drop(k);
                frozen(k, 1);
                e = save(k, &k->c, 1);
            }
        } else
            e = save(k, &k->c, 1);
    } else if (p == AT_SAVE_WAIT || p == AT_SAVE_SEND || p == AT_SAVE_REFUSED)
        e = save(k, &k->c, p == AT_SAVE_WAIT ? 0 : p == AT_SAVE_SEND ? 2 : 1);
    else if (p == AT_COMMIT) {
        if (k->plan)
            k->a->planned++;
        s = rk_sql_tx_commit(rt, k->tx, (u)k, 0);
    } else if (p == AT_READ_BACK)
        s = rk_sql_execute(rt, k->a->h, S(set.admin ? "SELECT id, due, computer, noted FROM _frozen WHERE id = ?"
                                       : "SELECT id, due, computer FROM _frozen WHERE id = ?"),
                           &id, 1, (u)k, 0);
    else if (p == AT_RECORD)
        s = record(k);
    else if (p == AT_WAKE_UP || p == AT_WAKE_UP_AGAIN || p == AT_BEAT)
        s = rk_cron_every(rt, k->a->h, S(WAKE_UP), (int64_t)plan_beat(k->a), S(WAKE_UP), (rk_bytes){0}, true, 0, (u)k,
                          0);
    else if (p == AT_ALARM_STORED)
        s = rk_actor_ctx_wait_alarm_stored(rt, k->a->h, (u)k, 0);
    else if (p == AT_EARLIEST)
        e = plan_earliest(k);
    else if (p == AT_SLOWER)
        s = rk_cron_every(rt, k->a->h, S(WAKE_UP), (int64_t)plan_period(k->due, wallclock(), set.slow_ms), S(WAKE_UP),
                          (rk_bytes){0}, true, 0, (u)k, 0);
    else if (p == AT_NO_WAKE_UP)
        s = rk_cron_delete(rt, k->a->h, S(WAKE_UP), (u)k, 0);
    else if (p == AT_LOAD) {
        rk_sql_value page[2] = {{.kind = RK_SQL_INTEGER, .integer = (int64_t)k->a->last},
                                {.kind = RK_SQL_INTEGER, .integer = (int64_t)set.page}};
        s = rk_sql_execute(rt, k->a->h, S(set.admin ? "SELECT id, due, computer, noted FROM _frozen WHERE id > ? ORDER BY id LIMIT ?"
                                       : "SELECT id, due, computer FROM _frozen WHERE id > ? ORDER BY id LIMIT ?"),
                           page, 2, (u)k, 0);
    }
    return s ? sent(s) : e;
}
#define IS(s, w) ((s).len == strlen(w) && !memcmp((s).ptr, w, (s).len))
int not_tried(const rk_completion *c) {
    if (c->status != RK_STATUS_ERROR || !c->error)
        return 0;
    rk_str g = rk_error_group(c->error), d = rk_error_code(c->error);
    return IS(g, "sqlite") && (IS(d, "storage_overloaded") || IS(d, "storage_timeout") || IS(d, "writer_busy")) ||
           IS(g, "actor") && IS(d, "overloaded");
}
int not_taken(const rk_completion *c) {
    return c->status == RK_STATUS_ERROR && c->error && IS(rk_error_group(c->error), "sqlite") &&
           IS(rk_error_code(c->error), "transaction_queue_full");
}
static int ends_with(rk_str s, const char *end) {
    size_t n = strlen(end);
    return s.len >= n && !memcmp(s.ptr + s.len - n, end, n);
}
// SQLite could not read or write a page: the storage's failure, though Rivet has no code of its own for it. As in
// commit_refused only the end counts: the actor's key stands in this text, and callers choose that.
static int page_failed(const rk_completion *c) {
    rk_str why = rk_error_metadata_json(c->error);
    return IS(rk_error_group(c->error), "core") && IS(rk_error_code(c->error), "internal_error") &&
           (ends_with(why, ": disk I/O error\"}") ||
            // The engine did not send a page in time. The actor lives on, and its next statements may work.
            ends_with(why, "sqlite storage get_pages timed out before storage answered\"}"));
}
// What the storage says about a request, sorted into the statement's own mistakes and failures of the storage. An error
// this list does not know counts as the statement's: undoing it then shows whether the storage still works.
enum event store_event(const rk_completion *c, enum place at) {
    if (!c->status)
        return EV_DONE;
    if (!c->error || c->status != RK_STATUS_ERROR)
        return EV_BROKEN;
    rk_str g = rk_error_group(c->error), d = rk_error_code(c->error);
    if (at == AT_COMMIT)
        return commit_refused(c) ? EV_WRONG : EV_BROKEN;
    if (at == AT_STATEMENT || at == AT_SAVE)
        if (IS(g, "sqlite") && IS(d, "transaction_expired"))
            return EV_EXPIRED;
    int too_large = IS(g, "sqlite") && IS(d, "transaction_too_large");
    if (at == AT_STATEMENT)
        return page_failed(c) || IS(g, "actor") ||
                       IS(g, "sqlite") && !too_large && !IS(d, "remote_execution_failed") &&
                           !IS(d, "invalid_bind_parameter")
                   ? EV_BROKEN
                   : EV_WRONG;
    return at == AT_SAVE && too_large ? EV_WRONG : EV_BROKEN;
}
// Only the end of the reason counts. The text before it holds the actor's key, and callers choose that.
const char *commit_refused(const rk_completion *c) {
    static const struct {
        const char *end, *says;
    } known[] = {
        {": FOREIGN KEY constraint failed\"}",
         "the database refused to commit this write: a deferred foreign key is broken; nothing of it is there"},
        // The numbers in this one are settings of Rivet's library, so they are left out.
        {", so it only runs while the database's in-use pages fit under this limit\"}",
         "the database refused to commit this write: it changes more than one commit can hold; nothing of it is there; "
         "split it into smaller ones"},
    };
    if (!c->error || c->status != RK_STATUS_ERROR)
        return 0;
    rk_str g = rk_error_group(c->error), d = rk_error_code(c->error), why = rk_error_metadata_json(c->error);
    // Rivet has ended it by itself, and nothing of it is stored (tests/real/RESULTS.md).
    if (IS(g, "sqlite") && IS(d, "transaction_expired"))
        return "the write was not carried out: its transaction took longer than Rivet allows, which is a minute; "
               "nothing of it is there; split it into smaller ones";
    if (!IS(g, "core") || !IS(d, "internal_error"))
        return 0;
    for (int i = 0; i < 2; i++)
        if (ends_with(why, known[i].end))
            return known[i].says;
    return 0;
}
void noted(const rk_sql_value *v, u *started, u *saved) {
    *started = *saved = 0;
    if (v[3].kind != RK_SQL_BLOB || v[3].bytes.len != NOTED)
        return;
    memcpy(started, v[3].bytes.ptr, 8);
    if (v[2].kind == RK_SQL_BLOB && v[2].bytes.len >= 8 &&
        !memcmp(v[3].bytes.ptr + 16, v[2].bytes.ptr + v[2].bytes.len - 8, 8))
        memcpy(saved, v[3].bytes.ptr + 8, 8);
}
const char *row_judge(const struct actor *a, const rk_sql_value *v, struct row *r) {
    *r = (struct row){
        .owner = a->owner, .id = (u)v[0].integer, .due = (u)v[1].integer, .takes_frames = 1, .takes_effects = 1};
    const void *p = v[2].bytes.ptr;
    size_t n = v[2].bytes.len;
    const char *why = v[0].integer <= 0 || v[1].kind != RK_SQL_INTEGER || v[1].integer < 0 ? "number"
                      : v[2].kind != RK_SQL_BLOB ? "not_bytes"
                                                 : row_read(p, n, MOST_CPU_NS, r);
    if (why && !strcmp(why, "other_build") && images_get(row_image(p, n)))
        why = row_read(p, n, MOST_CPU_NS, r);
    return why;
}
const char *from_row(struct call *k, const rk_sql_value *v) {
    struct row r;
    const char *why = row_judge(k->a, v, &r);
    const void *p = v[2].bytes.ptr;
    size_t n = v[2].bytes.len;
    if (why) { // the caller decides what becomes of it
        count.refused++;
        if (!strcmp(why, "other_build") || !strcmp(why, "format"))
            leaves(k->a, (u)v[0].integer, row_image(p, n));
        else if (row_stays(why) && strcmp(why, "other_namespace") && strcmp(why, "other_actor")) // it is this actor's
            leaves(k->a, (u)v[0].integer, 0);
        fprintf(stderr, "one: refused a saved call: %s (number %lld)\n", why, (long long)v[0].integer);
        return why;
    }
    wall_drop(&k->c);
    ahead_drop(k);
    k->id = v[0].integer;
    k->due = v[1].integer;
    k->saved = 1;
    k->large = set.save_most && n > set.save_most;
    k->ends = 0;
    k->c.cpu = r.cpu;
    k->c.image = r.image;
    k->clock = r.clock;
    k->effects = r.effects;
    k->planning = 0;
    k->reads = 0;
    k->sending = r.answered == 2;
    k->clock_at = r.clock_at;
    k->clock_up = 0;
    if (set.admin) {
        u saved;
        noted(v, &k->started, &saved);
    }
    k->c.n = k->c.cap = r.n;
    k->c.c = malloc(r.n * sizeof(struct chg) + 1);
    memcpy(k->c.c, r.change, r.n * sizeof(struct chg));
    if (r.frame) {
        k->c.nframe = r.nframe;
        k->c.frame = malloc(r.nframe + 1);
        memcpy(k->c.frame, r.frame, r.nframe);
    }
    k->c.state = W_DOOR;
    k->pend.n = 0;
    if (r.answered)
        raw(&k->pend, r.answer, r.len);
    return 0;
}
