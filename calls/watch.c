// See watch.h. The rules are numbered as in sim/watcher.py.
#include "watch.h"
#include <stdlib.h>
#include <string.h>
static unsigned hash(str s) { unsigned h = 5381; while (*s) h = h * 33 ^ (unsigned char)*s++; return h; }
// ---- rows
static struct post *post_find(struct posts *p, str whom) {
    struct post *r = p->room ? p->by[hash(whom) & (p->room - 1)] : 0;
    while (r && strcmp(r->whom, whom)) r = r->same;
    return r;
}
static void post_hang(struct posts *p, struct post *r) { struct post **b = &p->by[hash(r->whom) & (p->room - 1)]; r->same = *b, *b = r; }
static void post_put(struct posts *p, str whom, int64_t nr, int64_t due) { // a row that is there keeps its place
    struct post *r = post_find(p, whom);
    if (!r) {
        if (p->n >= p->room) {
            p->room = p->room ? 2 * p->room : 64, free(p->by), p->by = calloc(p->room, sizeof *p->by);
            for (struct post *q = p->first; q; q = q->next) post_hang(p, q);
        }
        r = calloc(1, sizeof *r), r->whom = strdup(whom), r->prev = p->last;
        *(p->last ? &p->last->next : &p->first) = r, p->last = r, p->n++;
        post_hang(p, r);
    }
    r->nr = nr, r->due = due, r->asked = 0, r->absent = 0;
}
static void post_drop(struct posts *p, struct post *r) {
    struct post **b = &p->by[hash(r->whom) & (p->room - 1)];
    while (*b != r) b = &(*b)->same;
    *b = r->same;
    *(r->prev ? &r->prev->next : &p->first) = r->next, *(r->next ? &r->next->prev : &p->last) = r->prev;
    p->n--, free(r->whom), free(r);
}
static void posts_free(struct posts *p) { while (p->first) post_drop(p, p->first); free(p->by), memset(p, 0, sizeof *p); }

// ---- lists
static void act(struct watcher *w, enum watch_what what, str conn, str whom, int64_t nr) {
    struct watch_act *a = malloc(sizeof *a);
    *a = (struct watch_act){what, conn ? strdup(conn) : 0, whom ? strdup(whom) : 0, nr, 0};
    *w->acts_end = a, w->acts_end = &a->next;
}
struct watch_act *watch_next(struct watcher *w) {
    struct watch_act *a = w->acts;
    if (a && !(w->acts = a->next)) w->acts_end = &w->acts;
    return a;
}
void watch_done(struct watch_act *a) { free(a->conn), free(a->whom), free(a); }
static void wish(struct wish ***end, str conn, str whom, int64_t x) {
    struct wish *n = malloc(sizeof *n);
    *n = (struct wish){conn ? strdup(conn) : 0, strdup(whom), x, 0}, **end = n, *end = &n->next;
}
static struct wish *wish_take(struct wish **l, struct wish ***end) {
    struct wish *n = *l;
    if (n && !(*l = n->next)) *end = l;
    return n;
}
static void wish_free(struct wish *n) { free(n->conn), free(n->whom), free(n); }
struct watcher *watcher_new(int64_t last, bool ready) {
    struct watcher *w = calloc(1, sizeof *w);
    w->last = last, w->ready = ready, w->waiting_end = &w->waiting, w->replies_end = &w->replies, w->acts_end = &w->acts;
    return w;
}
void watcher_row(struct watcher *w, str whom, int64_t nr, int64_t due) { post_put(&w->rows, whom, nr, due); }
void watcher_free(struct watcher *w) {
    for (struct wish *n; (n = wish_take(&w->waiting, &w->waiting_end));) wish_free(n);
    for (struct wish *n; (n = wish_take(&w->replies, &w->replies_end));) wish_free(n);
    for (struct watch_act *a; (a = watch_next(w));) watch_done(a);
    posts_free(&w->rows), posts_free(&w->flight), free(w);
}

