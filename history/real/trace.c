// Records what a server does to its database, without changing the server: loaded with LD_PRELOAD between runner/server.c
// (built with the stand-in of tests/everypoint) and SQLite's library. One line of JSON for each statement that ran, each reply
// that was told, and the end of the process, in the order in which they happened. Each line is one write(), so a stopped
// server loses none.  TRACE=file
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
#define REAL(name) static __typeof__(name) *real; if (!real) real = (__typeof__(name) *)dlsym(RTLD_NEXT, #name)
static struct { sqlite3_stmt *s; char sql[300], values[1200]; int begun; } one; // the stand-in runs one statement at a time

static void put(const char *what, const char *text, const char *values) {
    static int fd = -1;
    static long seq;
    if (fd < 0 && (fd = open(getenv("TRACE"), O_WRONLY | O_APPEND | O_CREAT, 0644)) < 0) abort();
    char b[2000], t[700];
    size_t j = 0;
    for (const char *p = text; *p && j + 8 < sizeof t; p++) {
        unsigned char c = *p;
        if (c == '"' || c == '\\') t[j++] = '\\', t[j++] = c;
        else if (c < 32) j += snprintf(t + j, 8, "\\u%04x", c);
        else t[j++] = c;
    }
    t[j] = 0;
    int n = snprintf(b, sizeof b, "{\"process\":%d,\"seq\":%ld,\"what\":\"%s\",\"text\":\"%s\",\"values\":[%s]}\n", getpid(), ++seq, what, t, values);
    if (write(fd, b, n) != n) abort();
}
static void value(const char *f, ...) {
    size_t n = strlen(one.values);
    va_list v;
    va_start(v, f);
    if (n + 100 < sizeof one.values) {
        if (n) strcat(one.values, ","), n++;
        vsnprintf(one.values + n, sizeof one.values - n, f, v);
    }
    va_end(v);
}
int sqlite3_prepare_v2(sqlite3 *d, const char *q, int n, sqlite3_stmt **s, const char **t) {
    REAL(sqlite3_prepare_v2);
    int r = real(d, q, n, s, t);
    snprintf(one.sql, sizeof one.sql, "%.*s", n < 0 ? (int)strlen(q) : n, q);
    one.s = *s, one.values[0] = 0, one.begun = 0;
    return r;
}
int sqlite3_bind_int64(sqlite3_stmt *s, int i, long long v) {
    REAL(sqlite3_bind_int64);
    value("%lld", v);
    return real(s, i, v);
}
int sqlite3_bind_double(sqlite3_stmt *s, int i, double v) {
    REAL(sqlite3_bind_double);
    value("%.17g", v);
    return real(s, i, v);
}
int sqlite3_bind_text(sqlite3_stmt *s, int i, const char *p, int n, void (*d)(void *)) {
    REAL(sqlite3_bind_text);
    value("\"%.*s\"", n > 80 ? 80 : n, p); // the names of tests/everypoint: letters, digits and spaces
    return real(s, i, p, n, d);
}
int sqlite3_bind_blob(sqlite3_stmt *s, int i, const void *p, int n, void (*d)(void *)) {
    REAL(sqlite3_bind_blob);
    value("{\"bytes\":%d}", n);
    return real(s, i, p, n, d);
}
int sqlite3_step(sqlite3_stmt *s) {
    REAL(sqlite3_step);
    long long (*number)(sqlite3_stmt *, int) = (void *)dlsym(RTLD_NEXT, "sqlite3_column_int64");
    int r = real(s);
    if (r == 100 && strstr(one.sql, "FROM _frozen")) { // a saved call that was read: its number
        char v[40];
        snprintf(v, sizeof v, "%lld", number(s, 0));
        put("row", one.sql, v);
    } else if (r == 101)
        put("ran", one.sql, one.values);
    else if (r != 100)
        put("failed", one.sql, one.values);
    return r;
}
int sqlite3_exec(sqlite3 *d, const char *q, int (*f)(void *, int, char **, char **), void *a, char **e) {
    REAL(sqlite3_exec);
    int r = real(d, q, f, a, e);
    put(r ? "failed" : "ran", q, "");
    return r;
}
// The stand-in writes what a caller is told to the file LOG and flushes it.
int fflush(FILE *f) {
    REAL(fflush);
    static long at = -1;
    int r = real(f);
    char b[300];
    FILE *l = f && f != stderr && f != stdout ? fopen(getenv("LOG"), "r") : 0;
    if (l) {
        if (at < 0) at = getenv("TRACE_LOG_AT") ? atol(getenv("TRACE_LOG_AT")) : 0;
        fseek(l, at, SEEK_SET);
        while (fgets(b, sizeof b, l)) b[strcspn(b, "\n")] = 0, put("told", b, "");
        at = ftell(l);
        fclose(l);
    }
    return r;
}
void _exit(int code) {
    REAL(_exit);
    char v[20];
    snprintf(v, sizeof v, "%d", code);
    put("exit", "", v);
    real(code);
    abort();
}
