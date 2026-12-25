// The watcher, as functions of events, without input, output or clock. The C counterpart of sim/watcher.py, proved in model/wake.
//
// Rivet confirms a wake-up job before its engine has the alarm. A server that dies in between strands the call. So before the first
// save of an actor counts, one small actor of the pool, the watcher, has stored that actor's name. It visits those that are overdue.
//
// `struct watcher` is the side of the watcher, `struct watched` the side of an actor with calls. All texts are opaque here.
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef const char *str;
struct post { // a row of the watcher
    char *whom;
    int64_t nr, due, asked;        // nr: 0 in a commit removes the row. asked: not visited again before this time
    int absent;                    // so many visits in a row found no such actor
    struct post *next, *prev, *same; // in the order they came; with the same hash
};
struct posts { struct post *first, *last, **by; size_t n, room; };
enum watch_what { W_SET_ALARM, W_SLEEP, W_KEEP, W_STORED, W_VISIT, W_GONE, W_REOPEN, W_EMPTY };
struct watch_act {
    enum watch_what what;
    char *conn, *whom;
    int64_t nr;                    // the row's number; of W_KEEP: the ticket. Its rows are in `flight`, and `flight_last` belongs to them
    struct watch_act *next;
};
struct wish { char *conn, *whom; int64_t x; struct wish *next; };
struct watcher {
    bool ready;                    // the engine has the alarm of its own job. Before that it takes no actor
    int64_t last, tickets, ticket; // ticket: of the commit on its way, or 0
    struct posts rows, flight;
    int64_t flight_last;
    struct wish *waiting, **waiting_end, *replies, **replies_end;
    struct watch_act *acts, **acts_end;
};
struct watcher *watcher_new(int64_t last, bool ready);
void watcher_row(struct watcher *, str whom, int64_t nr, int64_t due);
void watcher_free(struct watcher *);
struct watch_act *watch_next(struct watcher *); // the next action or 0; the caller frees it with watch_done
void watch_done(struct watch_act *);
void watch_opened(struct watcher *);
void watch_alarm_set(struct watcher *);
void watch_store(struct watcher *, str conn, str whom, int64_t due); // conn comes back with W_STORED
void watch_remove(struct watcher *, str whom, int64_t nr);
void watch_committed(struct watcher *);
void watch_fenced(struct watcher *);
void watch_unknown(struct watcher *);
void watch_tick(struct watcher *, int64_t now, int64_t again);
void watch_visited(struct watcher *, str whom, int64_t nr, bool there, int64_t now, int64_t again); // `there`: false if the engine knows no such actor
void watch_drain(struct watcher *);

// One life of an actor with calls. Zero at its start, with ok = true.
struct watched {
    int64_t nr, gone;              // its present number at the watcher, or 0; the last one it gave back
    bool job, stored, ok;          // the job is confirmed; the watcher has the name; both
};
struct watched_do { bool store, set; int64_t remove; }; // ask to be stored; the alarm is set; tell the watcher that this number is over
struct watched_do watched_alarm(struct watched *);            // an alarm is wanted
struct watched_do watched_again(struct watched *);            // no answer for a while
struct watched_do watched_job(struct watched *);              // Rivet has confirmed the job
struct watched_do watched_stored(struct watched *, int64_t nr, bool idle); // idle: nothing is open
struct watched_do watched_visit(struct watched *, int64_t nr, bool idle);
struct watched_do watched_idle(struct watched *);             // nothing is open any more
