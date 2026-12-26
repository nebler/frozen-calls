# A plain read has no commit

A saved call is saved after every statement, also after one that only reads. With `FROZEN_SKIP_READS=1` it is not saved again after a plain `SELECT`: the statement is sent without a transaction, and the call goes on with the answer. The next write, wait, event or end saves what was read together with itself. Off by default. This holds for calls with and without a number of their caller.

After a stop the call goes on from its last save and reads again. It can then read something else. That is allowed because nobody has heard of the first answer: whatever others can see of a call is committed together with the memory that holds what was read ([judged by the cluster team](savings-judged.md)).

## The rule

The save is left out only if all of this holds. Otherwise the call is saved as before.

| Condition | Without it |
|---|---|
| `FROZEN_EFFECTS=1`. The server does not start with `FROZEN_SKIP_READS=1` alone | an event leaves with what was read, the call moves, reads something else and sends the same event with other content (A22) |
| The call has a row. The first statement of a call without a number is saved, also a read. A call with a number has its row from the start | a call that only reads would answer without any commit, and only the engine's refusal of an old owner's reads would keep old data from its caller (P9) |
| The statement is a plain read, see below | a write would be there without its place, and happen twice |
| At most 64 reads since the last save, and less than a second since the first of them | a long loop of reads begins again on every server, and never ends (A1) |
| The actor is not leaving this server | the next server would begin the reads again |

**Plain** means: one statement whose first word is `SELECT`. Not `WITH`, which can stand before an `INSERT`. Not one with a second statement behind it. Not one that has the names `temp`, `temporary`, `sqlite_temp_master`, `sqlite_temp_schema`, `optimize` or any name that begins with `pragma_`, in any kind of quotes: temporary tables end with a stop, and some PRAGMAs write also when they are read as a table (`SELECT * FROM pragma_optimize`). The same words as a text value cost a commit for nothing. `last_insert_rowid()`, `changes()` and `total_changes()` are refused in every saved call. Whatever is not recognised is saved, so a mistake in this direction only costs a commit. `querytest.c` compares the rule with SQLite itself: whatever the server takes for a plain read writes nothing, stands alone and uses nothing temporary.

A temporary table that is named without `temp.` in front is not recognised. It is gone after a stop, with this setting or without.

## When many calls read at once

A read counts among the at most 64 requests that an actor's calls have on their way, like every other request outside a transaction ([many-calls.md](many-calls.md)). If Rivet's queue is full all the same, the read is sent again after 25 ms, and that does not count as a failure.

## When the storage does not answer a read

Nothing was changed, so nothing is in doubt. The call goes on from its row after a pause, as after any failure of the storage. The program does not hear of it. If that fails too often without a save in between, the actor stops and its calls stay saved. An error of the statement itself, such as a table that does not exist, goes to the program as before.

## What it saves

Counted at the stand-in, with the shorter ending on:

| Call | | Commits | Requests |
|---|---|---:|---:|
| three times "read, write" | as it is | 6 | 24 |
| | `FROZEN_SKIP_READS=1` | 4 | 18 |
| 20 reads, then the answer | as it is | 20 | 80 |
| | `FROZEN_SKIP_READS=1` | 2 | 24 |

With `FROZEN_JOIN_WAIT=1` as well, a page of "read, write, wait" costs one commit, and the first page of a call two.

Measured on Rivet's engine with `tests/everypoint/reads.py`: a call that three times reads, writes and waits 150 ms (waits of 450 ms in all). Six rounds each, with and without the setting in turn; mean over all calls, calls per second as the median of the rounds. Every line that a call wrote was read back and right, 0 bad calls.

| Waits | Calls at once | | Commits per call | Time per call | Calls per second | CPU per call, engine | CPU per call, server |
|---|---:|---|---:|---:|---:|---:|---:|
| not joined | 1 | as it is | 10.43 | 484 ms | 2.06 | 26.3 ms | 18.1 ms |
| | | `FROZEN_SKIP_READS=1` | 10.35 | 477 ms | 2.10 | 25.1 ms | 15.3 ms |
| | 64 | as it is | 10.54 | 1873 ms | 35.9 | 17.8 ms | 10.0 ms |
| | | `FROZEN_SKIP_READS=1` | 8.52 | 1574 ms | 43.0 | 15.1 ms | 8.4 ms |
| `FROZEN_JOIN_WAIT=1` | 1 | as it is | 7.43 | 484 ms | 2.07 | 22.4 ms | 16.5 ms |
| | | `FROZEN_SKIP_READS=1` | 7.32 | 476 ms | 2.10 | 21.8 ms | 14.0 ms |
| | 64 | as it is | 7.47 | 1342 ms | 48.3 | 12.5 ms | 8.0 ms |
| | | `FROZEN_SKIP_READS=1` | 5.43 | 1093 ms | 60.7 | 10.0 ms | 6.5 ms |

The gain is in the load: 64 at a time finish 20 to 26 % more calls per second. One call alone is 7 ms shorter, because most of its time is waiting. The commits are those of the engine's whole database, so they contain work that belongs to no call. One call at a time, two of six rounds with the setting had about 5 commits per call more than the other four, which hides the saving in the mean: those four had 8.4 to 8.8 (not joined) and 5.3 to 5.7 (joined). Why is not known.

Engine 3.1.4, Linux ARM64, process wall (a test wall), engine, server and clients on one CPU of a shared machine with a load of about 6, 2026-12-26.

## What to know before turning it on

- A program that reads twice can get two different answers. That was so before too, because a call is not one transaction. After a stop the later answer replaces the earlier one.
- The computing after a read that was not saved is done again after a stop. Only the time up to the last save counts against `FROZEN_CPU_MS`.
- That a read does not see what another call has written and not yet committed was found on Rivet's engine 3.1.4 ([RESULTS](../tests/real/RESULTS.md) §29) and comes from a lock in Rivet's library. Check it again with each new library.
- Rows are the same as before. Servers with and without the setting can work on the same calls.
