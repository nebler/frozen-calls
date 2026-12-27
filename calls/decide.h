// What a server decides about the numbered calls of one actor: a function of events, without input, output, clock or
// randomness. The C counterpart of sim/decisions.py; sim/INTERFACE.md describes every event and action. calls/pipe.c lets the
// simulator test this file, calls/calls.c uses it in the server. All texts are opaque here: compared or passed on, never read.
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "names.h"
typedef const char *str;
enum state { OPEN, WAITING, ASKING, ENDED, FORGOTTEN, DAMAGED };
enum kind { ACCEPTED, SAVED, WAIT, OUTGOING, INCOMING, END, FORGET };
struct entry {
    char *call, *input, *parent, *child, *to, *child_input, *reply_value, *reply_fault, *value, *fault, *payload;
    int64_t step, due;
    enum state state;
    bool mine, runnable, replied;
    struct name name;
};
struct change {
    enum kind kind;
    char *call, *input, *parent, *child, *to, *value, *fault, *payload, *successor; // successor: an END that starts this call again under another number
    int64_t step, wait; // wait: of a WAIT, or until the deadline of an OUTGOING if `dated`
    bool dated;
};
enum what { A_COMMIT, A_RUN, A_KILL, A_REPLY, A_UNKNOWN, A_WAKE_AT, A_FORGET_AT, A_REQUEST, A_REQUEST_DONE, A_THANKS, A_REFUSE_ROW,
            A_SET_ALARM, A_DROP_ALARM, A_CUT_AT, A_REOPEN, A_GONE, A_EMPTY, A_ALARM_AT, A_ASLEEP, A_ASK_NEEDED };
struct todo {
    enum what what;
    int64_t n;       // the ticket, run, due time or limit
    int64_t step;
    char *conn, *call, *value, *fault, *child, *to, *input;
    struct change c; // A_COMMIT
    struct entry *row; // A_RUN: valid until the next event
    struct todo *next;
};
struct pair { char *conn, *call, *input, *parent; struct name name; };
struct job { struct change c; struct name name; };
struct decide {
    bool draining, over, resting; // resting: asleep as soon as the alarm for the earliest due time is set
    enum { NO_ALARM, ASKED, SET } alarm;
    struct names rows; // struct entry, by call, like all of these
    int64_t open, damaged, calls_held; // so many rows of this actor have not ended, and so many of them are damaged; so many calls are in `held`
    char *running; // the call that has the turn
    int64_t run, tickets, ticket; // ticket: of the commit on its way, or 0
    struct change flight;
    struct names queue; // struct job
    struct names ready, waiting, held; // struct pair
    struct todo *acts, **acts_end; // what to do now, in this order. Taken with decide_next
};
struct decide *decide_new(void);
struct entry *decide_row(struct decide *, struct entry); // one row of the start transaction, or one that was found; copies its texts
void decide_free(struct decide *);
struct todo *decide_next(struct decide *); // the next action or 0; the caller frees it with decide_done
void decide_done(struct todo *);
struct entry *decide_find(struct decide *, str call);
void decide_drop(struct decide *, str call); // forgets a finished row in memory only. The database still has it

bool decide_waits(struct decide *, str conn, str call); // this caller waits for the end of an accepted call

void on_opened(struct decide *);
void on_ask(struct decide *, str conn, str call, str input, str parent);
void on_cancel(struct decide *, str conn, str call);
void on_again(struct decide *, str conn, str call, str successor); // optional: ends the call and starts its successor in one commit
void on_alarm_set(struct decide *);
void on_effect(struct decide *, str call, int64_t run, struct change op);
void on_committed(struct decide *, int64_t ticket, int64_t due);
void on_found(struct decide *, int64_t ticket, struct entry); // the accept did not happen: this row was there already
void on_fenced(struct decide *, int64_t ticket);
void on_unknown(struct decide *, int64_t ticket);
void on_due(struct decide *, str call, int64_t step); // the step of the A_WAKE_AT: the call may have moved on
void on_rest(struct decide *, int64_t now);           // optional: nothing has happened for a while. The actor may go to sleep
void on_left(struct decide *, str conn, str call);    // optional: this caller has gone
void on_answer(struct decide *, str call, str child, str value, str fault);
void on_thanks(struct decide *, str call);
void on_needed(struct decide *, str call, str child, str to); // `to` asks whether our call still needs the answer to its request `child`
void on_forget(struct decide *, str call);
void on_image_back(struct decide *, str call);
void on_planned(struct decide *, struct entry); // a row whose time has come. It was written long ago, so it starts like one that a start has read
void on_drain(struct decide *, int64_t limit);
void on_cut(struct decide *);
extern str DAMAGED_FAULT, CANCELLED_FAULT, CONFLICT_FAULT, REFUSED_FAULT, GONE_FAULT, BUSY_FAULT, DEADLINE_FAULT; // the words for the table's own faults
extern bool decide_ends_damaged, decide_always_alarm;
extern int64_t decide_most; // open calls of one actor; requests of other actors get twice the room. The server has a limit of its own
