#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "seal.h"
#include "walls/sha256.h"
enum { MOST_KEYS = 8, BLOCK = 64 };
static struct key { u nr; uint8_t k[BLOCK]; } keys[MOST_KEYS]; // k: as HMAC wants it, a long one already hashed
static int nkeys;
static int nibble(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }
static bool one_key(const char *s, size_t n) {
    struct key *k = keys + nkeys;
    size_t at = 0;
    if (nkeys == MOST_KEYS) return false;
    for (; at < n && at < 18 && isdigit((unsigned char)s[at]); at++) k->nr = k->nr * 10 + s[at] - '0';
    if (!at || at == n || s[at++] != ':' || (n - at) % 2 || n - at < 64) return false;
    for (int i = 0; i < nkeys; i++) if (keys[i].nr == k->nr) return false;
    struct buf b = {0};
    for (; at < n; at += 2) {
        int h = nibble(s[at]), l = nibble(s[at + 1]);
        if (h < 0 || l < 0) return false;
        raw(&b, &(uint8_t){h << 4 | l}, 1);
    }
    if (b.n > BLOCK) sha256(b.p, b.n, k->k); else memcpy(k->k, b.p, b.n);
    memset(b.p, 0, b.n), free(b.p), nkeys++;
    return true;
}
void seal_read(void) {
    char *s = getenv("FROZEN_KEY");
    if (!s || !*s) return;
    for (char *p = s;; p++) {
        size_t n = strcspn(p, ",");
        if (!one_key(p, n)) { // says nothing of what it found
            fprintf(stderr, "FROZEN_KEY has to be NUMBER:HEX, with at least 64 hexadecimal digits, and more of them behind a comma\n");
            exit(1);
        }
        if (!*(p += n)) break;
    }
    unsetenv("FROZEN_KEY");
}
bool seal_there(void) { return nkeys > 0; }
u seal_first(void) { return keys[0].nr; }
bool seal_make(u nr, const char *what, const void *bytes, size_t n, uint8_t out[32]) {
    struct key *k = keys;
    while (k < keys + nkeys && k->nr != nr) k++;
    if (k == keys + nkeys) return false;
    static struct buf b;
    uint8_t pad[BLOCK], inner[32];
    for (int i = 0; i < BLOCK; i++) pad[i] = k->k[i] ^ 0x36;
    b.n = 0, raw(&b, pad, BLOCK), raw(&b, "frozen seal 1", 13), num(&b, nr), txt(&b, what, strlen(what)), txt(&b, bytes, n);
    sha256(b.p, b.n, inner);
    for (int i = 0; i < BLOCK; i++) pad[i] = k->k[i] ^ 0x5c;
    b.n = 0, raw(&b, pad, BLOCK), raw(&b, inner, 32);
    sha256(b.p, b.n, out), memset(b.p, 0, BLOCK);
    return true;
}
bool seal_same(const uint8_t a[32], const uint8_t b[32]) {
    uint8_t d = 0;
    for (int i = 0; i < 32; i++) d |= a[i] ^ b[i];
    return !d;
}
static bool words(u key, const char *what, const struct owner *o, rk_str text, int64_t nr, uint8_t out[32]) {
    struct buf b = {0};
    txt(&b, o->space, sizeof o->space), txt(&b, text.ptr, text.len), num(&b, nr);
    bool there = seal_make(key, what, b.p, b.n, out);
    free(b.p);
    return there;
}
void seal_words(struct buf *out, const char *what, const struct owner *o, rk_str text, int64_t nr) {
    uint8_t h[32];
    char s[100];
    if (!words(seal_first(), what, o, text, nr, h)) return;
    int n = snprintf(s, sizeof s, "%llu.", (unsigned long long)seal_first());
    for (int i = 0; i < 32; i++) n += sprintf(s + n, "%02x", h[i]);
    raw(out, s, n);
}
bool seal_good(rk_str s, const char *what, const struct owner *o, rk_str text, int64_t nr) {
    uint8_t h[32], g[32];
    u key = 0;
    size_t at = 0;
    for (; at < s.len && at < 18 && isdigit((unsigned char)s.ptr[at]); at++) key = key * 10 + s.ptr[at] - '0';
    if (!at || s.len != at + 65 || s.ptr[at++] != '.') return false;
    for (int i = 0; i < 32; i++) {
        int a = nibble(s.ptr[at + 2 * i]), b = nibble(s.ptr[at + 2 * i + 1]);
        if (a < 0 || b < 0) return false;
        g[i] = a << 4 | b;
    }
    return words(key, what, o, text, nr, h) && seal_same(h, g);
}
