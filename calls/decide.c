// See decide.h. The comments name the action of model/table (T:) or model/handover (H:) that a piece of code carries out.
#include "decide.h"
#include <stdlib.h>
#include <string.h>
str DAMAGED_FAULT = "damaged", CANCELLED_FAULT = "cancelled", CONFLICT_FAULT = "conflict", REFUSED_FAULT = "refused", GONE_FAULT = "gone", BUSY_FAULT = "busy", DEADLINE_FAULT = "deadline";
int64_t decide_most = INT64_MAX;
bool decide_ends_damaged = true; // decision 5 of 2026-12-24
bool decide_always_alarm = false; // the reference sets the alarm at every start, also when nothing is open
static char *dup(str s) { return s ? strdup(s) : 0; }
static bool same(str a, str b) { return a && b ? !strcmp(a, b) : a == b; }
static void put(char **to, str s) { char *n = dup(s); free(*to); *to = n; }

// ---- rows
#define ENTRY(n) MEMBER(struct entry, name, n)
#define PAIR(n) MEMBER(struct pair, name, n)
#define JOB(n) MEMBER(struct job, name, n)
struct entry *decide_find(struct decide *d, str call) { return ENTRY(names_find(&d->rows, call)); }
static bool over(struct entry *r) { return r->state == ENDED || r->state == FORGOTTEN; }
static void count(struct decide *d, struct entry *r, int one) { // before its state changes and after. Nobody goes through all rows to know how many are open
    if (r->mine && !over(r)) d->open += one, d->damaged += r->state == DAMAGED ? one : 0;
}
struct entry *decide_row(struct decide *d, struct entry v) {
    struct entry *r = malloc(sizeof *r);
    *r = v;
    char **t = &r->call;
    for (int i = 0; i < 11; i++) t[i] = dup(t[i]);
    names_add(&d->rows, &r->name, r->call), count(d, r, 1);
    return r;
}
static void row_free(struct entry *r) { char **t = &r->call; for (int i = 0; i < 11; i++) free(t[i]); free(r); }

// ---- changes, actions, lists
static struct change copy(struct change c) { char **t = &c.call; for (int i = 0; i < 9; i++) t[i] = dup(t[i]); return c; }
static void clear(struct change *c) { char **t = &c->call; for (int i = 0; i < 9; i++) free(t[i]); memset(c, 0, sizeof *c); }
static void act(struct decide *d, struct todo a) {
    struct todo *n = malloc(sizeof *n);
    *n = a, n->next = 0;
    char **t = &n->conn;
    for (int i = 0; i < 7; i++) t[i] = dup(t[i]);
    n->c = copy(a.c), *d->acts_end = n, d->acts_end = &n->next;
}
#define ACT(...) act(d, (struct todo){__VA_ARGS__})
struct todo *decide_next(struct decide *d) {
    struct todo *a = d->acts;
    if (a && !(d->acts = a->next)) d->acts_end = &d->acts;
    return a;
}
void decide_done(struct todo *a) { char **t = &a->conn; for (int i = 0; i < 7; i++) free(t[i]); clear(&a->c); free(a); }
static void add(struct names *l, str conn, str call, str input, str parent) {
    struct pair *n = malloc(sizeof *n);
    *n = (struct pair){dup(conn), dup(call), dup(input), dup(parent)};
    names_add(l, &n->name, n->call);
}
static struct pair *take(struct names *l, str call) { // the first with this call, or the first of all; the caller drops it
    struct name *n = call ? names_find(l, call) : l->first;
    if (n) names_drop(l, n);
    return PAIR(n);
}
static void drop(struct pair *p) { free(p->conn), free(p->call), free(p->input), free(p->parent), free(p); }
static struct name *has(struct names *l, str call, str conn) {
    struct name *n = names_find(l, call);
    while (n && conn && !same(PAIR(n)->conn, conn)) n = names_again(n);
    return n;
}
static void hold(struct decide *d, str conn, str call, str input, str parent) { d->calls_held += !has(&d->held, call, 0), add(&d->held, conn, call, input, parent); }
static struct pair *let_go(struct decide *d, str call) { // out of `held`
    struct pair *p = take(&d->held, call);
    if (p) d->calls_held -= !has(&d->held, p->call, 0);
    return p;
}
struct decide *decide_new(void) {
    struct decide *d = calloc(1, sizeof *d);
    d->acts_end = &d->acts;
    return d;
}
void decide_free(struct decide *d) {
    for (struct name *n; (n = d->rows.first);) names_drop(&d->rows, n), row_free(ENTRY(n));
    for (struct todo *a; (a = decide_next(d));) decide_done(a);
    for (struct name *n; (n = d->queue.first);) names_drop(&d->queue, n), clear(&JOB(n)->c), free(JOB(n));
    struct names *l[] = {&d->ready, &d->waiting, &d->held};
    struct pair *p;
    for (int i = 0; i < 3; i++) while ((p = take(l[i], 0))) drop(p);
    clear(&d->flight), free(d->running), free(d);
}
void decide_drop(struct decide *d, str call) {
    struct entry *r = decide_find(d, call);
    if (r && (over(r) || !r->mine)) names_drop(&d->rows, &r->name), row_free(r);
}

