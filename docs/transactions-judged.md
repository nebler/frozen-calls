# Transactions inside a saved call, judged against the contract

26 December 2026, before anything is built. The wish: a group of statements that the program marks is committed together, in one commit, with the place the call is saved at, so that a stop never leaves half a group. Question: do P1 to P14 and A1 to A22 of the [contract](contract.md) still hold?

Labels: **proved** in [model/group](../model/group/group_tests.blood), a small setting; **read** in our source at 5f3e6cb and in Rivet's library at the commit of `setup.sh`; **ran** by us, with what; **inferred**.

## Answer

**The idea is sound, the simplest version is not.** With the exceptions below no promise is lost (proved for the main ones), and a group of ten statements costs one commit where it costs ten today.

*The simplest version:* `rivet.transaction() { ... }` opens a transaction of Rivet and keeps it open. Statements run in it without a save. Its end saves the place and commits. Everything else stays as it is.

It breaks **P1, P3, P5, P7, P8, P9, P10, P11** and **A1, A3, A5, A7, A8, A9, A10, A11, A17, A22**. Nearly all of that has three causes: something else in the call wants to save while the group is open; the server waits for its own group; the server goes on after the database has ended the group.

What a program gets, and what it does not:

- After a stop the **whole group runs again** from the place before it, with new reads. Code before the group does not run again.
- **No other call of the actor touches the database while a group is open.** So "read, compute, write" is safe. It also means that the whole actor waits for the group.
- When a group is undone, the **variables of the program stay** as they are. Only the database goes back. That is so in the kit too.
- It is **stricter than the kit** in three things: a failed statement cannot be caught and passed over, and events and waits are not allowed inside. Rivet's own example with a transaction (`order-machine`) keeps to that (read).

## The exceptions

- **a. Only the kit's `rivet.transaction`.** `BEGIN`, `COMMIT`, `SAVEPOINT` and the others stay refused as text, also inside a group. Rivet does not know a `BEGIN` sent as text and holds nobody back: other calls saw such writes, 6 of 6 runs ([RESULTS](../tests/real/RESULTS.md) §29).
- **b. Inside a group only statements, the time of day and the clock.** Events, questions to other actors, planned calls, waits and a second group are refused. None of the call's own requests may go to the database outside the open transaction.
- **c. The first statement that fails ends the group.** The server rolls back at once and refuses everything up to the end of the group, also its commit.
- **d. A group that was undone is saved too**, in a commit of its own that holds the place behind it and the result "undone". Before that nothing may leave the call.
- **e. Whoever ends a call rolls back first**: computing time, crash, memory, an answer that is too large, an answer given while a group is open, leaving, a cut. Only then the end is recorded, outside the group.
- **f. With a number the group has the turn** from before its `BEGIN` until its commit is settled. No other commit of the table may be asked for in between.
- **g. A limit on time**, one second from `BEGIN` to the sending of the commit. At the limit the server rolls back itself, long before Rivet does.
- **h. A commit that the database refuses is told to the program**, the second time in a row. Then the count of failures begins again.

## The shortest story against the simplest version

**An event inside (b, A22).** The group writes an order and sends "ordered". A later statement fails, the group is undone, and the event is out (`EventInside`). With `FROZEN_EFFECTS=1` it is no better: the event has to be saved before it is sent, and that save would commit the first half.

**A wait inside (b, P3, A11).** A wait of more than 100 ms saves the place, and a save is a commit: half a group is stored (`WaitSavesInside`). To refuse it with an error is not enough: the clock in `door.blood` drops the error of a wait, so the program would go on at once and the wait would be skipped without a word (read). A short wait is not saved, but the actor stands still for that time.

**A question or a plan inside (b, P10, A10).** The question leaves before it is saved. A plan could go into the group, because it is only a row. But the server may first have to set the repeating job, which is a statement outside the group, and that waits for the group. So refuse it now; it can come later, if the job is made sure of before the `BEGIN`.

