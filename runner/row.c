#include <string.h>
#include "row.h"
// letters and format 8 | namespace 16 | actor 16 | image 8 | id 8 | due 8 | answered 8 | cpu 8 | clock 8 | clock_at 8 |
// n 8 | n changes of 12 | length 8 | answer | sum of everything before 8
// The upper half of the format says what is saved: 0 memory, as above; 1 a frame, and then n is its length and it
// stands in the place of the changes.
#define LETTERS 0x4e5a5246ull // "FRZN"
#define FORMAT (LETTERS | 5ull << 32)
#define SEALED (LETTERS | 6ull << 32) // the same, with a seal of 40 bytes (docs/seal.md) in the place of the sum
#define FRAME (1ull << 48)
// The call has sent numbered requests, or is about to. Then `answered` is the stage and, from its second byte on, how
// many. Stage 2: the request in the answer's place is to be sent. A call without any has the row it always had.
#define EFFECTS (1ull << 49)
struct seal_keys row_keys;
int row_unsealed;
enum { BROADCAST = 25, HTTP_REQ = 29, SPARE = 256 }; // SPARE: what a request can grow by when it gets its number
enum { HEAD = ROW_HEAD, CHANGE = sizeof(struct chg) };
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
    return HEAD + place_size(r) + 8 + r->len + (row_keys.n ? SEAL_BYTES : 8);
}
void row_write(const struct row *r, char *start) {
    char *o = start;
    u format = (row_keys.n ? SEALED : FORMAT) | (r->frame ? FRAME : 0) | (r->effects ? EFFECTS : 0), len = r->len;
    u head[8] = {
        wall_image_id(r->image),    r->id, r->due, r->answered | r->effects << 8, r->cpu, r->clock, r->clock_at,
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
    o += 8 + len;
    if (row_keys.n) {
        seal_make(&row_keys, SEAL_ROW, r->owner.space, &(struct piece){start, o - start}, 1, (uint8_t *)o);
        return;
    }
    u sum = row_sum(start, o - start);
    memcpy(o, &sum, 8);
}
u row_image(const void *p, size_t size) {
    u format = size >= HEAD ? get(p) & ~(FRAME | EFFECTS) : 0;
    return format == FORMAT || format == SEALED ? get((const char *)p + 40) : 0;
}
int row_stays(const char *why) {
    return !strcmp(why, "format") || !strcmp(why, "no_seal") || !strncmp(why, "other_", 6);
}
// Whether a row that no key or seal here can judge was cut or made longer: its own fields say how long it is. Whose it
// is and its stage are only hints then, but a row that may be somebody else's, or of another form, is not judged. The
// sizes are compared with each other and not with what this build allows.
static int cut(const char *p, size_t size, const struct owner *mine, int frame, int counted) {
    u stage = counted ? get(p + 64) & 255 : get(p + 64), n = get(p + 96), one = frame ? 1 : CHANGE;
    if (memcmp(p + 8, mine, 32) || stage > 1 + (u)counted)
        return 0;
    size -= HEAD + 8; // the changes and the answer
    return n > size / one || get(p + HEAD + n * one) != size - n * one;
}
const char *row_read(const void *bytes, size_t size, u cpu_limit, struct row *r) {
    const char *p = bytes;
    if (size < 8)
        return "too_short";
    if ((uint32_t)get(p) != LETTERS)
        return "letters";
    u format = get(p);
    int frame = r->takes_frames && format & FRAME;
    if (frame)
        format &= ~FRAME;
    int counted = r->takes_effects && format & EFFECTS;
    if (counted)
        format &= ~EFFECTS;
    if (format != FORMAT && format != SEALED)
        return "format";
    size_t end = format == SEALED ? SEAL_BYTES : 8;
    if (size < HEAD + 8 + end)
        return "too_short";
    size -= end;
    if (format == SEALED) {
        if (memcmp(p + 8, r->owner.space, 16)) // before the seal: the key belongs to a namespace
            return "other_namespace";
        enum seal_verdict v =
            seal_check(&row_keys, SEAL_ROW, r->owner.space, &(struct piece){p, size}, 1, (const uint8_t *)p + size);
        if (v == SEAL_OTHER_KEY && cut(p, size, &r->owner, frame, counted))
            return "length";
        if (v != SEAL_GOOD)
            return v == SEAL_OTHER_KEY ? "other_key" : "seal";
    } else if (row_keys.n && !row_unsealed) // whoever can write to the database can write such a row
        return cut(p, size, &r->owner, frame, counted) ? "length" : "no_seal";
    else if (get(p + size) != row_sum(p, size))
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
    u effects = counted ? answered >> 8 : 0;
    if (counted)
        answered &= 255;
    if (answered > 1 + counted) // its sum or seal is right, so whoever wrote it knows more than this build
        return "other_stage";
    if (counted && !effects)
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
    if (answered == 2 && len >= 8 && get(p + at + 8) != BROADCAST && get(p + at + 8) != HTTP_REQ)
        return "other_request";
    // An answer starts with 0 or 1 and fits in the box. A call that waits for its time has none.
    if (answered == 2 ? len < 8 || len > WALL_BOX + SPARE
        : answered    ? len < 8 || len > WALL_BOX || get(p + at + 8) > 1
                      : len != 0)
        return "answer";
    *r = (struct row){r->owner,      r->id,  r->due,      cpu,        clock, clock_at,
                      (int)answered, change, (uint32_t)n, p + at + 8, len,   image};
    r->effects = effects;
    if (frame)
        r->frame = change, r->nframe = (uint32_t)n, r->change = 0, r->n = 0;
    return 0;
}
