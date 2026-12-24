// The shell around decide.c: carries out its actions with Rivet's interface, and tells it what became of them.
// The table, its transactions and the names of the reserved actions are described in calls/README.md.
#define COLS "number, input, owner, state, step, due, place, answer, fault_group, fault_code, fault_message, life, build, accepted, saved, ended, elapsed, seal"
enum { C_NUMBER, C_INPUT, C_OWNER, C_STATE, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_BUILD, C_ACCEPTED, C_SAVED, C_ENDED, C_ELAPSED, C_SEAL, C_ALL };
static bool over(struct row *r) { return r->state == ENDED || r->state == FORGOTTEN; }
enum { ROW_OPEN, ROW_ANSWERED, ROW_FAILED, ROW_FORGOTTEN };   // `state` in the database
enum { P_WAITS, P_ANSWER, P_START };                          // what follows a saved place: nothing, an answer, the whole input
enum { O_LIFE = 1, O_ROWS, O_SWEEP, O_LOOK, O_ONE, O_BEGIN, O_SAVE, O_COMMIT };
static void calls_tables(struct type *t) {
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _life (one INTEGER PRIMARY KEY CHECK (one = 1), life INTEGER NOT NULL, who BLOB NOT NULL)");
    t->mig[t->nmig++] = S("CREATE TABLE IF NOT EXISTS _calls (number TEXT PRIMARY KEY, input BLOB NOT NULL, owner BLOB NOT NULL, state INTEGER NOT NULL, "
                          "step INTEGER NOT NULL, due INTEGER NOT NULL, place BLOB, answer BLOB, fault_group TEXT, fault_code TEXT, fault_message TEXT, "
                          "life INTEGER NOT NULL, build TEXT NOT NULL, accepted INTEGER NOT NULL, saved INTEGER NOT NULL, ended INTEGER NOT NULL, "
                          "elapsed INTEGER NOT NULL, seal BLOB)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_open ON _calls (state) WHERE state NOT IN (1, 2, 3)");
    t->mig[t->nmig++] = S("CREATE INDEX IF NOT EXISTS _calls_kept ON _calls (ended) WHERE state IN (1, 2)");
}
// One row, as it is in the database or will be. Empty texts and blobs are saved as NULL.
struct line { struct buf text[C_ALL]; int64_t n[C_ALL]; };
static const char IS_TEXT[C_ALL] = {[C_NUMBER] = 1, [C_GROUP] = 1, [C_CODE] = 1, [C_MESSAGE] = 1, [C_BUILD] = 1}, IS_BLOB[C_ALL] = {[C_INPUT] = 1, [C_OWNER] = 1, [C_PLACE] = 1, [C_ANSWER] = 1, [C_SEAL] = 1};
static void set(struct buf *b, const void *p, size_t n) { b->n = 0, raw(b, p, n); }
static void line_free(struct line *l) { for (int i = 0; i < C_ALL; i++) free(l->text[i].p); }
// The seal covers every column, so a damaged row is noticed. It does not protect from somebody who computes a new one.
static void seal(struct line *l, uint8_t out[32]) {
    static struct buf b;
    b.n = 0;
    for (int i = 0; i < C_SEAL; i++) if (IS_TEXT[i] || IS_BLOB[i]) txt(&b, l->text[i].p, l->text[i].n); else num(&b, l->n[i]);
    sha256(b.p, b.n, out);
}
struct kept { // a call in memory
    struct line row;   // as committed
    struct line next;  // as the commit on its way will leave it
    char *number;
    struct call *k;    // its computer, or 0
    struct buf in;     // what the computer gets when it goes on
    int64_t run;
    u since;           // when `elapsed` of the row was true, on this server's clock
    int early;         // its end was committed together with its last write
    struct buf out[4]; // its end: answer, or group, code, message
    int failed;
    struct kept *after;
};
enum { SEND, ATTACH, PEEK };
struct want { // somebody who waits for a reply
    char conn[24], input[65], *number;
    int kind;
    u reply, inv, cancel;
    struct buf start;
    struct want *next;
};
struct table {
    struct decide *d;
    enum { CLOSED, OPENING, READY } phase;
    int64_t life, epoch, ticket;
    u conns, swept;
    int pumping, closing;
    uint8_t owner[32], who[16]; // the actor in its namespace; this start of it
    struct kept *kept, *flying; // flying: the call of the commit on its way
    struct want *wants, *early; // early: requests that came before the rows were read
};
// ---- operations: each has a small record, and its address with the lowest bit set is the user_data
struct op_ { int what; struct actor *a; int64_t epoch; struct want *w; };
static int calls_idle(struct actor *);
static u op_new(struct actor *a, int what, struct want *w) {
    struct op_ *o = malloc(sizeof *o);
    *o = (struct op_){what, a, a->table ? a->table->epoch : 0, w};
    a->calls++;
    return (u)o | 1;
}
static void op_refused(u me) { // it was not even submitted
    rk_completion c = {.kind = RK_EV_OP_COMPLETE, .status = RK_STATUS_ERROR, .user_data = me};
    calls_done(&c);
}
static u keep_ns(void) { // how long an answer is kept
    static u ns;
    if (!ns) ns = getenv("CALL_KEEP_MS") ? strtoull(getenv("CALL_KEEP_MS"), 0, 10) * 1000000 : 7ull * 86400 * 1000000000;
    return ns;
}
static const char *build_name(void) {
    static char b[20];
    if (!*b) snprintf(b, sizeof b, "%016llx", (unsigned long long)wall_image);
    return b;
}
static void hex(const uint8_t *p, char *out) { for (int i = 0; i < 32; i++) sprintf(out + 2 * i, "%02x", p[i]); }

