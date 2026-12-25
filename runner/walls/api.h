// What every wall must offer. A wall runs one guest program ("image"), one call at a time, and can put a call aside at
// any request, turn it into bytes, and continue it later, also in another process or behind another kind of wall.
//
// Rules that hold for every wall (tests/conformance checks them):
//  - A call sees the freshly warmed guest and nothing of any other call.
//  - Registers: at a request a call keeps what any function must keep (x19 to x30, sp, d8 to d15, fpcr) and the thread
//    register. When its turn is over, in the middle of anything, it keeps every register and the flags.
//  - A guest may use what is in its image and nothing else. What walls do differently is no promise: special processor
//    registers, waiting instructions, and the reason code of a fault.
//  - A call that traps, loops, or reads or writes wild memory ends alone. The wall, its host and all other calls go on.
//  - No function exits the process or prints. Errors are returned.
//  - One wall belongs to the thread that opened it. Only wall_stop may be called from another thread, and not at the
//    same time as wall_close.
#ifndef FROZEN_WALL_API_H
#define FROZEN_WALL_API_H
#include <stddef.h>
#include <stdint.h>

enum { WALL_BOX = 65536 - 64 }; // the largest input, request, answer and result, in bytes

enum wall_result {
    WALL_ASKS = 1,       // text = its request; continue it with an answer
    WALL_DONE = 2,       // text = its result; the call holds no more state
    WALL_TRAPPED = 3,    // it failed; why = the reason; the call can never continue
    WALL_TURN_OVER = 4,  // its turn ended or wall_stop was called; continue it without an answer
    WALL_TOO_LARGE = 5,  // the answer is over WALL_BOX; nothing ran and the call is unchanged
    WALL_OVER_LIMIT = 6, // it used up a limit; like TRAPPED, why = which one
    WALL_MISUSE = 7,     // this call cannot be run here or now; nothing ran and the call is unchanged
    WALL_HOST_ERROR = 8, // the wall itself failed: close it. The call is unchanged and can run in another wall
};
enum wall_why {
    WHY_FAULT = -1,       // bad memory access, forbidden instruction or system call
    WHY_BAD_LENGTH = -2,  // it announced more text than the box holds
    WHY_UNKNOWN_DOOR = -3, // it left through a door that does not exist
    WHY_CPU = -4,         // over limits.cpu_ns
    WHY_STATE = -5,       // over limits.state_bytes
    WHY_EXIT = -6,        // the program ended itself (exit or abort)
    WHY_BAD_FRAME = -7,   // it offered two records for one request, an empty or too long one, or went on from one without
                          // taking the answer to its request, and only that, once and first
    WHY_FRAME_REFUSED = -8, // it says that the record it was given is damaged
    WHY_FRAME_OTHER = -9, // it says that the record is another program's: nothing is wrong with the call, it needs that program
    // greater than 0: the trap number the program itself reported
};
struct wall_limits {
    uint64_t cpu_ns;      // computing time of one call in all its turns together; 0 = none. Checked at least when a turn ends
    uint64_t state_bytes; // size of one call that is put aside; 0 = none
};
struct wall_info {
    const char *kind;     // "process", "apple"
    uint8_t program[32];  // the image and where it lies in memory
    uint8_t start[32];    // all of the guest's memory after warming up: equal behind every wall
    uint64_t code_bytes, data_bytes;
};
struct wall;
struct wall_call;         // one call; a null pointer is a call that has not started

struct wall *wall_open(const char *image, struct wall_limits, char err[256]); // null and a message if it fails
void wall_info(const struct wall *, struct wall_info *);

// Starts *call (when it is null) or continues it, until one of the results above. turn_ns = 0: no turn limit.
enum wall_result wall_run(struct wall *, struct wall_call **call, const void *text, size_t n, uint64_t turn_ns);
void wall_stop(struct wall *); // from any thread: ends the turn that runs now, if any, and never a later one

const void *wall_text(const struct wall_call *, size_t *n); // request or result, until the call runs again or is dropped
int wall_why(const struct wall_call *);
uint64_t wall_cpu(const struct wall_call *);          // computing time used, in ns
size_t wall_state_bytes(const struct wall_call *);
void wall_drop(struct wall_call **);
void wall_close(struct wall *);

// Calls whose code the compiler split. Just before a request such a program can hand out a record of its own: with it a fresh
// guest can go on, and the memory of this one is not needed. A call that offers nothing, or whose host does not care, stays
// as it is. The guest's doors: hvc 4 "this is my record", hvc 5 "give me the answer to this request", hvc 6 "I cannot
// continue this", with 1 in the box's length if it is another program's record, and 0 if it is damaged.
const void *wall_record(const struct wall_call *, size_t *n); // of a call that asks; 0 = it offered none
// Starts a fresh guest that goes on from a record. `input` is what tells it so, with the record in it; `answer` is the answer
// to the request of that record. The last 8 bytes of `input` name that request (runner/kernel.c puts them behind every
// record). The guest gets the answer when it gives the same name in the box's length, before it asks for anything else. cpu_ns: the computing time the call has used so far.
// *call must be null. Input and answer are each at most WALL_BOX bytes: a record that leaves no room in the input for the rest
// cannot be continued this way, so do not throw the memory away for it.
enum wall_result wall_continue(struct wall *, struct wall_call **call, const void *input, size_t n, const void *answer, size_t answer_n, uint64_t cpu_ns, uint64_t turn_ns);

// A saved call as bytes, see tools/move/FORMAT.md. Only a call that asks can be saved. `number` comes back at import.
int wall_export(const struct wall *, const struct wall_call *, uint64_t number, uint8_t **bytes, size_t *n); // 0 = done
// Returns 0, or why the bytes are refused (enum row_verdict in row.h); then nothing changed. The wall never ends the
// call of a refused row. Its host may do that only if row_stays says no: then the row is damaged, and not merely unknown here.
int wall_import(struct wall *, const uint8_t *bytes, size_t n, struct wall_call **, uint64_t *number);
#endif
