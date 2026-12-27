// What hello.c and tests/computer/cost.c say to a computer in place of a server: calls for the actors of
// build/images/waiter.elf, and answers of a database that only counts (packages/inside, "raw").
#pragma once
#include "wall.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
static char say[1000];
static size_t said;
static void say_n(u v) {
    memcpy(say + said, &v, 8);
    said += 8;
}
static void say_t(const char *s, size_t n) {
    say_n(n);
    memcpy(say + said, s, n);
    said += n;
}
static void say_call(const char *actor, const char *action, const uint8_t *cbor, size_t n) {
    said = 0;
    say_n(4);
    say_t(actor, strlen(actor));
    say_t(action, strlen(action));
    say_t((const char *)cbor, n);
    say_n(0);
}
static void say_increment(int amount) { // by less than 24
    uint8_t a[] = "\x81\xa1\x66"
                  "amount\0";
    a[9] = amount;
    say_call("counter", "increment", a, 10);
}
static void say_order(const char *text) { // a write, a wait of 2 s, and a write
    uint8_t a[200] = "\x81\xa2\x64"
                     "text\x78";
    size_t n = 8, k = strlen(text);
    a[n++] = k;
    memcpy(a + n, text, k);
    n += k;
    memcpy(a + n,
           "\x67"
           "wait_ms\x19\x07\xd0",
           11);
    say_call("waiter", "order", a, n + 11);
}
static void say_split(int people) { // 10 / people
    uint8_t a[] = "\x81\xa2\x65"
                  "total\x0a\x66"
                  "people\0";
    a[16] = people;
    say_call("risky", "split", a, 17);
}
static u hear_n(const char **p, const char *end) {
    u v = 0;
    if (end - *p >= 8) {
        memcpy(&v, *p, 8);
        *p += 8;
    }
    return v;
}
static const char *hear_t(const char **p, const char *end, u *n) {
    *n = hear_n(p, end);
    if (*n > (u)(end - *p))
        *n = 0;
    *p += *n;
    return *p - *n;
}
enum { AN_EVENT = 25, A_STATEMENT = 26, A_WAIT = 27 };
// Prepares the answer to what `c` asks for. A statement gets one row with one number, `count`. Returns what it was, and
// the statement in `sql` if there is one.
static u say_answer(const struct comp *c, const char *column, u count, char *sql, size_t room) {
    const char *p = c->box, *end = p + c->len;
    u what = hear_n(&p, end), n;
    const char *s = what == A_STATEMENT ? hear_t(&p, end, &n) : 0;
    if (sql) {
        n = s ? n < room ? n : room - 1 : 0;
        memcpy(sql, s, n);
        sql[n] = 0;
    }
    said = 0;
    say_n(0);
    if (s) {
        say_n(1); // columns
        say_t(column, strlen(column));
        say_n(1); // rows
        say_n(1); // a whole number
        say_n(count);
    }
    return what;
}
// Until it asks for something or is over, however often others would have had their turn.
static void step(struct comp *c) {
    do
        wall_step(c, say, said);
    while (c->state == W_PREEMPTED);
}
// Whether its answer is {"count": want}.
static int counted(const struct comp *c, u want) {
    const uint8_t *s = (const uint8_t *)c->box + 16;
    if (c->state != W_DONE || c->len < 24 ||
        memcmp(s,
               "\xa1\x65"
               "count",
               7) ||
        *(u *)c->box)
        return 0;
    int more = s[7] < 24 ? 0 : 1 << (s[7] - 24);
    u v = more ? 0 : s[7];
    for (int i = 0; i < more && i < 8; i++)
        v = v << 8 | s[8 + i];
    return v == want && c->len == 24u + more;
}
