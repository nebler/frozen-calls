// SHA-256 (FIPS 180-4), in plain C, and with the instructions that most ARMv8 processors have for it. Both give the same bytes
// (tests/seal/sha.c).
#include "sha256.h"
#include <string.h>
#if defined __aarch64__ && (defined __linux__ || defined __APPLE__)
#include <arm_neon.h>
#define FAST
#ifdef __ARM_FEATURE_SHA2
#define USES_SHA2
#elif defined __clang__
#define USES_SHA2 __attribute__((target("sha2")))
#else
#define USES_SHA2 __attribute__((target("+sha2")))
#endif
#endif
static const uint32_t K[64] = {
    0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
    0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
    0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
    0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define R(x, n) ((x) >> (n) | (x) << (32 - (n)))
static void plain(uint32_t h[8], const uint8_t *p) {
    uint32_t w[64], s[8];
    for (int i = 0; i < 16; i++) w[i] = (uint32_t)p[4 * i] << 24 | p[4 * i + 1] << 16 | p[4 * i + 2] << 8 | p[4 * i + 3];
    for (int i = 16; i < 64; i++)
        w[i] = w[i - 16] + w[i - 7] + (R(w[i - 15], 7) ^ R(w[i - 15], 18) ^ w[i - 15] >> 3) + (R(w[i - 2], 17) ^ R(w[i - 2], 19) ^ w[i - 2] >> 10);
    memcpy(s, h, 32);
    for (int i = 0; i < 64; i++) {
        uint32_t a = s[7] + (R(s[4], 6) ^ R(s[4], 11) ^ R(s[4], 25)) + ((s[4] & s[5]) ^ (~s[4] & s[6])) + K[i] + w[i];
        uint32_t b = (R(s[0], 2) ^ R(s[0], 13) ^ R(s[0], 22)) + ((s[0] & s[1]) ^ (s[0] & s[2]) ^ (s[1] & s[2]));
        memmove(s + 1, s, 28);
        s[4] += a;
        s[0] = a + b;
    }
    for (int i = 0; i < 8; i++) h[i] += s[i];
}
int sha256_fast;
#ifdef FAST
USES_SHA2 static void fast(uint32_t h[8], const uint8_t *p, size_t n) {
    uint32x4_t a = vld1q_u32(h), e = vld1q_u32(h + 4);
    for (; n; n--, p += 64) {
        uint32x4_t a0 = a, e0 = e, w[4];
        for (int i = 0; i < 4; i++) w[i] = vreinterpretq_u32_u8(vrev32q_u8(vld1q_u8(p + 16 * i)));
#pragma GCC unroll 16
        for (int i = 0; i < 16; i++) { // four rounds each. w[i % 4] holds their four words, and then those of sixteen rounds later
            uint32x4_t *now = &w[i % 4], k = vaddq_u32(*now, vld1q_u32(K + 4 * i)), before = a;
            a = vsha256hq_u32(a, e, k), e = vsha256h2q_u32(e, before, k);
            if (i < 12) *now = vsha256su1q_u32(vsha256su0q_u32(*now, w[(i + 1) % 4]), w[(i + 2) % 4], w[(i + 3) % 4]);
        }
        a = vaddq_u32(a, a0), e = vaddq_u32(e, e0);
    }
    vst1q_u32(h, a), vst1q_u32(h + 4, e);
}
// Without the instructions the first of them would end the server, so the processor is asked, once, before main. The two functions are
// declared here because <sys/auxv.h> includes <elf.h>, and runner/ has a file of that name.
#ifdef __linux__
unsigned long getauxval(unsigned long);
static int has_sha2(void) { return getauxval(16) >> 6 & 1; } // AT_HWCAP, HWCAP_SHA2
#else
int sysctlbyname(const char *, void *, size_t *, void *, size_t);
static int has_sha2(void) {
    int yes = 0;
    size_t n = sizeof yes;
    return !sysctlbyname("hw.optional.arm.FEAT_SHA256", &yes, &n, 0, 0) && yes;
}
#endif
__attribute__((constructor)) static void choose(void) { sha256_fast = has_sha2(); }
#endif
static void blocks(uint32_t h[8], const uint8_t *p, size_t n) {
#ifdef FAST
    if (sha256_fast) { fast(h, p, n); return; }
#endif
    for (; n; n--, p += 64) plain(h, p);
}
void sha256_start(struct sha256 *s) {
    *s = (struct sha256){{0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19}, {0}, 0};
}
void sha256_add(struct sha256 *s, const void *d, size_t n) {
    const uint8_t *p = d;
    size_t have = s->n % 64;
    s->n += n;
    if (have) {
        size_t k = n < 64 - have ? n : 64 - have;
        if (k) memcpy(s->part + have, p, k);
        p += k, n -= k;
        if (have + k < 64) return;
        blocks(s->h, s->part, 1);
    }
    if (n >= 64) blocks(s->h, p, n / 64), p += n / 64 * 64, n %= 64;
    if (n) memcpy(s->part, p, n);
}
void sha256_end(struct sha256 *s, uint8_t out[32]) {
    size_t k = s->n % 64;
    s->part[k++] = 128;
    if (k > 56) memset(s->part + k, 0, 64 - k), blocks(s->h, s->part, 1), k = 0;
    memset(s->part + k, 0, 56 - k);
    for (int i = 0; i < 8; i++) s->part[63 - i] = s->n * 8 >> 8 * i;
    blocks(s->h, s->part, 1);
    for (int i = 0; i < 32; i++) out[i] = s->h[i / 4] >> (24 - 8 * (i % 4));
}
void sha256(const void *d, size_t n, uint8_t out[32]) {
    struct sha256 s;
    sha256_start(&s), sha256_add(&s, d, n), sha256_end(&s, out);
}
