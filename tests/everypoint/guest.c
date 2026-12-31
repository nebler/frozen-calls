// A small actor in C for the inside of a computer, to test the runner with exact sizes and chosen mistakes.
// It speaks the same requests as packages/inside. Its actions take one number or word as raw text.
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
void *malloc(size_t);
size_t strlen(const char *);
int nanosleep(const void *, void *), clock_gettime(int, long *), sched_yield(void), *__errno_location(void);
u wall_door(const char *ask, size_t n);
void wall_take(char *out, size_t n);
// A thread's own words, as many bytes as Blood's runtime and library have there. The last one is the reason of a trap.
enum { WORDS = 4144 / 8 };
static _Thread_local volatile u threads[WORDS];
extern char __stack_low[];
int blood_cdylib_last_trap(void) {
    return threads[WORDS - 1];
}
static char said[2100]; // what Blood's runtime says of a trap, at most 1024 bytes of it
const char *blood_last_trap_msg(void) {
    return said;
}
static char *o; // where the next request or answer is written
static u at;
static void num(u v) {
    memcpy(o + at, &v, 8), at += 8;
}
static void txt(const char *p, u n) {
    num(n), memcpy(o + at, p, n), at += n;
}
static void str(const char *p) {
    txt(p, strlen(p));
}
static char *ask, *got;
static u door(void) { // sends what was written, returns the length of the answer
    u n = wall_door(ask, at);
    wall_take(got, n < 70000 ? n : 70000);
    return n;
}
static u gotnum(u i) {
    u v;
    memcpy(&v, got + 8 * i, 8);
    return v;
}
// Writes one line into the actor's table. Returns 0, or 1 when the actor is told that it failed.
static u note(const char *what, u pad) {
    o = ask, at = 0;
    num(26), str("INSERT INTO log (what) VALUES (?)"), num(1), num(3), num(strlen(what) + pad);
    memcpy(o + at, what, strlen(what)), at += strlen(what);
    memset(o + at, 'x', pad), at += pad;
    door();
    return gotnum(0);
}
static u sql(const char *q) {
    o = ask, at = 0;
    num(26), str(q), num(0);
    door();
    return gotnum(0);
}
// The error code of the last answer, as a line in the table.
// More than one commit can hold, where the stand-in allows 100 pages.
#define TOO_MUCH                                                                                                       \
    "INSERT INTO heap WITH RECURSIVE n (i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 300) "                 \
    "SELECT zeroblob(4000) FROM n"
