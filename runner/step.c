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
        return e == EV_DONE ? go_to(DO_ANSWER, AT_COMPUTE, 0) : after_failure(AT_READ_BACK, failures);
    case AT_SAVE_WAIT: // the same row again is harmless
        return e == EV_DONE ? go_to(DO_SLEEP, AT_SLEEP, 0) : after_failure(AT_SAVE_WAIT, failures);
    case AT_READ_BACK:
        if (e == EV_DONE)
            return go_to(DO_CONTINUE, AT_COMPUTE, failures);
        if (e == EV_NO_ROW)
            return go_to(saved ? TELL_LOST : TELL_NOTHING_SAVED, AT_COMPUTE, failures);
        return e == EV_BAD_ROW ? go_to(TELL_LOST, AT_COMPUTE, failures) : after_failure(AT_READ_BACK, failures);
    case AT_RECORD: // doing it twice is harmless
        return e == EV_DONE ? go_to(DO_END, AT_COMPUTE, 0) : after_failure(AT_RECORD, failures);
    case AT_LOAD: // the actor may not serve anybody before it knows its saved calls
        return e == EV_DONE ? go_to(DO_START, AT_COMPUTE, 0) : after_failure(AT_LOAD, failures);
    default: // AT_DIRECT, and places that wait for nothing
        return go_to(DO_ANSWER, AT_COMPUTE, 0);
    }
}
