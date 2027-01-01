#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "row.h"
#include "settings.h"
struct settings set;
static u number(const char *name, u usual, u least, u most) {
    const char *s = getenv(name);
    if (!s)
        return usual;
    char *end;
    errno = 0;
    u v = strtoull(s, &end, 10);
    if (*s < '0' || *s > '9' || *end || errno || v < least || v > most) {
        fprintf(stderr, "%s has to be a number from %llu to %llu\n", name, least, most);
        exit(1);
    }
    return v;
}
void settings_read(void) {
    const char *prof = getenv("FROZEN_PROFILE");
    int durable_profile = 0;
    if (prof && *prof) {
        if (!strcmp(prof, "durable"))
            durable_profile = 1, set.profile = "durable";
        else if (!strcmp(prof, "default"))
            set.profile = "default";
        else {
            fprintf(stderr, "FROZEN_PROFILE has to be default or durable\n");
            exit(1);
        }
    }
    set.durable = number("DURABLE", durable_profile ? 1 : 0, 0, 1);
    set.cpu_ns = number("FROZEN_CPU_MS", 1000, 1, MOST_CPU_NS / 1000000) * 1000000;
    set.turn_ns = number("FROZEN_TURN_US", 5000, 100, 1000000) * 1000;
    set.max_wait_ns = number("FROZEN_MAX_WAIT_MS", 3600000, 1, 10ull * 365 * 86400000) * 1000000;
    set.actor_calls = number("FROZEN_ACTOR_CALLS", 10000, 1, 100000000);
    set.actor_bytes = number("FROZEN_ACTOR_BYTES", 256ull << 20, 1, 1ull << 40);
    set.alarm_stored = number("FROZEN_ALARM_STORED", 0, 0, 1);
#ifndef ALARM_STORED
    if (set.alarm_stored) {
        fprintf(stderr, "FROZEN_ALARM_STORED needs a server built with lab/patches/rivet-alarm-stored.patch\n");
        exit(1);
    }
#endif
    set.plans = number("FROZEN_PLANS", durable_profile ? 1 : 0, 0, 1);
    set.slow_ms = number("FROZEN_SLOW_WAKE_MS", 600000, 5000, 86400000);
    set.wake_ms = number("FROZEN_WAKE_MS", 15000, 5000, 86400000); // 5 s is the least that Rivet takes
    set.sleep_removes_job = number("FROZEN_SLEEP_REMOVES_JOB", 0, 0, 1);
    set.effects = number("FROZEN_EFFECTS", durable_profile ? 1 : 0, 0, 1);
    set.join_end = number("FROZEN_JOIN_END", durable_profile ? 1 : 0, 0, 1);
    set.join_wait = number("FROZEN_JOIN_WAIT", durable_profile ? 1 : 0, 0, 1);
    set.skip_reads = number("FROZEN_SKIP_READS", (durable_profile && set.effects) ? 1 : 0, 0, 1);
    if (set.skip_reads && !set.effects) { // an event would leave with what was read, and nothing would say so later
        fprintf(stderr, "FROZEN_SKIP_READS needs FROZEN_EFFECTS=1\n");
        exit(1);
    }
    set.frames = number("FROZEN_FRAMES", durable_profile ? 1 : 0, 0, 1);
    set.finish_ns = number("FROZEN_FINISH_MS", 6000, 0, 86400000) * 1000000;
    set.leave_ns = number("FROZEN_LEAVE_MS", 60000, 1, 86400000) * 1000000;
    set.processes = number("FROZEN_PROCESSES", 1, 1, MOST_PROCESSES);
    set.watcher = number("FROZEN_WATCHER", 0, 0, 1);
    set.asks = number("FROZEN_ASKS", 0, 0, 1);
    set.ask_ms = number("FROZEN_ASK_MS", 3600000, 1, 10ull * 365 * 86400000);
    set.http = number("FROZEN_HTTP", 0, 0, 1);
    set.http_timeout_ms = number("FROZEN_HTTP_TIMEOUT_MS", 30000, 100, 300000);
    set.http_allow = getenv("FROZEN_HTTP_ALLOW");
    set.call_memory = number("FROZEN_CALL_MEMORY_KB", 0, 0, 16384) * 1024;
    set.images = getenv("FROZEN_IMAGES");
    if (set.images && (!*set.images || strlen(set.images) > 1000)) {
        fprintf(stderr, "FROZEN_IMAGES has to name a folder\n");
        exit(1);
    }
    const char *bad = seal_read_keys(getenv("FROZEN_KEY"), &row_keys);
    if (bad) {
        fprintf(stderr, "FROZEN_KEY cannot be used: %s\n", bad);
        exit(1);
    }
    row_unsealed = number("FROZEN_UNSEALED", 0, 0, 1);
    set.examples = number("FROZEN_EXAMPLES", durable_profile ? 16 : 0, 0, 64);
    set.lock_pages = number("FROZEN_LOCK_PAGES", 0, 0, 1);
    set.page = number("FROZEN_PAGE", 500, 1, 100000);
    set.admin = number("FROZEN_ADMIN", 0, 0, 1);
    set.crashed = number("FROZEN_CRASHED", 0, 0, 100);
    set.crashed_ns = number("FROZEN_CRASHED_KEEP_MS", set.crashed ? 7ull * 86400000 : 0, 0, MOST_KEEP_MS) * 1000000;
    set.failed_ns = number("FROZEN_FAILED_KEEP_MS", 0, 0, MOST_KEEP_MS) * 1000000;
    set.failed = number("FROZEN_FAILED_MOST", 0, 0, 1000000);
    set.save_most = number("FROZEN_SAVE_BYTES", 0, 0, 1ull << 40);
    set.save_warn = number("FROZEN_SAVE_WARN_BYTES", 0, 0, 1ull << 40);
}
