// A hostile actor for the whole server: `talk:n` sends requests that are damaged in a way that n chooses, `trap:n` ends with a
// reason of its own, and `honest:n` works beside them. See server.py.
#include <stddef.h>
#include <stdint.h>
typedef uint64_t u;
void *malloc(size_t), *memcpy(void *, const void *, size_t);
size_t strlen(const char *);
u wall_door(const char *, size_t);
void wall_take(char *, size_t);
static int reason;
int blood_cdylib_last_trap(void) { return reason; }
static char *o, *ask, *got;
static u at, s;
static u rnd(void) { return s ^= s << 13, s ^= s >> 7, s ^= s << 17; }
static void num(u v) { memcpy(o + at, &v, 8), at += 8; }
static void txt(const char *p, u n) { num(n), memcpy(o + at, p, n), at += n; }
static void str(const char *p) { txt(p, strlen(p)); }
static u door(void) {
    u n = wall_door(ask, at), v = 0;
    wall_take(got, n < 70000 ? n : 70000);
    if (n >= 8) memcpy(&v, got, 8);
    return v;
}
static u odd(void) { // a length or a kind as nobody honest sends it
    static const u v[] = {0, 1, 2, 3, 4, 5, 7, 8, 9, 23, 24, 999, 1000, 65471, 65472, 65473, 1ul << 31, 1ul << 32, 1ul << 61, 1ul << 63, -1ul, -2ul, -8ul, -9ul, -16ul};
    u k = rnd() % (sizeof v / 8 + 6);
    return k < sizeof v / 8 ? v[k] : k < sizeof v / 8 + 4 ? rnd() % 200 : rnd();
}
static void request(void) {
    static const char *const text[] = {"SELECT count(*) FROM log", "SELECT ?, ?", "/* ", "SELECT 'x", "", "PRAGMA foreign_keys", "SELECT last_insert_rowid(/**/)", "EXPLAIN SELECT 1", "\xef\xbb\xbf--", "SELECT \"\"\"", "BEGIN", "SELECT [a"};
    static const u ops[] = {26, 26, 26, 26, 25, 25, 25, 27, 28, 28, 22, 23, 21, 16, 2, 3, 4, 24, 29, 30, 0, 1, 5, 6, 63, 64};
    u op = rnd() % 16 ? ops[rnd() % (sizeof ops / 8)] : odd();
    o = ask, at = 0, num(op);
    if (op == 26) {
        str(text[rnd() % (sizeof text / 8)]);
        u n = rnd() % 4 ? rnd() % 3 : odd();
        num(n);
        for (u i = 0; i < n && i < 1100 && at < 60000; i++) {
            u kind = rnd() % 6;
            num(rnd() % 8 ? kind : odd());
            if (kind == 1 || kind == 2) num(rnd());
            if (kind == 3 || kind == 4) rnd() % 4 ? str("value") : num(odd());
        }
    } else if (op == 27) num(rnd() % 3000000);
    else if (op == 25 || op == 28) {
        static const char *const cbor[] = {"\x80", "\x81\x01", "\x82\x01\x02", "\x9a\xff\xff\xff\xff", "\x98", "\x9b\xff\xff\xff\xff\xff\xff\xff\xff\x01", "\x9f\x01\xff", "\xa1\x01\x02", "\x9c", "\x99\x01"};
        str("event"), str(cbor[rnd() % 10]);
        if (op == 28) str("x"), str(cbor[rnd() % 10]), num(odd());
    }
    for (u k = rnd() % 3; k--;) { // and some damage
        u p = rnd() % at & ~7ul, v = odd();
        if (p < 8 && op == 27) continue; // a long wait only makes the test long
        if (p + 8 > at || op == 27) continue;
        if (rnd() % 2 && p >= 8) memcpy(o + p, &v, 8);
        else if (p >= 8) o[p + rnd() % 8] ^= 1 << rnd() % 8;
    }
    if (rnd() % 6 == 0) at = rnd() % 3 ? rnd() % (at + 1) : rnd() % 65473;
    if (!at) at = 1;
    door();
}
static u line(u v) {
    o = ask, at = 0, num(26), str("INSERT INTO log (what) VALUES (?)"), num(1), num(1), num(v);
    return door();
}
static int is(const char *p, u n, const char *q) {
    if (n != strlen(q)) return 0;
    while (n--) if (p[n] != q[n]) return 0;
    return 1;
}
u cell_call(const char *in, u n, char *out, u cap) {
    u kind, len, v = 0;
    memcpy(&kind, in, 8);
    if (kind != 4) {
        o = out, at = 0;
        num(0), num(1), str("probe"), num(30000), num(300000), num(0), num(1);
        str("CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, what INTEGER NOT NULL)"), num(0);
        return at;
    }
    ask = malloc(70000), got = malloc(70000);
    in += 8, memcpy(&len, in, 8), in += 8 + len, memcpy(&len, in, 8);
    const char *act = in + 8;
    u alen = len;
    in += 8 + len, memcpy(&len, in, 8), in += 8;
    for (u i = 0; i < len; i++) if (in[i] >= '0' && in[i] <= '9') v = v * 10 + in[i] - '0';
    s = (v + 1) * 0x9e3779b97f4a7c15 | 1;
    if (is(act, alen, "talk")) {
        for (int i = 0; i < 40; i++) request();
        if (v % 3 == 0) { // an answer that is none
            o = out, at = 0;
            for (int i = 0; i < 6; i++) num(odd());
            return rnd() % 4 ? rnd() % 49 : odd();
        }
        if (v % 3 == 1) reason = odd();
    } else if (is(act, alen, "trap")) {
        line(0), reason = -(int)v;
        return 0;
    } else {
        static u mine[2000];
        u bad = 0;
        for (int k = 0; k < 6; k++) {
            for (u i = 0; i < 2000; i++) mine[i] = v * i + k;
            __asm__ volatile("" ::: "memory");
            bad += line(v * 10 + k) != 0;
            o = ask, at = 0, num(27), num(1000000), door();
            __asm__ volatile("" ::: "memory");
            for (u i = 0; i < 2000; i++) bad += mine[i] != v * i + k;
        }
        v = bad ? 666 : v;
    }
    o = out, at = 0, num(0), num(9), o[at++] = 'S', num(v);
    return at;
}
