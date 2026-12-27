// Rivet's counter once more, in C: checks its input, one statement, one event, the answer. The same file is built for the
// computer behind the wall and for WebAssembly. It skips the general conversions that Blood's kit does for any actor, so it says
// what the two walls cost, and not what Blood costs.
typedef unsigned long long U;
typedef unsigned char B;
static void put(B *p, U x) { __builtin_memcpy(p, &x, 8); }
static U get(const B *p) { U x; __builtin_memcpy(&x, p, 8); return x; }
#ifdef __wasm__
__attribute__((import_module("env"), import_name("door"))) extern unsigned door(B *p, unsigned n);
#else
extern U wall_door(const char *, U);
extern void wall_take(char *, U);
static unsigned door(B *p, unsigned n) { U k = wall_door((char *)p, n); wall_take((char *)p, k); return k; }
#endif
unsigned run(B *p, unsigned n) { // the call lies at p, and so does each request, each answer and the result
    static const char sql[] = "INSERT INTO counter VALUES (1, ?)\nON CONFLICT (id) DO UPDATE SET value = value + ?\nRETURNING value AS count";
    enum { SQL = sizeof sql - 1 };
    if (n != 66 || get(p) != 4 || p[48] != 0x81 || p[57] >= 24) return 0;
    U amount = p[57];
    put(p, 26), put(p + 8, SQL), __builtin_memcpy(p + 16, sql, SQL);
    B *v = p + 16 + SQL;
    put(v, 2), put(v + 8, 1), put(v + 16, amount), put(v + 24, 1), put(v + 32, amount);
    if (door(p, 16 + SQL + 40) != 53 || get(p)) return 0;
    U count = get(p + 45);
    B b[16] = {0xa1, 0x65, 'c', 'o', 'u', 'n', 't'};
    unsigned more = count < 24 ? 0 : count < 256 ? 1 : count < 65536 ? 2 : 4;
    b[7] = !more ? count : more == 1 ? 24 : more == 2 ? 25 : 26;
    for (unsigned i = 0; i < more; i++) b[8 + i] = count >> (more - i - 1) * 8;
    put(p, 25), put(p + 8, 12), __builtin_memcpy(p + 16, "countChanged", 12), put(p + 28, 9 + more), p[36] = 0x81;
    __builtin_memcpy(p + 37, b, 16);
    if (door(p, 45 + more) != 8 || get(p)) return 0;
    put(p, 0), put(p + 8, 8 + more), __builtin_memcpy(p + 16, b, 16);
    return 24 + more;
}
#ifndef __wasm__
int blood_cdylib_last_trap(void) { return 0; }
U cell_call(const char *in, U n, char *out, U most) {
    B p[200];
    if (n != 66) return 0;
    __builtin_memcpy(p, in, 66);
    unsigned k = run(p, n);
    __builtin_memcpy(out, p, 32);
    return k;
}
#endif
