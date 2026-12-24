#include <stdlib.h>
#include <string.h>
#include "codec.h"
void room(struct buf *b, size_t n) {
    if (b->n + n > b->cap) {
        b->cap = (b->n + n) * 2;
        b->p = realloc(b->p, b->cap);
    }
}
void raw(struct buf *b, const void *d, size_t n) {
    room(b, n);
    if (n)
        memcpy(b->p + b->n, d, n);
    b->n += n;
}
void num(struct buf *b, u v) {
    raw(b, &v, 8);
}
void txt(struct buf *b, const void *d, size_t n) {
    num(b, n);
    raw(b, d, n);
}
u rn(struct rd *r) {
    u v = 0;
    if (r->n - r->at < 8) {
        r->at = r->n;
        return 0;
    }
    memcpy(&v, r->p + r->at, 8);
    r->at += 8;
    return v;
}
rk_str rt_(struct rd *r) {
    u k = rn(r);
    if (k > r->n - r->at)
        k = 0;
    rk_str s = {r->p + r->at, k};
    r->at += k;
    return s;
}
rk_str S(const char *s) {
    return (rk_str){s, strlen(s)};
}
