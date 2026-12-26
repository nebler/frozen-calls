// What a saved call may not ask of the database connection, found in the text of its statement.
#pragma once
#include "codec.h"
// The function it calls that speaks of the statement before it: last_insert_rowid, changes or total_changes. 0: none.
const char *query_asks_back(rk_str sql);
// The setting that a PRAGMA is given a value for, or the table it asks about. 0: it is none, or only reads one.
int query_sets(rk_str sql, char name[40]);
// Whether it begins, ends or undoes a transaction.
int query_is_transaction(rk_str sql);
// Whether it is one statement that only reads, and whose answer depends on nothing but what is committed. When in
// doubt: no. Then the call is saved after it as after a write.
int query_only_reads(rk_str sql);
// Whether a saved call may not send it. Then `code` and `why` are what its author hears.
int query_refused(rk_str sql, const char **code, char why[400]);
