// The small part of a wall that differs between systems. core.c does everything else, once for all of them.
#ifndef FROZEN_MACHINE_H
#define FROZEN_MACHINE_H
#include <stddef.h>
#include <stdint.h>
// Everything a guest program has besides its memory. Saved in this order (tools/move/FORMAT.md).
struct regs {
    uint64_t x[31], sp, pc, flags, thread, fpcr, fpsr, v[64];
};
enum { REG_WORDS = sizeof(struct regs) / 8 };
struct image {
    uint64_t base, data, end, entry; // code is [base, data), data is [data, end), in guest addresses
    char *start;                     // the bytes from base to end, before the first instruction
};
int image_load(const char *file, struct image *, char err[256]); // 0 = done
enum { M_TURN = -1, M_FAULT = -2, M_HOST = -3 };                 // or 0 and above: the number of the door it left by
struct machine_ops {
    const char *kind;
    // Gives a machine and the host's own view of the guest's memory, from base to end.
    void *(*open)(const struct image *, char **memory, char err[256]);
    // Runs from *r until the guest leaves, and gives back *r and the computing time. `starting`: the guest still sets
    // up its processor. Ends with M_TURN after turn_ns (0 = never), or soon after `kick` when *stop is not 0.
    int (*run)(void *, struct regs *r, int starting, uint64_t turn_ns, const int *stop, uint64_t *cpu_ns);
    void (*kick)(void *); // any thread
    void (*close)(void *);
};
extern const struct machine_ops machine; // the one linked in
#endif
