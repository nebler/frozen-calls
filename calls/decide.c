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
static unsigned bucket(str s) { unsigned h = 5381; while (*s) h = h * 33 ^ (unsigned char)*s++; return h & 255; }
struct entry *decide_find(struct decide *d, str call) {
    struct entry *r = d->by[bucket(call)];
    while (r && strcmp(r->call, call)) r = r->same;
    return r;
}
struct entry *decide_row(struct decide *d, struct entry v) {
    struct entry *r = malloc(sizeof *r);
    *r = v;
    char **t = &r->call;
    for (int i = 0; i < 11; i++) t[i] = dup(t[i]);
    r->next = 0, *d->rows_end = r, d->rows_end = &r->next;
    r->same = d->by[bucket(r->call)], d->by[bucket(r->call)] = r;
    return r;
}
static void row_free(struct entry *r) { char **t = &r->call; for (int i = 0; i < 11; i++) free(t[i]); free(r); }
static bool over(struct entry *r) { return r->state == ENDED || r->state == FORGOTTEN; }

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
static void add(struct pair **l, str conn, str call, str input, str parent) {
    struct pair *n = malloc(sizeof *n);
    *n = (struct pair){dup(conn), dup(call), dup(input), dup(parent), 0};
    while (*l) l = &(*l)->next;
    *l = n;
}
static struct pair *take(struct pair **l, str call) { // the first with this call, or the first of all; the caller drops it
    while (*l && call && strcmp((*l)->call, call)) l = &(*l)->next;
    struct pair *p = *l;
    if (p) *l = p->next;
    return p;
}
static void drop(struct pair *p) { free(p->conn), free(p->call), free(p->input), free(p->parent), free(p); }
static bool has(struct pair *l, str call, str conn) {
    for (; l; l = l->next) if (!strcmp(l->call, call) && (!conn || same(l->conn, conn))) return true;
    return false;
}
struct decide *decide_new(void) {
    struct decide *d = calloc(1, sizeof *d);
    d->rows_end = &d->rows, d->acts_end = &d->acts;
    return d;
}
void decide_free(struct decide *d) {
    for (struct entry *r = d->rows, *n; r; r = n) n = r->next, row_free(r);
    for (struct todo *a; (a = decide_next(d));) decide_done(a);
    for (struct job *j = d->queue, *n; j; j = n) n = j->next, clear(&j->c), free(j);
    struct pair **l[] = {&d->ready, &d->waiting, &d->held}, *p;
    for (int i = 0; i < 3; i++) while ((p = take(l[i], 0))) drop(p);
    clear(&d->flight), free(d->running), free(d);
}
void decide_drop(struct decide *d, str call) {
    struct entry **p = &d->rows, **s = &d->by[bucket(call)];
    while (*p && strcmp((*p)->call, call)) p = &(*p)->next;
    if (!*p || (!over(*p) && (*p)->mine)) return;
    struct entry *r = *p;
    if (!(*p = r->next)) d->rows_end = p;
    while (*s != r) s = &(*s)->same;
    *s = r->same, row_free(r);
}

// ---- commits: one at a time
static bool coming(struct decide *d, str call) { // a commit for this call waits or is on its way
    if (d->ticket && !strcmp(d->flight.call, call)) return true;
    for (struct job *j = d->queue; j; j = j->next) if (!strcmp(j->c.call, call)) return true;
    return false;
}
static void send(struct decide *d) {
    if (d->ticket || !d->queue) return;
    struct job *j = d->queue;
    d->queue = j->next, d->flight = j->c, free(j);
    d->ticket = ++d->tickets;
    ACT(A_COMMIT, d->ticket, .c = d->flight);
}
static void change(struct decide *d, struct change c) {
    struct job *j = malloc(sizeof *j), **l = &d->queue;
    *j = (struct job){copy(c), 0};
    while (*l) l = &(*l)->next;
    *l = j;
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
    for (struct pair *p; (p = take(&d->held, 0));) ACT(A_UNKNOWN, .conn = p->conn, .call = p->call), drop(p);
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
        if (!d->running && !d->ticket && !d->queue) leave(d, A_EMPTY);
        return;
    }
    if (!d->running && d->ready) {
        struct pair *p = take(&d->ready, 0);
        start(d, decide_find(d, p->call)), drop(p);
    }
    if (d->alarm != SET || d->running || d->ticket || d->held) return;
    for (struct entry *r = d->rows; r; r = r->next) if (r->mine && !over(r) && (r->state != DAMAGED || decide_ends_damaged)) return;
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
    for (struct entry *r = d->rows; r; r = r->next) if (r->mine && !over(r)) ask_alarm(d);
    if (decide_always_alarm) ask_alarm(d);
    for (struct entry *r = d->rows; r; r = r->next) resume(d, r);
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
static bool idle(struct decide *d) { return !(d->running || d->ticket || d->queue || d->ready || d->held || d->draining || d->waiting); }
static void accept_held(struct decide *d) { // first the alarm, then the row: H: Register before Accept
    if (d->alarm != SET) return;
    for (struct pair *p = d->held; p; p = p->next)
        if (!coming(d, p->call) && !decide_find(d, p->call)) change(d, (struct change){ACCEPTED, p->call, .input = p->input, .parent = p->parent});
}
static bool full(struct decide *d, str call, str parent) { // the callers of other actors' requests were accepted already: twice the room
    int64_t n = 0;
    if (has(d->held, call, 0)) return false;
    for (struct entry *r = d->rows; r; r = r->next) n += r->mine && !over(r);
    for (struct pair *p = d->held; p; p = p->next) n += !has(p->next, p->call, 0);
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
        add(&d->held, conn, call, input, parent);
        ask_alarm(d), accept_held(d);
        return;
    }
