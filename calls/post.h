// Requests to other actors of the same pool. Rivet's C interface has none, so this is a seam: calls/post.c holds the place of a
// way through the engine's gateway, and the stand-in of tests/calls has one of its own.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "rivetkit.h"
enum post_to { TO_WATCHER, TO_ACTOR }; // the watcher of this pool, or the actor with this ID
// Sends a request after `after_ms`. `then` hears once what became of it: ok and the answer in CBOR, or not ok for an error and for
// silence. It is called from post_run, never from here. Without `then` nobody wants to know.
void post(enum post_to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *me, int ok, const uint8_t *p, size_t n), void *me);
void post_run(void);  // from the server's loop
int post_there(void); // is there a way at all?