// ---- commits: one at a time
static bool coming(struct decide *d, str call) { // a commit for this call waits or is on its way
    return (d->ticket && !strcmp(d->flight.call, call)) || names_find(&d->queue, call);
}
static void send(struct decide *d) {
    if (d->ticket || !d->queue.n) return;
    struct job *j = JOB(d->queue.first);
    names_drop(&d->queue, &j->name), d->flight = j->c, free(j);
    d->ticket = ++d->tickets;
    ACT(A_COMMIT, d->ticket, .c = d->flight);
}
static void change(struct decide *d, struct change c) {
    struct job *j = malloc(sizeof *j);
    j->c = copy(c), names_add(&d->queue, &j->name, j->c.call);
    send(d);
}
static bool is_running(struct decide *d, str call) { return d->running && !strcmp(d->running, call); }
static void stop_running(struct decide *d) { free(d->running), d->running = 0; }
static void start(struct decide *d, struct entry *r) {
    put(&d->running, r->call);
    ACT(A_RUN, ++d->run, .call = r->call, .row = r);
}
static void tell(struct decide *d, str call, str value, str fault) { // T: Reply. Only called once the outcome is committed
    for (struct pair *p; (p = take(&d->waiting, call));) ACT(A_REPLY, .conn = p->conn, .call = (char *)call, .value = (char *)value, .fault = (char *)fault), drop(p);
}
static void tell_all_unknown(struct decide *d) { // T: GiveUp, said by the server
    for (struct pair *p; (p = take(&d->waiting, 0));) {
        ACT(A_UNKNOWN, .conn = p->conn, .call = p->call);
        for (struct pair *q; (q = take(&d->waiting, p->call));) ACT(A_UNKNOWN, .conn = q->conn, .call = q->call), drop(q);
        drop(p);
    }
    for (struct pair *p; (p = let_go(d, 0));) ACT(A_UNKNOWN, .conn = p->conn, .call = p->call), drop(p);
}
static void leave(struct decide *d, enum what how) {
    if (d->running) ACT(A_KILL, d->run, .call = d->running), stop_running(d);
    tell_all_unknown(d);
    d->over = true;
    ACT(how);
}
static void go_on(struct decide *d) {
    send(d);
    if (d->draining) {
        if (!d->running && !d->ticket && !d->queue.n) leave(d, A_EMPTY);
        return;
    }
    if (!d->running && d->ready.n) {
        struct pair *p = take(&d->ready, 0);
        start(d, decide_find(d, p->call)), drop(p);
    }
    if (d->alarm != SET || d->running || d->ticket || d->held.n) return;
    if (d->open > (decide_ends_damaged ? 0 : d->damaged)) return;
    d->alarm = NO_ALARM;
    ACT(A_DROP_ALARM); // H: Retire. Only now: nothing is open, and no commit is in doubt in this life
}

