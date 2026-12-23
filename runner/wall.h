#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
enum { W_DOOR = 1, W_DONE = 2, W_CRASHED = 3, W_PREEMPTED = 4 };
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
               size_t n); // start (n bytes in) or continue it until it asks, ends, crashes or its turn is over
void wall_drop(struct comp *);
u wall_private_bytes(void), wall_code_bytes(void);
extern u wall_image, wall_slice_ns, wall_boot_ns, wall_heap_used;
