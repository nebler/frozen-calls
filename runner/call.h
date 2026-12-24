// An actor that runs here, and one call of it.
#pragma once
#include "codec.h"
#include "step.h"
struct type {
    rk_str name;
    u sleep_ms, action_ms;
    size_t nmig;
    rk_str *mig;
};
struct actor {
    u h;
    struct type *t;
    int calls, ended, stopping;
    struct call *all; // its calls, linked by `sister`
    struct actor *next;
};
// One event being worked on: an action in its computer, or the migrations of an actor that starts.
struct call {
    struct comp c;
    struct actor *a;
    u reply, inv, cancel, id, tx, awake;
    u due;  // when its wait ends, on the wall clock
    u wake; // when to take it from the heap: `due`, or the next try after a failure of the storage
    enum place at;
    int failures, saved, failed;   // failed: `pend` holds an error as its outcome, not an answer
    int sent, queued, again, dead; // sent: a request is on its way. again: taken from the heap, it sends once more
    size_t mig, slot;              // slot: its place in the heap, counted from 1
    long counted;                  // bytes in frozen_bytes
    struct call *next, *sister, **me;
    struct buf pend; // the answer the computer gets when this step is saved, or the outcome of the call
};
struct counters {
    u live, peak, done, crashed, frozen_bytes, peak_bytes, slices, busy_ns, resumed, refused, saves, saved_bytes;
};
extern struct counters count;
extern rk_runtime *rt;
enum { CPU_LIMIT = 1000000000 }; // ns of computing per call