// ---- the start of a life: every open call goes on from its row, asked for or not. T: Load, H: Start
static void take_up(struct decide *d, struct entry *r) {
    if (r->state == ENDED) ACT(A_FORGET_AT, .call = r->call);
    else if (!r->runnable) return; // the image of its build is gone: it stays, is listed, and keeps the alarm. It does not ask either: without its program no answer can be saved
    else if (r->state == ASKING) {
        ACT(A_REQUEST, .call = r->call, .child = r->child, .to = r->to, .input = r->child_input);
        if (r->due) ACT(A_WAKE_AT, r->due, r->step, .call = r->call);
    }
    else if (r->state == WAITING) ACT(A_WAKE_AT, r->due, r->step, .call = r->call);
    else if (r->state == OPEN) add(&d->ready, 0, r->call, 0, 0);
}
static void stay(struct decide *d) { if (d->resting) d->resting = false, d->alarm = ASKED, ACT(A_SET_ALARM); }
static void ask_alarm(struct decide *d) { if (d->alarm == NO_ALARM) d->alarm = ASKED, ACT(A_SET_ALARM); }
static void resume(struct decide *d, struct entry *r) { // what a server does with a row that it has just read
    if (r->state == DAMAGED) ACT(A_REFUSE_ROW, .call = r->call);
    if (!r->mine) return; // a copy of an actor stands still for what it inherited
    if (r->state != DAMAGED) take_up(d, r);
    else if (decide_ends_damaged) change(d, (struct change){END, r->call, .fault = (char *)DAMAGED_FAULT, .step = r->step + 1});
}
void on_opened(struct decide *d) {
    if (d->open) ask_alarm(d);
    if (decide_always_alarm) ask_alarm(d);
    for (struct name *n = d->rows.first; n; n = n->next) resume(d, ENTRY(n));
    go_on(d);
}
void on_image_back(struct decide *d, str call) {
    struct entry *r = decide_find(d, call);
    if (d->over || !r || r->runnable) return;
    r->runnable = true;
    if ((r->state == OPEN || r->state == WAITING || r->state == ASKING) && r->mine && !d->draining && !coming(d, call)) take_up(d, r), go_on(d);
}
void on_planned(struct decide *d, struct entry v) {
    if (d->over || d->draining || decide_find(d, v.call)) return;
    stay(d), ask_alarm(d), resume(d, decide_row(d, v)), go_on(d);
}

// ---- requests
static bool idle(struct decide *d) { return !(d->running || d->ticket || d->queue.n || d->ready.n || d->held.n || d->draining || d->waiting.n); }
static void accept(struct decide *d, struct pair *p) { // first the alarm, then the row: H: Register before Accept
    if (d->alarm == SET && !coming(d, p->call) && !decide_find(d, p->call)) change(d, (struct change){ACCEPTED, p->call, .input = p->input, .parent = p->parent});
}
static void accept_held(struct decide *d) { for (struct name *n = d->held.first; n; n = n->next) accept(d, PAIR(n)); }
static bool full(struct decide *d, str call, str parent) { // the callers of other actors' requests were accepted already: twice the room
    int64_t n = d->open + d->calls_held;
    if (has(&d->held, call, 0)) return false;
    return parent ? n / 2 >= decide_most : n >= decide_most;
}
static void ask(struct decide *d, str conn, str call, str input, str parent) { // T: Arrive
    if (d->draining) { ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call); return; }
    stay(d);
    struct entry *r = decide_find(d, call);
    if (!r && full(d, call, parent)) {
        if (parent) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call); // it only asks again; "busy" would be recorded there
        else ACT(A_REPLY, .conn = (char *)conn, .call = (char *)call, .fault = (char *)BUSY_FAULT);
        return;
    }
    if (!r) {
        hold(d, conn, call, input, parent);
        ask_alarm(d), accept(d, PAIR(d->held.last)); // for everybody before a commit is on its way already
        return;
    }
#define SAY(v, f) ACT(A_REPLY, .conn = (char *)conn, .call = (char *)call, .value = (char *)(v), .fault = (char *)(f))
    if (r->state == DAMAGED && !decide_ends_damaged) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else if (!r->mine) SAY(0, REFUSED_FAULT);
    else if (r->input && r->state != DAMAGED && !same(r->input, input)) SAY(0, CONFLICT_FAULT);
    else if (r->state == ENDED) SAY(r->value, r->fault);
    else if (r->state == FORGOTTEN) SAY(0, GONE_FAULT);
    else if (!has(&d->waiting, call, conn)) add(&d->waiting, conn, call, 0, 0);
}
void on_ask(struct decide *d, str conn, str call, str input, str parent) {
    if (d->over) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else ask(d, conn, call, input, parent);
}
static void cancel(struct decide *d, str conn, str call, str successor) { // T: Cancel
    struct entry *r = decide_find(d, call);
    if (!d->over && r && r->state == ENDED) SAY(r->value, r->fault);
    else if (!d->over && r && r->state == FORGOTTEN) SAY(0, GONE_FAULT);
    else if (d->over || (r && (r->state == DAMAGED || !r->mine)) || d->draining || d->ticket || d->queue.n || d->alarm != SET) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else {
        if (is_running(d, call)) ACT(A_KILL, d->run, .call = (char *)call), stop_running(d);
        struct pair *p = take(&d->ready, call);
        if (p) drop(p);
        add(&d->waiting, conn, call, 0, 0);
        change(d, (struct change){END, (char *)call, .fault = (char *)CANCELLED_FAULT, .successor = (char *)successor, .step = r ? r->step + 1 : 1});
    }
}
void on_cancel(struct decide *d, str conn, str call) { cancel(d, conn, call, 0); }
void on_again(struct decide *d, str conn, str call, str successor) { // a repeat finds the outcome and starts nothing
    struct entry *r = decide_find(d, call);
    if (d->over || !r || (!over(r) && decide_find(d, successor))) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else cancel(d, conn, call, successor);
}
void on_alarm_set(struct decide *d) {
    if (d->over) return;
    if (d->resting) { idle(d) ? leave(d, A_ASLEEP) : stay(d); return; }
    if (d->alarm == ASKED) d->alarm = SET;
    accept_held(d), go_on(d);
}

