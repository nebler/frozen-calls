#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "admin.h"
#include "dispatch.h"
#include "images.h"
#include "life.h"
#include "settings.h"
#include "store.h"
#include "walls/sha256.h"
#include "../calls/calls.h"
#include "../calls/cbor.h"
#include "../calls/letter.h"
enum { PAGE_MOST = 50, ASKS_MOST = 4 }; // rows of one page, and requests of an actor at the same time
enum { FROZEN_TABLE, CALLS_TABLE };
struct ask {
    struct actor *a;
    struct letter letter; // the reply is sealed for it
    u reply, inv, cancel;
    int64_t table;
    size_t limit; // of a page. 0: it is to end a call, and the rest says which
    int64_t id;
    char state[2 * STATE_BYTES + 1], number[65], word[21]; // as they stood in the list. word: only if the operator has said it
};
void admin_tables(struct type *t) {
    t->looks = t->nmig;
    t->mig[t->nmig++] = S("SELECT 1 FROM sqlite_master WHERE name = '_frozen' AND instr(sql, ' noted BLOB') > 0");
    t->mig[t->nmig++] = S("ALTER TABLE _frozen ADD COLUMN noted BLOB");
}
struct actor *admin_actor(u user_data) {
    return ((struct ask *)(user_data & ~3ull))->a;
}
void said_text(struct buf *b, const char *key, const char *value) {
    cbor_text(b, key, strlen(key));
    cbor_text(b, value, strlen(value));
}
void said_time(struct buf *b, const char *key, int64_t value) {
    cbor_text(b, key, strlen(key));
    if (value > 0)
        cbor_count(b, value);
    else
        raw(b, "\xf6", 1);
}
static void hex(const void *p, size_t n, char out[65]) {
    *out = 0;
    for (size_t i = 0; i < n && i < 32; i++)
        snprintf(out + 2 * i, 3, "%02x", ((const uint8_t *)p)[i]);
}
void said_hex(struct buf *b, const char *key, const void *p, size_t n) {
    char s[65];
    hex(p, n, s);
    said_text(b, key, s);
}
static void let_go(const rk_completion *c) {
    if (c->invocation)
        rk_actor_ctx_release(rt, c->invocation, 0);
    if (c->cancel)
        rk_cancel_token_release(rt, c->cancel, 0);
}
static void refuse(const rk_completion *c, const char *code, const char *why) {
    rk_reply_error(rt, c->reply, S("wall"), S(code), S(why), (rk_str){0}, 0);
    let_go(c);
}
static void done(struct ask *q) {
    struct actor *a = q->a;
    if (q->inv)
        rk_actor_ctx_release(rt, q->inv, 0);
    if (q->cancel)
        rk_cancel_token_release(rt, q->cancel, 0);
    free(q);
    a->admin--;
    a->calls--;
    actor_gone(a);
}
static void tell(struct ask *q, struct buf *b) {
    struct buf s = {0};
    letter_answer(&s, &q->letter, &q->a->owner, b);
    rk_reply_bytes(rt, q->reply, (rk_bytes){(const uint8_t *)s.p, s.n}, 0);
    free(s.p);
    free(b->p);
    done(q);
}
static void tell_unknown(struct ask *q) {
    if (!q->limit) { // it may have ended by now
        admin_ended(q, "unknown");
        return;
    }
    rk_reply_error(rt, q->reply, S("wall"), S("unknown"), S("the actor's database did not answer; ask again"), (rk_str){0},
                   0);
    done(q);
}
static void tell_word(struct ask *q, const char *what, const char *here) {
    struct buf b = {0};
    raw(&b, here ? "\xa2" : "\xa1", 1);
    said_text(&b, "end", what);
    if (here)
        said_text(&b, "here", here);
    tell(q, &b);
}
void admin_ended(struct ask *q, const char *what) {
    tell_word(q, what, 0);
}
// The hash that says whether a row is still the one that was shown.
static void state_of(const rk_sql_value *v, uint8_t out[32]) {
    struct buf b = {0};
    num(&b, v[1].kind == RK_SQL_INTEGER ? (u)v[1].integer : 0);
    if (v[2].kind == RK_SQL_BLOB || v[2].kind == RK_SQL_TEXT)
        raw(&b, v[2].bytes.ptr, v[2].bytes.len);
    sha256(b.p, b.n, out);
    free(b.p);
}
// In one word whether the call of this row can go on here.
static const char *here(struct actor *a, const rk_sql_value *v) {
    struct row r;
    const char *why = row_judge(a, v, &r);
    if (why)
        return row_stays(why) ? why : "damaged";
    for (int i = 0; i < a->waiting; i++) // nothing is wrong with the row, but this server has let the call go
        if (a->left[i].id == (u)v[0].integer)
            return "stopped";
    return "yes";
}
static void say_row(struct actor *a, struct buf *b, const rk_sql_value *v) {
    uint8_t state[32];
    char build[17];
    u started, saved;
    noted(v, &started, &saved);
    state_of(v, state);
    size_t n = v[2].kind == RK_SQL_BLOB || v[2].kind == RK_SQL_TEXT ? v[2].bytes.len : 0;
    snprintf(build, sizeof build, "%016llx", row_image(v[2].bytes.ptr, v[2].kind == RK_SQL_BLOB ? n : 0));
    raw(b, "\xa8", 1);
    said_time(b, "id", v[0].integer);
    said_time(b, "started", started);
    said_time(b, "saved", saved);
    said_time(b, "due", v[1].integer);
    said_text(b, "build", build);
    cbor_text(b, "size", 4);
    cbor_count(b, n);
    said_hex(b, "state", state, STATE_BYTES);
    said_text(b, "here", here(a, v));
}
static void list(struct ask *q, const rk_sql_result *r) {
    struct buf b = {0};
    size_t n = r->row_count < q->limit ? r->row_count : q->limit;
    images_look_again(); // a program that has arrived since counts
    raw(&b, "\xa2", 1);
    cbor_text(&b, "rows", 4);
    raw(&b, (char[]){0x98, n}, 2);
    int64_t last = 0;
    for (size_t i = 0; i < n; i++) {
        const rk_sql_value *v = r->cells + i * r->column_count;
        last = v[0].integer;
        if (q->table == CALLS_TABLE)
            calls_say(q->a, &b, v);
        else
            say_row(q->a, &b, v);
    }
    said_time(&b, "after", r->row_count > q->limit ? last : 0); // where the next page begins
    tell(q, &b);
}
// The row as it is now. The call ends only if nothing has changed since the operator saw it, and if the operator has
// said in so many words that a row which cannot be judged here is to go.
static void end(struct ask *q, const rk_sql_result *r) {
    const rk_sql_value *v = r->cells;
    uint8_t state[32], number[32] = {0};
    char s[65], n[65] = "";
    const char *word;
    if (!r->row_count || v[0].integer != q->id) {
        tell_word(q, "not_there", 0);
        return;
    }
    images_look_again();
    if (q->table == CALLS_TABLE) {
        word = calls_judge(q->a, v, state, number);
        hex(number, 32, n);
    } else {
        state_of(v, state);
        word = here(q->a, v);
    }
    hex(state, STATE_BYTES, s);
    if (strcmp(s, q->state) || strcmp(n, q->number))
        tell_word(q, "changed", 0);
    else if (!strcmp(word, "other_actor") || !strcmp(word, "other_namespace"))
        tell_word(q, "not_ours", word);
    else if (strcmp(word, "yes") && strcmp(word, "stopped") && strcmp(word, "damaged") && strcmp(word, q->word))
        tell_word(q, "needs_word", word);
    else if (q->table == CALLS_TABLE)
        calls_end(q->a, v, q);
    else if ((word = end_saved(q->a, v[0].integer, v[1].kind == RK_SQL_INTEGER ? v[1].integer : 0, q)))
        tell_word(q, word, 0);
}
void admin_done(const rk_completion *c) {
    struct ask *q = (struct ask *)(c->user_data & ~3ull);
    const rk_op_result *r = c->status ? 0 : c->payload;
    if (!r || q->a->ended)
        tell_unknown(q);
    else if (q->limit)
        list(q, r->sql);
    else
        end(q, r->sql);
}
static rk_sql_value count_(int64_t n) {
    return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = n};
}
static rk_status page(struct actor *a, int64_t after, int64_t most, u user_data) {
    rk_sql_value v[2] = {count_(after), count_(most)};
    return rk_sql_execute(rt, a->h, S("SELECT id, due, computer, noted FROM _frozen WHERE id > ? ORDER BY id LIMIT ?"), v,
                          2, user_data, 0);
}
// The parts of an array, at most `most`. Returns how many, or 0 if it is none.
static int parts(rk_str body, rk_str *out, int most) {
    const uint8_t *p = (const uint8_t *)body.ptr;
    int n = body.len ? p[0] - 0x80 : 0;
    size_t at = 1;
    if (n < 1 || n > most)
        return 0;
    for (int i = 0; i < n; i++) {
        size_t k = cbor_skip(p + at, body.len - at, 0);
        if (!k)
            return 0;
        out[i] = (rk_str){(const char *)p + at, k};
        at += k;
    }
    return at == body.len ? n : 0;
}
static int64_t number_at(rk_str s) {
    return cbor_number((const uint8_t *)s.ptr, s.len);
}
// A text of exactly `n` letters into `out`, or with `n` 0 one that fits.
static int text_in(rk_str s, char *out, size_t size, size_t n) {
    rk_str t;
    if (!cbor_text_at((const uint8_t *)s.ptr, s.len, &t) || t.len >= size || n && t.len != n || memchr(t.ptr, 0, t.len))
        return 0;
    memcpy(out, t.ptr, t.len);
    out[t.len] = 0;
    return 1;
}
// Fills in what is asked, or returns 0. A list: [table, after which number, how many]. An end: [table, number, state,
// hash of the call's number or "", word or ""], as they stood in the list.
static int asked(struct ask *q, rk_str body, int ends) {
    rk_str x[5];
    int n = parts(body, x, 5);
    if (n != (ends ? 5 : 3))
        return 0;
    q->table = number_at(x[0]);
    if (q->table < 0 || q->table > CALLS_TABLE || (q->id = number_at(x[1])) < 0)
        return 0;
    if (ends)
        return q->id > 0 && text_in(x[2], q->state, sizeof q->state, 2 * STATE_BYTES) &&
               text_in(x[3], q->number, sizeof q->number, q->table == CALLS_TABLE ? 64 : 0) &&
               text_in(x[4], q->word, sizeof q->word, 0);
    int64_t limit = number_at(x[2]);
    q->limit = limit < PAGE_MOST ? limit : PAGE_MOST;
    return limit > 0;
}
int admin_action(const rk_completion *c, struct actor *a, const rk_ev_action *v) {
    int ends = cbor_is(v->name, "_end_saved");
    if (!ends && !cbor_is(v->name, "_saved"))
        return 0;
    struct ask x = {a, .reply = c->reply, .inv = c->invocation, .cancel = c->cancel};
    rk_str args = v->args.ptr ? (rk_str){(const char *)v->args.ptr, v->args.len} : (rk_str){0}, body;
    if (letter_read(args, v->name, &a->owner, a->named, &x.letter, &body) != GOOD_LETTER) {
        refuse(c, "not_allowed", "only an operator with the key of this namespace may ask this");
        return 1;
    }
    if (!asked(&x, body, ends)) {
        refuse(c, "bad_request", "this is no question about saved calls");
        return 1;
    }
    if (a->admin >= ASKS_MOST) {
        refuse(c, "too_many_calls", "an operator has asked this actor too much at once; ask again");
        return 1;
    }
    struct ask *q = malloc(sizeof *q);
    *q = x;
    a->admin++;
    a->calls++;
    int64_t after = ends ? q->id - 1 : q->id, most = ends ? 1 : q->limit + 1;
    if (q->table == CALLS_TABLE ? calls_page(a, after, most, (u)q | 2) : page(a, after, most, (u)q | 2))
        tell_unknown(q);
    return 1;
}
