// What runner/server.c takes from macOS, for Linux.
#pragma once
#include <time.h>
#define CLOCK_UPTIME_RAW CLOCK_MONOTONIC
unsigned long long sim_clock(int);
