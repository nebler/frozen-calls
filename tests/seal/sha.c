// runner/walls/sha256.c and the HMAC of runner/seal.c: the published examples, and the processor's instructions against plain C.
// With -DWITHOUT the processor says that it does not have the instructions. SPEED=1 prints times as well.
#define _GNU_SOURCE
#include "runner/seal.c" // for hmac()
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#ifdef WITHOUT
#ifdef __linux__
unsigned long getauxval(unsigned long what) { return (void)what, 0; }
#else
int sysctlbyname(const char *a, void *b, size_t *c, void *d, size_t e) { return (void)a, (void)b, (void)c, (void)d, (void)e, -1; }
#endif
#endif
static int wrong;
static void same(const char *what, const uint8_t got[32], const char *want) {
    char t[65];
    for (int i = 0; i < 32; i++) sprintf(t + 2 * i, "%02x", got[i]);
    if (strcmp(t, want)) wrong++, printf("%s: %s, not %s\n", what, t, want);
}
static void examples(void) {
    static uint8_t many[1000000];
    uint8_t h[32], key[131];
    memset(many, 'a', sizeof many);
    static const struct { const char *text, *want; } sha[] = { // FIPS 180-4, the examples of NIST
        {"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        {"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"},
        {"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"},
        {"abcdefghbcdefghicdefghijdefghijkefghijklfghijklmghijklmnhijklmnoijklmnopjklmnopqklmnopqrlmnopqrsmnopqrstnopqrstu", "cf5b16a778af8380036ce59e7b0492370b249b11e8f07a51afac45037afee9d1"}};
    for (int i = 0; i < 4; i++) sha256(sha[i].text, strlen(sha[i].text), h), same("SHA-256", h, sha[i].want);
    sha256(many, sizeof many, h), same("SHA-256 of a million a", h, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0");
    // RFC 4231. A shorter key ends in zeros anyway, and a key of more than one block counts as its hash. Case 5 is cut to 16 bytes there.
    static const struct { int byte, n; const char *key, *text; int times; const char *want; } mac[] = {
        {0x0b, 20, 0, "Hi There", 0, "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7"},
        {0, 4, "Jefe", "what do ya want for nothing?", 0, "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"},
        {0xaa, 20, 0, "\xdd", 50, "773ea91e36800e46854db8ebd09181a72959098b3ef8c122d9635514ced565fe"},
        {-1, 25, 0, "\xcd", 50, "82558a389a443c0ea4cc819899f2083a85f0faa3e578f8077a2e3ff46729665b"},
        {0xaa, 131, 0, "Test Using Larger Than Block-Size Key - Hash Key First", 0, "60e431591ee0b67f0d8a26aacbf5b77f8e0bc6213728c5140546040f0ee37f54"},
        {0xaa, 131, 0, "This is a test using a larger than block-size key and a larger than block-size data. The key needs to be hashed before being used by the HMAC algorithm.", 0, "9b09ffa71b942fcb27635fbcd5b0e944bfdc63644f0713938a7f51535c3a35e2"}};
    for (int i = 0; i < 6; i++) {
        uint8_t text[200], k[32] = {0};
        size_t n = mac[i].times ? (size_t)mac[i].times : strlen(mac[i].text);
        mac[i].times ? (void)memset(text, mac[i].text[0], n) : (void)memcpy(text, mac[i].text, n);
        for (int j = 0; j < mac[i].n; j++) key[j] = mac[i].key ? mac[i].key[j] : mac[i].byte < 0 ? j + 1 : mac[i].byte;
        mac[i].n > 64 ? sha256(key, mac[i].n, k) : (void)memcpy(k, key, mac[i].n);
        hmac(k, &(struct piece){text, n}, 1, h), same("HMAC", h, mac[i].want);
    }
}
static uint64_t seed = 7;
static uint32_t any(void) { return seed = seed * 6364136223846793005ull + 1442695040888963407ull, seed >> 33; }
static void pieces(const uint8_t *p, size_t n, size_t cut, size_t cut2, uint8_t h[32]) {
    struct sha256 s;
    sha256_start(&s), sha256_add(&s, p, cut), sha256_add(&s, p + cut, cut2 - cut), sha256_add(&s, p + cut2, n - cut2), sha256_end(&s, h);
}
static long both(long inputs) { // every length up to five blocks, from every place in a word, in up to three pieces
    static uint8_t d[4096];
    long differ = 0;
    for (size_t i = 0; i < sizeof d; i++) d[i] = any();
    for (long i = 0; i < inputs; i++) {
        size_t n = i % 1000 ? i % 321 : 321 + any() % 3000, at = any() % 700, cut = any() % (n + 1), cut2 = cut + any() % (n - cut + 1);
        uint8_t a[32], b[32];
        d[any() % sizeof d] = any();
        sha256_fast = 0, pieces(d + at, n, cut, cut2, a), sha256_fast = 1, pieces(d + at, n, cut, cut2, b);
        differ += memcmp(a, b, 32) != 0;
    }
    return differ;
}
static double now(void) { struct timespec t; return clock_gettime(CLOCK_MONOTONIC, &t), t.tv_sec * 1e6 + t.tv_nsec / 1e3; }
static void speed(void) {
    static uint8_t row[6117];
    struct seal_keys k;
    uint8_t s[SEAL_BYTES];
    seal_read_keys("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f", &k);
    double best = 1e9;
    for (int i = 0; i < 2000; i++) {
        double t = now();
        seal_make(&k, SEAL_ROW, row, &(struct piece){row, sizeof row}, 1, s), t = now() - t, row[i]++;
        if (t < best) best = t;
    }
    printf("     the seal of %zu bytes %s: %.2f us, the best of 2000\n", sizeof row, sha256_fast ? "by the instructions" : "in plain C", best);
}
int main(void) {
    int had = sha256_fast, times = getenv("SPEED") != 0;
#ifdef WITHOUT
    if (had) return puts("the instructions are used on a processor that does not have them"), 1;
#endif
    examples(), times ? speed() : (void)0;
    if (!had) return wrong ? 1 : (puts("ok   SHA-256 in plain C: the published examples"), 0);
    long differ = both(1000000);
    if (differ) wrong++, printf("%ld of a million inputs have another hash\n", differ);
    sha256_fast = 0, examples(), times ? speed() : (void)0;
    if (!wrong) puts("ok   SHA-256 by the processor's instructions and in plain C: the published examples, and a million inputs alike");
    return wrong != 0;
}