// ---- the callers
// Every error of the table says so in its metadata: {"frozen_call": word}. An author may use any group and code, and Rivet has
// its own; without the mark a caller could not tell a recorded failure ("failed") from trouble on the way.
static void reply_marked(u reply, rk_str g, rk_str c, rk_str m, const char *word) {
    char x[60];
    snprintf(x, sizeof x, "{\"frozen_call\":\"%s\"}", word);
    rk_reply_error(rt, reply, g, c, m, S(x), 0);
}
static void reply_word(struct want *w, const char *code, const char *message) { reply_marked(w->reply, S("call"), S(code), S(message), code); }
static void want_done(struct want *w) {
    if (w->inv) rk_actor_ctx_release(rt, w->inv, 0);
    if (w->cancel) rk_cancel_token_release(rt, w->cancel, 0);
    free(w->start.p), free(w->number), free(w);
}
static void unknown(struct want *w) { reply_word(w, "unknown", "not known now; ask again with this number"), want_done(w); }
static void gone(struct want *w) { reply_word(w, "gone", "this call has ended, and its answer is no longer kept"), want_done(w); }
static void outcome(struct want *w, int failed, const struct buf *o) {
#define T_(b) ((rk_str){(b).p, (b).n})
    if (failed) reply_marked(w->reply, T_(o[1]), T_(o[2]), T_(o[3]), "failed");
    else rk_reply_bytes(rt, w->reply, (rk_bytes){(const uint8_t *)o[0].p, o[0].n}, 0);
    want_done(w);
}
static struct want *want_take(struct want **l, const char *conn) { // the one with this name, or the first
    while (*l && conn && strcmp((*l)->conn, conn)) l = &(*l)->next;
    struct want *w = *l;
    if (w) *l = w->next, w->next = 0;
    return w;
}
static void want_add(struct want **l, struct want *w) { while (*l) l = &(*l)->next; w->next = 0, *l = w; }

// ---- calls in memory
static struct kept *kept_find(struct table *t, const char *number) {
    struct kept *e = t->kept;
    while (e && strcmp(e->number, number)) e = e->after;
    return e;
}
static struct kept *kept_new(struct table *t, const char *number) {
    struct kept *e = calloc(1, sizeof *e);
    e->number = strdup(number), e->after = t->kept, e->since = now();
    return t->kept = e;
}
static int queued(struct call *k) {
    for (size_t i = 0; i < nheap; i++) if (heap[i] == k) return 1;
    for (struct call *q = head; q; q = q->next) if (q == k) return 1;
    return 0;
}
static void drop_call(struct kept *e) { // its computer goes away; its row stays
    struct call *k = e->k;
    e->k = 0;
    if (!k) return;
    k->kept = 0;
    if (k->busy || queued(k)) k->gone = 1; // freed when it comes back
    else k->gone = 1, finish(k);
}
static void kept_drop(struct table *t, struct kept *e) {
    struct kept **p = &t->kept;
    while (*p != e) p = &(*p)->after;
    *p = e->after;
    if (t->flying == e) t->flying = 0;
    drop_call(e);
    line_free(&e->row), line_free(&e->next), free(e->in.p), free(e->number);
    for (int i = 0; i < 4; i++) free(e->out[i].p);
    free(e);
}
static u elapsed(struct kept *e) { return e->row.n[C_ELAPSED] + (now() - e->since); }
static struct call *computer(struct actor *a, struct kept *e) { // from its saved place, or a new one
    if (e->k) return e->k;
    struct call *k = calloc(1, sizeof *k);
    k->a = a, a->calls++, live++, k->mig = ~0ull, k->kept = e, e->k = k;
    if (live > peak) peak = live;
    rk_actor_ctx_keep_awake_begin(rt, a->h, &k->awake, 0);
    struct rd r = {e->row.text[C_PLACE].p, 0, e->row.text[C_PLACE].n};
    rn(&r);
    u what = rn(&r);
    k->c.cpu = rn(&r);
    u n = rn(&r);
    if (what != P_START) { // the seal covers its size
        k->c.n = k->c.cap = n, k->c.c = malloc(n * sizeof(struct chg) + 1), memcpy(k->c.c, r.p + r.at, n * sizeof(struct chg));
        r.at += n * sizeof(struct chg), k->c.state = W_DOOR, resumed++;
    }
    rk_str p = rt_(&r);
    e->in.n = 0;
    if (what == P_WAITS) num(&e->in, 0);
    else raw(&e->in, p.ptr, p.len);
    return k;
}
static void place(struct buf *b, struct call *k, int what, const struct buf *more) {
    b->n = 0;
    num(b, wall_image), num(b, what), num(b, k ? k->c.cpu : 0), num(b, k ? k->c.n : 0);
    if (k) raw(b, k->c.c, k->c.n * sizeof(struct chg));
    txt(b, more ? more->p : 0, more ? more->n : 0);
}

