#include <string.h>
#include "row.h"
// letters and format 8 | namespace 16 | actor 16 | image 8 | id 8 | due 8 | answered 8 | cpu 8 | clock 8 | clock_at 8 |
// n 8 | n changes of 12 | length 8 | answer
#define FORMAT (0x4e5a5246 | 4ull << 32) // "FRZN", 4
enum { HEAD = 104, CHANGE = sizeof(struct chg) };
static u get(const char *p) {
    u v;
    memcpy(&v, p, 8);
    return v;
}
size_t row_size(const struct row *r) {
    return HEAD + (size_t)r->n * CHANGE + 8 + r->len;
}
void row_write(const struct row *r, char *o) {
    u format = FORMAT, len = r->len;
    u head[8] = {wall_image, r->id, r->due, r->answered, r->cpu, r->clock, r->clock_at, r->n};
    memcpy(o, &format, 8);
    memcpy(o + 8, &r->owner, 32);
    memcpy(o + 40, head, 64);
    if (r->n)
        memcpy(o + HEAD, r->change, (size_t)r->n * CHANGE);
    o += HEAD + (size_t)r->n * CHANGE;
    memcpy(o, &len, 8);
    if (len)
        memcpy(o + 8, r->answer, len);
}
int row_stays(const char *why) {
    return !strcmp(why, "format") || !strncmp(why, "other_", 6);
}
const char *row_read(const void *bytes, size_t size, u cpu_limit, struct row *r) {
    const char *p = bytes;
    if (size < 8)
        return "too_short";
    if (get(p) != FORMAT)
        return "format";
    if (size < HEAD + 8)
        return "too_short";
    // Whose it is comes first: "not yours" matters more than "you cannot run it".
    if (memcmp(p + 8, r->owner.space, 16))
        return "other_namespace";
    if (memcmp(p + 24, r->owner.actor, 16))
        return "other_actor";
    if (get(p + 40) != wall_image)
        return "other_build";
    if (get(p + 48) != r->id || get(p + 56) != r->due)
        return "number";
    u answered = get(p + 64), cpu = get(p + 72), clock = get(p + 80), clock_at = get(p + 88), n = get(p + 96);
    if (answered > 1)
        return "stage";
    if (cpu > cpu_limit)
        return "cpu";
    if ((clock | clock_at) >> 63)
        return "clock";
    if (n > (size - HEAD - 8) / CHANGE)
        return "changes";
    const char *change = p + HEAD;
    if (!wall_check(change, (uint32_t)n))
        return "place";
    size_t at = HEAD + n * CHANGE;
    u len = get(p + at);
    if (len != size - at - 8)
        return "length";
    // An answer starts with 0 or 1 and fits in the box. A call that waits for its time has none.
    if (answered ? len < 8 || len > WALL_BOX || get(p + at + 8) > 1 : len != 0)
        return "answer";
    *r = (struct row){r->owner,      r->id,  r->due,      cpu,        clock, clock_at,
                      (int)answered, change, (uint32_t)n, p + at + 8, len};
    return 0;
}
