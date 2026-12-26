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
static void utf8(struct buf *b, unsigned c) {
    uint8_t x[4];
    int n = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
    for (int i = n - 1; i > 0; i--, c >>= 6)
        x[i] = 0x80 | (c & 63);
    x[0] = n == 1 ? c : (0xf00 >> n & 0xff) | c;
    raw(b, x, n);
}
// The four digits behind \u, or 0 when they are not there.
static unsigned four(rk_str j, size_t at) {
    unsigned x = 0;
    for (size_t i = at; i < at + 4; i++) {
        static const char digits[] = "0123456789abcdef";
        const char *d = i < j.len && j.ptr[i] ? strchr(digits, j.ptr[i] | 32) : 0;
        if (!d)
            return 0;
        x = x << 4 | (unsigned)(d - digits);
    }
    return x;
}
u key_parts(rk_str j, struct buf *out) {
    struct buf one = {0};
    u n = 0;
    for (size_t i = 1; i < j.len && j.ptr[i] != ']';) {
        if (j.ptr[i] == ',' || j.ptr[i] == ' ') {
            i++;
            continue;
        }
        one.n = 0;
        if (j.ptr[i] != '"') // a number stays as it is written
            do
                raw(&one, j.ptr + i, 1);
            while (++i < j.len && !strchr(",] ", j.ptr[i]));
        else {
            for (i++; i < j.len && j.ptr[i] != '"'; i++) {
                if (j.ptr[i] != '\\' || i + 1 >= j.len) {
                    raw(&one, j.ptr + i, 1);
                    continue;
                }
                char c = j.ptr[++i];
                const char *e = c ? strchr("b\bf\fn\nr\rt\t", c) : 0;
                if (c != 'u') {
                    raw(&one, e ? e + 1 : &c, 1);
                    continue;
                }
                unsigned x = four(j, i + 1);
                i += 4;
                if (x >> 10 == 0x36) { // the first half of a letter that takes two
                    x = 0x10000 + ((x & 1023) << 10) + (four(j, i + 3) & 1023);
                    i += 6;
                }
                utf8(&one, x);
            }
            i++;
        }
        txt(out, one.p, one.n);
        n++;
    }
    free(one.p);
    return n;
}
