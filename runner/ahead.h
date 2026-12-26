#pragma once
#include "call.h"
// What this call does once it gets the answer in `pend`, if it asks for nothing but short waits before. A copy finds it
// out: the call itself stays as it is.
// ENDS: `end` holds what its caller hears, and `end_wait` how long that takes. Only where `ends` allows it.
// FAILS: `end` holds the three texts of its error. Only with `ends` AT_ONCE, which takes no end after a wait.
// RESTS: it comes to a wait that has to be saved. `ahead` is the copy at that wait, `due` and `rest_ns` say how long.
// 0: anything else.
enum { FAILS = 4, AT_ONCE = 2 }; // beside ENDS and RESTS (step.h)
int look_ahead(struct call *, int ends, int rests);
// The commit with that wait in it has happened: the copy that got there is the call now. The wait counts from here, as if
// the program had asked for it only then. The time in the row is for another server.
void ahead_joined(struct call *);
void ahead_drop(struct call *); // the copy at the wait is not needed: the call did not get there
