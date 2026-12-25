// calls/other.c by itself: reads "request HEX", "reply HEX" or "row HEX" from every line and says what it finds. The bytes lie in a
// block of exactly their size, so that the sanitizer sees whoever reads past them. Built by tests/calls/other.py.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../../calls/other.h"
#include "../../calls/seal.h"
int main(void) {
    static char line[1 << 19], kind[20];
    seal_read();
    while (fgets(line, sizeof line, stdin)) {
        int at = 0;
        sscanf(line, "%19s %n", kind, &at);
        size_t n = strcspn(line + at, "\n") / 2;
        uint8_t *p = malloc(n);
        for (size_t i = 0; i < n; i++) sscanf(line + at + 2 * i, "%2hhx", p + i);
        struct buf out = {0}, row = {(char *)p, n};
        struct request q;
        struct asked x;
        if (!strcmp(kind, "request")) {
            const char *bad = request_read((rk_str){(char *)p, n}, &q);
            if (bad) printf("no: %s\n", bad);
            else printf("%.*s %zu %lld\n", (int)q.action.len, q.action.ptr, q.args.len, (long long)q.deadline_ms);
        } else if (!strcmp(kind, "reply")) {
            int how = reply_read(p, n, &out);
            printf("%d ", how);
            for (size_t i = 0; how && i < out.n && i < 80; i++) printf("%02x", (uint8_t)out.p[i]);
            printf("\n");
        } else printf("%s\n", asked_read(&row, &x) ? "good" : "bad");
        free(out.p), free(p);
    }
}
