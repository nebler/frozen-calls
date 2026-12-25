#pragma once
#include "call.h"
// Whether this call ends without asking for anything but short waits, once it gets the answer in `pend`. Then `end`
// holds what its caller hears, and `end_wait` how long that takes. A copy finds it out: the call itself stays as it is.
int ends_ahead(struct call *);