// ---- rows
static void line_read(struct line *l, const rk_sql_value *v) {
    for (int i = 0; i < C_ALL; i++)
        if (IS_TEXT[i] || IS_BLOB[i]) set(&l->text[i], v[i].bytes.ptr, v[i].kind == RK_SQL_TEXT || v[i].kind == RK_SQL_BLOB ? v[i].bytes.len : 0);
        else l->n[i] = v[i].kind == RK_SQL_INTEGER ? v[i].integer : 0;
}
static int line_whole(struct line *l) {
    uint8_t s[32];
    seal(l, s);
    return l->text[C_SEAL].n == 32 && !memcmp(l->text[C_SEAL].p, s, 32);
}
static rk_sql_value cell(struct line *l, int i) {
    if (!IS_TEXT[i] && !IS_BLOB[i]) return (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = l->n[i]};
    if (!l->text[i].n && i != C_ANSWER && i != C_GROUP && i != C_CODE && i != C_MESSAGE) return (rk_sql_value){.kind = RK_SQL_NULL};
    if (!l->text[i].n && l->n[C_STATE] != (i == C_ANSWER ? ROW_ANSWERED : ROW_FAILED)) return (rk_sql_value){.kind = RK_SQL_NULL};
    return (rk_sql_value){.kind = IS_TEXT[i] ? RK_SQL_TEXT : RK_SQL_BLOB, .bytes = {(const uint8_t *)(l->text[i].p ? l->text[i].p : ""), l->text[i].n}};
}
// What decide.c gets to know of a row.
static struct row known(struct table *t, struct kept *e, char input[65]) {
    struct line *l = &e->row;
    int64_t s = l->n[C_STATE];
    int mine = l->text[C_OWNER].n == 32 && !memcmp(l->text[C_OWNER].p, t->owner, 32), built = l->text[C_BUILD].n == 16 && !memcmp(l->text[C_BUILD].p, build_name(), 16);
    struct row r = {.call = e->number, .input = input, .step = l->n[C_STEP], .due = l->n[C_DUE], .mine = mine, .runnable = built, .payload = "p"};
    *input = 0;
    if (l->text[C_INPUT].n == 32) hex((uint8_t *)l->text[C_INPUT].p, input);
    if (s == ROW_FORGOTTEN) r.state = FORGOTTEN;
    else if (!line_whole(l)) r.state = DAMAGED, r.mine = 1; // a damaged row does not say whose it is either
    else if (s == ROW_ANSWERED) r.state = ENDED, r.value = "v";
    else if (s == ROW_FAILED) r.state = ENDED, r.fault = "f";
    else r.state = l->n[C_DUE] ? WAITING : OPEN;
    e->failed = s == ROW_FAILED;
    for (int i = 0; i < 4; i++) set(&e->out[i], l->text[C_ANSWER + i].p, l->text[C_ANSWER + i].n);
    return r;
}
static rk_status insert(struct table *t, struct actor *a, struct kept *e, u me) {
    rk_sql_value v[C_ALL + 1];
    for (int i = 0; i < C_ALL; i++) v[i] = cell(&e->next, i);
    v[C_ALL] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Looking and inserting are one statement. A row that is there comes back as it is.
    return rk_sql_execute(rt, a->h, S("INSERT INTO _calls (" COLS ") SELECT ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ? WHERE (SELECT life FROM _life) = ? "
                                      "ON CONFLICT (number) DO UPDATE SET number = excluded.number RETURNING " COLS), v, C_ALL + 1, me, 0);
}
static rk_status update(struct table *t, struct actor *a, struct kept *e, u tx, u me) {
    static const int I[] = {C_STATE, C_STEP, C_DUE, C_PLACE, C_ANSWER, C_GROUP, C_CODE, C_MESSAGE, C_LIFE, C_SAVED, C_ENDED, C_ELAPSED, C_SEAL};
    rk_sql_value v[16];
    for (int i = 0; i < 13; i++) v[i] = cell(&e->next, I[i]);
    v[13] = cell(&e->row, C_NUMBER), v[14] = cell(&e->row, C_STEP), v[15] = (rk_sql_value){.kind = RK_SQL_INTEGER, .integer = t->life};
    // Only from the place this call started from, only while it is open, only in the newest life.
    rk_str q = S("UPDATE _calls SET state = ?, step = ?, due = ?, place = ?, answer = ?, fault_group = ?, fault_code = ?, fault_message = ?, life = ?, saved = ?, ended = ?, elapsed = ?, "
                 "seal = ? WHERE number = ? AND step = ? AND state NOT IN (1, 2, 3) AND (SELECT life FROM _life) = ? RETURNING step");
    saves++, saved_bytes += e->next.text[C_PLACE].n;
    return tx ? rk_sql_tx_execute(rt, tx, q, v, 16, me, 0) : rk_sql_execute(rt, a->h, q, v, 16, me, 0);
}
// The row after the next commit: a step further, nothing waits. The caller fills in the rest and seals it.
static struct line *after(struct table *t, struct kept *e, int steps) {
    struct line *n = &e->next;
    for (int i = 0; i < C_ALL; i++)
        if (i == C_PLACE || (i >= C_ANSWER && i <= C_MESSAGE)) n->text[i].n = 0;
        else if (IS_TEXT[i] || IS_BLOB[i]) set(&n->text[i], e->row.text[i].p, e->row.text[i].n);
        else n->n[i] = e->row.n[i];
    n->n[C_STEP] += steps, n->n[C_DUE] = 0, n->n[C_LIFE] = t->life, n->n[C_SAVED] = wallclock(), n->n[C_ELAPSED] = elapsed(e);
    return n;
}
static void finish_line(struct kept *e) { uint8_t s[32]; seal(&e->next, s), set(&e->next.text[C_SEAL], s, 32); }
static void end_line(struct kept *e) { // the end of the call: its outcome instead of its place
    struct line *n = &e->next;
    n->n[C_STATE] = e->failed ? ROW_FAILED : ROW_ANSWERED, n->n[C_ENDED] = n->n[C_SAVED];
    for (int i = 0; i < 4; i++) set(&n->text[C_ANSWER + i], e->out[i].p, !i == !e->failed ? e->out[i].n : 0);
}

