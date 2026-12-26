# Two savings of a commit, judged against the contract

26 December 2026, before anything is built. Question: do A1 to A22 of the [contract](contract.md) and the promises still hold if

1. **the wait joins the write**: the commit of a write also holds the call's place at the wait that follows it, and
2. **a read is not saved**: after a plain `SELECT` nothing is committed, and after a stop the call reads again?

Labels: **proved** in [model/savings](../model/savings/savings_tests.blood), a small setting; **read** in the source at 74f7fa9; **ran** by us, with what; **inferred**.

## Answer

| | As described | With the exceptions below |
|---|---|---|
| 1. The wait joins the write | Safe for calls without a number. **With a number it skips the wait** if only the row is changed (A11) | Safe |
| 2. A read is not saved | **Not safe.** An event can leave with two contents, and a server that has lost the actor can answer | Safe |
| Both, with the shorter ending | | Safe together. None needs a commit that another one saves |

With both, a page of "`SELECT`, `INSERT`, wait" costs one commit, as the ordinary version does. The first statement of a call without a number still pays its own.

## The exceptions

**For 1:**

- **1a. With a number, the table has to be told that it is a wait.** `calls_write` announces a write, and `decide.c` answers its commit with "run on", whatever time the row holds (ran: `decide.c` alone, commit with a time of 999: `RUN`; announced as a wait: `WAKE_AT 999`). `committed` then hands the call the answer to its wait at once. Its state must become "waiting" with that commit, which also frees the turn for other calls.
- **1b. Only if the wait is the very next request.** Not after a clock, an event or a read. Short waits before it may be added to its time.
- **1c. While the server lives, count the wait from the reply of the commit**, and let the row keep the earlier time.

**For 2:**

- **2a. Only with `FROZEN_EFFECTS=1`.** Without it, which is the default, an event leaves at once and nothing is saved before it (read: `serve`, request 25, for both kinds of calls). The server should refuse the setting alone.
- **2b. Only for a call that has a row.** A call without a number saves its first statement as today, also a read.
- **2c. Only for a plain read**, defined below.
- **2d. Only a bounded stretch**: save at the latest after some reads or some time since the last save. The numbers are a choice; 64 reads or one second would cost next to nothing.
- **2e. Not while the actor is leaving.** Then every read is saved again, or the call is dropped at it.
- **2f. The read sees only what is committed**, see "To be run first".

## The shortest story against each

**1, with a number (1a).** The call writes, and the commit holds a wait of an hour. The server gets the reply and runs the call on. The wait is over after no time (`WaitForgotten`, 5 steps).

**1, after a stop (1c).** The write is sent at 0 s with a wait until 1 s. The commit arrives at 1 s and its reply is lost. The server reads the row, finds the time over and goes on: the next write follows the first at once (`JoinedWaitIsShorterAfterAStop`, 8 steps). A11 holds by its words: the wait began when the program asked, and it ends on time. **The program cannot notice it**, because a clock between write and wait prevents the joining. But whoever keeps a distance between two writes, say for a rate limit, gets it shorter by the time that the commit took. With 1c that happens only after a stop, a move or a doubt. It is a difference to today and should be written down.

**2, an event (2a).** `EventFromAnUnsavedRead`, 14 steps; without the steps before the read:

1. Server A reads "5 left" and sends the event "5 left". Nothing is saved.
2. The actor moves. Another call sells one.
3. B goes on from the place before the read, reads 4 and sends "4 left" as the same event.

Today the read is saved, so B would send "5 left" again (proved, `as today`). Saved events are safe: the read is in the row that the event needs.

**2, a call that only reads (2b).** `OldOwnerAnswersARead`, 5 steps:

1. A begins a call that only reads. It has no row.
2. The actor moves to B, another call changes the data there, and its caller is told.
3. A reads from its own copy and answers. No commit was needed, so nothing refused it. The caller hears old data (P9).

Today the save of the read is that commit. On engines 3.1.4 and 3.1.5 the reads of an old owner fail too (ran, [RESULTS](../tests/real/RESULTS.md) §2 and §27), so this needs a new version of the engine to happen. 2b costs one commit per call and does not rest on it. It also keeps two things as they are: a call that has read goes on after a stop, and its failure is recorded.

**2, without an end (2d).** A call reads 10,000 pages and adds them up. Servers are replaced every few minutes. Each time it begins again, and it never ends (A1, inferred). Today every read is a step forward.

## Can anything have depended on the first answer?

The call reads 5, another call writes 4, the call reads again after a stop and gets 4.

| Who | Verdict |
|---|---|
| The database | No. Every write is committed together with the call's memory, and that holds what was read. If the write happened, the call goes on with the answer behind it. If not, the write is made again from the new read (proved: what is written, sent and answered comes from one read) |
| The caller | No. It hears the end after its commit, and what it hears is what was recorded (proved). With 2b every end has a commit |
| Events, other actors, planned calls | No, if they are saved first: 2a. The number of a request does not move either: it counts saved steps, and an unsaved read is none (read) |
| The clock | No. A time that the call read is forgotten with the answer. Elapsed time goes on from the row and does not fall (read, `own_clock`) |
| A failure after the read | No. "Out of stock" is told only once it is recorded. After a stop before that, the call reads 4 and may succeed; nobody has heard otherwise |
| The call itself, reading twice | It can get 5 and then 4 today as well: a call is not one transaction (contract, section 3). A second run is a run that began to read later, and that could have happened too |

