// What a server decides about the numbered calls of one actor: a function of events, without input, output, clock or
// randomness. The C counterpart of sim/decisions.py; sim/INTERFACE.md describes every event and action. calls/pipe.c lets the
// simulator test this file, calls/calls.c uses it in the server. All texts are opaque here: compared or passed on, never read.
#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef const char *str;
enum state { OPEN, WAITING, ASKING, ENDED, FORGOTTEN, DAMAGED };
enum kind { ACCEPTED, SAVED, WAIT, OUTGOING, INCOMING, END, FORGET };
struct entry {
    char *call, *input, *parent, *child, *to, *child_input, *reply_value, *reply_fault, *value, *fault, *payload;
    int64_t step, due;
    enum state state;
    bool mine, runnable, replied;
    struct entry *next, *same; // all rows in the order they came; rows with the same hash
};
struct change {
    enum kind kind;
    char *call, *input, *parent, *child, *to, *value, *fault, *payload;
    int64_t step, wait;
};
enum what { A_COMMIT, A_RUN, A_KILL, A_REPLY, A_UNKNOWN, A_WAKE_AT, A_FORGET_AT, A_REQUEST, A_REQUEST_DONE, A_THANKS, A_REFUSE_ROW,
            A_SET_ALARM, A_DROP_ALARM, A_CUT_AT, A_REOPEN, A_GONE, A_EMPTY };
struct todo {
    enum what what;
    int64_t n;       // the ticket, run, due time or limit
    int64_t step;
    char *conn, *call, *value, *fault, *child, *to, *input;
    struct change c; // A_COMMIT
    struct entry *row; // A_RUN: valid until the next event
    struct todo *next;
};
struct pair { char *conn, *call, *input, *parent; struct pair *next; };
struct job { struct change c; struct job *next; };
struct decide {
    bool draining, over;
    enum { NO_ALARM, ASKED, SET } alarm;
    struct entry *rows, **rows_end, *by[256];
    char *running; // the call that has the turn
    int64_t run, tickets, ticket; // ticket: of the commit on its way, or 0
    struct change flight;
    struct job *queue;
    struct pair *ready, *waiting, *held;
    struct todo *acts, **acts_end; // what to do now, in this order. Taken with decide_next
};
struct decide *decide_new(void);
struct entry *decide_row(struct decide *, struct entry); // one row of the start transaction, or one that was found; copies its texts
void decide_free(struct decide *);
struct todo *decide_next(struct decide *); // the next action or 0; the caller frees it with decide_done
void decide_done(struct todo *);
struct entry *decide_find(struct decide *, str call);
void decide_drop(struct decide *, str call); // forgets a finished row in memory only. The database still has it

void on_opened(struct decide *);
void on_ask(struct decide *, str conn, str call, str input, str parent);
void on_cancel(struct decide *, str conn, str call);
void on_alarm_set(struct decide *);
void on_effect(struct decide *, str call, int64_t run, struct change op);
void on_committed(struct decide *, int64_t ticket, int64_t due);
void on_found(struct decide *, int64_t ticket, struct entry); // the accept did not happen: this row was there already
void on_fenced(struct decide *, int64_t ticket);
void on_unknown(struct decide *, int64_t ticket);
void on_due(struct decide *, str call);
void on_answer(struct decide *, str call, str child, str value, str fault);
void on_thanks(struct decide *, str call);
void on_forget(struct decide *, str call);
void on_image_back(struct decide *, str call);
void on_drain(struct decide *, int64_t limit);
void on_cut(struct decide *);
extern str DAMAGED_FAULT, CANCELLED_FAULT, CONFLICT_FAULT, REFUSED_FAULT, GONE_FAULT; // the words for the table's own faults
extern bool decide_ends_damaged, decide_always_alarm;