**A failure in the middle (c, P3).** Ran in SQLite 3.46.1: `BEGIN`, insert 2, a failing statement, insert 3, `COMMIT`.

| The failing statement | Transaction after it | `COMMIT` | In the table |
|---|---|---|---|
| `INSERT` of a key that is there | still open | ok | 2 and 3 |
| the same with `INSERT OR ROLLBACK` | **gone** | error | **only 3** |
| a trigger with `RAISE(ROLLBACK)` | **gone** | error | **only 3** |

In the second and third row "insert 3" was stored on its own, without a place, and after a stop it is there twice (`GoesOnAfterAnUndo`). Rivet's library does not look whether the transaction is still there before a statement (read), and its C interface cannot be asked. So the server has to take every failed statement for the end. In the kit a program may catch "key is taken" and go on. `ON CONFLICT` in the statement does the same without an error.

**A rollback that the program asks for (d, A7, A22).**

1. The group reads "none left" and rolls back. Nothing is saved. The call sends the event "sold out".
2. The server stops. Another call adds one.
3. The call goes on from the place before the group, reads "one left" and orders. Two contradicting events are out (`UndoIsNotSaved`).

For a call whose first request is the group it is worse: an old owner reads old data, undoes its group and answers "sold out", and no commit was needed that could have been refused (P9, `OldOwnerSaysNoneLeft`). The save costs one commit for each undone group.

**A second call that writes in between.** Without a number it cannot: Rivet holds it back until the group is over (read; ran for reads, §29). Proved: no change of another call is overwritten, and none sees a group that is not committed. **With a number the server blocks itself (f, P1):**

1. A call opens its group. No commit is on its way, as `decide.c` sees it.
2. A new call arrives. Its accept is sent, and has the turn. Rivet holds it back, because the group is open.
3. The group is ready to commit, and needs the turn. Both wait, until Rivet undoes the group after 60 s (`NeighbourTakesTheTurn`).

**The computing time is used up (e, P1, P8).** The server records the failure, as today, with a statement outside the transaction. That waits for the group, and nobody ends the group: 60 s of silence for the whole actor (`FailureWaitsForItsOwnGroup`). Recorded in the open transaction it would commit half a group (`FailureInTheGroup`). A crash, too much memory and an answer that is too large go the same way. The limit stays what it is: one second for the whole call, not for the group.

**Leaving during the group (e, A17).** Today a call that is in a transaction is not handed on, which is right for a step of a few milliseconds (`too_late`). For a group it can last. Dropping the call is no way out: `drop` releases the handle without a rollback, and the actor is held until Rivet's 60 s are over (`LeavesTheGroupOpen`). With a number, `on_cut` stops nothing while a commit counts as on its way, and with (f) that is the whole group. So the cut has to undo the group, unless its commit has been sent.

**A server stops, or loses the actor.** Nothing of the group is there, and its place is the one before it. An old owner's commit is refused. The next server runs the group again (proved).

**The commit is in doubt.** The row says it, as for a single statement: the place behind the group, or the one before it. To take the doubt for "done" is wrong (`DoubtIsDone`, the caller hears "ordered" and there is no order). For a first group without a row: no row means that nothing was written, and the caller hears that.

**The database refuses the commit (h, P8, A8).** `DEFERRABLE INITIALLY DEFERRED` begins to mean something with groups: child first, parent later, checked at `COMMIT` (ran, SQLite). If the parent never comes, `COMMIT` fails, every time. Our server takes each failed commit for a doubt, reads the row and runs the statements again. After seven it stops the **whole actor** (ran: `step.c` alone, 7 commits and 1.6 s of pauses), and the repeating job starts the actor into the same again (inferred) (`RefusedCommitAgainAndAgain`). If the row is read back as the old one, the commit did not happen and never will, so the program can be told. The model also asked for the last sentence of (h): without it two real failures of the storage added to two refusals stop the actor (`CountGoesOn`).