A statement that **fails** is handled this way already: its error is not saved for a call without a number, and after a stop the statement runs again (read, `AT_UNDO`).

## What "plain" has to mean

**The statement changes nothing, and its answer depends only on committed data and its values.**

- **By its first word:** one statement that begins with `SELECT`. Not `WITH`, which can stand before an `INSERT` (ran, SQLite 3.46.1), not `INSERT ... RETURNING`, not `PRAGMA`. A write taken for a read is there twice, or without its place (`WriteTakenForARead`, 3 steps). Whatever is not recognised is saved as today, so a mistake in this direction only costs a commit.
- **Better:** send it with `rk_sql_query`, "one read statement" in Rivet's header. If Rivet refuses writes there, a mistake becomes an error and no wrong data. That is to be tried.
- **Without what belongs to the connection:** `last_insert_rowid()`, `changes()`, `total_changes()`, and `temp` tables. After a move the connection is new. Story: `INSERT` an order, `SELECT last_insert_rowid()` gives 17, stop, the second read gives 0, and the lines of the order are written under 0. The gap exists today between the two commits; this change makes it longer.
- **Functions with side effects:** SQLite's own have none that reach the data; `load_extension` is off unless the host allows it. Whether Rivet adds functions of its own was not checked.
- `random()` and the time of day are harmless: nobody has seen the first answer.

*Found on the way:* `last_insert_rowid()` is wrong today. The first save of a call inserts a row in `_frozen`, and after it the function returns the number of the call and not that of the author's row (ran with the runner's statement in plain SQLite, not with the server).

## The cases that were asked for

| Case | Verdict |
|---|---|
| A stop or a move between the write and the wait | There is no "between": both are there or neither (proved). The row is the same as today's row of a wait, so older servers can read it, and there is no order of rollout (read) |
| A commit in doubt | The row says it: the new place or the old one. Better than with the shorter ending, because the row never goes (proved) |
| An old owner | Its commit is refused. **The two changes hold even if it could still read** (proved, `the two, old owner reads`). Only the shorter ending rests on that |
| The time has passed when the row is read | The call goes on at once, as after today's wait (read, `rest`) |
| A cancel | Only with a number. While the commit is on its way it hears "unknown", as today; afterwards the call ends and the timer finds nothing (ran, `decide.c` alone, announced as a wait) |
| The repeating job | Unchanged: it is there before the first save, and while a call is open it is neither removed nor made slower (read). A write that plans a call must still tell the job, also after a doubt: `planned_now` has to stay on both ways |
| With a number, the table runs ahead | See 1a. The copy that looks for the end can look for the wait too. Counting two steps, as for a joined end, keeps the numbers of steps as they are |
| The transaction is too large | The memory at the wait can be larger than right after the write. If the save is refused, throw the copy away: the program gets the error at its write, and nothing of it stays |

## All three together

Proved with and without a number (`all three`, 576,373 states; with a number and an old owner that reads, 943,266).

- **The copy finds one of three things after a write:** the end, a wait, or something else. The first deletes the row, the second saves at the wait, the third saves as today. The mark "the row is gone, so it happened" belongs to the first only and must fall when a save fails, as `step` does now.
- **A read that was not saved needs a later commit** before anybody hears of it. That is the next write, a wait, an event or the end. The shorter ending puts the end into a write that comes after the read, never before it. A read after the last write keeps the end's own commit.
- **A read after a write stops the copy**, so "write, read, wait" pays the write and the wait. That costs, and harms nothing.

## Each assertion

| | 1. The wait joins the write | 2. A read is not saved |
|---|---|---|
| A1 | Holds (proved) | Holds with 2d |
| A2, A5, A6 | Hold | Hold (proved); without a row only with 2b |
| A3, A4 | Hold (proved) | Hold with 2c and 2f. The journal of a call has fewer steps |
| A7, A8 | Hold | Hold; without 2b a failure after a first read is no longer recorded |
| A9 | Holds: the engine refuses | Holds; P9 needs 2b |
| A10, A20 | Not touched | Hold: a request is saved with what was read |
| A11 | Holds with 1a; see 1c for the distance between writes | Holds |
| A12, A18, A21 | Hold: one image does both | Hold: the read runs again on the image of the call |
| A13, A14, A19 | Not touched | Not touched |
| A15, A16 | Hold: a call rests only when its commit is confirmed | Hold |
| A17 | Holds | With 2e. With a number, `decide.c` sees only commits, so a call that only reads would stay until it is cut off |
| A22 | Holds: an event is no wait | **Only with 2a** |

## To be run first

1. **On Rivet's engine: does a read outside a transaction see what another call has written and not yet committed?** Today a read has a transaction of its own and waits for the other one. If it can see that, a call can act on a write that never happened (A3). The stand-in cannot show it: it holds everything back while a transaction is open (read). If the answer is yes, keep the transaction and roll it back after the read.
2. `rk_sql_query` with an `INSERT`, a `WITH ... INSERT` and an `INSERT ... RETURNING`.
3. The tools that write journals of real servers have to know a commit that holds a write and a wait, as with the shorter ending.

Tests that a build needs, each with the mistake that must turn it red: the wait with a number (1a), an event after a read with effects off, a call that only reads and an old owner, a read loop across stops, and a write that begins with `WITH`.

## Not covered

One call, two servers, two moves or stops and two lost replies; the clock in the model is the same for all servers. The endless read loop, cancel, the job and leaving are arguments from the source, not in the model. Nothing of the two changes exists yet, so nothing of them ran.
