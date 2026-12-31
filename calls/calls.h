// Calls with a number of their caller: the table of calls, in the actor's own database. See calls/README.md.
#pragma once
#include "call.h"
enum { CALLS_TABLES = 7 }; // so many statements it adds
void calls_tables(struct type *);
void calls_opening(struct actor *, u reply); // the actor starts: a new life. Answers `reply` once its rows are read, then its open calls go on
void calls_closing(struct actor *);     // the actor has ended: everything of it leaves memory, its rows stay
int calls_open(struct actor *);         // something of the table still needs the repeating job
// An actor whose actions take turns (runner/dispatch.c). Requests with a number wait in a line of their own, and so do planned calls whose time has come.
int calls_busy(struct actor *);         // one of them is under way, or may be
u calls_turn(struct actor *);           // when the first that waits came, or the largest number
void calls_take_turn(struct actor *);   // that one starts
void calls_leave(struct actor *);       // the actor has to leave this server. Called after each piece of work until it is gone
void calls_woken(struct actor *);       // the repeating job has fired
void calls_job(struct actor *, int ok); // the repeating job is set, or could not be
void calls_done(const rk_completion *); // an answer whose user_data has its lowest bit set
// For an operator (runner/admin.h): rowid and all columns of the calls that have not ended, one of these rows in words, and its end.
// calls_judge: in one word whether it can go on here, with the hashes of its row and of its number.
rk_status calls_page(struct actor *, int64_t after, int64_t most, u user_data);
void calls_say(struct actor *, struct buf *, const rk_sql_value *row);
const char *calls_judge(struct actor *, const rk_sql_value *row, uint8_t state[32], uint8_t number[32]);
void calls_end(struct actor *, const rk_sql_value *row, struct ask *ender); // answers with admin_ended
struct actor *calls_actor(u user_data);  // whose answer that is
int calls_action(const rk_completion *, struct actor *, const rk_ev_action *); // 1 if the request was for the table
// A call of the table, `kept`, goes through dispatch.c like any other, except here:
void calls_write(struct call *);                          // it asks for a statement
void calls_written(struct call *, const rk_completion *); // the statement was answered
void calls_wait(struct call *);                           // it asks for a wait until `due`
const char *calls_ask(struct call *, rk_str);              // it asks another actor. Returns what is wrong with the request, or 0
const char *calls_event(struct call *, rk_str name, rk_str args); // it sends an event. The same
const char *calls_step(struct call *, u *step);              // its number, and which step it is making
void calls_due(struct call *);                            // whose time has come: its wait is over, or it tries again after calls_broken
void calls_broken(struct call *);                         // the machine under its computer failed: not its fault. Lets go of `call`
void calls_clean(struct actor *);                         // old records of failed calls go, if there is a limit
void calls_said(struct call *, rk_str);                   // why its program crashed, for the log
void calls_over(struct call *);                           // it has ended: `pend` and `failed`