// ---- the watcher
static void send(struct watcher *w) { // everything that has come meanwhile goes into one commit
    if (w->ticket || !w->waiting) return;
    w->flight_last = w->last;
    for (struct wish *n; (n = wish_take(&w->waiting, &w->waiting_end)); wish_free(n)) {
        if (n->conn) { // rule 2: a new number, also when there is a row
            post_put(&w->flight, n->whom, ++w->flight_last, n->x);
            wish(&w->replies_end, n->conn, n->whom, w->flight_last);
            continue;
        }
        struct post *r = post_find(&w->flight, n->whom);
        if (!r) r = post_find(&w->rows, n->whom);
        if (r && r->nr == n->x) post_put(&w->flight, n->whom, 0, 0); // rule 2: only by its present number
    }
    act(w, W_KEEP, 0, 0, w->ticket = ++w->tickets);
}
void watch_opened(struct watcher *w) { act(w, W_SET_ALARM, 0, 0, 0); }
void watch_alarm_set(struct watcher *w) { if (!w->ready) act(w, W_SLEEP, 0, 0, 0); } // that proves the alarm: see watching.c
void watch_store(struct watcher *w, str conn, str whom, int64_t due) { if (w->ready) wish(&w->waiting_end, conn, whom, due), send(w); } // rule 4
void watch_remove(struct watcher *w, str whom, int64_t nr) {
    struct post *r = post_find(&w->rows, whom);
    if (r && r->nr == nr) wish(&w->waiting_end, 0, whom, nr), send(w);
}
void watch_committed(struct watcher *w) {
    if (!w->ticket) return;
    w->last = w->flight_last, w->ticket = 0;
    for (struct post *r = w->flight.first; r; r = r->next) {
        struct post *old = post_find(&w->rows, r->whom);
        if (r->nr) post_put(&w->rows, r->whom, r->nr, r->due);
        else if (old) post_drop(&w->rows, old);
    }
    posts_free(&w->flight);
    for (struct wish *n; (n = wish_take(&w->replies, &w->replies_end)); wish_free(n)) act(w, W_STORED, n->conn, n->whom, n->x); // rule 1
    send(w);
}
void watch_fenced(struct watcher *w) { act(w, W_GONE, 0, 0, 0); }
void watch_unknown(struct watcher *w) { act(w, W_REOPEN, 0, 0, 0); }
void watch_tick(struct watcher *w, int64_t now, int64_t again) {
    for (struct post *r = w->rows.first; r; r = r->next)
        if (r->due <= now && r->asked <= now) r->asked = now + again, act(w, W_VISIT, 0, r->whom, r->nr); // rule 3: the row stays
}
void watch_visited(struct watcher *w, str whom, int64_t nr, bool there, int64_t now, int64_t again) { // the row stays: only its actor may say that nothing is open
    struct post *r = post_find(&w->rows, whom);
    if (!r || r->nr != nr) return;
    r->absent = there ? 0 : r->absent < 20 ? r->absent + 1 : 20;
    if (!there) r->asked = again << r->absent < 3600000 ? now + (again << r->absent) : now + 3600000; // twice as long each time, at most an hour
}
void watch_drain(struct watcher *w) { act(w, W_EMPTY, 0, 0, 0); } // whoever got no answer asks again

// ---- the watched actor
static void leave(struct watched *w, bool idle, struct watched_do *d) { if (w->nr && idle) d->remove = w->gone = w->nr, w->nr = 0; }
static struct watched_do both(struct watched *w, struct watched_do d) {
    if (w->job && w->stored && !w->ok) w->ok = d.set = true;
    return d;
}
struct watched_do watched_alarm(struct watched *w) { return w->nr = 0, w->job = w->stored = w->ok = false, (struct watched_do){.store = true}; }
struct watched_do watched_again(struct watched *w) { return (struct watched_do){.store = !w->stored && !w->ok}; }
struct watched_do watched_job(struct watched *w) { return w->job = true, both(w, (struct watched_do){0}); }
struct watched_do watched_stored(struct watched *w, int64_t nr, bool idle) {
    struct watched_do d = {0};
    if (nr <= w->gone || nr <= w->nr) return d; // an old reply says nothing
    w->nr = nr;
    if (w->ok) leave(w, idle, &d); // nobody needs it any more
    else w->stored = true;
    return both(w, d);
}
struct watched_do watched_visit(struct watched *w, int64_t nr, bool idle) { // rule 3: only this actor may say that nothing is open
    struct watched_do d = {0};
    if (nr == w->gone) w->gone = 0; // the removal was lost: say it again
    if (nr > w->nr) w->nr = nr;
    leave(w, idle, &d);
    return d;
}
struct watched_do watched_idle(struct watched *w) { struct watched_do d = {0}; leave(w, true, &d); return d; }
