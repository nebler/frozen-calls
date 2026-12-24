#include <string.h>
#include "row.h"
// image and format 8 | answered 8 | cpu 8 | clock 8 | clock_at 8 | n 8 | n changes of 12 | length 8 | answer
enum { FORMAT = 2, HEAD = 48, CHANGE = sizeof(struct chg) };
static u get(const char *p) {
    u v;
    memcpy(&v, p, 8);
    return v;
}
size_t row_size(const struct row *r) {
    return HEAD + (size_t)r->n * CHANGE + 8 + r->len;
}
void row_write(const struct row *r, char *o) {
    u head[6] = {wall_image + FORMAT, r->answered, r->cpu, r->clock, r->clock_at, r->n}, len = r->len;
    memcpy(o, head, HEAD);
    if (r->n)
        memcpy(o + HEAD, r->change, (size_t)r->n * CHANGE);
    o += HEAD + (size_t)r->n * CHANGE;
    memcpy(o, &len, 8);
    if (len)
        memcpy(o + 8, r->answer, len);
}
const char *row_read(const void *bytes, size_t size, u cpu_limit, struct row *r) {
    const char *p = bytes;
    if (size < 8)
        return "too_short";
    if (get(p) != wall_image + FORMAT)
        return "other_build";
    if (size < HEAD + 8)
        return "too_short";
    u answered = get(p + 8), cpu = get(p + 16), clock = get(p + 24), clock_at = get(p + 32), n = get(p + 40);
    if (answered > 1)
        return "stage";
    if (cpu > cpu_limit)
        return "cpu";
    if ((clock | clock_at) >> 63)
        return "clock";
    if (n > (size - HEAD - 8) / CHANGE)
        return "changes";
    const char *change = p + HEAD;
    u last = 0;
    for (u i = 0; i < n; i++) {
        struct chg c;
        memcpy(&c, change + i * CHANGE, CHANGE);
        if (i && c.i <= last)
            return "order";
        if (!wall_may_change(c.i, c.v0 | (u)c.v1 << 32))
            return "place";
        last = c.i;
    }
    size_t at = HEAD + n * CHANGE;
    u len = get(p + at);
    if (len != size - at - 8)
        return "length";
    // An answer starts with 0 or 1 and fits in the box. A call that waits for its time has none.
    if (answered ? len < 8 || len > WALL_BOX || get(p + at + 8) > 1 : len != 0)
        return "answer";
    *r = (struct row){cpu, clock, clock_at, (int)answered, change, (uint32_t)n, p + at + 8, len};
    return 0;
}
