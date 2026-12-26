# A wait and the write before it in one commit

A saved call that writes and then waits makes two commits: the write with the place behind it, and then the place at the wait. Nothing happens between the two that anybody but the call could notice. With `FROZEN_JOIN_WAIT=1` the write's commit holds the place at the wait, and the second commit is not made. This page is about calls without a number of their caller (`runner/`); the last section says what calls with a number would need.

## The rule

When a statement has been answered and before its commit, a copy of the call runs on with that answer, as for the shorter ending ([ending.md](ending.md)). The wait goes into this commit only if the copy

1. comes to a wait of more than 100 ms (a shorter one is never saved), and no longer than the server allows,
2. and on the way asks for nothing but waits of at most 100 ms together. Their time is added to that of the long one. This is allowed because nobody can notice it: short waits are never saved, the program does nothing in between that anybody sees, and if it asked for the time the wait would not be joined.

Then the row gets the memory of the copy, or its frame, with the end of the wait and without an answer: byte for byte the kind of row that the second commit used to write. No reader needs to know of the change, older servers included. After the commit the copy takes the place of the call and rests. The program does not run a second time.

In every other case nothing changes. Whoever asks for the time, sends an event, asks another actor or plans a call between the write and the wait has the two commits as before.

## Where it sits

| Place | Before | With a joined wait |
|---|---|---|
| `runner/ahead.c` | the copy looks for the end | it may also stop at the wait, and is then kept in `k->ahead` |
| `runner/store.c`, `AT_SAVE` | row: place behind the write, with the answer | row: place at the wait, no answer, `due` |
| `runner/step.c`, `AT_COMMIT` done | `DO_ANSWER`: compute | `DO_SLEEP` |
| `runner/dispatch.c`, `serve`, request 27 | `AT_SAVE_WAIT`, a commit | not reached for this wait |
| `runner/dispatch.c`, `step` | | on `DO_SLEEP` after a commit the copy becomes the call |

The transaction is the same: begin, statement, row, commit. Only the content of the row is another.

## Why it is safe

- **Write and place are still one commit** (A2, A3). There is no moment at which the row says "waiting" and the write is missing, or the other way round.
- **A stop after the commit** loses nothing: the row says that the call waits, until when, and what it had in memory. Before the commit nothing has happened, and the call goes on from the row before.
- **A commit in doubt is settled by reading the row**, as before, and the row itself says which it is. It waits: the commit happened, and the call rests. It is the one before: the commit did not happen, and the statement runs again from there. The shorter ending has to conclude from a row that is **not** there; here nothing is concluded from absence. So it does not rest on that property of the engine, and the **first** write of a call can be joined too: no row then means that nothing was written, which is what the caller hears today.
- **A statement that is refused at the row** (a transaction that is too large) is undone, and the copy is thrown away. The call itself never moved, so its program hears the error as before.
- **A planned call** in the same step is announced after the commit, or after the row was read back, as before.
- **Nothing leaves the actor** while the copy runs (A22). It has no request but short waits behind it.

## The time of the wait

The row has to say when the wait ends before the commit is made, so it counts from before the commit. Two cases:

- **The server lives.** When the commit is confirmed it counts the wait anew from then, as before, and never less than the row says. So nobody sees the next write earlier than today.
- **The commit was in doubt, or the server died and another one goes on.** Then the time in the row counts, also when the actor has moved. Such a wait can end earlier than its time counted from the write's confirmation, by at most what saving the place and the commit took: 6 to 432 ms in the runs on the engine, up to 804 ms on a slow connection ([RESULTS](../tests/real/RESULTS.md) §32). It is never shorter than what the program asked for, counted from the moment at which it asked, which is after the write was answered and before its commit was sent: the copy is the program. So A11 holds, and the program cannot notice it, because a clock between write and wait prevents the joining. An observer outside can: whoever keeps a distance between two writes, say for a rate limit, gets it shorter by the time the commit took. That is a difference to two commits ([judged by the cluster team](savings-judged.md)). **Leave the setting off if a full interval after a confirmed write matters.**

## What it saves

Counted at the stand-in. A round is "write, wait 101 ms"; each call has three, and then answers.

| | Commits | Requests |
|---|---:|---:|
| as it is | 7 | 16 |
| `FROZEN_JOIN_WAIT=1` | 4 | 13 |

The fourth commit is the end after the last wait, which no write stands before.

**Measured** on 26 December 2026 (e203ad6, engine 3.1.5, Linux ARM64, process wall, one processor for caller, server and engine; the machine also had other work): 192 calls for each cell, waits of 150 ms, one series. CPU is per call.

| | | Commits | Calls per second | Server CPU | Engine CPU |
|---|---|---:|---:|---:|---:|
| 64 at a time, shorter ending on | two commits | 7 | 42.87 | 6.77 ms | 14.22 ms |
| | joined wait | 4 | 64.73 | 4.64 ms | 8.07 ms |
| 64 at a time, shorter ending off | two commits | 7 | 36.09 | 8.07 ms | 16.56 ms |
| | joined wait | 4 | 57.34 | 5.62 ms | 8.91 ms |

One call at a time took 475.04 ms with two commits and 471.82 ms with the joined wait (shorter ending on).

Such a series of single calls has a few commits more than the table above says. Six in 192 calls fit the actor's wake-ups every 15 s (`FROZEN_WAKE_MS`): with 5 s instead there were 4 more in 48 calls, with 60 s none. With both settings on there were two more, 776 instead of 774. **Those two are unexplained.** At 64 at a time every count was exact.

It costs a second copy of the call's memory from the row until the commit is confirmed, and the computing after a write that comes to neither an end nor a wait is done twice.

## Calls with a number

Not changed here; the calls team decides how `decide.c` learns of the wait. Changing only the row would skip the wait: `decide.c` answers the commit of a write with "run on". They have the same two commits, in `calls/`:

| Place | Now | It would need |
|---|---|---|
| `place_ahead` in `calls/place.c` | knows an end only, and runs for one turn | the wait as a third result, with the copy |
| `save` in `calls/calls.c` | `after(t, e, 1)`, `due` 0, `place_save` with the answer | `due` set, `place_save` of the copy without an answer |
| `committed` | the answer goes into `e->in` | already right for a row with `due`; the copy has to take the place of `e->k`'s computer |
| `on_committed` in `calls/decide.c` | after `SAVED` the call is `OPEN` and starts | with a `due` it is `WAITING`, and `A_WAKE_AT` is asked for |
| the step in the row | a write and a wait are two steps | one step. The numbers of requests to others and of events come from the step, so both servers of a move have to count alike: they do, because the step is read from the row |
