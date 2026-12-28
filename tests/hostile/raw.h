// What the test tells the hostile program to do. The same bytes on both sides of the wall; hostile.S knows the places.
#pragma once
typedef unsigned long long word;
enum { // the first word of a call's input. 6 is taken: a frame (runner/kernel.c)
    LOOK = 100, // say all that this program can read: registers as they were at its first instruction, and memory
    RAW,        // do what `struct raw` says
    READ,       // read one system register
    WRITE,      // write one, and leave as `struct raw` would
    MAPS,       // look through page tables of its own, and leave
    MAPPED,     // what the two swapped pages and every translation look like
    TIMER,      // let the timer ring
    MATRIX,     // use the matrix unit (SME) and leave it on
    ASK,        // an honest one: writes, asks, looks whether everything is as it left it
    LATE,       // asks first, honestly, and does what `struct raw` says when it goes on
    AROUND,     // use its own memory around the processor's cache. x[0]: one of the next, x[1]: how the page is mapped, x[2]: what it writes
};
enum { STORE, WRITE_PAST, READ_PAST, INVALIDATE, READ_USUAL, HOW_FAST }; // for AROUND
enum { UNCACHED = 1, DEVICE };                                            // places in MAIR_EL1, as boot.S sets it
enum { NPOKE = 12, WELL = 0x600d }; // WELL: what an honest call says that found everything
enum { FAULT = 10, SPIN, SVC, BRK, UNDEFINED, WFI, SMC, FRAME }; // ways to leave after hvc #0 to #9
struct raw {
    word kind;
    word fill, fills;  // fills: first write `fill` into every word of its memory
    word x[31], sp;    // and these registers. x30 is lost: it holds the way out
    word how;          // hvc #how, or one of the above
    word fpcr, fpsr, flags, thread;
    word q[64];
    word mail[9];      // len, trap, used, no_memory, low, parked, 2 unused, the first word of the box
    word npoke, poke[2 * NPOKE]; // address and value, last
};
_Static_assert(sizeof(struct raw) == 1104, "hostile.S knows the places");
