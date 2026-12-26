// Every one-byte change and every shortened or lengthened form of a real saved call, read and then run.
// FROZEN_KEY: the key of a sealed row.
// usage: rowtest IMAGE ROW, or rowtest PROBE for the sizes at the wall alone   (built with the address checker, so any
// access outside a buffer ends the program)
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "row.h"
#define LIMIT 1000000000ull
static long tried, taken, wrong;
static u words;
static struct row mine; // whose row it is: what a server would expect
static void bad(const char *what, size_t at, int value) {
    if (++wrong < 9)
        printf("  %s (byte %zu, value %d)\n", what, at, value);
}
static size_t end = 8; // the sum, or the seal
static void put_right(char *p, size_t n) {
    if (row_keys.n) {
        seal_make(&row_keys, SEAL_ROW, mine.owner.space, &(struct piece){p, n - end}, 1, (uint8_t *)p + n - end);
        return;
    }
    u sum = row_sum(p, n - end);
    memcpy(p + n - end, &sum, 8);
}
// Judged without the reader's own code: a row that is taken may only name places inside the computer, in rising order.
// With the sum put right, as an actor could; and as it is, which must be refused unless nothing was changed.
static void judge(const char *p, size_t n, size_t at, int value, int step) {
    char *exact = malloc(n);
    memcpy(exact, p, n);
    struct row r = mine;
    tried++;
    if (value >= 0 && !row_read(exact, n, LIMIT, &r))
        bad("damage was not noticed", at, value);
    r = mine;
    if (n >= end)
        put_right(exact, n);
    if (!row_read(exact, n, LIMIT, &r)) {
        taken++;
        long last = -1;
        for (uint32_t i = 0; i < r.n; i++) {
            struct chg c;
            memcpy(&c, r.change + i * 12, 12);
            if (c.i <= last || c.i < 65536 / 8 || c.i >= words)
                bad("took a change outside the computer", at, value);
            last = c.i;
        }
        if (104 + (size_t)r.n * 12 + 8 + r.len + end != n || r.len > 65472 || r.cpu > LIMIT)
            bad("took a wrong length", at, value);
        if (step && !wrong) {
            struct comp c = {.state = W_DOOR, .n = r.n, .cap = r.n, .cpu = r.cpu, .c = malloc(r.n * 12 + 1)};
            memcpy(c.c, r.change, r.n * 12);
            u zero = 0;
            wall_step(&c, r.answered ? r.answer : (char *)&zero, r.answered ? r.len : 8);
            wall_drop(&c);
        }
    }
    free(exact);
}
// A row of another length than its own fields say is damaged, whatever keys this server has. Only a whole row under a
// key that is not here stays: that one another server can continue.
static void lengths(const char *row, size_t n) {
    struct seal_keys had = row_keys, other = {.n = 1};
    memset(&other.key[0], 0x5a, sizeof other.key[0]);
    const struct seal_keys *each[] = {&had, &other, &(struct seal_keys){0}};
    for (int i = 0; i < 3; i++)
        for (size_t k = 0; k <= n + 16; k++) {
            char *exact = malloc(k);
            memcpy(exact, row, k);
            struct row r = mine;
            row_keys = *each[i];
            const char *why = row_read(exact, k, LIMIT, &r);
            if (k == n ? i && (!why || !row_stays(why)) : !why || row_stays(why))
                bad(k == n ? "a whole row under another key does not stay" : "a row of another length stays", k, i);
            tried++;
            free(exact);
        }
    row_keys = had;
}
// A host that forgets to check the size loses that call, and nothing else. Nor does it get an answer that cannot be.
static void too_large(void) {
    static char big[WALL_BOX + 1];
    struct comp c = {0}, d = {0};
    wall_step(&c, big, sizeof big);
    if (c.state != W_TOO_LARGE)
        bad("too much input was not refused", 0, c.state);
    wall_drop(&c);
    u lengths[] = {0, WALL_BOX + 1, ~0ull};
    for (int i = 0; i < 3; i++) {
        u ask[2] = {5, lengths[i]};
        do
            wall_step(&c, (char *)ask, 16);
        while (c.state == W_PREEMPTED);
        if (c.state != W_TOO_LARGE || c.len)
            bad("an answer of an impossible length looks fine", lengths[i], c.state);
        wall_drop(&c);
    }
    u three = 3;
    do
        wall_step(&d, (char *)&three, 8);
    while (d.state == W_PREEMPTED);
    if (d.state != W_DONE)
        bad("the next call failed", 0, d.state);
    wall_drop(&d);
}
int main(int argc, char **argv) {
    wall_slice_ns = 1000000;
    wall_boot(argv[1]);
    if (argc == 2) {
        too_large();
        return wrong != 0;
    }
    words = wall_private_bytes() / 8;
    if (seal_read_keys(getenv("FROZEN_KEY"), &row_keys))
        return 2;
    if (row_keys.n)
        end = SEAL_BYTES;
    FILE *f = fopen(argv[2], "rb");
    static char row[200000];
    size_t n = fread(row, 1, sizeof row / 2, f);
    memcpy(&mine.owner, row + 8, 32), memcpy(&mine.id, row + 48, 8), memcpy(&mine.due, row + 56, 8);
    judge(row, n, 0, -1, 1);
    if (taken != 1)
        bad("the untouched row was refused", 0, -1);
    long before = taken;
    for (size_t k = 0; k < n; k++)
        judge(row, k, k, 0, 0);
    for (int k = 1; k <= 16; k++)
        judge(row, n + k, n + k, 0, 0);
    if (taken != before)
        bad("a row with another length was taken", 0, -1);
    if (row_keys.n)
        lengths(row, n);
    // Every value of every byte is read. One changed bit per byte is also run. With a seal only that bit: a seal takes
    // a hundred times as long as a sum, and what is checked behind it is the same.
    for (size_t at = 0; at < n - end; at++) {
        char was = row[at];
        for (int x = 1; x < 256; x++) {
            if (row_keys.n && x != 1 << at % 8)
                continue;
            row[at] = was ^ x;
            judge(row, n, at, x, x == 1 << at % 8);
        }
        row[at] = was;
    }
    // Every place there is, in a row with one change of value 0.
    char small[124 + SEAL_BYTES] = {0};
    u count = 1;
    memcpy(small, row, 64), memcpy(small + 96, &count, 8);
    for (uint32_t place = 0; place < words + 300; place++) {
        struct row r = mine;
        struct chg c = {place, 0, 0};
        memcpy(small + 104, &c, 12);
        put_right(small, 124 + end);
        int want = place >= 65536 / 8 && place < words; // memory after the box, and no register
        if (!row_read(small, 124 + end, LIMIT, &r) != want)
            bad("wrong about a place", place, want);
        tried++;
    }
    // The untouched row still does what it did: nothing was left behind.
    judge(row, n, 0, -1, 1);
    printf("%s: %zu bytes, %ld forms, %ld taken, %ld wrong\n", argv[2], n, tried, taken, wrong);
    return wrong != 0;
}
