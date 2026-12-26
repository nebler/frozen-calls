// The part of SQLite's stable interface that tests/everypoint and tests/calls use, for systems that have the library but not its header.
#pragma once
typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
enum { SQLITE_INTEGER = 1, SQLITE_FLOAT, SQLITE_TEXT, SQLITE_BLOB, SQLITE_NULL, SQLITE_ROW = 100, SQLITE_DONE };
#define SQLITE_STATIC ((void (*)(void *))0)
int sqlite3_open(const char *, sqlite3 **), sqlite3_exec(sqlite3 *, const char *, int (*)(void *, int, char **, char **), void *, char **);
const char *sqlite3_errmsg(sqlite3 *), *sqlite3_column_name(sqlite3_stmt *, int);
int sqlite3_prepare_v2(sqlite3 *, const char *, int, sqlite3_stmt **, const char **), sqlite3_step(sqlite3_stmt *), sqlite3_finalize(sqlite3_stmt *);
int sqlite3_total_changes(sqlite3 *);
int sqlite3_get_autocommit(sqlite3 *);
int sqlite3_bind_int64(sqlite3_stmt *, int, long long), sqlite3_bind_double(sqlite3_stmt *, int, double);
int sqlite3_bind_text(sqlite3_stmt *, int, const char *, int, void (*)(void *)), sqlite3_bind_blob(sqlite3_stmt *, int, const void *, int, void (*)(void *));
int sqlite3_column_count(sqlite3_stmt *), sqlite3_column_type(sqlite3_stmt *, int), sqlite3_column_bytes(sqlite3_stmt *, int);
long long sqlite3_column_int64(sqlite3_stmt *, int);
double sqlite3_column_double(sqlite3_stmt *, int);
const void *sqlite3_column_blob(sqlite3_stmt *, int);
// functions of its own in SQL
typedef struct sqlite3_context sqlite3_context;
typedef struct sqlite3_value sqlite3_value;
int sqlite3_create_function(sqlite3 *, const char *, int, int, void *, void (*)(sqlite3_context *, int, sqlite3_value **),
                            void (*)(sqlite3_context *, int, sqlite3_value **), void (*)(sqlite3_context *));
const void *sqlite3_value_blob(sqlite3_value *);
const unsigned char *sqlite3_column_text(sqlite3_stmt *, int);
int sqlite3_value_bytes(sqlite3_value *);
long long sqlite3_value_int64(sqlite3_value *);
void sqlite3_result_text(sqlite3_context *, const char *, int, void (*)(void *)), sqlite3_result_int64(sqlite3_context *, long long);
#define SQLITE_UTF8 1
#define SQLITE_TRANSIENT ((void (*)(void *)) - 1)
// For tests/everypoint/querytest.c: what SQLite says about a statement while it reads it.
enum { SQLITE_OK = 0, SQLITE_PRAGMA = 19, SQLITE_TRANSACTION = 22, SQLITE_FUNCTION = 31, SQLITE_SAVEPOINT = 32 };
int sqlite3_set_authorizer(sqlite3 *, int (*)(void *, int, const char *, const char *, const char *, const char *), void *);
int sqlite3_stricmp(const char *, const char *);
long long sqlite3_soft_heap_limit64(long long);
int sqlite3_close(sqlite3 *);
