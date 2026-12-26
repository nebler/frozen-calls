// Flat lists of numbers and byte strings: what crosses the wall, in both directions.
#pragma once
#include <stddef.h>
#include "rivetkit.h"
#include "wall.h"
struct buf {
    char *p;
    size_t n, cap;
};
void room(struct buf *b, size_t n);
void raw(struct buf *b, const void *d, size_t n);
void num(struct buf *b, u v);
void txt(struct buf *b, const void *d, size_t n);
// The same for a text that goes to Rivet, which refuses one that is not UTF-8: each byte that belongs to no letter
// becomes U+FFFD.
void utf8_txt(struct buf *b, rk_str s);
// Reads what a computer wrote. Past the end every number is 0 and every text is empty.
struct rd {
    const char *p;
    size_t at, n;
};
u rn(struct rd *r);
rk_str rt_(struct rd *r);
rk_str S(const char *s);
// The parts of an actor's key, one text after the other, from the JSON array in which Rivet hands it out. Says how
// many.
u key_parts(rk_str json, struct buf *out);
