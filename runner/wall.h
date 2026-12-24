#pragma once
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
enum { W_DOOR = 1, W_DONE = 2, W_CRASHED = 3, W_PREEMPTED = 4, W_TOO_LARGE = 5, W_BROKEN = 6 };
// W_BROKEN: the machine under the computer failed. The call did nothing wrong, but what it had in memory is gone.
enum { WHY_NO_MEMORY = -1000 }; // `why` of a crash: the program asked for more memory than its computer has. A trap has a positive number, and 1 is one of them
enum { WALL_BOX = 65536 - 64 }; // the most bytes that cross at once, in either direction
struct chg {
    uint32_t i, v0, v1;
} __attribute__((packed));
// A computer that is not running: what differs from the freshly started one, and what it said last.
struct comp {
    struct chg *c;
    uint32_t n, cap;
    int state, why;
    u cpu;
    char *box;
    uint32_t len;
};
void wall_boot(const char *elf); // on the thread that will run the computers
void wall_step(struct comp *, const char *in,
               size_t n); // start (n bytes in) or continue it until it asks, ends, crashes, says more than fits or its turn is over
void wall_drop(struct comp *);
// Whether `n` changes that were read from outside can be continued: only words of the computer's own memory, none in the
// box, in rising order. A computer in W_DOOR has no others: its registers lie in its memory. `changes` may lie anywhere.
int wall_check(const void *changes, uint32_t n);
u wall_private_bytes(void), wall_code_bytes(void);
extern u wall_image, wall_slice_ns, wall_boot_ns, wall_heap_used;
