#include "step.h"
static struct next go_to(enum act a, enum place p, int failures) {
    return (struct next){a, p, failures, 0};
}
// The storage failed: `p` is what to send next, unless it has failed too often.
static struct next after_failure(enum place p, int failures) {
    if (failures + 1 >= MAX_FAILURES)
        return go_to(GIVE_UP, p, failures + 1);
    return (struct next){DO_SEND, p, failures + 1, 25 << failures};
}
struct next next_step(enum place at, enum event e, int failures, int saved) {
    if (e == EV_LARGE)
        return go_to(END_LARGE, AT_COMPUTE, failures);
    if (e == EV_NEVER) {
        int last = failures + 1 >= MAX_FAILURES;
        if (at == AT_RECORD && !last)
            return go_to(DO_RECORD_PLAIN, AT_RECORD, failures + 1);
        // A transaction may only have ended: the step gets another one, but not for ever.
        if (at == AT_RECORD || at == AT_BEGIN || at == AT_READ_BACK || at >= AT_SAVE_REFUSED && at <= AT_SAVE_SEND ||
            at >= AT_STATEMENT && at <= AT_COMMIT && last)
            return go_to(LET_GO, AT_COMPUTE, failures);
        e = EV_BROKEN; // nobody's in particular: the start and the job
    }
    if (e == EV_EXPIRED) {
        // It would take as long each time. The transaction is over, so the program's error is saved outside of it.
        if (at == AT_STATEMENT || at == AT_SAVE)
            return go_to(DO_SEND, AT_SAVE_REFUSED, 0);
        e = EV_BROKEN; // it only waited behind another one
    }
    switch (at) {
    case AT_BEGIN: // nothing has happened yet, so it can simply be tried again
        return e == EV_DONE ? go_to(DO_SEND, AT_STATEMENT, failures) : after_failure(AT_BEGIN, failures);
    case AT_STATEMENT:
        if (e == EV_DONE)
            return go_to(DO_SEND, AT_SAVE, failures);
        return e == EV_WRONG ? go_to(DO_SEND, AT_UNDO, failures) : after_failure(AT_READ_BACK, failures);
    case AT_UNDO:
        return e == EV_DONE ? go_to(DO_ANSWER, AT_COMPUTE, failures) : after_failure(AT_READ_BACK, failures);
    case AT_SAVE:
        if (e == EV_DONE)
            return go_to(DO_SEND, AT_COMMIT, failures);
        return e == EV_WRONG ? go_to(DO_SEND, AT_UNDO, failures) : after_failure(AT_READ_BACK, failures);
    case AT_COMMIT: // a commit that reports a failure may have happened
        if (e == EV_DONE)
            return saved == RESTS ? go_to(DO_SLEEP, AT_SLEEP, 0)
                                  : go_to(saved == ENDS ? DO_END : DO_ANSWER, AT_COMPUTE, 0);
        if (e == EV_WRONG) // it never happens. The storage answers, so its failures before this do not count
            return go_to(DO_SEND, AT_SAVE_REFUSED, 0);
        return after_failure(AT_READ_BACK, failures);
    case AT_SAVE_WAIT: // the same row again is harmless
        return e == EV_DONE ? go_to(DO_SLEEP, AT_SLEEP, 0) : after_failure(AT_SAVE_WAIT, failures);
    case AT_SAVE_SEND: // nothing has left yet, and the same row again is harmless
        return e == EV_DONE ? go_to(DO_SEND_OUT, AT_COMPUTE, 0) : after_failure(AT_SAVE_SEND, failures);
    case AT_SAVE_REFUSED: // the program hears it only when it is saved. The same row again is harmless
        return e == EV_DONE ? go_to(DO_ANSWER, AT_COMPUTE, 0) : after_failure(AT_SAVE_REFUSED, failures);
    case AT_READ: // after a failure the call reads again, from its row. Nothing is saved, so failures are not forgotten
        return e == EV_BROKEN ? after_failure(AT_READ_BACK, failures) : go_to(DO_ANSWER, AT_COMPUTE, failures);
    case AT_READ_BACK:
        if (e == EV_DONE)
            return go_to(DO_CONTINUE, AT_COMPUTE, failures);
        if (e == EV_NO_ROW && saved == ENDS) // nothing else deletes the row, so the commit happened
            return go_to(DO_END, AT_COMPUTE, 0);
        if (e == EV_NO_ROW && !saved && failures == 1) // nothing of it is there: the whole step once more
            return go_to(DO_SEND, AT_BEGIN, failures);
        if (e == EV_NO_ROW)
            return go_to(saved ? TELL_LOST : TELL_NOTHING_SAVED, AT_COMPUTE, failures);
        return e == EV_BAD_ROW ? go_to(TELL_LOST, AT_COMPUTE, failures) : after_failure(AT_READ_BACK, failures);
    case AT_RECORD: // doing it twice is harmless
        return e == EV_DONE ? go_to(DO_END, AT_COMPUTE, 0) : after_failure(AT_RECORD, failures);
    case AT_LOAD: // the actor may not serve anybody before it knows its saved calls
        return e == EV_DONE ? go_to(DO_START, AT_COMPUTE, 0) : after_failure(AT_LOAD, failures);
    case AT_WAKE_UP: // before the saved calls are read, so that none continues without it
        return e == EV_DONE ? go_to(DO_SEND, AT_LOAD, failures) : after_failure(AT_WAKE_UP, failures);
    case AT_WAKE_UP_AGAIN: // before the call computes, so before its first save
        return e == EV_DONE ? go_to(DO_ANSWER, AT_COMPUTE, 0) : after_failure(AT_WAKE_UP_AGAIN, failures);
    case AT_ALARM_STORED: // asking again is harmless
        return e == EV_DONE ? go_to(DO_ANSWER, AT_COMPUTE, 0) : after_failure(AT_ALARM_STORED, failures);
    case AT_EARLIEST:
        return e == EV_DONE     ? go_to(DO_SEND, AT_SLOWER, 0)
               : e == EV_NO_ROW ? go_to(DO_SEND, AT_NO_WAKE_UP, 0)
                                : go_to(DO_FORGET, AT_COMPUTE, 0); // nobody knows: the job stays as it is
    case AT_SLOWER: // one statement changes the job, so there is one at every moment, with the old period or the new
                    // one
    case AT_NO_WAKE_UP: // the next call makes a new one either way
        return go_to(DO_FORGET, AT_COMPUTE, 0);
    default: // AT_DIRECT, and places that wait for nothing
        return go_to(DO_ANSWER, AT_COMPUTE, 0);
    }
}
