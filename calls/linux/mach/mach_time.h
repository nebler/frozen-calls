// What runner/wall.c takes from macOS's mach_time.h, for calls/build.sh on Linux: one tick is one nanosecond.
#pragma once
#include <stdint.h>
typedef struct { uint32_t numer, denom; } mach_timebase_info_data_t;
static inline int mach_timebase_info(mach_timebase_info_data_t *b) { return *b = (mach_timebase_info_data_t){1, 1}, 0; }
// The pretend hypervisor (tests/conformance/pretend-apple) counts the time of its computers under another name.
uint64_t pretend_computed(void);
static inline int hv_vcpu_get_exec_time(uint64_t cpu, uint64_t *t) { return *t = pretend_computed(), 0; }
