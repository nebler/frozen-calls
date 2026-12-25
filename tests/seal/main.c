// KEYS WHAT(0-3) SPACE(hex) CUT < text: prints the seal; with a fifth argument, the verdict on that seal. The text is given in pieces of CUT bytes.
#include "../../runner/seal.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static void bytes(const char *h, uint8_t *o, int n) { for (int i = 0; i < n; i++) sscanf(h + 2 * i, "%2hhx", o + i); }
int main(int c, char **v) {
    static uint8_t t[1 << 20];
    static struct piece p[1 << 20];
    struct seal_keys k;
    uint8_t space[16], s[SEAL_BYTES];
    const char *why = seal_read_keys(v[1], &k);
    if (why) return printf("%s\n", why), 0;
    if (c < 5) return printf("%d keys\n", k.n), 0;
    size_t n = fread(t, 1, sizeof t, stdin), cut = strtoul(v[4], 0, 10);
    int m = 0;
    for (size_t at = 0; at < n; at += cut, m++) p[m] = (struct piece){t + at, n - at < cut ? n - at : cut};
    bytes(v[3], space, 16);
    if (c > 5) return bytes(v[5], s, SEAL_BYTES), printf("%s\n", (const char *[]){"good", "other_key", "seal"}[seal_check(&k, atoi(v[2]), space, p, m, s)]), 0;
    seal_make(&k, atoi(v[2]), space, p, m, s);
    for (int i = 0; i < SEAL_BYTES; i++) printf("%02x", s[i]);
    puts("");
}
