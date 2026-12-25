#include <string.h>
#include "row.h"
// letters and format 8 | namespace 16 | actor 16 | image 8 | id 8 | due 8 | answered 8 | cpu 8 | clock 8 | clock_at 8 |
// n 8 | n changes of 12 | length 8 | answer | sum of everything before 8
// The upper half of the format says what is saved: 0 memory, as above; 1 a frame, and then n is its length and it
// stands in the place of the changes.
#define LETTERS 0x4e5a5246ull // "FRZN"
#define FORMAT (LETTERS | 5ull << 32)
#define WITH_FRAME (FORMAT | 1ull << 48)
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
static size_t place_size(const struct row *r) {
    return r->frame ? r->nframe : (size_t)r->n * CHANGE;
}
size_t row_size(const struct row *r) {
    return HEAD + place_size(r) + 8 + r->len + 8;
}
void row_write(const struct row *r, char *start) {
    char *o = start;
    u format = r->frame ? WITH_FRAME : FORMAT, len = r->len;
    u head[8] = {wall_image_id(r->image),    r->id, r->due, r->answered, r->cpu, r->clock, r->clock_at,
                 r->frame ? r->nframe : r->n};
    memcpy(o, &format, 8);
    memcpy(o + 8, &r->owner, 32);
    memcpy(o + 40, head, 64);
    if (place_size(r))
        memcpy(o + HEAD, r->frame ? r->frame : r->change, place_size(r));
    o += HEAD + place_size(r);
    memcpy(o, &len, 8);
    if (len)
        memcpy(o + 8, r->answer, len);
    u sum = row_sum(start, row_size(r) - 8);
    memcpy(o + 8 + len, &sum, 8);
}
u row_image(const void *p, size_t size) {
    return size >= HEAD && (get(p) == FORMAT || get(p) == WITH_FRAME) ? get((const char *)p + 40) : 0;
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
    int frame = r->takes_frames && get(p) == WITH_FRAME;
    if (get(p) != FORMAT && !frame)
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
    if (n > (size - HEAD - 8) / (frame ? 1 : CHANGE) || frame && n > WALL_FRAME)
        return "changes";
    const char *change = p + HEAD;
    if (!frame && !wall_fits(image, change, (uint32_t)n)) // whether a frame fits, only the program can say
        return "place";
    size_t at = HEAD + n * (frame ? 1 : CHANGE);
    u len = get(p + at);
    if (len != size - at - 8)
        return "length";
    // An answer starts with 0 or 1 and fits in the box. A call that waits for its time has none.
    if (answered ? len < 8 || len > WALL_BOX || get(p + at + 8) > 1 : len != 0)
        return "answer";
    *r = (struct row){r->owner,      r->id,  r->due,      cpu,        clock, clock_at,
                      (int)answered, change, (uint32_t)n, p + at + 8, len,   image};
    if (frame)
        r->frame = change, r->nframe = (uint32_t)n, r->change = 0, r->n = 0;
    return 0;
}
