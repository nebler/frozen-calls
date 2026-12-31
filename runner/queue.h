// Which call runs next: those that are ready, in order, and those that wait for a time. Knows no clock.
#pragma once
#include "call.h"
void ready(struct call *);
struct call *next_ready(void); // or 0
int any_ready(void);
void later(struct call *);             // at `wake`. The call can be at another place after this (example.h)
struct call *not_later(struct call *); // it does not wait any more. Returns where it is now
struct call *due(u time);              // the earliest call whose time has come, or 0
// Each actor's line of calls that may not ask the database yet, in order.
void hold_back(struct call *);
struct call *held_back(struct actor *); // the first of them, taken out, or 0
void not_held_back(struct call *);
// Each actor's line of calls that may not start yet, because its actions take turns. In order, and by the same links.
void turn_wait(struct call *);
void turn_leave(struct call *);
u next_due(void); // its time, or the largest number
