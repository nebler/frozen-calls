// The saved form of a call that has not ended. The table of calls stores it as bytes and does not look into it: calls.c knows
// that a call can be saved, read, continued and run ahead, not how. There are two forms, the changed memory of the call's
// computer and a frame of a few bytes that its program offered (runner/row.c, docs/frames.md). calls.c and decide.c know neither.
#pragma once
#include <stdbool.h>
#include "call.h"
const char *place_build(void); // 16 characters: the build of the calls that start here. Its program continues what they save, on any server that has the image
bool place_runs(const struct buf *build); // whether this server has the program of that build, or finds it in the store (runner/images.c)
void place_program(struct call *, const struct buf *build); // the call runs on that program
// What a call starts with, before its first save. false: more than a call can take, and nothing may be recorded.
bool place_start(struct actor *, rk_str action, rk_str args, int scheduled, struct buf *out);
void place_save(struct call *, int64_t step, int64_t due, int answered, struct buf *out); // answered: `pend` holds what the call gets next
// 0: this place of this step can be continued here, by the program of `build`. Otherwise why not; `stays`: another build could, so it is no damage.
int place_unknown(const struct buf *place); // a form that this server does not know: the letters are right and the format is another
const char *place_check(struct actor *, const struct buf *build, const struct buf *place, int64_t step, int64_t due, int *stays);
void place_resume(struct call *, const struct buf *place, int64_t step, int64_t due, struct buf *in); // `in`: what the call gets first
// Runs a copy of the call on with the answer in `pend`, for one turn; the call itself stays as it is (runner/ahead.h).
// ENDS, FAILS: that is its end, and `end` holds the answer, or the three texts. RESTS, only with FROZEN_JOIN_WAIT=1: it comes to a wait that
// has to be saved, until `due`. The copy is kept: place_save_ahead is its place there. 0: anything else.
int place_ahead(struct call *);
size_t place_size(const struct call *, int answered); // the bytes that place_save would write
size_t place_size_ahead(const struct call *);
void place_save_ahead(struct call *, int64_t step, struct buf *out);
