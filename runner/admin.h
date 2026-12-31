// What an operator can ask about an actor's saved calls (FROZEN_ADMIN=1): sealed messages as in docs/seal.md, so only
// whoever has FROZEN_KEY can send them. tools/saved.py is their other end; docs/saved-calls.md has their form.
//   _saved       one page of the list. It reads and changes nothing
//   _end_saved   ends one call, if its row is still the one that was shown
//   _programs    how many of them need which program, for tools/programs.py. It reads and changes nothing
#pragma once
#include "call.h"
enum { ADMIN_TABLES = 2, STATE_BYTES = 16 };
void admin_tables(struct type *); // the column `noted` of _frozen (store.h)
// Whether this action is one of them. Then it is answered here, now or later.
int admin_action(const rk_completion *, struct actor *, const rk_ev_action *);
void admin_done(const rk_completion *); // an answer of the database. `user_data` has the bit 2
struct actor *admin_actor(u user_data);
void admin_ended(struct ask *, const char *what); // what became of a call that was to end: the operator hears it, and `ask` is gone
// For the rows of the table of calls, which only calls/ can judge.
void said_text(struct buf *, const char *key, const char *value);
void said_time(struct buf *, const char *key, int64_t value); // of 0 or less: null, for "not known"
void said_hex(struct buf *, const char *key, const void *, size_t);
