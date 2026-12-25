// Requests to other actors of the same namespace, through the engine's gateway. Rivet's C interface has none, so post.c speaks HTTP. The
// stand-in of tests/calls has a post office of its own in its place.
//
// Only the host sends. The engine's address and token stay in post.c: they are in no message, no row and no computer.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include "codec.h"
// Whom: an actor's ID, or a name: its text, the number of parts of the key and each of them,
// an ID or an empty text, 1 if the actor may be created. As runner/codec.h writes them.
enum post_to { TO_WATCHER, TO_ACTOR, TO_NAMED }; // TO_WATCHER: a name too, that of post_watcher. Its answers come soon or not at all
void post_watcher(struct buf *whom);              // the watcher of this pool
// Sends a request after `after_ms`. `then` hears once what became of it: ok (1) and the answer in CBOR, or 0 for an error and for
// silence, or -1 if the engine knows no such actor. It is called from post_run, never from here. Without `then` nobody wants to know.
void post(enum post_to, rk_str whom, const char *action, const uint8_t *args, size_t n, uint64_t after_ms, void (*then)(void *me, int ok, const uint8_t *p, size_t n), void *me);
void post_drop(void *me);     // `me` wants to hear nothing any more
void post_run(void);          // from the server's loop
uint64_t post_wait(void);     // how many ms the loop may wait before it calls post_run again
const char *post_ready(void); // 0 if requests can be sent, or why not
