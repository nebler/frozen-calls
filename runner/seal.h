// The keyed seal of docs/seal.md: 40 bytes that only somebody with the secret can make.
#ifndef FROZEN_SEAL_H
#define FROZEN_SEAL_H
#include <stddef.h>
#include <stdint.h>
enum { SEAL_ID = 8, SEAL_BYTES = 40, SEAL_KEYS = 4 };
enum seal_for { SEAL_ROW, SEAL_CALL, SEAL_MESSAGE, SEAL_REPLY };
enum seal_verdict { SEAL_GOOD, SEAL_OTHER_KEY, SEAL_BAD }; // OTHER_KEY: this server cannot judge it. BAD: it was changed
struct seal_keys {
    int n; // 0: no key is set
    struct { uint8_t secret[32], id[SEAL_ID]; } key[SEAL_KEYS];
};
struct piece { const void *p; size_t n; };
// FROZEN_KEY: one to four secrets of 64 hex digits, with commas between. Returns 0, or what is wrong; it never quotes the text.
const char *seal_read_keys(const char *text, struct seal_keys *);
// Seals with the first key. `space`: the namespace as in owner.h. The pieces are sealed as one text.
void seal_make(const struct seal_keys *, enum seal_for, const void *space, const struct piece *, int pieces, uint8_t out[SEAL_BYTES]);
enum seal_verdict seal_check(const struct seal_keys *, enum seal_for, const void *space, const struct piece *, int pieces, const uint8_t seal[SEAL_BYTES]);
#endif