// ---- sleeping: an actor whose calls all wait needs no server until the first of them is due
void on_rest(struct decide *d, int64_t now) {
    int64_t first = 0;
    if (d->over || d->alarm != SET || !idle(d)) return;
    for (struct name *n = d->rows.first; n; n = n->next) {
        struct entry *r = ENTRY(n);
        if (!r->mine || over(r)) continue;
        if (r->state != WAITING || !r->runnable || r->due <= now) return;
        if (!first || r->due < first) first = r->due;
    }
    if (first) d->alarm = ASKED, d->resting = true, ACT(A_ALARM_AT, first);
}
bool decide_waits(struct decide *d, str conn, str call) { return !d->over && has(&d->waiting, call, conn); }
void on_left(struct decide *d, str conn, str call) { // nobody waits there any more. The call goes on
    if (d->over) return;
    struct name *n = has(&d->waiting, call, conn);
    if (n) names_drop(&d->waiting, n), drop(PAIR(n));
}

// ---- what became of a commit
static void ask_again(struct decide *d, str call) {
    struct names mine = {0};
    struct pair *p;
    while ((p = let_go(d, call))) names_add(&mine, &p->name, p->call);
    while ((p = take(&mine, 0))) ask(d, p->conn, p->call, p->input, p->parent), drop(p);
}
void on_effect(struct decide *d, str call, int64_t run, struct change op) { // T: Step, Trap
    if (d->over || !is_running(d, call) || d->run != run) return;
    op.call = (char *)call, op.step = decide_find(d, call)->step + 1;
    change(d, op);
}
void on_committed(struct decide *d, int64_t ticket, int64_t due) {
    if (d->over || d->ticket != ticket) return;
    struct change c = d->flight;
    memset(&d->flight, 0, sizeof c), d->ticket = 0;
    struct entry *r = decide_find(d, c.call);
    if (!r) r = decide_row(d, (struct entry){c.call, c.input, c.parent, .state = OPEN, .mine = true, .runnable = true});
    if (c.kind == ACCEPTED) {
        add(&d->ready, 0, c.call, 0, 0);
        ask_again(d, c.call);
    } else {
        char *child = r->child, *to = r->to;
        count(d, r, -1);
        r->child = r->to = 0;
        r->step = c.step, r->due = due, r->replied = false;
        put(&r->child_input, 0), put(&r->reply_value, 0), put(&r->reply_fault, 0);
        if (c.kind != INCOMING) put(&r->payload, c.kind == END || c.kind == FORGET ? 0 : c.payload);
        r->state = c.kind == WAIT ? WAITING : c.kind == OUTGOING ? ASKING : c.kind == END ? ENDED : c.kind == FORGET ? FORGOTTEN : OPEN;
        count(d, r, 1);
        if (c.kind == OUTGOING) put(&r->child, c.child), put(&r->to, c.to), put(&r->child_input, c.input);
        if (c.kind == INCOMING) r->replied = true, put(&r->reply_value, c.value), put(&r->reply_fault, c.fault);
        if (c.kind == END || c.kind == FORGET) put(&r->value, c.value), put(&r->fault, c.fault);
        if (child) ACT(A_REQUEST_DONE, .call = c.call, .child = child);
        if (c.kind == SAVED && d->running && !d->draining) start(d, r);
        else if (is_running(d, c.call)) stop_running(d);
        if (c.kind == WAIT) ACT(A_WAKE_AT, due, c.step, .call = c.call);
        if (c.kind == OUTGOING) ACT(A_REQUEST, .call = c.call, .child = c.child, .to = c.to, .input = c.input);
        if (c.kind == OUTGOING && due) ACT(A_WAKE_AT, due, c.step, .call = c.call);
        if (c.kind == INCOMING) {
            ACT(A_THANKS, .call = c.call, .child = child, .to = to);
            if (r->runnable) add(&d->ready, 0, c.call, 0, 0);
        }
        if (c.kind == END) {
            ACT(A_FORGET_AT, .call = c.call);
            tell(d, c.call, c.value, c.fault);
            if (c.successor) decide_row(d, (struct entry){c.successor, r->input, .state = OPEN, .mine = true, .runnable = true}), add(&d->ready, 0, c.successor, 0, 0);
            ask_again(d, c.call);
        }
        free(child), free(to);
    }
    clear(&c), go_on(d);
}
void on_found(struct decide *d, int64_t ticket, struct entry v) { // T: Arrive at a row that is there. Look and insert were one transaction
    if (d->over || d->ticket != ticket) return;
    d->ticket = 0, clear(&d->flight);
    if (v.state == DAMAGED) { // a finished row that cannot be read. Its outcome was told once, so no other may be recorded
        ACT(A_REFUSE_ROW, .call = v.call);
        for (struct pair *p; (p = let_go(d, v.call));) ACT(A_UNKNOWN, .conn = p->conn, .call = p->call), drop(p);
        go_on(d);
        return;
    }
    struct entry *r = decide_find(d, v.call);
    if (!r) r = decide_row(d, v), r->mine && !over(r) && r->state != DAMAGED ? take_up(d, r) : (void)0;
    ask_again(d, r->call), go_on(d);
}
void on_fenced(struct decide *d, int64_t ticket) { if (!d->over && d->ticket == ticket) leave(d, A_GONE); }
void on_unknown(struct decide *d, int64_t ticket) { // it may have happened, or happen later: read the rows again in a new life
    if (!d->over && d->ticket == ticket) leave(d, d->draining ? A_EMPTY : A_REOPEN);
}