// ---- carrying out what decide.c wants
static void shut(struct actor *a) { // forgets everything in memory; who waits hears "unknown"
    struct table *t = a->table;
    t->epoch++, t->phase = CLOSED, t->flying = 0, a->wake.table = 0;
    while (t->kept) kept_drop(t, t->kept);
    for (struct want *w; (w = want_take(&t->wants, 0));) unknown(w);
    for (struct want *w; (w = want_take(&t->early, 0));) unknown(w);
    if (t->d) decide_free(t->d);
    t->d = 0;
}
static int who_is(struct actor *a, uint8_t out[32]) { // the names of the namespace and the actor. The text can hold a token: it is never printed
    rk_buffer *id = 0, *conf = 0;
    int ok = 0;
    if (!rk_actor_ctx_actor_id(rt, a->h, &id, 0) && !rk_actor_ctx_client_config_json(rt, a->h, &conf, 0)) {
        rk_bytes i = rk_buffer_bytes(id), c = rk_buffer_bytes(conf);
        static const char key[] = "\"namespace\":\"";
        const char *p = memmem(c.ptr, c.len, key, sizeof key - 1), *end = (const char *)c.ptr + c.len, *q;
        if (p && i.len) {
            for (q = p += sizeof key - 1; q < end && *q != '"'; q++) if (*q == '\\') q++;
            struct buf b = {0};
            txt(&b, p, q - p), txt(&b, i.ptr, i.len);
            sha256(b.p, b.n, out), free(b.p), ok = q > p && q < end;
        }
    }
    if (id) rk_buffer_free(id);
    if (conf) rk_buffer_free(conf);
    return ok;
}
static void opening(struct actor *a, int again) {
    struct table *t = a->table;
    t->phase = OPENING;
    if (!who_is(a, t->owner)) {
        fprintf(stderr, "one: this actor's name is not known, so its calls stay where they are\n");
        shut(a);
        return;
    }
    // A new life. `again`: only if the newest life is still ours; `who` tells whether a start in doubt was our own.
    rk_sql_value v[4] = {{.kind = RK_SQL_BLOB, .bytes = {t->who, 16}}, {.kind = RK_SQL_INTEGER, .integer = !again || !t->life}, {.kind = RK_SQL_INTEGER, .integer = t->life}, {.kind = RK_SQL_BLOB, .bytes = {t->who, 16}}};
    u me = op_new(a, O_LIFE, 0);
    if (rk_sql_execute(rt, a->h, S("INSERT INTO _life (one, life, who) VALUES (1, 1, ?) ON CONFLICT (one) DO UPDATE SET life = life + 1, who = excluded.who "
                                   "WHERE ? OR _life.life = ? OR _life.who = ? RETURNING life"), v, 4, me, 0)) op_refused(me);
}
static void calls_opening(struct actor *a) {
    if (!a->table) a->table = calloc(1, sizeof *a->table), arc4random_buf(a->table->who, 16);
    opening(a, 0);
}
static void sweep(struct actor *a) { // answers that were kept long enough go; their numbers stay
    struct table *t = a->table;
    u w = wallclock();
    if (w <= keep_ns() || (t->swept && w - t->swept < 60000000000ull)) return;
    t->swept = w;
    rk_sql_value v[2] = {{.kind = RK_SQL_INTEGER, .integer = w - keep_ns()}, {.kind = RK_SQL_INTEGER, .integer = t->life}};
    u me = op_new(a, O_SWEEP, 0);
    if (rk_sql_execute(rt, a->h, S("UPDATE _calls SET state = 3, step = step + 1, answer = NULL, fault_group = NULL, fault_code = NULL, fault_message = NULL, seal = NULL "
                                   "WHERE state IN (1, 2) AND ended <= ? AND (SELECT life FROM _life) = ?"), v, 2, me, 0)) op_refused(me);
}
static void commit(struct actor *a, struct act *x) {
    struct table *t = a->table;
    struct change *c = &x->c;
    struct kept *e = kept_find(t, c->call);
    t->ticket = x->n;
    if (c->kind == ACCEPTED) {
        struct want *w = t->wants;
        while (w && !(w->kind == SEND && !strcmp(w->number, c->call) && !strcmp(w->input, c->input))) w = w->next;
        if (!w) { on_unknown(t->d, x->n); return; } // does not happen: an accept is only asked for by a waiting caller
        if (!e) e = kept_new(t, c->call);
        struct line *n = &e->next;
        uint8_t h[32];
        for (int i = 0; i < 32; i++) sscanf(w->input + 2 * i, "%2hhx", h + i);
        set(&n->text[C_NUMBER], e->number, strlen(e->number)), set(&n->text[C_INPUT], h, 32), set(&n->text[C_OWNER], t->owner, 32), set(&n->text[C_BUILD], build_name(), 16);
        place(&n->text[C_PLACE], 0, P_START, &w->start);
        n->n[C_LIFE] = t->life, n->n[C_ACCEPTED] = n->n[C_SAVED] = wallclock();
        finish_line(e);
    } else if (c->kind == END) {
        if (e->early) { // it is in the database since the last write
            e->early = 0;
            on_committed(t->d, x->n, 0);
            return;
        }
        if (!strcmp(c->fault ? c->fault : "", DAMAGED_FAULT)) e->failed = 1, set(&e->out[1], "call", 4), set(&e->out[2], "damaged", 7), set(&e->out[3], "the saved call was damaged; its earlier writes stay", 51);
        after(t, e, 1), end_line(e), finish_line(e);
    } else if (c->kind == WAIT) {
        struct line *n = after(t, e, 1);
        place(&n->text[C_PLACE], e->k, P_WAITS, 0);
        n->n[C_DUE] = wallclock() + c->wait;
        finish_line(e);
    }
    t->flying = e;
    u me = op_new(a, c->kind == SAVED ? O_BEGIN : O_ONE, 0);
    if (c->kind == SAVED ? rk_sql_begin_transaction(rt, a->h, 0, S("step"), me, 0) : c->kind == ACCEPTED ? insert(t, a, e, me) : update(t, a, e, 0, me)) op_refused(me);
}
static void pump(struct actor *a) {
    struct table *t = a->table;
    if (!t || t->pumping || !t->d) return;
    t->pumping = 1, a->calls++;
    int left = 0;
    for (struct act *x; !left && !t->closing && (x = decide_next(t->d)); decide_done(x)) {
        struct kept *e = x->call ? kept_find(t, x->call) : 0;
        struct want *w = x->conn ? want_take(&t->wants, x->conn) : 0;
        switch (x->what) {
        case A_COMMIT: commit(a, x); break;
        case A_RUN: {
            struct call *k = computer(a, e);
            struct buf in = e->in;
            e->in = (struct buf){0}, e->run = x->n;
            if (e->early) on_effect(t->d, e->number, e->run, e->failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
            else go(k, in.p, in.n);
            free(in.p);
            break;
        }
        case A_KILL: if (e) drop_call(e); break;
        case A_REPLY:
            if (!w) break;
            if (x->value || (x->fault && (!strcmp(x->fault, "f") || !strcmp(x->fault, DAMAGED_FAULT)))) outcome(w, e->failed, e->out);
            else if (!strcmp(x->fault, GONE_FAULT)) gone(w);
            else if (!strcmp(x->fault, CONFLICT_FAULT)) reply_word(w, "conflict", "this number was used with another input; nothing was run"), want_done(w);
            else reply_word(w, "refused", "this actor is a copy and does not have this call; nothing was run"), want_done(w);
            break;
        case A_UNKNOWN: if (w) unknown(w); break;
        case A_WAKE_AT: {
            struct call *k = computer(a, e);
            k->due = x->n, k->timer = 1;
            size_(k, 1), hpush(k);
            break;
        }
        case A_REFUSE_ROW: fprintf(stderr, "one: saved call %s refused: damaged\n", x->call); break;
        case A_SET_ALARM: wake_want(a); break;
        case A_REOPEN: case A_GONE: case A_EMPTY: left = x->what; break;
        default: break; // A_DROP_ALARM: wake_tick asks calls_idle. A_FORGET_AT: sweep. The rest is for calls between actors
        }
    }
    t->pumping = 0;
    if (left || t->closing) {
        t->closing = 0, shut(a);
        if (left == A_REOPEN) opening(a, 1);
    } else if (t->d)
        for (struct kept *e = t->kept, *n; e; e = n) { // what has ended is in the database; memory is for open calls
            struct row *r = decide_find(t->d, e->number);
            n = e->after;
            if (e != t->flying && (!r || over(r) || !r->mine)) decide_drop(t->d, e->number), kept_drop(t, e);
        }
    a->calls--, actor_gone(a);
}
static int calls_idle(struct actor *a) {
    struct table *t = a->table;
    return t && t->phase == READY && !t->wants && !t->flying && t->d && t->d->alarm == NO_ALARM;
}
static void calls_alarm(struct actor *a, int ok) {
    struct table *t = a->table;
    if (!t || !t->d) return;
    if (ok) on_alarm_set(t->d), pump(a);
    else if (t->pumping) t->closing = 1;
    else shut(a); // nothing was accepted, and nothing can be now. The next request or start tries again
}

// ---- requests
static void begin(struct actor *a, struct want *w) {
    struct table *t = a->table;
    struct row *r = decide_find(t->d, w->number);
    if (w->kind == SEND || (r && !over(r))) {
        if (w->kind == PEEK) { reply_word(w, "running", "this call has not ended yet"), want_done(w); return; }
        want_add(&t->wants, w);
        sweep(a);
        on_ask(t->d, w->conn, w->number, w->kind == SEND ? w->input : r->input, 0);
        pump(a);
        return;
    }
    rk_sql_value v = {.kind = RK_SQL_TEXT, .bytes = {(const uint8_t *)w->number, strlen(w->number)}};
    u me = op_new(a, O_LOOK, w);
    if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE number = ?"), &v, 1, me, 0)) op_refused(me);
}
static void looked(struct actor *a, struct want *w, const rk_completion *c) { // for those who only fetch
    struct table *t = a->table;
    if (c->status || t->phase != READY) { unknown(w); return; }
    const rk_sql_result *q = ((const rk_op_result *)c->payload)->sql;
    if (decide_find(t->d, w->number)) { begin(a, w); return; } // it was accepted meanwhile
    if (!q->row_count) { reply_word(w, "not_found", "no call with this number was accepted here"), want_done(w); return; }
    struct kept e = {.number = w->number};
    char input[65];
    line_read(&e.row, q->cells);
    struct row r = known(t, &e, input);
    if (r.state == FORGOTTEN) gone(w);
    else if (r.state == DAMAGED) fprintf(stderr, "one: saved call %s refused: damaged\n", w->number), unknown(w);
    else if (!r.mine) reply_word(w, "refused", "this actor is a copy and does not have this call; nothing was run"), want_done(w);
    else if (r.state == ENDED) outcome(w, e.failed, e.out);
    else unknown(w);
    line_free(&e.row);
    for (int i = 0; i < 4; i++) free(e.out[i].p);
}
static void opened(struct actor *a, const rk_sql_result *q) {
    struct table *t = a->table;
    t->d = decide_new(), t->phase = READY;
    for (size_t i = 0; i < q->row_count; i++) {
        const rk_sql_value *v = q->cells + i * C_ALL;
        char *number = strndup((const char *)v[C_NUMBER].bytes.ptr, v[C_NUMBER].bytes.len), input[65];
        struct kept *e = kept_new(t, number);
        free(number);
        line_read(&e->row, v);
        struct row r = known(t, e, input);
        if (!r.mine) { kept_drop(t, e); continue; } // a copy stands still for what it inherited
        // After a restart a call has seen at least the whole wait that it was in.
        if (e->row.n[C_DUE] > e->row.n[C_SAVED]) e->row.n[C_ELAPSED] += r.state == WAITING ? e->row.n[C_DUE] - e->row.n[C_SAVED] : 0;
        if (r.state != DAMAGED && !r.runnable) fprintf(stderr, "one: saved call %s refused: build %.16s, this server runs %s\n", e->number, e->row.text[C_BUILD].p, build_name());
        decide_row(t->d, r);
    }
    sweep(a);
    on_opened(t->d), pump(a);
    for (struct want *w; t->phase == READY && (w = want_take(&t->early, 0));) begin(a, w);
}
static void enter(struct actor *a, struct want *w) {
    struct table *t = a->table;
    if (!t) { unknown(w); return; }
    snprintf(w->conn, sizeof w->conn, "%llu", (unsigned long long)++t->conns);
    if (t->phase == READY) { begin(a, w); return; }
    want_add(&t->early, w);
    if (t->phase == CLOSED) opening(a, 1);
}

// ---- the number in a request: the second argument of the action, {"frozen_call": "the number"}
static size_t cbor_skip(const uint8_t *p, size_t n, int deep) { // the length of one value, 0 if it is broken
    if (!n || deep > 64) return 0;
    int kind = p[0] >> 5, low = p[0] & 31;
    u v = low;
    size_t at = 1;
    if (low >= 24 && low <= 27) {
        size_t k = 1u << (low - 24);
        if (n < 1 + k) return 0;
        for (v = 0; at <= k; at++) v = v << 8 | p[at];
    } else if (low > 27 && low < 31) return 0;
    if (low == 31 && (kind < 2 || kind == 6 || kind == 7)) return 0;
    if (kind < 2 || kind == 7) return at;
    if (kind < 4 && low != 31) return v <= n - at ? at + v : 0;
    if (kind == 6) { size_t k = cbor_skip(p + at, n - at, deep + 1); return k ? at + k : 0; }
    if (kind == 5 && low != 31) { if (v > n) return 0; v *= 2; }
    for (u i = 0; low == 31 || i < v; i++) {
        if (low == 31 && at < n && p[at] == 0xff) return at + 1;
        size_t k = cbor_skip(p + at, n - at, deep + 1);
        if (!k) return 0;
        at += k;
    }
    return at;
}
static int cbor_text_at(const uint8_t *p, size_t n, rk_str *out) { // a text of known length
    size_t all = cbor_skip(p, n, 0), head = 1;
    if (!all || p[0] >> 5 != 3 || (p[0] & 31) == 31) return 0;
    if ((p[0] & 31) >= 24) head += 1u << ((p[0] & 31) - 24);
    *out = (rk_str){(const char *)p + head, all - head};
    return 1;
}
static int is(rk_str s, const char *t) { return s.len == strlen(t) && !memcmp(s.ptr, t, s.len); }
static int good_number(rk_str s) { return s.len && s.len <= 200 && !memchr(s.ptr, 0, s.len); }
static int calls_action(const rk_completion *c, struct actor *a, const rk_ev_action *v) {
    const uint8_t *p = (const uint8_t *)v->args.ptr;
    size_t n = v->args.len;
    if (is(v->name, "_frozen_wake")) {
        struct table *t = a->table;
        rk_reply_unit(rt, c->reply, 0);
        if (c->invocation) rk_actor_ctx_release(rt, c->invocation, 0);
        if (c->cancel) rk_cancel_token_release(rt, c->cancel, 0);
        if (t && t->phase == CLOSED) opening(a, 1); // the last try to read the rows failed: open calls must not wait for a visitor
        else wake_tick(a);
        return 1;
    }
    int kind = is(v->name, "_attach") ? ATTACH : is(v->name, "_peek") ? PEEK : SEND, count = 0;
    rk_str number = {0};
    const uint8_t *arg[2] = {0};
    size_t len[2] = {0};
    if (n && p[0] >> 5 == 4) { // the arguments: an array
        int endless = p[0] == 0x9f;
        size_t all = cbor_skip(p, n, 0), at = 1;
        if (all && (p[0] & 31) >= 24 && !endless) at += 1u << ((p[0] & 31) - 24);
        while (all && count < 2 && at < all && !(endless && p[at] == 0xff)) arg[count] = p + at, at += len[count] = cbor_skip(p + at, n - at, 0), count++;
    }
    if (kind != SEND) {
        if (!count || !cbor_text_at(arg[0], len[0], &number)) number.len = 0;
    } else {
        if (count < 2 || arg[1][0] >> 5 != 5) return 0;
        int found = 0;
        size_t at = 1, k;
        if ((arg[1][0] & 31) >= 24 && arg[1][0] != 0xbf) at += 1u << ((arg[1][0] & 31) - 24);
        while (!found && at < len[1] && arg[1][at] != 0xff && (k = cbor_skip(arg[1] + at, len[1] - at, 0))) {
            rk_str key;
            size_t m = at + k < len[1] ? cbor_skip(arg[1] + at + k, len[1] - at - k, 0) : 0;
            if (!m) break;
            if (cbor_text_at(arg[1] + at, k, &key) && is(key, "frozen_call")) found = 1, number.len = 0, cbor_text_at(arg[1] + at + k, m, &number);
            at += k + m;
        }
        if (!found) return 0; // an ordinary call
    }
    if (!good_number(number)) {
        reply_marked(c->reply, S("call"), S("bad_number"), S("a call number is a text of 1 to 200 bytes; nothing was run"), "bad_number");
        if (c->invocation) rk_actor_ctx_release(rt, c->invocation, 0);
        if (c->cancel) rk_cancel_token_release(rt, c->cancel, 0);
        return 1;
    }
    struct want *w = calloc(1, sizeof *w);
    w->kind = kind, w->number = strndup(number.ptr, number.len), w->reply = c->reply, w->inv = c->invocation, w->cancel = c->cancel;
    if (kind == SEND) {
        struct buf h = {0}, one = {0};
        uint8_t d[32];
        txt(&h, v->name.ptr, v->name.len), raw(&h, arg[0], len[0]); // the same bytes are the same input
        sha256(h.p, h.n, d), hex(d, w->input), free(h.p);
        raw(&one, "\x81", 1), raw(&one, arg[0], len[0]); // the program does not see the number
        num(&w->start, 4), txt(&w->start, a->t->name.ptr, a->t->name.len), txt(&w->start, v->name.ptr, v->name.len), txt(&w->start, one.p, one.n), num(&w->start, v->has_scheduled_fire);
        free(one.p);
    }
    enter(a, w);
    return 1;
}

// ---- a call computes
static int calls_popped(struct call *k) {
    if (k->gone) { finish(k); return 1; }
    if (!k->timer) return 0;
    k->timer = 0;
    struct table *t = k->a->table;
    struct kept *e = k->kept;
    u waited = e->row.n[C_DUE] - e->row.n[C_SAVED]; // this server's clock may have stood still while the call waited
    if (elapsed(e) < e->next.n[C_ELAPSED] + waited && e->next.n[C_STEP] == e->row.n[C_STEP]) e->row.n[C_ELAPSED] = e->next.n[C_ELAPSED] + waited, e->since = now();
    on_due(t->d, e->number), pump(k->a);
    return 1;
}
static int calls_door(struct call *k) {
    struct rd r = {k->c.box, 0, k->c.len};
    u op = rn(&r), ns = rn(&r);
    struct table *t = k->a->table;
    struct kept *e = k->kept;
    if (op == 23) { ans.n = 0, num(&ans, 0), num(&ans, 1000000000 + elapsed(e)); return 2; }
    if (op == 26) on_effect(t->d, e->number, e->run, (struct change){SAVED, .payload = "p"});
    else if (op == 27 && ns > 100000000) on_effect(t->d, e->number, e->run, (struct change){WAIT, .payload = "p", .wait = ns > 1ull << 61 ? 1ll << 61 : ns});
    else return 0;
    pump(k->a);
    return 1;
}
static void calls_over(struct call *k, int failed, rk_str x, rk_str code, rk_str message) {
    struct kept *e = k->kept;
    struct actor *a = k->a;
    e->failed = failed;
    if (failed) set(&e->out[1], x.ptr, x.len), set(&e->out[2], code.ptr, code.len), set(&e->out[3], message.ptr, message.len);
    else set(&e->out[0], x.ptr, x.len);
    on_effect(a->table->d, e->number, e->run, failed ? (struct change){END, .fault = "f"} : (struct change){END, .value = "v"});
    pump(a);
}
// Does the call end right after this write? Then its outcome belongs into the same transaction. A copy of the computer runs
// on until its next request. If it asks for anything, the copy is thrown away and the call goes on after the commit.
static int ends_here(struct call *k, struct kept *e) {
    struct comp c = k->c;
    c.c = malloc(c.n * sizeof(struct chg) + 1), memcpy(c.c, k->c.c, c.n * sizeof(struct chg)), c.cap = c.n, c.box = 0, c.len = 0;
    wall_step(&c, k->pend.p, k->pend.n);
    int ends = c.state == W_DONE || c.state == W_CRASHED;
    if (c.state == W_CRASHED) crashed++, e->failed = 1, set(&e->out[1], "user", 4), set(&e->out[2], "actor_crashed", 13), set(&e->out[3], "the actor crashed in its own computer", 37);
    if (c.state == W_DONE) {
        struct rd r = {c.box, 0, c.len};
        e->failed = rn(&r) != 0;
        for (int i = e->failed ? 1 : 0; i < (e->failed ? 4 : 1); i++) { rk_str s = rt_(&r); set(&e->out[i], s.ptr, s.len); }
    }
    wall_drop(&c);
    return ends;
}
static void failed(struct actor *a) { // the commit on its way: nobody knows whether it happened
    a->table->flying = 0;
    on_unknown(a->table->d, a->table->ticket), pump(a);
}
static void calls_written(struct call *k, const rk_completion *c) {
    struct actor *a = k->a;
    struct table *t = a->table;
    struct kept *e = k->kept;
    k->busy = 0;
    if (c) read_answer(c);
    if (k->gone || (c && c->status) || !c) { // the write failed, so nothing of this transaction stays
        rk_sql_tx_rollback(rt, k->tx, 0, 0), rk_sql_tx_release(rt, k->tx, 0), k->tx = 0;
        if (k->gone) { finish(k); return; }
    }
    set(&k->pend, ans.p, ans.n);
    e->early = k->tx && ends_here(k, e);
    struct line *n = after(t, e, e->early ? 2 : 1);
    if (e->early) end_line(e);
    else place(&n->text[C_PLACE], k, P_ANSWER, &k->pend);
    finish_line(e);
    u me = op_new(a, k->tx ? O_SAVE : O_ONE, 0); // a write that failed is a step too: the program gets the same error again after a stop
    if (update(t, a, e, k->tx, me)) op_refused(me);
}
static void committed(struct actor *a) {
    struct table *t = a->table;
    struct kept *e = t->flying;
    struct line l = e->row;
    e->row = e->next, e->next = l, t->flying = 0;
    e->next.n[C_STEP] = e->row.n[C_STEP], e->next.n[C_ELAPSED] = e->row.n[C_ELAPSED], e->since = now();
    if (e->k && !e->row.n[C_DUE]) set(&e->in, e->k->pend.p, e->k->pend.n);
    else if (e->k) e->in.n = 0, num(&e->in, 0);
    on_committed(t->d, t->ticket, e->row.n[C_DUE]), pump(a);
}
static void calls_done(const rk_completion *c) {
    struct op_ o = *(struct op_ *)(c->user_data & ~1ull);
    free((void *)(c->user_data & ~1ull));
    struct actor *a = o.a;
    struct table *t = a->table;
    const rk_op_result *r = c->status ? 0 : c->payload;
    int rows = r && r->kind == RK_OP_SQL_RESULT ? r->sql->row_count : 0;
    if (o.what >= W_SET) wake_done(a, o.what, c);
    else if (o.what == O_LOOK) looked(a, o.w, c);
    else if (o.epoch != t->epoch) { if (o.what == O_BEGIN && r) rk_sql_tx_rollback(rt, r->handle, 0, 0), rk_sql_tx_release(rt, r->handle, 0); }
    else if (o.what == O_LIFE) {
        if (!rows) shut(a);
        else {
            t->life = r->sql->cells[0].integer;
            u me = op_new(a, O_ROWS, 0);
            if (rk_sql_execute(rt, a->h, S("SELECT " COLS " FROM _calls WHERE state NOT IN (1, 2, 3) ORDER BY saved, number"), 0, 0, me, 0)) op_refused(me);
        }
    } else if (o.what == O_ROWS) {
        if (r) opened(a, r->sql);
        else shut(a);
    } else if (o.what == O_BEGIN) {
        struct call *k = t->flying->k;
        if (!r) failed(a);
        else {
            k->tx = r->handle, k->busy = 1;
            if (serve(k)) calls_written(k, 0);
        }
    } else if (o.what == O_SAVE || o.what == O_ONE || o.what == O_COMMIT) {
        struct kept *e = t->flying;
        struct call *k = e->k;
        int fresh = !e->row.text[C_NUMBER].n; // an accept
        if (o.what == O_SAVE && r && rows) {
            u me = op_new(a, O_COMMIT, 0);
            if (rk_sql_tx_commit(rt, k->tx, me, 0)) op_refused(me);
        } else {
            if (k && k->tx) {
                if (o.what == O_SAVE) rk_sql_tx_rollback(rt, k->tx, 0, 0);
                rk_sql_tx_release(rt, k->tx, 0), k->tx = 0;
            }
            if (!r) failed(a);
            else if (o.what != O_COMMIT && !rows) t->flying = 0, on_fenced(t->d, t->ticket), pump(a);
            else if (fresh && !(r->sql->cells[C_LIFE].integer == t->life && r->sql->cells[C_STATE].integer == ROW_OPEN && !r->sql->cells[C_STEP].integer)) {
                char input[65]; // the number is taken: this is its row
                line_read(&e->row, r->sql->cells), t->flying = 0;
                on_found(t->d, t->ticket, known(t, e, input)), pump(a);
            } else committed(a);
        }
    }
    a->calls--, actor_gone(a);
}
static void calls_gone(struct actor *a) {
    if (!a->table) return;
    a->ended = 0; // no second free while the table goes away
    shut(a), free(a->table), a->table = 0;
}
#include "wake.c"
