// Requests of a call that leave the actor: each has a number of its own and is saved before it is sent
// (docs/effects.md).
#pragma once
#include "call.h"
enum { EFFECT_TEXT = 68 }; // "ask:" and 64 hexadecimal digits
// The number of the call's `counter`-th request, always the same.
void effect_number(const struct owner *, u call, u counter, char out[EFFECT_TEXT]);
// Counts one more broadcast and puts it into `pend` with its number, as it will be saved and sent. Returns 0 if a
// number has no place in it: its arguments are no CBOR array of a known length.
int effect_make(struct call *, rk_str name, rk_str args);
// Sends what is in `pend`. `ans` holds the answer.
void effect_send(struct call *);
