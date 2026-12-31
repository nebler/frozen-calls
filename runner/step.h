// What a call does next, decided without clock, input or output: the same function can run in a simulation.
#pragma once
// Where a call is. Every place except COMPUTE and SLEEP waits for the answer to one request to the storage.
enum place {
    AT_COMPUTE,   // its computer runs, or waits for its turn
    AT_DIRECT,    // a statement of an actor whose calls are not saved
    AT_BEGIN,     // starts the transaction for one step
    AT_STATEMENT, // the actor's own statement
    AT_UNDO,      // the statement was wrong: ends the transaction, then the actor is told
    AT_SAVE,      // the call's new place in the code, in the same transaction
    AT_COMMIT,
    AT_SAVE_REFUSED,  // the database refused that commit: the call's place with the error as its answer
    AT_READ,          // a statement that only reads, without a transaction and without a save
    AT_SAVE_WAIT,     // the call's place, before a wait
    AT_SAVE_SEND,     // the call's place and a request that leaves the actor, before that is sent
    AT_SLEEP,         // until its time
    AT_READ_BACK,     // nobody knows what the storage did: reads what is saved about this call
    AT_RECORD,        // the call is over: removes it, and keeps the reason if it failed
    AT_LOAD,          // the actor starts: reads its saved calls
    AT_WAKE_UP,       // the actor starts: makes sure that something wakes it if this server dies
    AT_WAKE_UP_AGAIN, // the same before a call starts, because it had been removed
    AT_ALARM_STORED,  // the job is there; before a call starts, the engine has to have its alarm too
    AT_EARLIEST,      // no call is open: asks which one waits for the earliest time
    AT_SLOWER,        // one does: the job fires at that time, or after its longest period
    AT_NO_WAKE_UP,    // nothing is saved: removes it
    AT_BEAT,          // a call is open: moves the job to the earliest call that waits, if that is sooner
};
enum event {
    EV_DONE,
    EV_WRONG,   // the statement itself is wrong; that is the actor's business. A commit: the database refused it
    EV_BROKEN,  // the storage failed, and may or may not have done it
    EV_EXPIRED, // the transaction of this step took longer than Rivet allows: certainly not done
    EV_NEVER,   // Rivet does not accept this request (INVALID_ARG): not done, and the same again never will be
    EV_LARGE,   // a save with more bytes than this server allows: it was not sent, and never will be
    EV_NO_ROW,  // read back: nothing is saved about this call. Asked for the earliest: none waits
    EV_BAD_ROW, // read back: what is saved cannot be continued
};
enum act {
    DO_SEND,            // send the request of `place`, after `pause_ms`
    DO_ANSWER,          // hand the kept answer to the computer and let it run
    DO_SEND_OUT,        // the request that leaves the actor is saved: send it
    DO_SLEEP,           // wait for the call's time
    DO_CONTINUE,        // go on from the row that was read
    DO_START,           // the actor is ready; continue its saved calls
    DO_END,             // the end is committed: tell the caller the outcome
    TELL_NOTHING_SAVED, // nothing of this call was ever written, and nothing will be
    TELL_LOST,          // something was saved, and is gone or damaged
    DO_FORGET,          // the wake-up is gone, or may be, or has another period
    DO_RECORD_PLAIN,    // the error of the program cannot be saved: record and tell a plain one instead
    END_LARGE,          // the call has to keep more than this server saves: undo this step, and end it with that error
    LET_GO,             // only this call cannot go on: the caller hears "unknown", what is saved stays, the actor lives
    GIVE_UP,            // the storage does not answer. Whatever is saved stays; the caller hears "unknown"
};
struct next {
    enum act act;
    enum place place;
    int failures; // of the storage, in a row; a step that is saved sets it back
    int pause_ms;
};
enum { MAX_FAILURES = 7 }; // about 3 seconds
// `saved`: whether something about this call has been committed before.
enum {
    ENDS = 2,  // it has, and the commit in doubt deletes that, because the call ends with it
    RESTS = 3, // only for a commit that is done: its row says that the call waits
};
struct next next_step(enum place, enum event, int failures, int saved);
