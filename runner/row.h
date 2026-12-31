// A saved call as bytes: whose it is, what its computer looked like when it was frozen, and the answer it was waiting
// for, if that has already come. Reading it trusts nothing: the bytes come from a database the actor can write to.
#pragma once
#include "owner.h"
#include "seal.h"
#include "wall.h"
struct row {
    struct owner owner;
    u id, due;          // the same as in the other two columns
    u cpu;              // computing time used so far
    u clock;            // what the call's own clock said last, 0 if it never asked
    u clock_at;         // the time of day at that moment
    int answered;       // 1: `answer` is there. 0: the call waits for its time. 2: it is a request, to be sent
    const char *change; // `n` changes of 12 bytes each; points into the bytes that were read
    uint32_t n;
    const char *answer;
    size_t len;
    struct image *image; // its program; 0: this server's own
    const char *frame;   // not 0: the call is this frame of `nframe` bytes, and has no changes
    uint32_t nframe;
    u effects;         // how many numbered requests have left the call, with the one to be sent
    int takes_effects; // for reading: the caller knows such calls. Otherwise it is a format it does not know
    int takes_frames;  // for reading: the caller can go on from a frame. Otherwise it is a format it does not know
};
extern struct seal_keys row_keys; // with a key every row is sealed (docs/seal.md); without one it has a sum
extern int row_unsealed;          // with a key: rows without a seal are read all the same
size_t row_size(const struct row *);
void row_write(const struct row *, char *out); // `row_size` bytes
enum { ROW_HEAD = 104 };                      // the bytes before the memory or the frame
u row_image(const void *, size_t);             // the number of the image that a row names, 0 if it has none
u row_sum(const void *, size_t);               // the last 8 bytes of a row: the sum of all before
// Checks everything: the sum, that it is this call of this owner (`owner`, `id` and `due` of `r` say what is expected),
// that its image is loaded, every length, the order and place of every change, and that nothing is left over. Returns 0
// and fills the rest of `r` when the row can be continued, or the reason why not.
const char *row_read(const void *p, size_t n, u cpu_limit, struct row *r);
// Whether a refused row is somebody else's to continue: another actor's, or that of another build or key, or of a form
// that this build does not know. Nobody runs, changes or ends such a row here. Everything else is damage: a row of a
// form that is known here, whose check fails, or that is not as long as it says, whatever keys are here. So whatever is
// new in a row needs a mark that older builds do not know: a number or a bit of the format, a stage, or a kind of
// request.
int row_stays(const char *why);
