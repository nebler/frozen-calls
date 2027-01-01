#pragma once
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
enum { W_DOOR = 1, W_DONE = 2, W_CRASHED = 3, W_PREEMPTED = 4, W_TOO_LARGE = 5, W_BROKEN = 6 };
// W_BROKEN: the machine under the computer failed. The call did nothing wrong, but what it had in memory is gone.
enum { WHY_NO_MEMORY = -1000 }; // `why` of a crash: the program asked for more memory than its computer has. A trap has a positive number, and 1 is one of them
enum { WHY_BAD_FRAME = -1001, WHY_OTHER_FRAME = -1002 }; // it was started with a frame that is damaged, or another program's
enum { WALL_REASON = 1024 }; // the most bytes that a crashed program can say about that: then they are in `box`
enum { WALL_BOX = 65536 - 64 }; // the most bytes that cross at once, in either direction
struct chg {
    uint32_t i, v0, v1;
} __attribute__((packed));
struct image; // a program that computers can start from
// A computer that is not running: what differs from the freshly started one, and what it said last.
struct comp {
    struct chg *c;
    uint32_t n, cap;
    int state, why;
    u cpu;
    char *box;
    uint32_t len;
    struct image *image; // its program. 0: the one of wall_boot
    // A program that a compiler has split at its waits can offer a frame with a request (docs/frames.md). Where `frames` says
    // that they are wanted, a computer in W_DOOR then is its frame and has no changes; it goes on in a fresh computer.
    int frames, offered, resumed; // resumed: it was started from a frame, and has not asked for anything since
    char *frame, *late; // late: the answer to its request, until the fresh computer asks for it
    uint32_t nframe, nlate;
    // Requests that its server answers at once, a bit for each number. After one of them the computer stays in the machine
    // for its next step, and `n` says nothing about its memory until wall_leave.
    u at_once;
    u bound; // the last 8 bytes of the frame it was started from: what its request asks for. Only who names it gets `late`
};
enum { WALL_FRAME = WALL_BOX - 8 }; // the longest frame: a fresh computer gets it with a number before it
void wall_boot(const char *elf); // on the thread that will run the computers
void wall_step(struct comp *, const char *in,
               size_t n); // start (n bytes in) or continue it until it asks, ends, crashes, says more than fits or its turn is over
void wall_drop(struct comp *);
void wall_note(struct comp *); // makes `c` and `n` right for a computer that stays in place, and leaves it there
void wall_leave(void); // whoever stayed in the machine is written down and leaves it. Before anything but the next step or a drop
// Whether `n` changes that were read from outside can be continued: only words of the computer's own memory, none in the
// box, in rising order. A computer in W_DOOR has no others: its registers lie in its memory. `changes` may lie anywhere.
int wall_check(const void *changes, uint32_t n);
int wall_fits(const struct image *, const void *changes, uint32_t n); // the same for a computer of that image
// Loads one more image beside the others, on the same thread. `at`: where it lies, where its data starts, where it ends.
// An image that is loaded already is not loaded twice. Returns 0 and says why when it cannot be used.
struct image *wall_image_load(const void *elf, size_t n, const u at[3], const char **why);
struct image *wall_image_find(u id); // 0: not loaded
u wall_image_id(const struct image *);
void wall_image_place(const struct image *, u at[3]);
const u *wall_fresh(const struct image *, u *words); // the writable memory of a computer that has just started
u wall_private_bytes(void), wall_code_bytes(void);
// 1: the processor stops a program at its first write to a page of its memory, and pages without one are not looked at
// (hv_vm_protect). To be set before wall_boot. 0, as it is unless a setting says otherwise: every page is looked at.
extern int wall_lock_pages;
// Minimum per-call private memory in bytes (0: use the image's built-in ceiling). Set before wall_boot.
extern u wall_call_memory;
extern u wall_image, // the number of the image of wall_boot
    wall_slice_ns, wall_boot_ns, wall_heap_used;
