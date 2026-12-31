// What happens in the server: Rivet's events, the requests of the computers, and whose turn it is.
#pragma once
#include "call.h"
enum { MAX_TYPES = 32 };
extern struct type types[MAX_TYPES]; // the kinds of actor in the image
extern int ntypes;
void event(const rk_completion *);
void go(struct call *, const char *in, size_t n); // lets its computer go on. The call can be over and gone after this
// An operator ends the call of this row, which was judged a moment ago. 0: it is on its way, and `ender` hears of it (admin_ended).
// Otherwise why not now: nothing has happened then.
const char *end_saved(struct actor *, u id, u due, struct ask *ender);
void planned_now(struct call *); // a step that planned a call is committed, or perhaps: the job has to be in time for it
// The call cannot be saved, because that takes more than FROZEN_SAVE_BYTES: it ends with that error. It is gone after this.
void end_large(struct call *, size_t size);
void need_job(struct actor *);                    // answers with calls_job
void started(struct actor *);                     // Rivet knows that the actor has started: its saved calls go on
void settled(struct actor *);                     // after work on an actor outside event(), which counted it in `busy`
int turn_free(struct actor *); // its actions take turns, and none of its calls is under way, here or in its rows
u came_now(struct actor *);    // the time of a request that comes now: later than the one before
void run_some(void);                              // calls whose time has come, and one that is ready
