// The actors that run here and their calls: from the first moment until nothing of them is left in memory.
#pragma once
#include "call.h"
struct actor **find(u handle);   // where the actor is, or where it belongs
void actor_gone(struct actor *); // lets go of an actor that has ended, once it has no calls
struct call *newcall(struct actor *, u reply);
void drop(struct call *);
void frozen(struct call *, int yes);
void rests(struct call *, int yes);
