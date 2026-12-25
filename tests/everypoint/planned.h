// The names of calls/planned.h for the simpler table of planned.c in this folder, which starts nothing. The server has the real one too.
#define planned_number simple_planned_number
#define planned_add simple_planned_add
#define planned_saved simple_planned_saved
#define planned_page simple_planned_page
#define planned_cancel simple_planned_cancel
// Planned calls: rows of _calls that start at a later time. The row is the truth, a job only wakes the actor. 
#pragma once
#include "../../runner/call.h"
enum { PLANNED_NUMBER = 4 + 64 }; // "due:" and 64 hexadecimal digits
struct planned {
    rk_str number;
    int64_t due; // time of day in ns, like every `due` here. Rivet's jobs count in ms: round up
    rk_str action, args; // args: the CBOR array, as a caller would send it
};
// The digits are those of an outward request, only the first four letters differ. `call`: the caller's number, or 0 and then `own` counts.
void planned_number(const struct owner *, const char *call, u own, u counter, char out[PLANNED_NUMBER + 1]);
// 1. Sends one statement in the open transaction k->tx. Its answer comes to `user_data` like any other: one row = it is there;
// no row = a newer start has this actor, undo the step. Returns 0 when it was sent, or why not, and then nothing was sent:
// "too_large", "bad_action", "bad_number": the program's mistake; "later": the table is being read again, try the step again;
// "storage": the statement could not be sent. Only while the repeating job is confirmed: a row that is saved before it could wait
// for ever if the server dies in between.
const char *planned_add(struct call *k, const struct planned *, u user_data);
// After the commit and before the job is set. The table tells the watcher the due time, if there is one. Sends at most a message.
void planned_saved(struct actor *, int64_t due);
// 2. No function: calls_action takes the action PLANNED_DUE with [number] by itself, only with has_scheduled_fire, and answers Rivet.
// The row starts if its time has come, waits here if the job came early, and nothing happens if it has run or was cancelled.
#define PLANNED_DUE "_due"
// 3. One page of the rows that have not started, the earliest first: the columns are number, due. One that is due is among them until
// it has started. The table starts these itself, at each start and whenever the repeating job fires, with or without their own job.
// A limit of 1 gives the earliest. A row is seen from the commit that writes it. First page: 0 and an empty text; then the due and number of the last row. false: not sent.
bool planned_page(struct actor *, int64_t after_due, rk_str after_number, int limit, u user_data);
// 4. Cancels a row that has not started, in k->tx if there is one. One row = cancelled, its number stays and never runs.
// No row = it has started or ended, there is no such number, or a newer start has this actor. false: not sent.
bool planned_cancel(struct call *k, rk_str number, u user_data);
