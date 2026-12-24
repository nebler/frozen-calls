// The wake-up of an actor with saved calls: a repeating job of Rivet, because Rivet starts no actor of a lost server by
// itself (tests/real/RESULTS.md). The rules are those of model/handover:
//   - it is set and confirmed before the first accept or save, and set again in every life that needs it;
//   - it stays when it fires;
//   - it is removed only when it fires and finds nothing open, nothing in memory and no commit in doubt. While the removal is
//     on its way nothing is accepted; whoever needs the job then waits until it is set again.
// Removing it only when it fires costs one unneeded wake-up, and saves two writes for every call that comes alone.
static int64_t wake_ms(void) {
    static int64_t ms;
    if (!ms) ms = getenv("CALL_WAKE_MS") ? atoll(getenv("CALL_WAKE_MS")) : 15000;
    return ms < 5000 ? 5000 : ms; // Rivet's shortest interval
}
static void wake_send(struct actor *a, int what) {
    struct wake *w = &a->wake;
    rk_status s;
    u me = op_new(a, what, 0);
    w->busy = 1;
    if (what == W_SET) s = rk_cron_every(rt, a->h, S("_frozen_wake"), wake_ms(), S("_frozen_wake"), (rk_bytes){(const uint8_t *)"\x80", 1}, true, 0, me, 0);
    else if (what == W_COUNT) s = rk_sql_execute(rt, a->h, S("SELECT count(*) FROM _frozen"), 0, 0, me, 0);
    else s = rk_cron_delete(rt, a->h, S("_frozen_wake"), me, 0);
    if (s) op_refused(me);
}
static void wake_told(struct actor *a, int ok) { // to everybody who waits for the job
    struct call *k = a->wake.line;
    a->wake.line = 0;
    if (a->wake.table) a->wake.table = 0, calls_alarm(a, ok);
    for (struct call *n; k; k = n) {
        n = k->next;
        ans.n = 0;
        if (!ok) undo(k);
        else if (*(u *)k->c.box == 26) {
            k->stage = TX_BEGIN;
            if (rk_sql_begin_transaction(rt, k->inv ? k->inv : a->h, 0, S("step"), (u)k, 0)) undo(k);
        } else if (serve(k)) size_(k, -1), go(k, ans.p, ans.n);
    }
}
static int wake_there(struct actor *a) { return a->wake.there && !a->wake.busy; }
static void wake_want(struct actor *a) {
    a->wake.table = 1;
    if (wake_there(a)) wake_told(a, 1);
    else if (!a->wake.busy) wake_send(a, W_SET);
}
static int wake_first(struct call *k) {
    struct actor *a = k->a;
    u op = k->c.len >= 8 ? *(u *)k->c.box : 0;
    if ((op != 26 && op != 27) || wake_there(a)) return 0;
    size_(k, 1);
    k->next = a->wake.line, a->wake.line = k;
    if (!a->wake.busy) wake_send(a, W_SET);
    return 1;
}
static int wake_idle(struct actor *a) { return !a->plain && !a->wake.line && !a->wake.table && calls_idle(a); }
static void wake_tick(struct actor *a) {
    a->wake.there = 1; // it fired, so it exists
    if (!a->wake.busy && wake_idle(a)) wake_send(a, W_COUNT);
}
static void wake_done(struct actor *a, int what, const rk_completion *c) {
    struct wake *w = &a->wake;
    const rk_op_result *o = c->payload;
    int ok = !c->status;
    w->busy = 0;
    if (what == W_SET) {
        w->there = ok;
        wake_told(a, ok);
        return;
    }
    if (what == W_COUNT && ok && o->sql->row_count == 1 && !o->sql->cells[0].integer && wake_idle(a)) {
        w->there = 0; // from here on whoever needs the job waits, and then sets it again
        wake_send(a, W_DROP);
        return;
    }
    if (what == W_DROP) w->there = 0; // also when it failed: a job that is still there is set again, or fires and is removed
    if (!w->there && (w->table || w->line)) wake_send(a, W_SET);
    else if (w->table || w->line) wake_told(a, 1);
}
