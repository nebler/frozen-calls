// The actors that run here and their calls: from the first moment until nothing of them is left in memory.
#pragma once
#include "call.h"
struct actor **find(u handle);     // where the actor is, or where it belongs
struct actor **life_of(rk_str id); // the life of this actor that has not ended here, or where it belongs
void actor_gone(struct actor *);   // lets go of an actor that has ended, but for what late answers need
struct call *newcall(struct actor *, u reply);
void drop(struct call *);
void leaves(struct actor *, u id, u image); // a saved call stays in its row, because its program is not here
void frozen(struct call *, int yes);
// It does not run, but stays in the machine: its memory is counted when something else needs that.
void lingers(struct call *);
// Now: before another call runs, and before anybody asks how much memory the calls take.
void displace(void);
void rests(struct call *, int yes);
