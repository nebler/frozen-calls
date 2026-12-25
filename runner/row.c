#include <string.h>
#include "row.h"
// letters and format 8 | namespace 16 | actor 16 | image 8 | id 8 | due 8 | answered 8 | cpu 8 | clock 8 | clock_at 8 |
// n 8 | n changes of 12 | length 8 | answer | sum of everything before 8
#define LETTERS 0x4e5a5246ull // "FRZN"
#define FORMAT (LETTERS | 5ull << 32)
enum { HEAD = 104, CHANGE = sizeof(struct chg) };
static u get(const char *p) {
    u v;
    memcpy(&v, p, 8);
    return v;
}
// Any single changed word changes the sum. It is there against mistakes and failing disks, not against intent.
u row_sum(const void *bytes, size_t n) {
    const char *p = bytes;
    u h = n, w = 0;
    for (; n >= 8; n -= 8, p += 8) {
        h = (h ^ get(p)) * 0x9e3779b97f4a7c15;
        h ^= h >> 32;
    }
    memcpy(&w, p, n);
    h = (h ^ w) * 0x9e3779b97f4a7c15;
    return h ^ h >> 32;
}
size_t row_size(const struct row *r) {
    return HEAD + (size_t)r->n * CHANGE + 8 + r->len + 8;
}
void row_write(const struct row *r, char *start) {
    char *o = start;
    u format = FORMAT, len = r->len;
    u head[8] = {wall_image_id(r->image), r->id, r->due, r->answered, r->cpu, r->clock, r->clock_at, r->n};
    memcpy(o, &format, 8);
    memcpy(o + 8, &r->owner, 32);
    memcpy(o + 40, head, 64);
    if (r->n)
        memcpy(o + HEAD, r->change, (size_t)r->n * CHANGE);
    o += HEAD + (size_t)r->n * CHANGE;
    memcpy(o, &len, 8);
    if (len)
        memcpy(o + 8, r->answer, len);
    u sum = row_sum(start, row_size(r) - 8);
    memcpy(o + 8 + len, &sum, 8);
}
u row_image(const void *p, size_t size) {
    return size >= HEAD && get(p) == FORMAT ? get((const char *)p + 40) : 0;
}
int row_stays(const char *why) {
    return !strcmp(why, "format") || !strncmp(why, "other_", 6);
}
const char *row_read(const void *bytes, size_t size, u cpu_limit, struct row *r) {
    const char *p = bytes;
    if (size < 8)
        return "too_short";
    if ((uint32_t)get(p) != LETTERS)
        return "letters";
    if (get(p) != FORMAT)
        return "format";
    if (size < HEAD + 16)
        return "too_short";
    size -= 8;
    if (get(p + size) != row_sum(p, size))
        return "sum";
    // Whose it is comes first: "not yours" matters more than "you cannot run it".
    if (memcmp(p + 8, r->owner.space, 16))
        return "other_namespace";
    if (memcmp(p + 24, r->owner.actor, 16))
        return "other_actor";
    struct image *image = wall_image_find(get(p + 40));
    if (!image)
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
    if (!wall_fits(image, change, (uint32_t)n))
        return "place";
    size_t at = HEAD + n * CHANGE;
    u len = get(p + at);
    if (len != size - at - 8)
        return "length";
    // An answer starts with 0 or 1 and fits in the box. A call that waits for its time has none.
    if (answered ? len < 8 || len > WALL_BOX || get(p + at + 8) > 1 : len != 0)
        return "answer";
    *r = (struct row){r->owner,      r->id,  r->due,      cpu,        clock, clock_at,
                      (int)answered, change, (uint32_t)n, p + at + 8, len,   image};
    return 0;
}
