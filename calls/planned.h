// Planned calls: rows of _calls that start at a later time. The row is the truth. Rivet's one repeating job only wakes the actor; the
// server keeps it while a row waits (runner/dispatch.c), and the table starts whatever is due.
#pragma once
#include "call.h"
#define DUE "due:" // the numbers of planned calls begin with this. No caller can use one
enum { PLANNED_NUMBER = 4 + 64 };
struct planned {
    rk_str number;
    int64_t due;         // time of day in ns, like every `due` here
    rk_str action, args; // args: the CBOR array, as a caller would send it
};
// The digits are those of an outward request (calls/README.md), only the first four letters differ. `call`: the caller's number, or 0
// and then `own` counts.
void planned_number(const struct owner *, const char *call, u own, u counter, char out[PLANNED_NUMBER + 1]);
// Sends one statement in the open transaction k->tx. Its answer comes to `user_data` like any other: one row = it is there, also if the
// same number was planned before, and then it stays as it was. Whether this server may still write is checked where the step itself is
// saved, in the same transaction. Returns 0 when it was sent, or why not, and then
// nothing was sent: "too_large", "bad_action", "bad_number": the program's mistake; "storage": the statement could not be sent. Only while the repeating job is confirmed: a row that is saved before it could
// wait for ever if the server dies in between.
const char *planned_add(struct call *k, const struct planned *, u user_data);
// After the commit, in the same turn and before the job is set. From here on the table looks at the time of the row too.
// Also after a commit in doubt: for a row that is not there it costs one look at the database, and nothing else hears of it.
void planned_saved(struct actor *, int64_t due);
// When the earliest row that waits is due, without a request to the database; 0: none. A row that waits is here, and from its due time on
// it counts in calls_open, so in one turn it is never in neither.
int64_t planned_next(struct actor *);
// One page of the rows that wait, the earliest first: the columns are number, due. First page: 0 and an empty text; then the due and
// number of the last row. A limit of 1 gives the earliest. false: not sent.
// A row is on the page until its call has saved something, so for a moment it is here and counts in calls_open. The answer takes time: a
// row that is saved after the request is not on it. planned_next knows that one.
// Whoever wants to remove the repeating job has to ask calls_open when the answer is there, whatever it said before the request: Rivet
// keeps no order between two requests, so the row may have begun and saved before the page was read, and then it is on no page.
// It is a plain read, so it also works while the actor starts, before calls_opening: once the migrations are done and a->owner is set
// (owner_ask). planned_next answers 0 until the start is over.
bool planned_page(struct actor *, int64_t after_due, rk_str after_number, int limit, u user_data);
// Cancels a row that has not started, in k->tx if there is one. One row = cancelled: its number stays and never runs. No row = it has
// started or ended, there is no such number, or the table has begun a newer life. false: not sent.
bool planned_cancel(struct call *k, rk_str number, u user_data);