// ---- time, answers of other actors, forgetting, leaving
void on_due(struct decide *d, str call, int64_t step) {
    struct entry *r = decide_find(d, call);
    if (d->over || d->draining || !r || r->step != step) return; // or it is the time of an earlier wait
    if (coming(d, call)) return; // somebody cancels it. If that commit fails, the next life asks for the time again
    if (r->state == ASKING && r->due) // the deadline: the asker records an outcome of its own
        change(d, (struct change){INCOMING, (char *)call, .child = r->child, .fault = (char *)DEADLINE_FAULT, .step = r->step + 1});
    if (r->state != WAITING || !r->runnable || has(&d->ready, call, 0) || is_running(d, call)) return;
    stay(d), add(&d->ready, 0, call, 0, 0), go_on(d);
}
void on_answer(struct decide *d, str call, str child, str value, str fault) {
    struct entry *r = decide_find(d, call);
    if (!d->over && r && r->state == ASKING && same(r->child, child) && !d->draining && !coming(d, call))
        change(d, (struct change){INCOMING, (char *)call, .child = (char *)child, .value = (char *)value, .fault = (char *)fault, .step = r->step + 1});
}
static void forget(struct decide *d, str call) { // T: Forget. The answer goes, the number stays
    struct entry *r = decide_find(d, call);
    if (!d->over && r && r->state == ENDED && r->mine && !d->draining && !coming(d, call)) change(d, (struct change){FORGET, (char *)call, .step = r->step + 1});
}
void on_thanks(struct decide *d, str call) { forget(d, call); }
void on_forget(struct decide *d, str call) { // an answer for another actor goes only after its thanks. That was said once and can be lost: so ask
    struct entry *r = decide_find(d, call);
    if (!r || r->state != ENDED || !r->parent || !r->mine) forget(d, call);
    else if (!d->over && !d->draining) ACT(A_ASK_NEEDED, .call = (char *)call, .to = r->parent), ACT(A_FORGET_AT, .call = (char *)call);
}
void on_needed(struct decide *d, str call, str child, str to) { // only a call that is over needs no answers. That it does not wait for this one says nothing
    struct entry *r = decide_find(d, call);
    if (!d->over && r && over(r) && r->mine) ACT(A_THANKS, .call = (char *)call, .child = (char *)child, .to = (char *)to);
}
void on_drain(struct decide *d, int64_t limit) {
    if (d->over) return;
    d->draining = true;
    tell_all_unknown(d);
    for (struct name *n = d->queue.first, *next; n; n = next) {
        struct job *j = JOB(n);
        next = n->next;
        if (!is_running(d, j->c.call)) names_drop(&d->queue, n), clear(&j->c), free(j);
    }
    for (struct pair *p; (p = take(&d->ready, 0));) drop(p);
    ACT(A_CUT_AT, limit);
    go_on(d);
}
void on_cut(struct decide *d) {
    if (d->over) return;
    if (d->running && !coming(d, d->running)) ACT(A_KILL, d->run, .call = d->running), stop_running(d);
    go_on(d);
}