static void note_error(void) {
    static char line[200];
    u g = gotnum(1), c;
    memcpy(&c, got + 16 + g, 8);
    if (g + c > 100)
        g = c = 0;
    memcpy(line, "told ", 5), memcpy(line + 5, got + 16, g), line[5 + g] = '.';
    memcpy(line + 6 + g, got + 24 + g, c), line[6 + g + c] = 0;
    note(line, 0);
}
// The same, and its text up to a point as a second line.
static void note_reason(void) {
    static char line[200];
    u g = gotnum(1), c, m;
    memcpy(&c, got + 16 + g, 8), memcpy(&m, got + 24 + g + c, 8);
    memcpy(line, got + 32 + g + c, m < 199 ? m : 199), line[m < 199 ? m : 199] = 0;
    note_error(), note(line, 0);
}
// What Context.info answers, as one line: id|name|datacenter|parts of the key|each of them.
static void note_info(void) {
    static char line[4000];
    o = ask, at = 0;
    num(16);
    door();
    if (gotnum(0)) {
        note_error();
        return;
    }
    u from = 8, to = 0, more = 3;
    for (int i = 0; more; i++) {
        u n;
        memcpy(&n, got + from, 8), from += 8;
        if (i)
            line[to++] = '|';
        if (i == 3) {
            line[to++] = '0' + n, more = n;
            continue;
        }
        memcpy(line + to, got + from, n), to += n, from += n;
        if (i != 2)
            more--;
    }
    line[to] = 0;
    note(line, 0);
}
// A number that the database knows: one row of one column.
static u count_(const char *q) {
    u v = -1ull;
    if (sql(q))
        note_error();
    else
        memcpy(&v, got + 41, 8);
    return v;
}
#define LINES "SELECT count(*) AS n FROM log"
// An event with one argument, and `pad` more bytes in a second one. What it says stands in the first.
static u tell(u what, u pad) {
    o = ask, at = 0;
    num(25), str("event"), num(pad ? 7 + pad : 2);
    o[at++] = pad ? 0x82 : 0x81, o[at++] = what;
    if (pad) {
        o[at++] = 0x7a;
        for (int i = 24; i >= 0; i -= 8)
            o[at++] = pad >> i;
        memset(o + at, 'x', pad), at += pad;
    }
    door();
    return gotnum(0);
}
static u wait_(u ns) {
    o = ask, at = 0;
    num(27), num(ns);
    door();
    return gotnum(0);
}
static u ask_clock(u which) {
    o = ask, at = 0;
    num(which);
    door();
    return gotnum(1);
}
static int is(const char *p, u n, const char *w) {
    if (n != strlen(w))
        return 0;
    while (n--)
        if (p[n] != w[n])
            return 0;
    return 1;
}
// One action in three builds (A, B, C): other local variables in other places, other words, another reply. The numbers
// after the waits come only from local variables, so a call that goes on in the wrong build cannot get them right.
#ifndef BUILD
#define BUILD 1
#endif
#ifndef TURNS
#define TURNS 0 // 1: its actions take turns (one_at_a_time)
#endif
#ifndef ACTION_MS
#define ACTION_MS 300000 // so long may an action take, for its caller
#endif
static void note_number(const char *what, u v) {
    static char line[60];
    u n = strlen(what), k = 20;
    memcpy(line, what, n);
    do
        line[n + --k] = '0' + v % 10;
    while (v /= 10);
    memcpy(line + n, line + n + k, 20 - k), line[n + 20 - k] = 0;
    note(line, 0);
}
// Data that every build starts with, and that differs in each. A call checks it after every wait.
#define ROW8 BUILD, BUILD * 3, BUILD * 5, BUILD * 7, BUILD * 9, BUILD * 11, BUILD * 13, BUILD * 15
static volatile u own[64] = {ROW8, ROW8, ROW8, ROW8, ROW8, ROW8, ROW8, ROW8};
static void pause_(u ns) {
    wait_(ns);
    for (int i = 0; i < 64; i++)
        if (own[i] != BUILD * (2 * (i % 8) + 1))
            note("the data of another build", 0), __builtin_trap();
}
static u tale(u v) {
#if BUILD == 1
    volatile u first = v, sum = 1;
    note_number("A0 ", first);
    for (volatile u i = 1; i < 3; i++) {
        pause_(first * 1000000);
        sum = sum * 10 + first % 7 + i;
        note_number(i == 1 ? "A1 " : "A2 ", sum);
    }
    return sum;
#elif BUILD == 2
    volatile u many[300];
    for (int i = 0; i < 300; i++)
        many[i] = v + i;
    note_number("B0 ", many[0]);
    pause_(many[0] * 1000000);
    volatile u all = 0;
    for (int i = 0; i < 300; i++)
        all += many[i];
    note_number("B1 ", all);
    pause_(many[0] * 1000000);
    note_number("B2 ", all + many[299]);
    return all;
#else
    volatile char word[24] = "xyz";
    volatile double half = v / 2.0;
    volatile u *far = (u *)malloc(300000) + 37000; // beyond the memory that the other builds have
    *far = 1;
    note_number("C0 ", v);
    for (volatile int left = 2; left; left--) {
        pause_((u)(half * 2) * 1000000);
        half += *far * word[left], word[left]++;
        note_number(left == 2 ? "C1 " : "C2 ", (u)(half * 4));
    }
    return (u)(half * 4) + word[1];
#endif
}
void wall_frame(const void *record, size_t n);
extern volatile struct {
    u len, more[7];
    char box[65472];
} mail;
static void offer_now(void) { // past the kernel, which sends a frame only together with a request
    mail.len = 1;
    __asm__ volatile("hvc #4" ::: "memory");
}
void wall_frame_for(u op, const void *record, size_t n);
void wall_again(void);
void wall_refuse(void);
// The answer to a frame's request, asked for as programs did before a frame was bound to its request: nothing is named.
static u old_way(void) {
    __asm__ volatile("hvc #5" ::: "memory");
    memcpy(got, (char *)mail.box, mail.len);
    return mail.len;
}
// A call that is split by hand, without any compiler: all it needs is in `h`. It writes, makes a wrong statement, waits
// and writes. Going on from a frame it makes the frame's request again and gets the saved answer.
//   hand     as it should be. It asks for the time between the offer and the request
//   astray   going on, it first makes another statement
//   oldway   going on, it fetches the answer without saying to which request
//   resends  going on, it forgets wall_again and sends its request once more
//   between  another request comes between the offer and its statement: too much has changed for the frame
#define HAND 0x444e4148
static struct hand {
    u what, stage, total, how;
} h;
static u hand(int resumed) {
    static struct hand record; // it has to stay as it is until the request is sent
    ask = malloc(70000), got = malloc(70000);
    for (; h.stage < 4; h.stage++, resumed = 0) {
        if (resumed && h.how == 3) {
            old_way();
            h.total = h.total * 10 + (gotnum(0) ? 7 : h.stage + 1);
            continue;
        }
        if (resumed) {
            if (h.how != 4)
                wall_again();
            if (h.how == 1)
                sql("INSERT INTO log (what) VALUES ('astray')");
        } else {
            record = h;
            wall_frame_for(h.stage == 2 ? 27 : 26, &record, sizeof record);
            if (h.how == 2) {
                o = ask, at = 0;
                num(25), str("event"), num(1), o[at++] = 0x80;
                door();
            }
            ask_clock(22);
        }
        if (h.stage == 1)
            sql("INSERT INTO nowhere VALUES (1)");
        else if (h.stage == 2)
            wait_(200000000);
        else
            note_number(h.stage ? "H3 " : "H0 ", h.total);
        h.total = h.total * 10 + (gotnum(0) ? 7 : h.stage + 1);
    }
    return h.total;
}
// The same with a request to another actor in the middle: a write, `order` of the waiter w1, a write.
#define ASKS 0x534b5341
static u asks(int resumed) {
    static struct hand record;
    ask = malloc(70000), got = malloc(70000);
    for (; h.stage < 3; h.stage++, resumed = 0) {
        if (resumed)
            wall_again();
        else {
            record = h;
            wall_frame_for(h.stage == 1 ? 28 : 26, &record, sizeof record);
        }
        if (h.stage == 1) {
            static const char order[] = "\xa2\x64text\x61q\x67wait_ms\x18\x96"; // {text: "q", wait_ms: 150}
            o = ask, at = 0;
            num(28), str("waiter"), num(1), str("w1"), str(""), num(1), str("order"), txt(order, sizeof order - 1),
                num(0);
            door();
        } else
            note_number(h.stage ? "K2 " : "K0 ", h.total);
        h.total = h.total * 10 + (gotnum(0) ? 7 : h.stage == 1 && !gotnum(1) ? 8 : h.stage + 1);
    }
    return h.total;
}
#ifdef SPLIT
#include "split.c"
#else
static u split(u seed, const char *record, u size) {
    return 0;
}
#endif
u cell_call(const char *in, u n, char *out, u cap) {
    u kind, len;
    memcpy(&kind, in, 8);
    if (kind == 6) { // a fresh computer that has to go on from this frame
        u v;
        memcpy(&v, in + 8, 8);
        if (v == HAND || v == ASKS) {
            if (n != 8 + sizeof h)
                wall_refuse();
            memcpy(&h, in + 8, sizeof h);
            if (h.stage > 3)
                wall_refuse();
            v = v == ASKS ? asks(1) : hand(1);
        } else
            v = split(0, in + 8, n - 8);
        o = out, at = 0;
        num(0), num(9), out[at++] = 'S', num(v);
        return at;
    }
    if (kind == 5) // an answer of a length that cannot be
        return ((u *)in)[1];
    if (kind != 4) {
        o = out, at = 0;
        num(0), num(1), str("probe"), num(30000), num(ACTION_MS), num(TURNS), num(1);
        str("CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, what TEXT NOT NULL)"), num(0);
        return at;
    }
    ask = malloc(70000), got = malloc(70000);
    // kind, actor name, action name, argument, scheduled
    in += 8;
    memcpy(&len, in, 8), in += 8 + len;
    memcpy(&len, in, 8);
    const char *act = in + 8;
    u alen = len, v = 0;
    in += 8 + len;
    memcpy(&len, in, 8), in += 8;
    u skip = 0; // over the real Rivet the text comes as CBOR: up to three bytes before it
    while (skip < len && skip < 3 && (in[skip] < '0' || in[skip] > '9'))
        skip++;
    for (u i = skip; i < len && in[i] >= '0' && in[i] <= '9'; i++)
        v = v * 10 + in[i] - '0';
    if (is(act, alen, "input")) { // its input came through whole: the answer says how long it was
        v = 8;
    } else if (is(act, alen, "ask")) { // a request of exactly v bytes
        if (note("n", v - 74))
            note_error();
        v = 8;
    } else if (is(act, alen, "read")) { // an answer from the database, as long as the stand-in makes it
        note("before", 0);
        if (sql("INSERT INTO log (what) VALUES ('read') RETURNING id"))
            note_error();
        v = 8;
    } else if (is(act, alen, "trap")) {
        note("before", 0);
        __builtin_trap();
    } else if (is(act, alen, "claim")) { // ends with a trap of its own choice: one of the wall's numbers, which are negative
        note("before", 0);
        threads[WORDS - 1] = -v;
        v = 8;
    } else if (is(act, alen, "says")) { // ends with a trap and this text. It waits before that if v > 9
        static const char *const texts[] = {"", "trap: assertion_failed in probe.says at probe.c:1: secret-of-the-program",
                                            "trap: a\x1b[2Jb\n\x7f\xc3\xa4\xff", "secret without the first word", "trap: "};
        note("before", 0);
        if (v > 9)
            wait_(150000000), v -= 10;
        memset(said, 'x', v == 5 ? 1024 : v == 6 ? 1025 : 0);
        if (v < 5)
            memcpy(said, texts[v], strlen(texts[v]));
        else
            memcpy(said, "trap: ", 6);
        threads[WORDS - 1] = 7;
        v = 8;
    } else if (is(act, alen,
                  "thread")) { // keeps the thread's own words over a write and a wait, and traps if v is not 0
        for (u i = 0; i < WORDS - 1; i++)
            threads[i] = ~i;
        threads[WORDS - 1] = v;
        note("before", 0), wait_(150000000);
        for (u i = 0; i < WORDS - 1; i++)
            if (threads[i] != ~i) {
                note("lost", 0);
                break;
            }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "litter")) { // leaves one word in each 128 bytes of the unused stack, always the v-th
        if (v <= 16)
            for (u *p = (u *)__stack_low + v - 1, *end = (u *)__builtin_frame_address(0) - 1000; p < end; p += 16)
                *(volatile u *)p = ~0ul;
        note("before", 0), wait_(150000000);
        v = 8;
    } else if (is(act, alen, "chats")) {
        // 200 requests that are answered at once, or 3000 from 100 on, and its own mark in its memory between them.
        // Then 4n ends, 4n+1 traps, 4n+2 never ends, and 4n+3 says too much
        static u mine[1024];
        for (u i = 0; i < 1024; i++)
            mine[i] = v << 32 | i;
        note("before", 0);
        for (u i = 0, n = v < 100 ? 200 : 3000; i < n; i++) {
            if (i % 2)
                ask_clock(i % 4 == 1 ? 22 : 23);
            else
                tell(v % 20, 0);
            for (u j = 0; i % 10 == 0 && j < 20000; j++)
                __asm__ volatile("");
            for (u j = 0; j < 1024; j++)
                if (mine[j] != (v << 32 | j) + (i + 1023 - j) / 1024) {
                    note("mixed", 0);
                    break;
                }
            mine[i % 1024]++;
            if (i == 150)
                wait_(1000000);
        }
        if (v % 4 == 1)
            __builtin_trap();
        while (v % 4 == 2)
            __asm__ volatile("");
        note("after", 0);
        v = v % 4 == 3 ? 99999 : 8;
    } else if (is(act, alen, "early")) {
        __builtin_trap();
    } else if (is(act, alen, "loop")) {
        note("before", 0);
        for (;;)
            __asm__ volatile("");
    } else if (is(act, alen, "offers")) { // offers a frame again and again, and never asks for anything
        note("before", 0);
        for (;;)
            offer_now();
    } else if (is(act, alen, "toolarge")) { // the request never leaves the computer, so its frame may not either
        note("before", 0);
        wall_frame("x", 1);
        o = ask, at = 0;
        num(26), txt(got, 65473);
        door();
        note_error();
        wait_(200000000);
        wall_frame("y", 1);
        wall_frame("", 0);
        note("end", 0);
        v = 8;
    } else if (is(act, alen, "late")) { // wants the answer to a request that it never made
        note("before", 0);
        for (;;)
            old_way();
    } else if (is(act, alen, "fail")) {
        note("before", 0);
        o = out, at = 0;
        num(1), str("shop"), str("sold_out"), str("nothing left");
        return at;
    } else if (is(act, alen, "cut") || is(act, alen, "cut0")) { // fails with a text whose last letter is cut in two
        if (!is(act, alen, "cut0"))
            note("before", 0);
        o = out, at = 0;
        num(1), str("shop"), str("sold_out"), str("no more caf\xc3");
        return at;
    } else if (is(act, alen, "bytes")) { // fails with a text of the bytes of v, whatever they are, between two letters
        note("before", 0);
        o = out, at = 0;
        num(1), str("shop"), str("sold_out"), num(8), o[at++] = '<', memcpy(o + at, &v, 6), at += 6, o[at++] = '>';
        return at;
    } else if (is(act, alen, "longcode")) { // a code of v small letters and 80 of three bytes each
        note("before", 0);
        o = out, at = 0;
        num(1), str("shop"), num(v + 240), memset(o + at, 'x', v), at += v;
        for (int i = 0; i < 80; i++)
            memcpy(o + at, "\xe2\x82\xac", 3), at += 3;
        str("nothing left");
        return at;
    } else if (is(act, alen, "cutcode")) { // a code that ends inside a letter; the length behind it, 150, would fit
        note("before", 0);
        o = out, at = 0;
        num(1), str("shop"), str("sold\xc3"), num(150), memset(o + at, 'm', 150), at += 150;
        return at;
    } else if (is(act, alen, "hold")) { // a transaction by hand, taken back after v ms
        sql("BEGIN");
        note("held", 0);
        wait_(v * 1000000);
        sql("ROLLBACK");
        v = 8;
    } else if (is(act, alen, "badsql")) {
        note("before", 0);
        if (sql("INSERT INTO nowhere VALUES (1)"))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "burn")) { // three times v million rounds of computing, with a write after each
        for (int i = 0; i < 3; i++) {
            for (volatile u x = 0; x < v * 1000000; x++)
                ;
            note("burnt", 0);
        }
        v = 8;
    } else if (is(act, alen, "flood")) { // the same impossible statement, v times
        for (u i = 0; i < v; i++) {
            o = ask, at = 0;
            num(26), str("SELECT 1"), num(1000);
            door();
        }
        v = 8;
    } else if (is(act, alen, "wait")) { // v is in milliseconds
        note("before", 0);
        if (wait_(v * 1000000))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "waits")) { // waits without a write before
        if (wait_(v * 1000000))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "tale")) {
        v = tale(v);
        o = out, at = 0;
        num(0), num(9), out[at++] = '@' + BUILD, num(v);
        return at;
    } else if (is(act, alen, "asks")) {
        h = (struct hand){ASKS};
        v = asks(0);
        o = out, at = 0;
        num(0), num(9), out[at++] = 'S', num(v);
        return at;
    } else if (is(act, alen, "hand") || is(act, alen, "astray") || is(act, alen, "between") ||
               is(act, alen, "oldway") || is(act, alen, "resends")) {
        h = (struct hand){HAND, 0, v, *act == 'a' ? 1 : *act == 'b' ? 2 : *act == 'o' ? 3 : *act == 'r' ? 4 : 0};
        v = hand(0);
        o = out, at = 0;
        num(0), num(9), out[at++] = 'H', num(v);
        return at;
    } else if (is(act, alen, "split")) {
        v = split(v, 0, 0);
        o = out, at = 0;
        num(0), num(9), out[at++] = 'S', num(v);
        return at;
    } else if (is(act, alen, "told") || is(act, alen, "kinds")) { // as one CBOR text: all lines of the table, or
        sql(*act == 't'                                           // format and size of each saved call
                ? "SELECT coalesce(group_concat(what), '') AS w FROM (SELECT what FROM log ORDER BY id)"
                : "SELECT coalesce(group_concat(hex(substr(computer, 5, 4)) || ' ' || length(computer)), '') AS w FROM "
                  "_frozen");
        memcpy(&v, got + 41, 8);
        o = out, at = 0;
        num(0), num(v + 3), out[at++] = 0x79, out[at++] = v >> 8, out[at++] = v;
        memcpy(o + at, got + 49, v), at += v;
        return at;
    } else if (is(act, alen, "tells")) { // three events, with a write and a wait around them, and then the largest one
        note("T0", 0);
        tell(1, 0);
        wait_(200000000);
        tell(2, 0), tell(3, 0);
        note("T1", 0);
        if (tell(4, 65472 - 8 - 13 - 8 - 7) || tell(5, 0))
            note_error();
        v = 8;
    } else if (is(act, alen, "plan") || is(act, alen, "badplan") || is(act, alen, "soon") ||
               is(act, alen, "second")) { // plans two calls, one v ms from now and one at a
        // time of day. The numbers it is given go into the table. badplan: four requests that cannot be.
        // soon: only the first. second: the same, one step later
        static char line[80] = "P1 ";
        int bad = *act == 'b';
        note("P0", 0);
        if (is(act, alen, "second"))
            note("P0", 0);
        for (int i = 0; i < (bad ? 4 : *act == 's' ? 1 : 2); i++) {
            o = ask, at = 0;
            num(10), str("later"), num(2), o[at++] = bad && !i ? 0x21 : 0x81, o[at++] = i;
            if (bad)
                num(i == 1 ? 3 : i == 2 ? 1 : i ? 2 : 0), num(-1ull);
            else
                num(i ? 2 : 1), num(i ? 1900000000000 : v);
            door();
            if (gotnum(0))
                note_error();
            else
                line[1] = '1' + i, memcpy(line + 3, got + 16, 68), note(line, 0);
        }
        v = 8;
    } else if (is(act, alen, "tales")) { // plans tale:8 for v ms from now and tale:9 for 1 ms later
        for (int i = 0; i < 2; i++) {
            o = ask, at = 0;
            num(10), str("tale"), num(3), o[at++] = 0x81, o[at++] = 0x61, o[at++] = '8' + i, num(1), num(v + i);
            door();
            if (gotnum(0))
                note_error();
        }
        note("planned", 0);
        v = 8;
    } else if (is(act, alen, "lastplan") || is(act, alen, "planwait")) {
        // the last thing it writes is a call planned for v ms from now. planwait: then it waits, and writes once more
        note("P0", 0);
        o = ask, at = 0;
        num(10), str("later"), num(2), o[at++] = 0x81, o[at++] = 0, num(1), num(v);
        door();
        if (gotnum(0))
            note_error();
        if (*act == 'p')
            wait_(200000000), note("P1", 0);
        v = 8;
    } else if (is(act, alen, "badtell")) { // these arguments are no array
        note("before", 0);
        o = ask, at = 0;
        num(25), str("event"), num(1), o[at++] = 1;
        door();
        if (gotnum(0))
            note_error();
        v = 8;
    } else if (is(act, alen, "rounds")) { // three times a write and a wait of v ms
        for (int i = 0; i < 3; i++)
            note(i == 0 ? "round 1" : i == 1 ? "round 2" : "round 3", 0), wait_(v * 1000000);
        v = 8;
    } else if (is(act, alen, "grows") || is(act, alen, "swells")) {
        // Four times a write and a wait of 400 ms, with 1, 2, 3 and 4 times v KB of memory in use; swells: 3, 3, 1 and 3
        // times. A saved call takes 12 bytes for 8 of them
        char *mine = malloc(4 * v * 1024);
        for (int i = 0; i < 4; i++) {
            u full = (*act == 'g' ? i + 1 : i == 2 ? 1 : 3) * v * 1024;
            memset(mine, 'm', full), memset(mine + full, 0, 4 * v * 1024 - full);
            note(i == 0 ? "round 1" : i == 1 ? "round 2" : i == 2 ? "round 3" : "round 4", 0), wait_(400000000);
        }
        v = 8;
    } else if (is(act, alen, "fattens")) { // v KB of memory come into use between a write and the wait after it
        char *mine = malloc(v * 1024);
        note("round 1", 0);
        memset(mine, 'm', v * 1024);
        wait_(400000000);
        note("round 2", 0);
        v = 8;
    } else if (is(act, alen, "naps")) { // three times a write, a wait of 40 ms and one of v ms
        for (int i = 0; i < 3; i++)
            note(i == 0 ? "round 1" : i == 1 ? "round 2" : "round 3", 0), wait_(40000000), wait_(v * 1000000);
        v = 8;
    } else if (is(act, alen, "learns")) { // three times a write, a wait of v ms, and then what that write had said
        for (int i = 0; i < 3; i++) {
            u bad = sql("INSERT INTO log (what) VALUES ('w') RETURNING id"), id = 0;
            if (!bad)
                memcpy(&id, got + 34 + 16 - 8, 8); // one row of one column with a name of two letters
            wait_(v * 1000000);
            note_number(bad ? "refused " : "got ", id);
        }
        v = 8;
    } else if (is(act, alen, "timed")) { // the same, and the length of its answer says whether v ms went by at the end
        note("round 1", 0), note("round 2", 0);
        u t = ask_clock(23);
        note("round 3", 0), wait_(v * 1000000);
        v = ask_clock(23) - t >= v * 1000000 ? 16 : 24;
    } else if (is(act, alen, "clocked")) { // it asks for the time between each write and the wait after it
        for (int i = 0; i < 3; i++)
            note(i == 0 ? "round 1" : i == 1 ? "round 2" : "round 3", 0), ask_clock(23), wait_(v * 1000000);
        v = 8;
    } else if (is(act, alen, "event")) { // the last thing it does is an event
        note("round 1", 0), note("round 2", 0), note("round 3", 0), tell(1, 0);
        v = 8;
    } else if (is(act, alen, "refuses")) { // it ends with an error after its last write
        note("round 1", 0), note("round 2", 0), note("round 3", 0);
        o = out, at = 0;
        num(1), str("shop"), str("sold_out"), str("nothing left");
        return at;
    } else if (is(act, alen, "back") || is(act, alen, "backwards")) {
        // three rows, and then what SQLite says about that statement: v chooses the function. backwards: a write before
        static const char *const ask_back[] = {"INSERT INTO log (what) SELECT 'n ' || last_insert_rowid()",
                                               "INSERT INTO log (what) SELECT 'n ' || changes()",
                                               "INSERT INTO log (what) SELECT 'n ' || Total_Changes ( )"};
        if (alen > 4)
            note("before", 0);
        sql("INSERT INTO log (what) VALUES ('x'), ('y'), ('z')");
        if (sql(ask_back[v % 3])) { // the text of the error, up to the name of the function
            static char line[60];
            u g = gotnum(1), c;
            memcpy(&c, got + 16 + g, 8);
            memcpy(line, got + 32 + g + c, 24), line[24] = 0;
            note_error(), note(line, 0);
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "returns")) { // how many rows each of these gives back, and the last number in them
        static const char *const texts[] = {
            "INSERT INTO log (what) VALUES ('x'), ('y'), ('z') RETURNING id",
            "UPDATE log SET what = what || '!' WHERE what IN ('x', 'y') RETURNING id",
            "UPDATE log SET what = 'never' WHERE what = 'nobody' RETURNING id",
            "DELETE FROM log WHERE what = 'x!' RETURNING id",
            "INSERT INTO log (id, what) VALUES (2, 'n') ON CONFLICT (id) DO UPDATE SET what = "
            "excluded.what RETURNING id"};
        for (int i = 0; i < 5; i++) {
            u bad = sql(texts[i]), rows, last = 0;
            memcpy(&rows, got + 26, 8); // after one column with a name of two letters
            if (rows)
                memcpy(&last, got + 34 + rows * 16 - 8, 8);
            note_number("rows ", bad ? 99 : rows * 10 + last);
        }
        v = 8;
    } else if (is(act, alen, "connection")) { // what else belongs to a connection, each with a write of ours in between
        static const char *const texts[] = {
            "CREATE TABLE IF NOT EXISTS auto (id INTEGER PRIMARY KEY AUTOINCREMENT, a)",
            "INSERT INTO auto (a) VALUES (1), (2), (3)",
            "DELETE FROM auto",
            "INSERT INTO auto (a) VALUES (4)",
            "INSERT INTO log (what) SELECT 'auto ' || id || ' ' || (SELECT group_concat(name || seq) FROM "
            "sqlite_sequence) "
            "FROM auto",
            "CREATE TEMP TABLE mine (a)",
            "INSERT INTO mine VALUES (5)",
            "INSERT INTO log (what) SELECT 'temp ' || a FROM mine",
            "PRAGMA cache_size = 77",
            "PRAGMA user_version = 78",
            "INSERT INTO log (what) SELECT 'pragma ' || cache_size || ' ' || user_version FROM pragma_cache_size, "
            "pragma_user_version",
            "CREATE TABLE IF NOT EXISTS child (a REFERENCES log (id))",
            "INSERT INTO log (what) SELECT 'keys ' || foreign_keys FROM pragma_foreign_keys",
            "INSERT INTO child VALUES (1000)",
            "INSERT INTO child VALUES (1)"};
        for (int i = 0; i < 15; i++)
            if (sql(texts[i]))
                note_error();
        v = 8;
    } else if (is(act, alen,
                  "settings")) { // v chooses one that a saved call may not have. Then its reason, up to a point
        static const char *const texts[] = {"PRAGMA foreign_keys = OFF", "PRAGMA main.defer_foreign_keys(1)",
                                            "PRAGMA query_only = ON", "PRAGMA recursive_triggers = ON"};
        note("before", 0);
        if (sql(texts[v % 4])) {
            note_reason();
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "ends")) { // it ends or undoes the server's transaction, or opens one
        static const char *const texts[] = {"COMMIT", "ROLLBACK", "BEGIN", "SAVEPOINT a", "RELEASE a"};
        for (int i = 0; i < 5; i++) {
            note_number("W", i);
            if (sql(texts[i]))
                note_error();
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen,
                  "transacts")) { // the doors behind the kit's own rivet.transaction: begin, commit, rollback
        for (int i = 2; i < 5; i++) {
            note_number("W", i);
            o = ask, at = 0;
            num(i);
            door();
            if (gotnum(0))
                note_reason();
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "doors")) { // every door of the kit that is refused, and one that nobody has
        static const int doors[] = {6, 7, 8, 9, 10, 11, 12, 13, 14, 17, 18, 19, 20, 99};
        for (int i = 0; i < 14; i++) {
            note_number("D", doors[i]);
            o = ask, at = 0;
            num(doors[i]);
            door();
            if (gotnum(0))
                note_reason();
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "adopt") || is(act, alen, "adopts") || is(act, alen, "heavy")) {
        // A child without its parent, which SQLite notices only at the commit. Then a wait of v ms, the parent, and the
        // child again. adopts: the child is the last thing it does, and the answer says whether it was refused
        note("before", 0);
        sql("CREATE TABLE IF NOT EXISTS child (a REFERENCES log (id) DEFERRABLE INITIALLY DEFERRED)");
        // heavy: instead of the child, more than one commit can hold
        u heavy = is(act, alen, "heavy");
        if (heavy)
            sql("CREATE TABLE IF NOT EXISTS heap (b)");
        u bad = sql(heavy ? TOO_MUCH : "INSERT INTO child VALUES (1000)");
        if (is(act, alen, "adopts")) {
            if (v)
                wait_(v * 1000000);
            o = out, at = 0;
            if (bad)
                num(1), str("shop"), str("no_parent"), str("the child was refused");
            else
                num(0), num(8), memset(o + at, 'y', 8), at += 8;
            return at;
        }
        if (bad)
            note_error();
        wait_(v * 1000000);
        if (!sql("INSERT INTO log (id, what) VALUES (1000, 'parent')") && sql("INSERT INTO child VALUES (1000)"))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "reasons")) { // what the program hears: 1 for the child, 2 for too much
        static char line[200];
        sql("CREATE TABLE IF NOT EXISTS child (a REFERENCES log (id) DEFERRABLE INITIALLY DEFERRED)");
        sql("CREATE TABLE IF NOT EXISTS heap (b)");
        if (sql(v == 2 ? TOO_MUCH : "INSERT INTO child VALUES (1000)")) {
            u g = gotnum(1), c, m;
            memcpy(&c, got + 16 + g, 8), memcpy(&m, got + 24 + g + c, 8);
            memcpy(line, got + 32 + g + c, m < 199 ? m : 199);
            note(line, 0);
        }
        v = 8;
    } else if (is(act, alen, "foundling")) { // the child is its first request, and with v = 0 its only one
        u bad = sql("INSERT INTO child VALUES (2000)");
        if (v)
            note_number("refused ", bad);
        v = 8;
    } else if (is(act, alen, "stubborn")) { // it does not listen, and sends the same v times
        note("before", 0);
        sql("CREATE TABLE IF NOT EXISTS child (a REFERENCES log (id) DEFERRABLE INITIALLY DEFERRED)");
        u bad = 0;
        for (u i = 0; i < v; i++)
            bad += sql("INSERT INTO child VALUES (3000)");
        note_number("refused ", bad);
        v = 8;
    } else if (is(act, alen,
                  "orphan")) { // the database refuses the commit: a child without its parent, looked at only then
        // v = 0: that is the first thing the call does, and the table is there
        if (v && (note("before", 0) ||
                  sql("CREATE TABLE IF NOT EXISTS orphan (a REFERENCES log (id) DEFERRABLE INITIALLY DEFERRED)")) ||
            sql("INSERT INTO orphan VALUES (1000)"))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "undoes")) { // a statement that fails and ends the server's transaction with it
        note("before", 0);
        if (sql("INSERT OR ROLLBACK INTO log (id, what) VALUES (1, 'taken')"))
            note_error();
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "whoami")) { // asks who it is, waits, and asks again
        note_info();
        wait_(v * 1000000);
        note_info();
        v = 8;
    } else if (is(act, alen, "looks")) { // three times: it reads how many lines there are, writes that, and waits v ms
        for (int i = 0; i < 3; i++)
            note_number("saw ", count_(LINES)), wait_(v * 1000000);
        v = 8;
    } else if (is(act, alen, "browses")) { // reads v times, and answers with that many bytes if all said the same
        u first = count_(LINES), same = 1;
        for (u i = 1; i < v; i++)
            same &= count_(LINES) == first;
        v = same ? v : 8;
    } else if (is(act, alen, "cries")) { // an event that says what was read
        note("before", 0);
        tell(count_(LINES), 0);
        wait_(200000000);
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "misreads")) { // reads what is not there, v times, and goes on
        note("before", 0);
        for (u i = 0; i < v; i++)
            if (!sql("SELECT a FROM nowhere"))
                note("read it", 0);
        note_error();
        v = 8;
    } else if (is(act, alen, "numbers")) { // the largest number that SQLite has, one that is too large, and a kind that nobody knows
        static const u kinds[][2] = {{1, ~0ull >> 1}, {5, 1ull << 63}, {5, ~0ull}, {9, 7}};
        for (int i = 0; i < 4; i++) {
            o = ask, at = 0;
            num(26), str("INSERT INTO log (what) VALUES (?)"), num(1), num(kinds[i][0]), num(kinds[i][1]);
            door();
            if (gotnum(0))
                note_reason();
        }
        note("after", 0);
        v = 8;
    } else if (is(act, alen, "nap")) { // only waits
        wait_(v * 1000000);
        v = 8;
    } else if (is(act, alen, "clock")) { // the time that passed must not run backwards, also after a restart
        for (int i = 0; i < 3; i++) {
            u t = ask_clock(23);
            wait_(v * 1000000);
            u d = ask_clock(23) - t;
            note(d >= v * 1000000 && d < (v + 5000) * 1000000 ? "clock ok" : "clock wrong", 0);
        }
        v = 8;
    } else if (is(act, alen,
                  "doze")) { // waits v ms as Blood's own library does where no system waits for it: by asking for
        note("before", 0);   // short sleeps until its clock says that the time is over (std/rt/futex.blood)
        long t[2], short_[2] = {0, 10000000};
        clock_gettime(1, t);
        long end = t[0] * 1000000000 + t[1] + v * 1000000, refused = 1;
        while (t[0] * 1000000000 + t[1] < end) {
            refused &= nanosleep(short_, 0) == -1 && *__errno_location() == 38;
            sched_yield(), clock_gettime(1, t);
        }
        note(refused ? "after" : "slept", 0);
        v = 8;
    } else if (is(act, alen, "swallow")) { // goes on whatever it is told
        for (int i = 0; i < 3; i++)
            if (note(i == 0 ? "one" : i == 1 ? "two" : "three", 0))
                note_error();
        v = 8;
    }
    // An answer of exactly v bytes in the box, or none when it does not fit, as packages/ does it.
    if (v < 16)
        v = 16 + 8;
    if (v > cap)
        return 0;
    o = out, at = 0;
    num(0), num(v - 16);
    memset(o + at, 'y', v - 16);
    if (v == 24)
        num(len);
    return v;
}
