// An actor that runs here, and one call of it.
#pragma once
#include "codec.h"
#include "owner.h"
#include "step.h"
struct type {
    rk_str name;
    u sleep_ms, action_ms;
    size_t nmig;
    rk_str *mig;
    int turns;    // its actions take turns (one_at_a_time): one starts when the one before has ended (docs/turns.md)
    size_t looks; // not 0: this one only looks. If it finds something, the one after it is left out
};
enum wake_up { REMOVED, THERE, LEAVING }; // the repeating job that wakes an actor with saved calls
struct left { // a saved call that this server cannot continue, but another can, or this one once the image is there
    u id, image;
};
struct ask; // of an operator (admin.h)
struct actor {
    u h;
    struct type *t;
    struct owner owner;
    struct buf id;     // what Rivet calls it. Two lives of it have the same
    struct buf info;   // what Context.info answers, as the program reads it
    uint8_t named[16]; // who it is for those who know only its name and key (calls/letter.h)
    int calls, ended, stopping;
    int owed;    // it has ended, and an answer is still missing
    int resting; // calls that only wait, and are saved as they are
    int busy;    // this actor is being worked on: it may not go away yet
    u leaving;   // Rivet wants it off this server since then, by the clock that nobody sets
    enum wake_up wake_up;
    int plans;     // a call that waits for its time has been seen here
    int admin;     // requests of an operator that are not answered yet (admin.h)
    int beats;     // 1 while it is asked when the job has to fire next, or the job is moved: that counts in `calls`
    int beat_more; // something changed since: once more
    struct call *setting; // the change of the job that is on its way. Rivet gives two at a time no order
    u earliest;           // when the first call that waits for its time is due, as far as this server knows. 0: none
    u planned;            // counts what this server writes about them: an answer from before is not used
    int alarm_stored;     // the engine has said that it has the alarm of that job (FROZEN_ALARM_STORED)
    int up;               // it has started: its saved calls are known
    int waiting, room;    // how many saved calls are in `left`, and how many fit
    struct left *left;    // those that could not be continued here
    int nwas, at;         // while they are read once more: how many there were, and the next one
    struct left *was;     // and which
    long bytes;           // of its frozen calls
    struct example *examples; // of its calls that wait (example.h)
    int nexamples;
    u last;                                // the last saved call that was read while it starts
    struct watching *watching;             // only in the watcher of the pool (calls/)
    struct table *table;                   // its calls with a number of their caller (calls/)
    struct call *all;                      // its calls, linked by `sister`
    struct call *ready_first, *ready_last; // those that are ready, linked by `next`
    int inside;                          // with turns: how many of its calls have theirs. After a start perhaps several
    struct call *turn_first, *turn_last; // with turns: those that wait for theirs, linked by `behind`
    u came;                              // when the last request came, by the wall clock, but no two at once
    int asking; // how many of its calls wait for an answer of the database outside a transaction
    struct call *line_first, *line_last; // those that may not ask yet, linked by `behind`
    struct actor *after;                 // the actor whose turn is after this one
    struct actor *next, *twin;           // in the tables of handles and of IDs
};
// One event being worked on: an action in its computer, or the migrations of an actor that starts.
struct call {
    // While a call waits for long, its memory can end after the list of `c` (example.h): what others look at in the
    // meantime stands before that.
    struct actor *a;
    struct call *sister, **me;
    u due;  // when its wait ends, on the wall clock
    u wake; // when to take it from the heap: `due`, or the next try after a failure of the storage
    u reply;
    struct packed *packed; // the memory of `c`, as what makes it different from an example (example.h)
    long counted;          // bytes in frozen_bytes
    size_t slot;           // its place in the heap, counted from 1
    uint32_t small;        // not 0: its memory ends early, and so many bytes behind that say what the rest was
    enum place at : 8;
    unsigned resting : 1, // counted in its actor's `resting`
        dead : 1,
        has_turn : 1, // counted in its actor's `inside`
        in_turn : 1,  // it stands in its actor's line for a turn: nothing of it has run, and `pend` holds its input
        held : 1,    // read from its row, continued when its actor has started
        in_line : 1; // its change of the job is sent after the one that is on its way
    struct comp c;
    u clock, clock_at, clock_up; // its own clock said `clock` at this time of day and this uptime (0: another server)
    u inv, cancel, id, tx, awake;
    int failures, saved, failed; // failed: `pend` holds an error as its outcome, not an answer
    int sent, queued, again;     // sent: a request is on its way. again: taken from the heap, it sends once more
    u plan;                      // when the call starts that this step plans; 0: it plans none
    u effects;                   // how many numbered requests it has sent, or is about to send
    int reads;                   // plain reads since its last save (docs/skip-reads.md)
    u read_since;                // the first of them was then, by the clock that nobody sets
    u read_step;                 // with a number: the step that they follow
    int sending;                 // its row says that the last of them is to be sent: `pend` holds it
    int http;                    // 1 while an async outbound HTTP request is in flight (http.h)
    u http_seed;                 // per-call nonce for non-durable outbound HTTP idempotency keys
    struct kept *kept;           // a call of the table of calls (calls/)
    int planning;                // it waits for the repeating job, and then plans a call
    int beat;  // no call: it only moves the repeating job to the earliest call that waits for its time
    u planned; // the actor's `planned` when the earliest call was asked for
    int job;   // no call: it only sees to the repeating job, for the table of calls
    size_t mig;
    int large;         // its row had more than FROZEN_SAVE_BYTES when it was read: the limit is not for this call here
    int crashed;       // it did not end by itself: its last row is kept (FROZEN_CRASHED)
    struct buf why;    // and what its program said of that, for the record only: it may hold data
    struct ask *ender; // the operator who ends it, until its row is gone
    u started; // when it came, on the wall clock. 0: not known (FROZEN_ADMIN)
    struct call *next;
    int asking;  // counted in its actor's `asking`
    int in_wait; // it stands in its actor's line until it may ask
    struct call *behind, *before;
    u came; // its place in the line for a turn (docs/turns.md)
    int ends; // ENDS: the commit on its way, or the last one, holds its end too: `end` is what its caller hears
              // RESTS: the commit on its way holds the wait after it too: `ahead` is the call at that wait
    struct buf end;
    u end_wait; // the waits that are left until then
    struct comp ahead;
    u rest_ns;       // how long it waits
    struct buf pend; // the answer the computer gets when this step is saved, or the outcome of the call
};
struct counters {
    u live, peak, done, crashed, frozen_bytes, peak_bytes, slices, busy_ns, resumed, handed_on, starts, refused, saves,
        saved_bytes, unanswered, // unanswered: actors that have ended and still miss an answer
        uneven,                  // uneven: actors that ended with `bytes` not 0
        copies;                  // copies: of calls at a wait after their write (ahead.h), that nobody has freed yet
};
extern struct counters count;
extern rk_runtime *rt;