**A group that takes long (g).** Rivet undoes a group after 60 s by default, and with it **fails every request of the actor that was waiting** (read, `expire_transaction_inner`). It lets at most 128 requests of an actor wait; the next one fails at once (read). A server allows 10,000 calls for each actor. A call without a number whose `BEGIN` fails seven times, over 1.6 s, stops the actor. So a group of two seconds in front of 129 other calls can stop the actor (inferred). One second stays below that.

## What the program is told

| It does this inside a group | It hears | The group |
|---|---|---|
| a statement that fails | the error of the statement, as today | undone |
| any statement or the commit after that | `wall.transaction_undone`, with the first error in the text | stays undone |
| an event, a question, a plan, a second group | `sql.transaction_open`, "end the transaction before you ...", the kit's own code and words | goes on, if the program handles the error |
| `BEGIN`, `COMMIT`, ... as text | `wall.no_transactions` | the same |
| a wait, of any length | nothing: the call **ends** with `wall.wait_in_transaction`, because a program cannot see that a wait failed | undone |
| more than the time allows | `wall.transaction_too_long`, at its next request | undone |
| too much computing, crash, memory | the call ends as today | undone, earlier writes stay |
| an answer while the group is open | the call ends with `wall.transaction_left_open` | undone |
| a commit that the database refuses twice | `wall.not_committed`: nothing of the group is there | undone |
| the group is too large (128 MiB) | the error at the statement if Rivet names it, otherwise as the line above | undone |

Whoever asks to **cancel** a numbered call in its group hears "unknown", as today during a commit, for a second at most.

The kit's own rollback after an error (`errdefer`) comes when the group is already undone. It has to be answered, and is the moment at which (d) saves.

## Each promise and assertion

| | The simplest version | With the exceptions |
|---|---|---|
| P1, A1 | **Broken**: the server waits for its own group, or stops the actor | Hold (proved: nobody waits for ever). A group cannot run for longer than its limit, so stops cannot keep it from ending for ever |
| P2, P6, A2, A6 | Hold | Hold (one outcome: proved) |
| P3, A3 | **Broken**: half a group after a wait, an event, a failure | Hold (proved) |
| P4, A4 | Hold, and one step is now many statements. The code of the group can run more than once, as all code between two saves | Hold |
| P5, A5 | **Broken** for a call whose first group was undone | Hold with (d) |
| P7, A7 | **Broken**: "sold out" is told, and then it orders | Hold with (d) (proved) |
| P8, A8 | **Broken**: a mistake in one call stops the actor or holds it for 60 s | Hold with (c), (e), (g), (h). "Its earlier writes stay" has to say: those of finished groups |
| P9, A9 | Commits hold: the engine refuses. **An undone first group is broken** | Hold with (d), also if an old owner may read (proved) |
| P10, A10, A20 | **Broken** if a question leaves the group | Hold with (b); the number of a question counts saved steps, and a group is one |
| P11, A11 | **Broken**: a refused wait is skipped | Hold with (b). Clocks go on from the row, as after every stop |
| P12, A12, A18, A21 | Hold: the group runs again on the image of the call | Hold |
| P13, P14, A13, A14, A19 | Not touched | Not touched |
| A15, A16 | Hold: "empty" waits for a sent commit | Hold |
| A17 | **Broken** | Holds with (e) |
| A22 | **Broken** | Holds with (b) and (d) |

In section 3 of the contract, "transactions of its own" are refused, "a whole call is not one transaction" and "no undo" need a sentence each.

## With the other settings

