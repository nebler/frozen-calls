// Provider for paused Blood functions, payload kind 2. Built by frame.py; the payload and its checks are in FRAMES.md.
// Call number i runs the generated function with the seed 7 * i + 5. The answer to its request r is r + 1. What it must
// return, and how often it asks, comes from the same code when it runs without a pause. Call i is saved at one of its waits
// and pauses again at every wait after that. Without WALL a step runs in this process. With WALL, PROGRAM is a guest and
// every step runs in a fresh wall.
#include "frame-table.h"
#include <dirent.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
enum { MOST = 65536, HEAD = 36 };
static uint64_t get(const uint8_t *p, int n) {
    uint64_t v = 0;
    while (n--) v = v << 8 | p[n];
    return v;
}
static void put(uint8_t *p, uint64_t v, int n) {
    for (int i = 0; i < n; i++) p[i] = v >> 8 * i;
}

// One step. Returns the bytes of its output, or -1 when it trapped.
#ifdef WALL
#include "../../runner/walls/api.h"
static struct wall *wall;
static long step(const uint8_t *in, size_t n, uint8_t *out) {
    struct wall_call *c = 0;
    enum wall_result r = wall_run(wall, &c, in, n, 0);
    size_t k = 0;
    const void *t = r == WALL_DONE ? wall_text(c, &k) : 0;
    if (t) memcpy(out, t, k);
    wall_drop(&c);
    return t ? (long)k : -1;
}
#else
extern uint64_t cell_call(const char *, uint64_t, char *, uint64_t);
static long step(const uint8_t *in, size_t n, uint8_t *out) { return cell_call((const char *)in, n, (char *)out, MOST); }
#endif

// The checks of a payload before its frames are continued. For tests, MOVE_PLANTED_FAULT leaves out the one it names.
static const char *planted = "";
#define REFUSE(name, bad) if ((bad) && strcmp(planted, name)) return name
static const char *check(const uint8_t *p, size_t n) {
    if (n < HEAD) return "cut_short";
    REFUSE("request", get(p + 4, 4) != 8 || !get(p + 8, 8));
    REFUSE("function", get(p + 24, 8) != FRAME_ROOT);
    REFUSE("frame_length", get(p + 32, 4) != n - HEAD || n - HEAD > 4096);
    // From the outermost function to the one that waits: each position says which function comes next.
    uint64_t f = FRAME_ROOT, frames = 0;
    size_t at = HEAD;
    for (; f; frames++) {
        const struct place *s = 0;
        REFUSE("frame_length", n - at < 4);
        for (size_t i = 0; i < sizeof places / sizeof *places; i++)
            if (places[i].function == f && places[i].position == get(p + at, 2)) s = &places[i];
        REFUSE("position", !s);
        if (!s) return 0;
        size_t gap = get(p + at + 2, 2);
        REFUSE("padding", (n - at) % s->align || gap >= s->align); // the end is aligned, and no gap is larger than needed
        REFUSE("frame_length", n - at < s->bytes + gap);
        for (size_t i = 0; i < s->bytes + gap && at + i < n; i++) REFUSE("unused_bytes", (i >= s->bytes || !s->used[i]) && p[at + i]);
        at += s->bytes + gap, f = s->inner;
    }
    REFUSE("frame_length", at != n);
    REFUSE("frame_count", get(p, 4) != frames);
    return 0;
}

