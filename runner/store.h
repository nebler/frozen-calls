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
// A row is id, due and computer, and with FROZEN_ADMIN=1 also `noted`: when the call started, when this was saved, and the
// last 8 bytes of `computer`. It is a column of the same row, so it costs no statement. A server that does not know it
// writes the row without it: then the 8 bytes are others, and nobody takes the old time for the new one.
enum { NOTED = 24 };
void noted(const rk_sql_value *row, u *started, u *saved); // 0: not known
// Whether a row can go on here: 0, or why not. It loads the program if that is in the store, and changes nothing else.
const char *row_judge(const struct actor *, const rk_sql_value *row, struct row *);
// Whether a save of `size` bytes is over FROZEN_SAVE_BYTES. A call that was saved with more before, under another limit,
// may go on. `large_said` is the message for the caller and the record.
int too_large(const struct call *, size_t size);
const char *large_said(size_t size);
// Says in the log, at most once a second, that a call is saved with FROZEN_SAVE_WARN_BYTES or more.
void large_warn(size_t size);
#define LARGE "save_too_large"
extern size_t large_size; // of the save that store_send refused last
// Fills a call from its row. Returns 0, or why it cannot be continued.
const char *from_row(struct call *, const rk_sql_value *);
