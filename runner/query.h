// What the text of an author's statement asks for that only the connection knows.
#pragma once
#include "codec.h"
// The function it calls that speaks of the statement before it: last_insert_rowid, changes or total_changes. 0: none.
const char *query_asks_back(rk_str sql);