- **Shorter ending, joined wait:** they fit, and only at the commit of the group: the copy that looks ahead starts with the answer to the commit, never with that of a statement inside. A group and the end behind it are one commit (proved, with and without a number). The first group of a call without a row keeps its own end, as now.
- **Reads that are not saved:** a `SELECT` in a group goes through the group's transaction. Sent outside it waits for its own group (`ReadOutside`). The bound on unsaved reads must not cause a save inside a group.
- **Calls that are not saved at all** can have the same groups, without the save. (a), (b), (c), (e) and (g) apply to them too, for the sake of the others.
- **Frames:** the place behind the commit lies inside the kit's `transaction`. Whether a frame can be offered there was not looked at; memory can always be saved.

## For the runner team

- **The server's own queue helps.** Among the calls that are ready, one with an open group should go first: the whole actor waits for it, and its second runs while others compute.
- **Tests, each with the mistake that must turn it red:** the fifteen names in `planted/models.txt` under `group`. Those that the stand-in can show: a kill at every moment of a group; `INSERT OR ROLLBACK` and then another statement; an event, a question, a plan and a wait inside; the computing time used up inside; SIGTERM inside; a numbered call that arrives while a group is open; a deferred foreign key; an undone group, then an event, then a kill.
- **The stand-in** leaves a transaction open in SQLite when its `COMMIT` fails by itself; Rivet's library rolls back (read). That has to be changed before the test of (h) means anything.
- The tools that write journals must know a commit with several writes.

## To be asked of Rivet's engine (Team 3)

1. **A failed `COMMIT` for a deferred foreign key.** What do status, group and code say? Is the transaction over, does the next request of the actor work, and is nothing of it there? Can it be told from a doubt?
2. **`INSERT OR ROLLBACK` in the middle of a transaction,** then another insert, then `COMMIT`. We expect that the second insert is stored alone. If Rivet refuses it, (c) could be relaxed for plain errors.
3. **A transaction that goes over 128 MiB in many small statements:** at which statement does it fail, with which error, or only at the commit? Is the transaction still open after that?
4. **Rivet's time limit:** `rk_sql_begin_transaction` with 2 s and nothing after it. When does it end, what do its handle and the waiting requests of other calls hear, and does the actor go on? Is a commit that was sent just before the limit finished?
5. **The queue of 128:** a transaction held open for one and for three seconds with 200 calls behind it. Does our server get through, or stop the actor?
6. **What else waits for an open transaction:** the repeating job (`rk_cron_every`), its alarm, going to sleep, and Rivet's own saving of the actor. Is any of it lost or late after a group of one second?
7. **Leaving with an open transaction:** does Rivet roll back by itself when the actor is told to stop, and how long does it take to be "empty"?
8. **An old owner with an open transaction:** paused after two of three statements, then the actor moves and it goes on. What do its next read, its rollback and its commit hear? On 3.1.4 and 3.1.5 reads of an old owner fail; not run for reads inside an open transaction.
9. **The connection to the engine breaks** in the middle of a group, before its commit. Is the group gone as a whole, and what does the next statement hear?
10. **The first group of a new actor**, committed before Rivet has stored the start of the actor (the known gap of the first save).
11. **Speed:** ten statements in one group against ten saved statements, and how long a neighbour waits.

## Found on the way

- **A deferred foreign key can stop an actor today,** without any group: a saved call that has a row inserts a child without a parent in a table with `DEFERRABLE INITIALLY DEFERRED`. Its commit is refused each time, and the actor stops after the seventh (`step.c` alone ran; the whole is inferred, not run). (h) cures that too. Question 1 can be run on `main`.
- **128 waiting calls and one slow commit** may do the same today, if the commit takes longer than about 1.6 s (inferred). Question 5 shows it.
- A statement that fails is not saved for a call without a number. If it is the first request and the program ends with the error, its caller hears it without any commit, also from an old owner. It is the story of (d) in small, and exists today (read).

## Not covered

One call with one group, one other call, two servers, two moves, stops or orders to leave, two lost commits. The time limit, cancel, plans, questions and the queue of 128 are arguments from the source, not in the model. In the model an undone group and the commit that saves it are as large as any other. Nothing of this exists yet, so nothing of it ran.
