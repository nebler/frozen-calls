#pragma once
#include "call.h"
// What this call does once it gets the answer in `pend`, if it asks for nothing but short waits before. A copy finds it
// out: the call itself stays as it is.
// ENDS: `end` holds what its caller hears, and `end_wait` how long that takes. Only where `ends` allows it.
// RESTS: it comes to a wait that has to be saved. `ahead` is the copy at that wait, `due` and `rest_ns` say how long.
// 0: anything else.
int look_ahead(struct call *, int ends, int rests);
void ahead_drop(struct call *); // the copy at the wait is not needed: the call did not get there
