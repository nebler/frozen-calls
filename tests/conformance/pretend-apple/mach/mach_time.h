// Apple's clock units, played: here one unit is one nanosecond.
#pragma once
#include <stdint.h>
typedef struct { uint32_t numer, denom; } mach_timebase_info_data_t;
static inline int mach_timebase_info(mach_timebase_info_data_t *b) { b->numer = b->denom = 1; return 0; }
