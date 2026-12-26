// What is kept in the actor's own database: its saved calls (_frozen) and the calls that failed (_frozen_failed).
#pragma once
#include "call.h"
#include "row.h"
enum { PLAN = 10 };       // the request that plans a call
#define WAKE_UP "_frozen" // the name of the repeating job, and of the action that it calls
// Sends the request of a place. EV_DONE: it is on its way. Anything else: it was not sent.
enum event store_send(struct call *, enum place);
// Sends the statement in the computer's box. If it was not sent, `ans` says why.
enum event send_statement(struct call *);
// Whether Rivet did not even take the request, because too many of this actor's are waiting (docs/many-calls.md).
int not_taken(const rk_completion *);
int not_tried(const rk_completion *); // the storage has too much to do and did not begin: the same again after a pause
// What a completion means for a call that is at this place.
enum event store_event(const rk_completion *, enum place);
// If this answer to a COMMIT says for certain that it did not happen and never will (docs/refused-commit.md): what to
// tell the program. Otherwise 0: whatever else fails a commit is a doubt.
const char *commit_refused(const rk_completion *);
// Fills a call from its row: id, due, computer. Returns 0, or why it cannot be continued.
const char *from_row(struct call *, const rk_sql_value *);
