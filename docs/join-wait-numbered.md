# The joined wait for calls with a number

**Built, off unless `FROZEN_JOIN_WAIT=1`,** the setting of calls without a number ([join-wait.md](join-wait.md)). A setting of its own would change nothing for an operator: the row is of the old form, and the gain and the one difference are the same for both kinds of calls. Not run on Rivet's engine. Labels: **ran** (against the stand-in, or `decide.c` alone, on Linux), **read** (in the code), **inferred**.

## In short

- **`decide.c` does not change.** The table tells it both steps of the one row, one after the other, as it already does for an end that is saved with the last write.
- The row is byte for byte of today's form, so older servers continue it, and no order of a rollout or a rollback matters.
- It saves one commit for each write that a wait of more than 100 ms follows. **It saves the caller no time:** today the second commit runs while the wait already counts. The gain is less work for the storage, and the actor's next call gets its turn one commit earlier.

## How

A call with a number looks ahead after every write (`place_ahead`), and if it finds the end, the row gets the outcome and counts two steps. `decide.c` hears "saved", says "run", the table answers at once "it has ended", and the commit it is then asked for writes nothing (`early`). The wait goes the same way (`rests`):

| Place | What it does |
|---|---|
| `look_ahead` in `runner/ahead.c`, now for both kinds of calls | The third result: a wait of more than 100 ms as the next request, after short ones of at most 100 ms together. The copy is kept in `k->ahead` |
| `save` in `calls/calls.c` | With that result: two steps, `due`, and the place of the copy without an answer |
| `committed` | The copy becomes the call's computer. The wait counts from now, and never ends before the row says. "Saved" is told with `due` 0 |
| `pump`, `A_RUN` | If the row waits already: tell "wait" and compute nothing |
| `commit`, a wait | If the row waits already: tell `on_committed` the time, write nothing |
| `commit`, an end | A cancel in between must write its end, unlike after `early`: it clears the mark |

The three conditions of [savings-judged.md](savings-judged.md): the table is told that it is a wait; it is joined only if the wait is the very next request, short waits apart; and it counts from the reply to the commit.

Ran: told this way, `decide.c` answers "saved" with `RUN` and the wait with `WAKE_AT 999` at step 2, and gives the turn to the next call. Told only once, with the time in the row, it answers `RUN`: the wait would be skipped.

**Two steps and not one:** the numbers of requests, events and planned calls come from the step. With two they are the same as without the joining, and `decide.c` and the row count alike.

## What stays as it is

- **Doubt, stop, move:** the row says by itself that the call waits (read: `known` makes it "waiting" by `due`).
- **Leaving:** if the server leaves during the commit, `decide.c` starts nothing after it (ran), and the next server finds the wait.
- **A write that plans a call:** `planned_now` is told at the commit, before any of this (read).
- **Too large for one transaction:** the second try has no transaction and looks for nothing, so the copy has to go there (read).
- **Storage too busy for the commit:** the whole step is tried again, and the copy of the earlier try is freed first. The server counts these copies and says at its end how many are left; every story of `run.py` fails if that is not 0.
- **Events:** their row is saved without a transaction of the program, so nothing is joined (read).

## Servers from before it

They see an open row with a step two higher, a time and a place at a wait. That is what they write themselves with two commits (ran: an older server goes on at every moment, and ends the wait on time). Unlike the [shorter ending](ending-numbered.md), nobody can hear an answer early, and nothing needs a mark.

**One difference stays,** as for calls without a number: after a stop, a move or a lost reply the wait counts from before the commit, so it can end earlier, by about the time of that commit, than if it counted from the commit's reply. Whoever keeps a distance between two writes gets it shorter by the time of that commit.

## Is it worth it?

| A call with a number | Commits as it was | Joined |
|---|---:|---:|
| three rounds of "write, wait 150 ms", then the answer | 8 | 5 |
| three writes, one wait of 150 ms, answer (counted from the code) | 6 | 5 |
| three writes, answer (counted from the code) | 4 | 4 |

Ran: two calls of the first kind on one actor take 18 commits as it was and 12 joined, the start of the actor included (`tests/calls/run.py joined`, story `budget`). The same three fewer for each call if an event follows each wait, if each write also plans a call, or if waits of 60 and 40 ms come before the long one. None fewer after waits of 60 and 41 ms, a look at the clock, or an event before the wait.

The case is not narrow: every program that polls, paces itself or tries again after a pause has it. But only the storage gains. The look ahead costs nothing new, because it runs after every write anyway; new is the second copy of the memory until the commit is confirmed. If only the time of callers counts, leave it off.

## Tests

`tests/calls/run.py joined`, and `planted.py joined` takes each rule out:

| Test | Planted mistake |
|---|---|
| Stopped at every moment, every commit lost or refused: no wait ends early (A11), no write twice | "Saved" is told with the time and "wait" is not told: the wait is skipped |
| The numbers of requests after a joined wait are those without joining, also when the servers change between | The row counts one step |
| A cancel between "saved" and "wait" ends the call in the database | The mark is not cleared: the cancel writes nothing |
| A clock, an event, a planned call or another actor before the wait: not joined | The copy runs on over any request |
| 60 and 60 ms before the wait: not joined; 60 and 40: joined, and the times add up | The short waits are not added |
| A row that is too large: the program hears the error, and the wait after it is still made | The mark stays |
| Servers with the setting, without it and an older one in turn | |
| The row of a call that waits holds no answer | The joined wait is saved with the write's answer |
| Storage that carries out nothing for a second, from each moment: the write and its wait are tried again together, and no copy is left at the end | The copy of the earlier try is not freed |
| Commits of 60 ms: no wait is shorter than asked, counted from the reply, and the answer comes at the same time as without the setting | The wait counts from before its commit |

## The older test modes with the setting on

`FROZEN_JOIN_WAIT=1 tests/calls/run.py MODE` plays any mode with it. They mean the same as without it, apart from these:

| Mode | With the setting on |
|---|---|
| `joined` | Sets it by itself, and compares with a server that does not have it |
| `busy`, `full` | A wait right after a write has no save of its own that could be refused. The save without a transaction is then met in the stories `tells`, where an event follows each wait: the event, and the end after it, have no write to go with |
| `wall` | The computer of a call runs fewer times, because the copy that came to the wait goes on from there. So nine failures of the wall fit only behind six different runs, not eight |
| `refused` | The commits that hold the three writes have other numbers |
