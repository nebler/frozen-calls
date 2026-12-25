// The shell around watch.c on the watcher's side: the actor `_frozen_watcher`, one for each pool, inside the server. See calls/README.md.
#pragma once
#include "call.h"
#define WATCHER "_frozen_watcher"
int watching_is(struct actor *);
struct type watching_type(void);
void watching_opening(struct actor *, u reply); // it starts: a new life. Answers `reply` when its rows are read
void watching_action(const rk_completion *, struct actor *, const rk_ev_action *);
void watching_done(const rk_completion *);      // an answer whose user_data has its two lowest bits set
struct actor *watching_actor(u user_data);
void watching_leave(struct actor *);            // Rivet wants it off this server. Called after each piece of work
void watching_slept(struct actor *, u reply);    // Rivet puts it to sleep, and waits for this reply
void watching_closing(struct actor *);          // it has ended
void watching_run(void);                        // from the server's loop: who is overdue?
