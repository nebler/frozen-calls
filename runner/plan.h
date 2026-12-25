// Calls that a call plans for later (docs/effects.md): a row in the table of calls, written with the call's own save.
// The repeating job sees to it that the actor is awake in time.
#pragma once
#include "call.h"
enum event plan_send(struct call *);                          // the request in the box, in the transaction of this step
enum event plan_answer(struct call *, const rk_completion *); // `ans`: the new call's number
int plan_saved(struct call *);                                // the step is committed. Returns 1 if it planned a call
extern const int plans_known;                                 // 0: this server has no table for them
enum event plan_earliest(struct call *);                      // asks for the earliest call that waits for its time
enum event plan_earliest_is(struct call *, const rk_completion *); // `due` is its time. EV_NO_ROW: none waits
u plan_beat(const struct actor *);      // of the job while a call is open, or at a start: the usual one, or less
u plan_period(u due, u now, u longest); // of the repeating job until then, in ms
