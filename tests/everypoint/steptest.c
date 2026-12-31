// Every place, event and count of failures through next_step: what must hold whatever the storage does.
#include <stdio.h>
#include "step.h"
static int wrong;
#define MUST(x, what)                                                                                                  \
    if (!(x) && ++wrong)                                                                                               \
    printf("%s: place %d, event %d, failures %d, saved %d -> act %d, place %d\n", what, p, e, f, saved, n.act, n.place)
int main(void) {
    int tried = 0;
    for (int p = AT_BEGIN; p <= AT_NO_WAKE_UP; p++)
        for (int e = EV_DONE; e <= EV_BAD_ROW; e++)
            for (int f = 0; f <= MAX_FAILURES; f++)
                for (int saved = 0; saved <= RESTS; saved++) {
                    if (saved == RESTS && p != AT_COMMIT || p == AT_SLEEP ||
                        e >= EV_NO_ROW && p != AT_READ_BACK &&
                            !(p == AT_EARLIEST && e == EV_NO_ROW) ||
                        e == EV_LARGE && p != AT_SAVE && (p < AT_SAVE_REFUSED || p > AT_SAVE_SEND || p == AT_READ)) // nothing is on its way there
                        continue;
                    struct next n = next_step(p, e, f, saved);
                    int send = n.act == DO_SEND;
                    tried++;
                    MUST(!(send && n.place == AT_STATEMENT) || p == AT_BEGIN && e == EV_DONE,
                         "a statement without a transaction");
                    MUST(!(send && n.place == AT_COMMIT) || p == AT_SAVE && e == EV_DONE, "a commit without the save");
                    MUST(!(send && n.place == AT_SAVE) || p == AT_STATEMENT && e == EV_DONE,
                         "a save without the statement");
                    MUST(p != AT_READ || n.act == (e == EV_NEVER                       ? LET_GO
                                                   : e != EV_BROKEN && e != EV_EXPIRED ? DO_ANSWER
                                                   : f + 1 < MAX_FAILURES              ? DO_SEND
                                                                                       : GIVE_UP) &&
                                             (!send || n.place == AT_READ_BACK),
                         "a read without an answer is not read again from the row");
                    MUST((n.act == END_LARGE) == (e == EV_LARGE), "a save that is too large does not end the call");
                    MUST(n.act != DO_ANSWER || p == AT_READ && e == EV_WRONG ||
                             e == EV_DONE && (p == AT_COMMIT || p == AT_SAVE_REFUSED || p == AT_UNDO || p == AT_READ ||
                                              p == AT_WAKE_UP_AGAIN || p == AT_ALARM_STORED),
                         "the actor hears of a step that is not settled");
                    MUST((send && n.place == AT_SAVE_REFUSED) ==
                             (p == AT_COMMIT && e == EV_WRONG ||
                              (p == AT_STATEMENT || p == AT_SAVE) && e == EV_EXPIRED ||
                              p == AT_SAVE_REFUSED && e != EV_DONE && e != EV_LARGE && n.act != GIVE_UP && n.act != LET_GO),
                         "a refused commit is not saved");
                    MUST(p != AT_COMMIT || e != EV_WRONG || !n.failures,
                         "a refused commit counts as a failure of the storage");
                    MUST(!(send && n.place == AT_BEGIN) || p == AT_BEGIN ||
                             p == AT_READ_BACK && e == EV_NO_ROW && !saved && f == 1,
                         "a step begins again that may be done");
                    MUST(n.act != DO_SEND_OUT || p == AT_SAVE_SEND && e == EV_DONE,
                         "a request leaves that is not saved");
                    MUST(n.act != DO_END || p == AT_RECORD && e == EV_DONE ||
                             saved == ENDS && (p == AT_COMMIT && e == EV_DONE || p == AT_READ_BACK && e == EV_NO_ROW),
                         "an outcome that is not recorded");
                    MUST(saved != ENDS || p != AT_COMMIT || n.act != DO_ANSWER, "a call that is over goes on");
                    MUST(saved != ENDS || n.act != TELL_LOST || e == EV_BAD_ROW,
                         "an end that happened is told as a loss");
                    MUST((n.act == DO_SLEEP) ==
                             (e == EV_DONE && (p == AT_SAVE_WAIT || p == AT_COMMIT && saved == RESTS)),
                         "it rests, and its row does not say so");
                    MUST(n.act != DO_START || p == AT_LOAD && e == EV_DONE, "ready without the saved calls");
                    MUST(n.act != TELL_NOTHING_SAVED || p == AT_READ_BACK && e == EV_NO_ROW && !saved,
                         "told that nothing is saved");
                    MUST((n.act == DO_FORGET) == (p == AT_NO_WAKE_UP || p == AT_SLOWER ||
                                                  p == AT_EARLIEST && e != EV_DONE && e != EV_NO_ROW),
                         "the wake-up is not settled");
                    MUST(!(send && n.place == AT_LOAD) || p == AT_LOAD || p == AT_WAKE_UP && e == EV_DONE,
                         "saved calls without a wake-up");
                    MUST(!(send && n.place == AT_NO_WAKE_UP) || p == AT_EARLIEST && e == EV_NO_ROW,
                         "the job goes while a call may wait");
                    if (p == AT_NO_WAKE_UP || p == AT_EARLIEST ||
                        p == AT_SLOWER) // may fail: a job too many only wakes an actor for nothing
                        continue;
                    MUST(e != EV_BROKEN || n.act == GIVE_UP || send && n.pause_ms > 0 && n.failures == f + 1,
                         "a failure that is not counted");
                    MUST(e != EV_BROKEN || f + 1 < MAX_FAILURES || n.act == GIVE_UP, "it never gives up");
                    MUST(e != EV_NEVER || n.act != GIVE_UP || p == AT_LOAD || p >= AT_WAKE_UP,
                         "a request that is not accepted stops the actor");
                    MUST(n.act != LET_GO && n.act != DO_RECORD_PLAIN || e == EV_NEVER, "a failure ends one call");
                    MUST(e != EV_NEVER || !send || n.pause_ms > 0 && n.failures == f + 1,
                         "asked again without a pause");
                    MUST(e != EV_NEVER || f + 1 < MAX_FAILURES || n.act == LET_GO || n.act == GIVE_UP,
                         "what is not accepted is asked for ever");
                    MUST(n.failures >= f || n.act == DO_END || p == AT_COMMIT && e == EV_WRONG ||
                             e == EV_EXPIRED && n.place == AT_SAVE_REFUSED ||
                             e == EV_DONE &&
                                 (p == AT_COMMIT || p == AT_SAVE_REFUSED || p == AT_SAVE_WAIT || p == AT_SAVE_SEND ||
                                  p == AT_WAKE_UP_AGAIN || p == AT_ALARM_STORED || p == AT_RECORD || p == AT_LOAD),
                         "failures forgotten without progress");
                }
    printf("%d steps, %d wrong\n", tried, wrong);
    return wrong != 0;
}
