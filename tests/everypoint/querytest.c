// runner/query.c against SQLite itself: its authorizer names every function that a statement calls.
#include <sqlite3.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "query.h"
static const char *called;
static char set[40];
static int sets, transaction;
static int hears(void *x, int what, const char *a, const char *b, const char *c, const char *d) {
    if (what == SQLITE_FUNCTION && !called)
        for (int i = 0; i < 3; i++) {
            static const char *const names[] = {"last_insert_rowid", "changes", "total_changes"};
            if (!sqlite3_stricmp(b, names[i]))
                called = names[i];
        }
    if (what == SQLITE_PRAGMA && b)
        sets = 1, snprintf(set, sizeof set, "%s", a);
    transaction |= what == SQLITE_TRANSACTION || what == SQLITE_SAVEPOINT;
    return SQLITE_OK;
}
#define F "\1" // stands for each of the three names
static const char *const texts[] = {
    "SELECT " F "()",
    "select " F " ( )",
    "SELECT\n" F "\t(\n)",
    "SELECT \"" F "\"()",
    "SELECT [" F "]()",
    "SELECT `" F "`()",
    "SELECT " F "(*)",
    "SELECT " F "(DISTINCT)",
    "SELECT " F "(all)",
    "SELECT " F "/* x */(--y\n)",
    "SELECT 1/" F "()",
    "SELECT 1-- it's\n," F "()",
    "SELECT 'it''s', " F "()",
    "SELECT \"a\"\"b\", " F "() FROM q",
    "SELECT 1 WHERE " F "()=0",
    "SELECT x'00'," F "()",
    "SELECT $a, " F "()",
    "SELECT :a, @b, ?1, " F "()",
    "INSERT INTO t (a) VALUES (" F "())",
    "INSERT INTO t (a) VALUES (?, 1), (" F "(), 2)",
    "UPDATE t SET a = " F "() WHERE b = ?",
    "DELETE FROM t WHERE a = " F "()",
    "INSERT INTO t (a) SELECT " F "() FROM t",
    "WITH c AS (SELECT " F "() AS n) SELECT n FROM c",
    "SELECT a, b FROM t ORDER BY " F "()",
    "SELECT (SELECT " F "())",
    "SELECT 1 /* open */ + " F "()",
    "EXPLAIN SELECT " F "()",
    "INSERT INTO t (a) VALUES (1) RETURNING " F "()",
    "INSERT INTO t (a) VALUES (1) ON CONFLICT DO UPDATE SET a = " F "()",
    // no hits: the name is something else
    "SELECT '" F "()'",
    "SELECT 'it''s " F "()'",
    "SELECT 1 -- " F "()",
    "SELECT 1 /* " F "() */",
    "SELECT 1 /* " F "()",
    "SELECT " F " FROM own",
    "SELECT o." F " FROM own o",
    "INSERT INTO " F " (a) VALUES (1)",
    "SELECT * FROM " F,
    "SELECT count(" F ") FROM own",
    "WITH " F "(n) AS (SELECT 1) SELECT n FROM " F,
    "SELECT 1 AS " F,
    "CREATE TABLE IF NOT EXISTS " F " (a)",
    "CREATE INDEX i1 ON " F " (a)",
    "INSERT INTO t (a) VALUES ('" F "(')",
    "SELECT my" F ", " F "2 FROM own",
    "SELECT $" F ", 1",
    "SELECT abs(1), count(*) FROM t",
    "SELECT \"" F "()\" FROM q",
    "UPDATE t SET a = 1 WHERE b IN (1, 2) RETURNING a",
    "CREATE TABLE x1 (" F " INTEGER, a REFERENCES " F " (a))",
    // a trigger speaks of its own statements
    "CREATE TRIGGER g1 AFTER INSERT ON t BEGIN INSERT INTO own (my" F ") VALUES (" F "()); END",
    "CREATE TEMP TRIGGER g2 AFTER INSERT ON t BEGIN SELECT " F "(); END",
    "",
    " ",
    ";",
    "--",
    "/*",
    "'",
    "\"",
    "[",
    "(",
};
// Every PRAGMA that this SQLite has (but hard_heap_limit: it takes effect at once, and leaves one byte of memory), in
// all these ways: \1 is its name.
static const char *const pragmas[] = {"PRAGMA " F,
                                      "PRAGMA main." F,
                                      "pragma \"main\".\"" F "\"",
                                      "PRAGMA " F " = 1",
                                      "PRAGMA " F "(1)",
                                      "PRAGMA main." F "=ON",
                                      "PRAGMA [main] . `" F "` ( 'x' )",
                                      "/* a */ PRAGMA -- b\n" F "/* = 1 */",
                                      "PRAGMA/**/" F "/**/=/**/-5",
                                      "EXPLAIN PRAGMA " F "=0",
                                      "EXPLAIN QUERY PLAN PRAGMA " F " = 0",
                                      "EXPLAIN PRAGMA " F,
                                      "\xef\xbb\xbfPRAGMA " F "=0",
                                      "PRAGMA " F " = 1;",
                                      "PRAGMA no" F " = 1",
                                      "SELECT 'PRAGMA " F " = 1'",
                                      "SELECT count(*) FROM pragma_pragma_list WHERE name = '" F "'"};
