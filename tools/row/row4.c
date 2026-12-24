// The server's own reader (runner/row.c) for tests/rows/test4.py. row4 IMAGE: prints how many words of data memory and which
// build, then for each record on stdin a verdict. A record: length (4 bytes), namespace and actor (32), id, due, the row.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "row.h"
#include "settings.h"
int main(int c, char **v) {
    wall_boot(v[1]);
    printf("%llu %016llx %llu\n", (unsigned long long)wall_private_bytes() / 8, (unsigned long long)wall_image, (unsigned long long)MOST_CPU_NS);
    uint32_t n;
    while (fread(&n, 4, 1, stdin) == 1) {
        struct row r = {0};
        char *p = malloc(n); // the exact size, so that the address checker sees a step too far
        if (fread(&r.owner, 32, 1, stdin) != 1 || fread(&r.id, 8, 1, stdin) != 1 || fread(&r.due, 8, 1, stdin) != 1 || n && fread(p, n, 1, stdin) != 1) return 1;
        const char *why = row_read(p, n, MOST_CPU_NS, &r);
        puts(why ? why : "ok");
        free(p);
    }
    return 0;
}
