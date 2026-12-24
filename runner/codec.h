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
// Reads what a computer wrote. Past the end every number is 0 and every text is empty.
struct rd {
    const char *p;
    size_t at, n;
};
u rn(struct rd *r);
rk_str rt_(struct rd *r);
rk_str S(const char *s);
