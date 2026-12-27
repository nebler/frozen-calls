#ifndef FROZEN_SHA256_H
#define FROZEN_SHA256_H
#include <stddef.h>
#include <stdint.h>
void sha256(const void *, size_t, uint8_t out[32]);
struct sha256 { // the same in pieces
    uint32_t h[8];
    uint8_t part[64];
    uint64_t n;
};
void sha256_start(struct sha256 *);
void sha256_add(struct sha256 *, const void *, size_t);
void sha256_end(struct sha256 *, uint8_t out[32]);
extern int sha256_fast; // whether the processor's own instructions do it: chosen before main. For the tests
#endif
