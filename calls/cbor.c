// The little of CBOR that the table of calls and the watcher need. A request can come from anybody, so every length is checked.
#include <string.h>
#include "cbor.h"
void cbor_text(struct buf *b, const char *p, size_t n) {
    uint8_t h[5] = {0x7a, n >> 24, n >> 16, n >> 8, n};
    raw(b, h, 5), raw(b, p, n);
}
void cbor_count(struct buf *b, u n) { uint8_t h[9] = {0x1b, n >> 56, n >> 48, n >> 40, n >> 32, n >> 24, n >> 16, n >> 8, n}; raw(b, h, 9); }
int64_t cbor_number(const uint8_t *p, size_t n) { // of a count from 0 to 2^63-1, or -1
    size_t k = n && p[0] < 24 ? 0 : n && p[0] >= 24 && p[0] <= 27 ? 1u << (p[0] - 24) : 99;
    if (k > 8 || n < 1 + k) return -1;
    u v = k ? 0 : p[0];
    for (size_t i = 1; i <= k; i++) v = v << 8 | p[i];
    return v >> 63 ? -1 : (int64_t)v;
}
size_t cbor_skip(const uint8_t *p, size_t n, int deep) { // the length of one value, 0 if it is broken
    if (!n || deep > 64) return 0;
    int kind = p[0] >> 5, low = p[0] & 31;
    u v = low;
    size_t at = 1;
    if (low >= 24 && low <= 27) {
        size_t k = 1u << (low - 24);
        if (n < 1 + k) return 0;
        for (v = 0; at <= k; at++) v = v << 8 | p[at];
    } else if (low > 27 && low < 31) return 0;
    if (low == 31 && (kind < 2 || kind == 6 || kind == 7)) return 0;
    if (kind < 2 || kind == 7) return at;
    if (kind < 4 && low != 31) return v <= n - at ? at + v : 0;
    if (kind == 6) { size_t k = cbor_skip(p + at, n - at, deep + 1); return k ? at + k : 0; }
    if (kind == 5 && low != 31) { if (v > n) return 0; v *= 2; }
    for (u i = 0; low == 31 || i < v; i++) {
        if (low == 31 && at < n && p[at] == 0xff) return at + 1;
        size_t k = cbor_skip(p + at, n - at, deep + 1);
        if (!k) return 0;
        at += k;
    }
    return at;
}
int cbor_text_at(const uint8_t *p, size_t n, rk_str *out) { // a text of known length
    size_t all = cbor_skip(p, n, 0), head = 1;
    if (!all || p[0] >> 5 != 3 || (p[0] & 31) == 31) return 0;
    if ((p[0] & 31) >= 24) head += 1u << ((p[0] & 31) - 24);
    *out = (rk_str){(const char *)p + head, all - head};
    return 1;
}
int cbor_is(rk_str s, const char *t) { return s.len == strlen(t) && !memcmp(s.ptr, t, s.len); }
int cbor_field(const uint8_t *p, size_t n, const char *name, rk_str *value) {
    size_t at = 1, k;
    if (!n || p[0] >> 5 != 5) return 0;
    if ((p[0] & 31) >= 24 && p[0] != 0xbf) at += 1u << ((p[0] & 31) - 24);
    while (at < n && p[at] != 0xff && (k = cbor_skip(p + at, n - at, 0))) {
        rk_str key;
        size_t m = at + k < n ? cbor_skip(p + at + k, n - at - k, 0) : 0;
        if (!m) break;
        if (cbor_text_at(p + at, k, &key) && cbor_is(key, name)) { *value = (rk_str){(const char *)p + at + k, m}; return 1; }
        at += k + m;
    }
    return 0;
}
