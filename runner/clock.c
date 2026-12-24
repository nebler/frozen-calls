#include <time.h>
#include "clock.h"
#ifdef server_time // the kill test brings its own clock
u server_time(int which);
#else
#define server_time clock_gettime_nsec_np
#endif
u now(void) {
    return server_time(CLOCK_UPTIME_RAW);
}
u wallclock(void) {
    return server_time(CLOCK_REALTIME);
}
