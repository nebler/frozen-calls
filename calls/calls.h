// The table of calls: numbered calls of an actor, their kept answers, and the wake-up that goes with them. calls/README.md.
// Included by server.c after its own types; calls.c and wake.c are included further down in the same file.
#pragma once
#include "decide.h"
#include "walls/sha256.h"
// Hooks in server.c. A hook that returns 1 has taken over.
static int calls_action(const rk_completion *, struct actor *, const rk_ev_action *); // a request with a number, or for one
static void calls_opening(struct actor *);                                            // the actor is awake
static int calls_popped(struct call *);          // before a call computes: it may be over, or its wait has ended
static int calls_door(struct call *);            // a call asks for something: 1 taken over, 2 the answer is in `ans`
static void calls_over(struct call *, int failed, rk_str, rk_str, rk_str); // a call has ended: answer, or group, code, message
static void calls_written(struct call *, const rk_completion *);           // the write of a call was carried out, not committed
static void calls_done(const rk_completion *);   // an operation of calls.c or wake.c is complete (user_data is odd)
static void calls_gone(struct actor *);          // the actor's memory is freed
static void calls_tables(struct type *);         // adds the tables to the migrations
// The wake-up: one repeating job of Rivet for each actor with open calls (wake.c).
static int wake_first(struct call *);            // for saved calls without a number: 1 if the call must wait for the job
static void wake_want(struct actor *);           // answers with calls_alarm, at once if the job is confirmed
static void wake_tick(struct actor *);           // the job has fired. The only place where it is removed
static void calls_alarm(struct actor *, int ok);
enum { W_SET = 100, W_COUNT, W_DROP };            // its operations
static void wake_done(struct actor *, int what, const rk_completion *);
