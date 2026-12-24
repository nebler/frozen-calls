// Which call runs next: those that are ready, in order, and those that wait for a time. Knows no clock.
#pragma once
#include "call.h"
void ready(struct call *);
struct call *next_ready(void); // or 0
int any_ready(void);
void later(struct call *);     // at `wake`
void not_later(struct call *); // it does not wait any more
struct call *due(u time);      // the earliest call whose time has come, or 0
u next_due(void);              // its time, or the largest number
