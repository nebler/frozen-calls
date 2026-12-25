#include "seal.h"
#include "walls/sha256.h"
#include <string.h>
static void hmac(const uint8_t key[32], const struct piece *p, int n, uint8_t out[32]) { // HMAC-SHA-256, RFC 2104
    struct sha256 s;
    uint8_t pad[64];
    for (int i = 0; i < 64; i++) pad[i] = (i < 32 ? key[i] : 0) ^ 0x36;
    sha256_start(&s), sha256_add(&s, pad, 64);
    for (int i = 0; i < n; i++) sha256_add(&s, p[i].p, p[i].n);
    sha256_end(&s, out);
    for (int i = 0; i < 64; i++) pad[i] ^= 0x36 ^ 0x5c;
    sha256_start(&s), sha256_add(&s, pad, 64), sha256_add(&s, out, 32), sha256_end(&s, out);
}
static int digit(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; }
const char *seal_read_keys(const char *t, struct seal_keys *k) {
    static const char name[] = "frozen-calls key 1";
    k->n = 0;
    if (!t || !*t) return 0;
    for (;; t++) {
        if (k->n == SEAL_KEYS) return k->n = 0, "more than 4 keys";
        uint8_t *s = k->key[k->n].secret, any = 0, h[32];
        for (int i = 0; i < 32; i++, t += 2) {
            int a = digit(t[0]), b = a < 0 ? -1 : digit(t[1]);
            if (b < 0) return k->n = 0, "a key is not 64 digits of 0-9 and a-f";
            any |= s[i] = a << 4 | b;
        }
        if (!any) return k->n = 0, "a key is all zeros";
        hmac(s, &(struct piece){name, sizeof name - 1}, 1, h);
        memcpy(k->key[k->n].id, h, SEAL_ID);
        for (int i = 0; i < k->n; i++)
            if (!memcmp(k->key[i].id, h, SEAL_ID)) return k->n = 0, "a key is there twice";
        k->n++;
        if (!*t) return 0;
        if (*t != ',') return k->n = 0, "a key is not 64 digits of 0-9 and a-f";
    }
}
static void make(const uint8_t secret[32], enum seal_for what, const void *space, const struct piece *p, int n, uint8_t out[32]) {
    static const char *const names[] = {"frozen-calls row 1", "frozen-calls call 1", "frozen-calls message 1", "frozen-calls reply 1"};
    uint8_t key[32]; // one key for each use in each namespace, so that a seal is good for nothing else
    hmac(secret, (struct piece[]){{names[what], strlen(names[what])}, {space, 16}}, 2, key);
    hmac(key, p, n, out);
}
void seal_make(const struct seal_keys *k, enum seal_for what, const void *space, const struct piece *p, int n, uint8_t out[SEAL_BYTES]) {
    memcpy(out, k->key[0].id, SEAL_ID);
    make(k->key[0].secret, what, space, p, n, out + SEAL_ID);
}
enum seal_verdict seal_check(const struct seal_keys *k, enum seal_for what, const void *space, const struct piece *p, int n, const uint8_t seal[SEAL_BYTES]) {
    for (int i = 0; i < k->n; i++)
        if (!memcmp(k->key[i].id, seal, SEAL_ID)) {
            uint8_t want[32], differ = 0;
            make(k->key[i].secret, what, space, p, n, want);
            for (int j = 0; j < 32; j++) differ |= want[j] ^ seal[SEAL_ID + j]; // always all of them: the time tells nothing
            return differ ? SEAL_BAD : SEAL_GOOD;
        }
    return SEAL_OTHER_KEY;
}
