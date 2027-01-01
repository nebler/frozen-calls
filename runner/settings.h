// The limits, read once from the environment. Every one has a name that an operator can change.
#pragma once
#include "wall.h"
struct settings {
    const char *profile; // FROZEN_PROFILE: "default" (unset) or "durable"
    int durable;         // DURABLE: calls are saved
    u cpu_ns;       // FROZEN_CPU_MS: computing time of one call, over all servers it runs on
    u turn_ns;      // FROZEN_TURN_US: computing time before others get their turn
    u max_wait_ns;  // FROZEN_MAX_WAIT_MS: the longest single wait
    u actor_calls;  // FROZEN_ACTOR_CALLS: calls of one actor at the same time
    u actor_bytes;  // FROZEN_ACTOR_BYTES: memory of one actor's frozen calls
    u plans;        // FROZEN_PLANS: 1: a call can plan another one for later
    u slow_ms;      // FROZEN_SLOW_WAKE_MS: the longest period of the repeating job while calls only wait for later
    u alarm_stored; // FROZEN_ALARM_STORED: 1: no call starts before the engine has the alarm that would wake its actor
    u wake_ms;      // FROZEN_WAKE_MS: how often an actor with saved calls is woken, if nothing else does
    u sleep_removes_job; // FROZEN_SLEEP_REMOVES_JOB: 1 if an actor that sleeps with nothing saved takes its job along
    u finish_ns;         // FROZEN_FINISH_MS: how long calls may go on when their actor has to leave this server
    u leave_ns;          // FROZEN_LEAVE_MS: how long this server waits for Rivet when it has to stop
    u processes;         // FROZEN_PROCESSES: servers side by side, one for each core that calls may use
    u watcher;           // FROZEN_WATCHER: 1 if no call counts as saved before the watcher of the pool has its actor
                         // (calls/watch.h)
    u asks;              // FROZEN_ASKS: 1 if a call may ask other actors (calls/other.h)
    u ask_ms;            // FROZEN_ASK_MS: how long a call waits for another actor when its program names no deadline
    u http;              // FROZEN_HTTP: 1 if a call may make outbound HTTP requests (http.h)
    u http_timeout_ms;   // FROZEN_HTTP_TIMEOUT_MS: default/max timeout for an outbound HTTP request
    const char *http_allow; // FROZEN_HTTP_ALLOW: optional comma-separated host allowlist for outbound HTTP
    u call_memory;       // FROZEN_CALL_MEMORY_KB: minimum per-call private memory in bytes (0: image default)
    u effects;           // FROZEN_EFFECTS: 1: an event of a saved call has a number and is saved before it is sent
    const char *images;  // FROZEN_IMAGES: the folder with the program images of all builds; 0 when there is none
    u join_end;          // FROZEN_JOIN_END: 1: a call that ends right after a write ends in the same commit
    u join_wait;         // FROZEN_JOIN_WAIT: 1: a call that waits right after a write is saved there in the same commit
    u skip_reads;        // FROZEN_SKIP_READS: 1: a saved call is not saved again after a plain SELECT
    u frames;            // FROZEN_FRAMES: 1 if a call is saved as a frame where its program offers one
    u examples;   // FROZEN_EXAMPLES: so many of an actor's waiting calls are kept as examples for the others; 0: none
    u lock_pages; // FROZEN_LOCK_PAGES: 1: pages that no call wrote to are not looked at (wall.h)
    u page;       // FROZEN_PAGE: saved calls that are read at once when an actor starts
    u admin;      // FROZEN_ADMIN: 1: whoever has the key can list saved calls and end them (admin.h)
    u crashed;    // FROZEN_CRASHED: so many calls that crashed keep their last saved row, in each actor; 0: none
    u crashed_ns; // FROZEN_CRASHED_KEEP_MS: and for how long; 0: no limit
    u failed_ns;  // FROZEN_FAILED_KEEP_MS: how long _frozen_failed keeps a line; 0: for ever
    u failed;     // FROZEN_FAILED_MOST: how many lines it keeps in each actor; 0: all
    u save_most;  // FROZEN_SAVE_BYTES: the most bytes that a saved call may have; 0: no limit
    u save_warn;  // FROZEN_SAVE_WARN_BYTES: from so many on the log says so; 0: never
};
enum { SHORT_WAIT = 100000000 };                 // ns: a wait up to this is not saved
enum { MOST_READS = 64, READS_NS = 1000000000 }; // so many reads, for so long, may stand behind the last save of a call
enum { MOST_CPU_S = 3600, MOST_PROCESSES = 64 };
#define MOST_KEEP_MS (10ull * 365 * 86400000)
#define MOST_CPU_NS (MOST_CPU_S * 1000000000ull) // no saved call can have used more
extern struct settings set;
void settings_read(void); // ends the program when a setting makes no sense
