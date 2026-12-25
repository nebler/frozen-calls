// A place as the changed memory of a call's computer, or as the frame that its program offered (docs/frames.md): runner/row.c
// writes and checks the bytes, runner/wall.c runs them.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "images.h"
#include "place.h"
#include "row.h"
#include "settings.h"
static void *copy(const void *p, size_t n) {
    void *to = malloc(n + 1);
    if (n) memcpy(to, p, n);
    return to;
}
const char *place_build(void) {
    static char b[20];
    if (!*b) snprintf(b, sizeof b, "%016llx", (unsigned long long)wall_image);
    return b;
}
// The program with this name: this server's own, one of another build that is loaded or in the store, or 0.
static struct image *program(const struct buf *build) {
    char b[17] = {0}, again[20];
    if (build->n != 16) return 0;
    memcpy(b, build->p, 16);
    u id = strtoull(b, 0, 16);
    snprintf(again, sizeof again, "%016llx", (unsigned long long)id);
    return strcmp(b, again) ? 0 : images_get(id);
}
bool place_runs(const struct buf *build) { return program(build) != 0; }
void place_program(struct call *k, const struct buf *build) { k->c.image = program(build); }
bool place_start(struct actor *a, rk_str action, rk_str args, int scheduled, struct buf *out) {
    out->n = 0, num(out, 4), txt(out, a->t->name.ptr, a->t->name.len), txt(out, action.ptr, action.len), txt(out, args.ptr, args.len), num(out, scheduled);
    return out->n <= WALL_BOX;
}
// The number in a row is the step.
static const char *look(struct actor *a, const struct buf *place, int64_t step, int64_t due, struct row *r) {
    *r = (struct row){a->owner, step, due, .takes_frames = 1};
    return row_read(place->p, place->n, MOST_CPU_NS, r);
}
const char *place_check(struct actor *a, const struct buf *build, const struct buf *place, int64_t step, int64_t due, int *stays) {
    struct row r;
    const char *why = look(a, place, step, due, &r);
    if ((!why || !strcmp(why, "other_build")) && row_image(place->p, place->n) != wall_image_id(program(build))) why = "build"; // row and place name different programs, loaded or not
    *stays = why && row_stays(why);
    return why;
}
int place_unknown(const struct buf *place) {
    return place->n >= 48 && !memcmp(place->p, "FRZN", 4) && !row_image(place->p, place->n);
}
void place_save(struct call *k, int64_t step, int64_t due, int answered, struct buf *out) {
    struct row r = {k->a->owner, step, due, k->c.cpu, k->clock, k->clock_at, answered, (char *)k->c.c, k->c.n, k->pend.p, answered ? k->pend.n : 0, k->c.image, k->c.frame, k->c.nframe};
    out->n = 0, room(out, row_size(&r)), row_write(&r, out->p), out->n = row_size(&r);
}
void place_resume(struct call *k, const struct buf *place, int64_t step, int64_t due, struct buf *in) {
    struct row r;
    if (look(k->a, place, step, due, &r)) return; // does not happen: it was checked when the table was read
    k->c.cpu = r.cpu, k->clock = r.clock, k->clock_at = r.clock_at;
    if (r.frame) k->c.nframe = r.nframe, k->c.frame = copy(r.frame, r.nframe);
    else k->c.n = k->c.cap = r.n, k->c.c = copy(r.change, r.n * sizeof(struct chg));
    k->c.state = W_DOOR, count.resumed++;
    if (r.answered) raw(in, r.answer, r.len);
    else num(in, 0);
}
int place_ahead(struct call *k, struct buf *out) {
    struct comp c = k->c;
    c.c = copy(k->c.c, c.n * sizeof(struct chg)), c.cap = c.n, c.box = c.late = 0, c.len = c.nlate = 0;
    if (c.frame) c.frame = copy(k->c.frame, c.nframe);
    wall_step(&c, k->pend.p, k->pend.n);
    int ends = 0;
    if (c.state == W_DONE && c.len >= 8 && c.cpu <= set.cpu_ns) {
        struct rd r = {c.box, 0, c.len};
        ends = rn(&r) ? 2 : 1;
        if (ends == 2) raw(out, c.box + 8, c.len - 8);
        else { rk_str s = rt_(&r); raw(out, s.ptr, s.len); }
    }
    wall_drop(&c);
    return ends;
}
