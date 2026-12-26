# The joined wait for calls with a number

**A design, not built.** For calls without a number see [join-wait.md](join-wait.md). Labels: **ran** (`decide.c` alone, on Linux), **read** (in the code), **inferred**.

## In short

- **`decide.c` does not change.** The table tells it both steps of the one row, one after the other, as it already does for an end that is saved with the last write.
- The row is byte for byte of today's form, so older servers continue it, and no order of a rollout or a rollback matters.
- It saves one commit for each write that a wait of more than 100 ms follows. **It saves the caller no time:** today the second commit runs while the wait already counts. The gain is less work for the storage, and the actor's next call gets its turn one commit earlier.

## How

A call with a number already looks ahead after every write (`place_ahead`), and if it finds the end, the row gets the outcome and counts two steps. `decide.c` hears "saved", says "run", the table answers at once "it has ended", and the commit it is then asked for writes nothing (`early`). The wait goes the same way:

| Place | Change |
|---|---|
| `calls/place.c`, `place_ahead` | A third result: a wait of more than 100 ms as the next request, after short ones of at most 100 ms together. The copy is kept in `k->ahead`, as in `runner/ahead.c` |
| `calls/calls.c`, `save` | With that result: two steps, `due`, and the place of the copy without an answer |
| `committed` | The copy becomes the call's computer. The wait counts from now, and never ends before the row says. "Saved" is told with `due` 0 |
| `pump`, `A_RUN` | If the row waits already: tell "wait" and compute nothing, as for `early` |
| `commit`, a wait | If the row waits already: tell `on_committed` the time, write nothing |
| a cancel in between | It must write its end, unlike after `early`, so it clears the mark |

Ran: told this way, `decide.c` answers "saved" with `RUN` and the wait with `WAKE_AT 999` at step 2, and gives the turn to the next call. Told only once, with the time in the row, it answers `RUN`: the wait would be skipped.

**Two steps and not one:** the numbers of requests, events and planned calls come from the step. With two they are the same as without the joining, and `decide.c` and the row count alike.

## What stays as it is

- **Doubt, stop, move:** the row says by itself that the call waits (read: `known` makes it "waiting" by `due`).
- **Leaving:** if the server leaves during the commit, `decide.c` starts nothing after it (ran), and the next server finds the wait.
- **A write that plans a call:** `planned_now` is told at the commit, before any of this (read).
- **Too large for one transaction:** the second try has no transaction and looks for nothing, so the copy has to go there (read).
- **Events:** their row is saved without a transaction of the program, so nothing is joined (read).

## Servers from before it

They see an open row with a step two higher, a time and a place at a wait. That is what they write themselves with two commits (read; the mode `back` has to show it). Unlike the [shorter ending](ending-numbered.md), nobody can hear an answer early, and nothing needs a mark.

One difference stays, as for calls without a number: after a stop, a move or a doubt the wait counts from before the commit. Whoever keeps a distance between two writes gets it shorter by the time of that commit.

## Is it worth it?

| A call with a number | Commits now | After |
|---|---:|---:|
| three rounds of "write, wait 150 ms", then the answer | 8 | 5 |
| three writes, one wait of 150 ms, answer | 6 | 5 |
| three writes, answer | 4 | 4 |

Counted from the code, not measured. The case is not narrow: every program that polls, paces itself or tries again after a pause has it. But only the storage gains. The look ahead costs nothing new, because it runs after every write today; new is the second copy of the memory until the commit is confirmed.

**Recommendation: build it, after the version without a number has run on the engine, behind the same setting `FROZEN_JOIN_WAIT`.** It is small, `decide.c` and its proofs stay as they are, and it asks nothing of an operator. If only the time of callers counts, leave it.

## Tests, before the code

| Test | Planted mistake |
|---|---|
| Stopped at every moment, every commit lost or refused: no wait ends early (A11), no write twice | "Saved" is told with the time and "wait" is not told: the wait is skipped |
| The numbers of requests after a joined wait are those without joining, also when the servers change between | The row counts one step |
| A cancel between "saved" and "wait" ends the call in the database | The mark is not cleared: the cancel writes nothing |
| A clock, an event, a planned call or another actor before the wait: not joined | The copy runs on over any request |
| 60 and 60 ms before the wait: not joined; 60 and 40: joined, and the times add up | The short waits are not added |
| Too large: the program hears the error, and the call goes on from its write | The copy stays |
| `back`: an older server has the row for a minute and ends the wait on time | It runs an old build |

The stand-in has to note "saved" and "waiting" for one commit; today it notes one of the two.
