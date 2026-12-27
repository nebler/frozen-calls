// Part of the stand-in for Rivet (tests/everypoint/rivet.c) in the demo's server. It sends one call for each point of a
// picture, the next when the last is answered, and writes down what the server answered, word for word.
//   POINTS=file  one byte for each point: the mistake its caller makes. SIDE=n: the picture has n times n points
//   TOLD=file    the answers, as the struct below; each server process adds its number: .0, .1 and so on
#include <fcntl.h>
#include <stdatomic.h>
#include <sys/file.h>
#include <sys/mman.h>
#include "watch.h"
struct image;
const uint64_t *wall_fresh(const struct image *, uint64_t *words); // runner/wall.h
struct seen_here seen_here;
enum { REASONS = 16 };
struct told_point {
    uint32_t n;
    uint8_t how; // 0: ok. Otherwise which of `why`, counted from 1
    uint8_t looked;
    uint16_t steps;
};
static struct board {
    _Atomic uint64_t done; // so many of `points` can be read
    uint64_t began, ended, calls, machines, processors, computers, looked, dirty, rows;
    char why[REASONS][120];
    struct told_point points[];
} *board;
static uint8_t *mistakes;
static long side, part = -1, parts, stride;
// The places are visited in steps of `stride`, so the picture appears everywhere at once. Each process has every n-th of them.
static uint32_t place_of(long i) {
    return (uint64_t)(i * parts + part) * stride % (side * side);
}
static void *mapped(const char *f, size_t n, int make) {
    int fd = open(f, make ? O_RDWR | O_CREAT | O_TRUNC : O_RDONLY, 0600);
    must(fd >= 0 && (!make || !ftruncate(fd, n)), "a file of the demo cannot be opened");
    void *p = mmap(0, n, make ? PROT_READ | PROT_WRITE : PROT_READ, MAP_SHARED, fd, 0);
    must(p != MAP_FAILED, "a file of the demo cannot be mapped");
    close(fd);
    return p;
}
static void feed_open(void) {
    char f[1000];
    side = atol(getenv("SIDE")), parts = atol(getenv("FROZEN_PROCESSES") ?: "1");
    for (stride = side * side * 0.6180339887; stride % 2 == 0 || stride % 3 == 0 || stride % 5 == 0; stride++) // side: only these factors
        ;
    mistakes = mapped(getenv("POINTS"), side * side, 0);
    // Which of the processes this is: the first number nobody has.
    for (part = 0; part < parts; part++) {
        snprintf(f, sizeof f, "%s.%ld.lock", getenv("TOLD"), part);
        int fd = open(f, O_RDWR | O_CREAT, 0600);
        if (!flock(fd, LOCK_EX | LOCK_NB))
            break; // held until the process ends
        close(fd);
    }
    must(part < parts, "too many processes");
    snprintf(f, sizeof f, "%s.%ld", getenv("TOLD"), part);
    loop = (side * side - part + parts - 1) / parts;
    board = mapped(f, sizeof *board + loop * sizeof *board->points, 1);
    board->calls = loop;
}
// Whether the computer's memory is exactly that of one that has just started: nothing of the last call is in it.
static void look(struct told_point *p) {
    uint64_t words;
    const uint64_t *fresh = wall_fresh(0, &words);
    p->looked = 1;
    board->looked++;
    board->dirty += !seen_here.memory || memcmp(seen_here.memory + 65536 / 8, fresh + 65536 / 8, words * 8 - 65536) != 0;
    for (int i = 0; i < 65536 / 8; i++) // where questions and answers cross
        if (seen_here.memory[i]) {
            board->dirty++;
            break;
        }
}
static size_t cbor_number(uint8_t *p, const char *name, uint32_t v) {
    size_t k = cbor_text(p, name);
    if (v < 24)
        p[k++] = v;
    else if (v < 256)
        p[k++] = 0x18, p[k++] = v;
    else
        p[k++] = 0x19, p[k++] = v >> 8, p[k++] = v;
    return k;
}
static void looked_after(long i) { // each point that failed, and every 64th
    struct told_point *p = board->points + i;
    if (p->how || i % 64 == 0)
        look(p);
    atomic_store_explicit(&board->done, i + 1, memory_order_release);
}
static size_t feed_call(long i, uint8_t *p) {
    if (!i) {
        const char *at = getenv("LOOP_AT");
        while (at && real_clock(CLOCK_REALTIME) / 1000000 < atol(at))
            usleep(1000);
        board->began = real_clock(CLOCK_MONOTONIC);
    } else
        looked_after(i - 1);
    seen_here.awaited = 1;
    uint32_t n = place_of(i);
    size_t k = 0;
    p[k++] = 0x81, p[k++] = 0xa4;
    k += cbor_number(p + k, "column", n % side);
    k += cbor_number(p + k, "row", n / side);
    k += cbor_number(p + k, "side", side);
    return k + cbor_number(p + k, "mistake", mistakes[n]);
}
static void feed_end(void) {
    board->ended = real_clock(CLOCK_MONOTONIC);
    looked_after(loop - 1);
    board->machines = seen_here.machines, board->processors = seen_here.processors;
    board->computers = seen_here.computers;
    // What the calls wrote into the actor's database.
    char f[1000];
    snprintf(f, sizeof f, "%s.%ld.rows", getenv("TOLD"), part);
    FILE *o = fopen(f, "wb");
    sqlite3_stmt *s;
    must(o && !sqlite3_prepare_v2(db, "SELECT n, steps FROM points", -1, &s, 0), "the demo's rows cannot be read");
    while (sqlite3_step(s) == SQLITE_ROW) {
        uint32_t row[2] = {sqlite3_column_int64(s, 0), sqlite3_column_int64(s, 1)};
        fwrite(row, sizeof row, 1, o), board->rows++;
    }
    sqlite3_finalize(s), fclose(o);
    snprintf(f, sizeof f, "%s.%ld.end", getenv("TOLD"), part);
    fclose(fopen(f, "wb"));
}
static void feed_told(uint64_t i, const uint8_t *answer, size_t n, const char *why) {
    struct told_point *p = board->points + i;
    p->n = place_of(i);
    if (answer) { // {"steps": a number}
        must(n > 7 && !memcmp(answer, "\xa1\x65steps", 7), "an answer that is none");
        const uint8_t *a = answer + 7;
        p->steps = *a < 24 ? *a : *a == 0x18 ? a[1] : *a == 0x19 ? a[1] << 8 | a[2] : 65535;
    } else {
        int j = 0;
        while (j < REASONS - 1 && *board->why[j] && strcmp(board->why[j], why))
            j++;
        if (!*board->why[j])
            snprintf(board->why[j], sizeof board->why[j], "%s", why);
        p->how = j + 1;
    }
}
