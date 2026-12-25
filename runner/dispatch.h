// What happens in the server: Rivet's events, the requests of the computers, and whose turn it is.
#pragma once
#include "call.h"
enum { MAX_TYPES = 32 };
extern struct type types[MAX_TYPES]; // the kinds of actor in the image
extern int ntypes;
extern int durable; // calls are saved
void event(const rk_completion *);
void go(struct call *, const char *in, size_t n); // lets its computer go on. The call can be over and gone after this
void planned_now(struct call *); // a step that planned a call is committed, or perhaps: the job has to be in time for it
void need_job(struct actor *);                    // answers with calls_job
void started(struct actor *);                     // Rivet knows that the actor has started: its saved calls go on
void settled(struct actor *);                     // after work on an actor outside event(), which counted it in `busy`
void run_some(void);                              // calls whose time has come, and one that is ready