#define SAY(v, f) ACT(A_REPLY, .conn = (char *)conn, .call = (char *)call, .value = (char *)(v), .fault = (char *)(f))
    if (r->state == DAMAGED && !decide_ends_damaged) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else if (!r->mine) SAY(0, REFUSED_FAULT);
    else if (r->input && r->state != DAMAGED && !same(r->input, input)) SAY(0, CONFLICT_FAULT);
    else if (r->state == ENDED) SAY(r->value, r->fault);
    else if (r->state == FORGOTTEN) SAY(0, GONE_FAULT);
    else if (!has(d->waiting, call, conn)) add(&d->waiting, conn, call, 0, 0);
}
void on_ask(struct decide *d, str conn, str call, str input, str parent) {
    if (d->over) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
    else ask(d, conn, call, input, parent);
}
static void cancel(struct decide *d, str conn, str call, str successor) { // T: Cancel
    struct entry *r = decide_find(d, call);
    if (!d->over && r && r->state == ENDED) SAY(r->value, r->fault);
    else if (!d->over && r && r->state == FORGOTTEN) SAY(0, GONE_FAULT);
    else if (d->over || (r && (r->state == DAMAGED || !r->mine)) || d->draining || d->ticket || d->queue || d->alarm != SET) ACT(A_UNKNOWN, .conn = (char *)conn, .call = (char *)call);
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
    for (struct entry *r = d->rows; r; r = r->next) {
        if (!r->mine || over(r)) continue;
        if (r->state != WAITING || !r->runnable || r->due <= now) return;
        if (!first || r->due < first) first = r->due;
    }
    if (first) d->alarm = ASKED, d->resting = true, ACT(A_ALARM_AT, first);
}
bool decide_waits(struct decide *d, str conn, str call) { return !d->over && has(d->waiting, call, conn); }
void on_left(struct decide *d, str conn, str call) { // nobody waits there any more. The call goes on
    if (d->over) return;
    for (struct pair **l = &d->waiting, *p; (p = *l); l = &p->next)
        if (!strcmp(p->call, call) && same(p->conn, conn)) { *l = p->next, drop(p); return; }
}

// ---- what became of a commit
static void ask_again(struct decide *d, str call) {
    struct pair *mine = 0, **end = &mine, *p;
    while ((p = take(&d->held, call))) p->next = 0, *end = p, end = &p->next;
    while ((p = mine)) mine = p->next, ask(d, p->conn, p->call, p->input, p->parent), drop(p);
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
        r->child = r->to = 0;
        r->step = c.step, r->due = due, r->replied = false;
        put(&r->child_input, 0), put(&r->reply_value, 0), put(&r->reply_fault, 0);
        if (c.kind != INCOMING) put(&r->payload, c.kind == END || c.kind == FORGET ? 0 : c.payload);
        r->state = c.kind == WAIT ? WAITING : c.kind == OUTGOING ? ASKING : c.kind == END ? ENDED : c.kind == FORGET ? FORGOTTEN : OPEN;
        if (c.kind == OUTGOING) put(&r->child, c.child), put(&r->to, c.to), put(&r->child_input, c.input);
        if (c.kind == INCOMING) r->replied = true, put(&r->reply_value, c.value), put(&r->reply_fault, c.fault);
        if (c.kind == END || c.kind == FORGET) put(&r->value, c.value), put(&r->fault, c.fault);
        if (child) ACT(A_REQUEST_DONE, .child = child);
        if (c.kind == SAVED && d->running && !d->draining) start(d, r);
        else if (is_running(d, c.call)) stop_running(d);
        if (c.kind == WAIT) ACT(A_WAKE_AT, due, c.step, .call = c.call);
        if (c.kind == OUTGOING) ACT(A_REQUEST, .call = c.call, .child = c.child, .to = c.to, .input = c.input);
        if (c.kind == OUTGOING && due) ACT(A_WAKE_AT, due, c.step, .call = c.call);
        if (c.kind == INCOMING) {
            ACT(A_THANKS, .child = child, .to = to);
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
        for (struct pair *p; has(d->held, v.call, 0) && (p = take(&d->held, v.call));) ACT(A_UNKNOWN, .conn = p->conn, .call = p->call), drop(p);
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
    if (r->state != WAITING || !r->runnable || has(d->ready, call, 0) || is_running(d, call)) return;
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
    if (!d->over && r && over(r) && r->mine) ACT(A_THANKS, .child = (char *)child, .to = (char *)to);
}
void on_drain(struct decide *d, int64_t limit) {
    if (d->over) return;
    d->draining = true;
    tell_all_unknown(d);
    for (struct job **l = &d->queue, *j; (j = *l);)
        if (is_running(d, j->c.call)) l = &j->next;
        else *l = j->next, clear(&j->c), free(j);
    for (struct pair *p; (p = take(&d->ready, 0));) drop(p);
    ACT(A_CUT_AT, limit);
    go_on(d);
}
void on_cut(struct decide *d) {
    if (d->over) return;
    if (d->running && !coming(d, d->running)) ACT(A_KILL, d->run, .call = d->running), stop_running(d);
    go_on(d);
}
