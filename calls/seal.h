// A keyed seal: only a server that has the namespace's key can make it. It is for what crosses hands that are not ours: requests that
// only a server may send (calls/other.h, calls/watching.h), and bytes that lie in a database an actor can write to.
//
// FROZEN_KEY="NUMBER:HEX[,NUMBER:HEX]..."  one secret per namespace, at least 32 bytes, the same on every server, from outside. The first
// key seals, each of them is accepted. To replace a key: add the new one behind the old one everywhere, then put it first, then drop
// the old one. The key is never stored, sent or printed, and no computer of a call can see it.
//
// The seal is HMAC-SHA-256 over: "frozen seal 1", the key's number (8 bytes), the length of `what` (8) and `what`, the length of the
// bytes (8) and the bytes. All numbers have their lowest byte first. `what` says what kind of thing it is, so that a seal for one is
// none for another.
#pragma once
#include <stdbool.h>
#include "codec.h"
#include "owner.h"
void seal_read(void);   // reads the setting and takes it out of the environment. Ends the server if it is no key
bool seal_there(void);
u seal_first(void);     // the number of the key that seals
bool seal_make(u key, const char *what, const void *bytes, size_t n, uint8_t out[32]); // false: there is no such key
bool seal_same(const uint8_t a[32], const uint8_t b[32]); // takes the same time wherever they differ
// For requests: over the namespace, a text and a number. Written as "KEY.HEX".
void seal_words(struct buf *out, const char *what, const struct owner *, rk_str text, int64_t nr);
bool seal_good(rk_str seal, const char *what, const struct owner *, rk_str text, int64_t nr);
