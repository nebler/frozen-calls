// The only two clocks of the server, in nanoseconds. A test can bring its own (server_time).
#pragma once
#include "wall.h"
u now(void);       // runs evenly, starts again with the machine
u wallclock(void); // the time of day: can be compared after a restart
