// Put before every file of the demo's server: counts what its wall asks of the hypervisor. Nothing else is changed.
#pragma once
#include <stdint.h>
struct seen_here {
    uint64_t machines, processors, // made
        computers,                 // how many calls began with the machine set to the place where a fresh computer starts
        front,                     // the wall's own page in front of the program (forget in runner/wall.c)
        fresh;                     // that place. It is on this page
    int awaited;                   // a call was sent, and the machine was not set since. Its later turns do not count again
    const uint64_t *memory;        // the memory of the computer in the machine
};
extern struct seen_here seen_here;
#ifdef server_time // only the server's own files, not the stand-in for the hypervisor on Linux
#include <Hypervisor/Hypervisor.h>
static inline hv_return_t seen_vm(void *c) {
    hv_return_t r = hv_vm_create(c);
    seen_here.machines += !r;
    return r;
}
static inline hv_return_t seen_vcpu(hv_vcpu_t *v, hv_vcpu_exit_t **x, void *c) {
    hv_return_t r = hv_vcpu_create(v, x, c);
    seen_here.processors += !r;
    return r;
}
static inline hv_return_t seen_map(void *p, uint64_t at, size_t n, uint64_t f) {
    if (f & HV_MEMORY_WRITE)
        seen_here.memory = p;
    else
        seen_here.front = at;
    return hv_vm_map(p, at, n, f);
}
static inline hv_return_t seen_reg(hv_vcpu_t v, hv_reg_t r, uint64_t x) {
    if (r == HV_REG_PC && x != seen_here.front) { // at that page's first word the processor only forgets translations
        if (!seen_here.fresh && x > seen_here.front && x < seen_here.front + 16384)
            seen_here.fresh = x;
        seen_here.computers += seen_here.awaited && x == seen_here.fresh;
        seen_here.awaited = 0;
    }
    return hv_vcpu_set_reg(v, r, x);
}
#define hv_vm_create seen_vm
#define hv_vcpu_create seen_vcpu
#define hv_vm_map seen_map
#define hv_vcpu_set_reg seen_reg
#endif