static const char *const others[] = {"BEGIN",
                                     "begin immediate",
                                     " BEGIN DEFERRED TRANSACTION",
                                     "/* x */COMMIT",
                                     "END",
                                     "END TRANSACTION",
                                     "ROLLBACK",
                                     "SAVEPOINT a",
                                     "RELEASE a",
                                     "RELEASE SAVEPOINT a",
                                     "ROLLBACK TO a",
                                     "EXPLAIN COMMIT",
                                     "\xef\xbb\xbf"
                                     "BEGIN",
                                     "SELECT 'BEGIN'",
                                     "SELECT 1 AS \"end\"",
                                     "SELECT CASE WHEN 1 THEN 2 END",
                                     "INSERT OR ROLLBACK INTO t (a) VALUES (1)",
                                     "SELECT 1 -- COMMIT",
                                     "CREATE TRIGGER g3 AFTER INSERT ON t BEGIN SELECT 1; END",
                                     "WITH \"begin\" AS (SELECT 1) SELECT * FROM \"begin\""};
static int tried, hits, wrong;
static void compare(sqlite3 *db, const char *form, const char *name) {
    char sql[600];
    size_t n = 0;
    for (const char *p = form; *p; p++)
        if (*p == 1)
            n += sprintf(sql + n, "%s", name);
        else
            sql[n++] = *p;
    sql[n] = 0;
    sqlite3_stmt *s = 0;
    called = 0, sets = transaction = 0, *set = 0;
    int bad = sqlite3_prepare_v2(db, sql, n, &s, 0);
    sqlite3_finalize(s);
    sqlite3_soft_heap_limit64(0); // SQLite has carried out the PRAGMA already
    char *exact = memcpy(malloc(n), sql, n), got[40] = "";
    rk_str q = {exact, n};
    int does = query_sets(q, got), is = query_is_transaction(q);
    tried++, hits += does + is;
    if (does != sets || is != transaction || does && sqlite3_stricmp(got, set))
        printf("%s: SQLite says %d %s %d, the server %d %s %d%s\n", sql, sets, set, transaction, does, got, is,
               bad ? " (refused)" : ""),
            wrong++;
    free(exact);
}
static void compare_settings(void) {
    sqlite3 *db, *list;
    sqlite3_stmt *s;
    sqlite3_open(":memory:", &db), sqlite3_open(":memory:", &list);
    sqlite3_exec(db, "CREATE TABLE t (a UNIQUE, b)", 0, 0, 0);
    sqlite3_set_authorizer(db, hears, 0);
    sqlite3_prepare_v2(list, "SELECT name FROM pragma_pragma_list WHERE name <> 'hard_heap_limit'", -1, &s, 0);
    int names = 0;
    for (; sqlite3_step(s) == SQLITE_ROW; names++)
        for (size_t i = 0; i < sizeof pragmas / sizeof *pragmas; i++)
            compare(db, pragmas[i], (const char *)sqlite3_column_text(s, 0));
    for (size_t i = 0; i < sizeof others / sizeof *others; i++)
        compare(db, others[i], "");
    wrong += names < 40;
    sqlite3_finalize(s), sqlite3_close(db), sqlite3_close(list);
}
int main(void) {
    static const char *const names[] = {"last_insert_rowid", "changes", "total_changes"};
    compare_settings();
    printf("%d statements that set something, %d hits, %d wrong\n", tried, hits, wrong);
    tried = hits = 0;
    for (int f = 0; f < 3; f++) {
        sqlite3 *db;
        char sql[600], *e = 0;
        sqlite3_open(":memory:", &db);
        snprintf(sql, sizeof sql,
                 "CREATE TABLE t (a UNIQUE, b); CREATE TABLE %1$s (a); CREATE TABLE q (\"a\"\"b\", \"%1$s()\");"
                 "CREATE TABLE own (%1$s, my%1$s, %1$s2)",
                 names[f]);
        if (sqlite3_exec(db, sql, 0, 0, &e))
            printf("%s\n", e), wrong++;
        sqlite3_set_authorizer(db, hears, 0);
        for (size_t i = 0; i < sizeof texts / sizeof *texts; i++)
            for (int upper = 0; upper < 2; upper++) {
                size_t n = 0;
                for (const char *p = texts[i]; *p; p++)
                    if (*p == 1)
                        for (const char *q = names[f]; *q; q++)
                            sql[n++] = upper && *q >= 'a' && *q <= 'z' ? *q - 32 : *q;
                    else
                        sql[n++] = *p;
                sql[n] = 0;
                sqlite3_stmt *s = 0;
                called = 0;
                int bad = sqlite3_prepare_v2(db, sql, n, &s, 0);
                sqlite3_finalize(s);
                char *exact = memcpy(malloc(n + 1), sql, n); // the address checker sees a read past its end
                exact = realloc(exact, n ? n : 1);
                const char *got = query_asks_back((rk_str){exact, n});
                free(exact);
                tried++, hits += got != 0;
                if (bad && strstr(texts[i], " ") && strlen(texts[i]) > 9 && !strstr(texts[i], "(?, 1)"))
                    printf("SQLite refuses %s: %s\n", sql, sqlite3_errmsg(db)), wrong++;
                if (!bad && strcmp(called ?: "none", got ?: "none"))
                    printf("%s: SQLite says %s, the server %s\n", sql, called ?: "none", got ?: "none"), wrong++;
            }
        sqlite3_close(db);
    }
    printf("%d statements, %d hits, %d wrong\n", tried, hits, wrong);
    return wrong || hits < 100;
}
