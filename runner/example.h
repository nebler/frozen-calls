// Calls that wait at the same place of a program have almost the same memory. With FROZEN_EXAMPLES an actor keeps some
// of them as examples, and of the others only what is different. A call is in this form exactly while it stands in the
// heap of the calls that wait for a time (queue.c): whatever saves, copies or runs it takes it from there first, and
// gets the list of changes as the wall wrote it.
#pragma once
#include "call.h"
void example_pack(struct call *);   // it waits, for longer than a moment
void example_unpack(struct call *); // it waits no more. Its memory is as before, or its state is W_BROKEN
void example_drop(struct call *);   // it is let go: nobody needs its memory
long example_holds(const struct call *);