// The payload of a call that waits, from a step's output. 0 = it cannot be saved.
static size_t pack(const uint8_t *out, long n, uint64_t wait, uint8_t *p) {
    if (n < 28 || get(out, 8) != 1) return 0;
    memcpy(p, out + 16, 4), put(p + 4, 8, 4), put(p + 8, wait, 8), memcpy(p + 16, out + 8, 8);
    put(p + 24, FRAME_ROOT, 8), put(p + 32, n - 24, 4), memcpy(p + HEAD, out + 24, n - 24);
    return check(p, HEAD + n - 24) ? 0 : HEAD + n - 24;
}
static struct { uint64_t result, waits; } right; // of the call at hand
static int whole(uint64_t i) {
    uint8_t in[16], out[64 + 4096];
    put(in, 4, 8), put(in + 8, 7 * i + 5, 8);
    if (step(in, 16, out) != 24) return 0;
    right.result = get(out + 8, 8), right.waits = get(out + 16, 8);
    return right.waits > 0;
}
static long start(uint64_t i, uint8_t *out) {
    uint8_t in[16];
    put(in, 0, 8), put(in + 8, 7 * i + 5, 8);
    return step(in, 16, out);
}
static long go_on(const uint8_t *p, size_t n, uint8_t *out) { // the listener answers the request and the frame continues
    static uint8_t in[MOST];
    put(in, 1, 8), put(in + 8, get(p + 16, 8) + 1, 8), memcpy(in + 16, p + 16, 8), memcpy(in + 24, p + HEAD, n - HEAD);
    return step(in, 24 + n - HEAD, out);
}
static const char *finish(uint64_t i, uint8_t *p, size_t n) {
    static uint8_t out[MOST];
    if (!whole(i)) return "it does not run without a pause";
    for (uint64_t wait = get(p + 8, 8);; wait++) {
        long k = go_on(p, n, out);
        if (k < 0) return "it trapped";
        if (k == 24 && !get(out, 8)) return wait != right.waits ? "it ended after another number of requests" : get(out + 8, 8) == right.result ? 0 : "wrong result";
        if (!(n = pack(out, k, wait + 1, p))) return "it gave a frame that cannot be saved";
        if (get(p + 16, 8) != wait + 1) return "another request";
    }
}
int main(int argc, char **v) {
    static uint8_t p[MOST], out[MOST];
    char path[4096];
    if (argc < 3) return 2;
    if (getenv("MOVE_PLANTED_FAULT")) planted = getenv("MOVE_PLANTED_FAULT");
#ifdef WALL
    char err[256];
    if (!(wall = wall_open(v[2], (struct wall_limits){1000000000, 0}, err))) return fprintf(stderr, "%s\n", err), 2;
    struct wall_info in;
    wall_info(wall, &in);
    put(p, 3, 8);
    if (step(p, 8, out) != 128 || memcmp(out, FRAME_LAYOUT FRAME_CODE, 128)) return fprintf(stderr, "this guest holds other code\n"), 2;
#endif
    if (!strcmp(v[1], "info")) {
        printf("kind 2\npayload_format 1\nfamily arm64\nfeatures 1\nprogram %s\nstart %s\nmaker frame/%s\n", FRAME_LAYOUT, FRAME_CODE,
#ifdef WALL
               in.kind
#else
               "no wall"
#endif
        );
    } else if (!strcmp(v[1], "freeze") && argc == 6) {
        for (uint64_t i = strtoull(v[3], 0, 0), end = i + strtoull(v[4], 0, 0); i < end; i++) {
            size_t n = whole(i) ? pack(out, start(i, out), 1, p) : 0;
            for (uint64_t w = 2; n && w <= 1 + i % right.waits; w++) n = pack(out, go_on(p, n, out), w, p);
            snprintf(path, sizeof path, "%s/%" PRIu64, v[5], i);
            FILE *f = n ? fopen(path, "wb") : 0;
            if (!f || fwrite(p, n, 1, f) != 1 || fclose(f)) return printf("call %" PRIu64 " was not saved\n", i), 1;
        }
    } else if (!strcmp(v[1], "resume") && argc == 4) {
        DIR *d = opendir(v[3]);
        struct dirent *e;
        while (d && (e = readdir(d))) {
            if (e->d_name[0] == '.') continue;
            snprintf(path, sizeof path, "%s/%s", v[3], e->d_name);
            FILE *f = fopen(path, "rb");
            size_t n = f ? fread(p, 1, sizeof p, f) : 0;
            if (f) fclose(f);
            const char *no = n == sizeof p ? "frame_length" : check(p, n), *bad = no ? 0 : finish(strtoull(e->d_name, 0, 10), p, n);
            printf("%s %s %s\n", e->d_name, no ? "refused" : bad ? "wrong" : "ok", no ? no : bad ? bad : "");
            fflush(stdout); // what was reported stays reported if a later frame kills this process
        }
        if (!d) return 1;
#ifdef WALL
    } else if (!strcmp(v[1], "sizes") && argc == 3) { // the same function with the same seed at the same waits, saved in both ways
        if (!whole(0)) return 1;
        long k = start(0, out);
        size_t n = pack(out, k, 1, p);
        uint8_t in[16], *row;
        put(in, 2, 8), put(in + 8, 5, 8);
        struct wall_call *c = 0;
        enum wall_result r = wall_run(wall, &c, in, 16, 0);
        for (uint64_t w = 1; w <= right.waits; w++) {
            size_t rn, qn;
            if (r != WALL_ASKS || !n || get(wall_text(c, &qn), 8) != w || get(p + 16, 8) != w || wall_export(wall, c, 0, &row, &rn)) return 1;
            printf("wait %" PRIu64 ": frames %zu, their payload %zu, memory row %zu\n", w, n - HEAD, n, rn);
            free(row);
            uint8_t a[8];
            put(a, w + 1, 8);
            k = go_on(p, n, out), n = w < right.waits ? pack(out, k, w + 1, p) : 0;
            r = wall_run(wall, &c, a, 8, 0);
        }
        size_t qn;
        const uint8_t *t = r == WALL_DONE ? wall_text(c, &qn) : 0;
        if (!t || get(t + 8, 8) != right.result || k != 24 || get(out + 8, 8) != right.result) return 1;
        printf("both end with %" PRIu64 "\n", right.result);
#endif
    } else
        return 2;
#ifdef WALL
    wall_close(wall);
#endif
    return 0;
}
