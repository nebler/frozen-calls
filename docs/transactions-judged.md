# Transactions inside a saved call, judged against the contract

26 December 2026, before anything is built; brought up to what Rivet's engine answered ([RESULTS](../tests/real/RESULTS.md) §35). The wish: a group of statements that the program marks is committed together, in one commit, with the place the call is saved at, so that a stop never leaves half a group. Question: do P1 to P14 and A1 to A22 of the [contract](contract.md) still hold?

Labels: **proved** in [model/group](../model/group/group_tests.blood), a small setting; **read** in our source at 5f3e6cb and in Rivet's library at the commit of `setup.sh`; **ran** by us, with what, "§35" on the engine 3.1.4; **inferred**.

## Answer

**The idea is sound, the simplest version is not.** With the exceptions below no promise is lost (proved for the main ones), and a group of ten statements costs one commit where it costs ten today. The engine allows none of the exceptions to be dropped (§35): (g) had to become stricter, (h) more direct, and (d) is the most important.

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
- **d. A group that was undone is saved too**, in a commit of its own that holds the place behind it and the result "undone". Before that nothing may leave the call. **An old owner notices nothing until it commits**, so this commit is the only thing that finds it out. That holds for every way a group can be undone, also for (h).
- **e. Whoever ends a call rolls back first**: computing time, crash, memory, an answer that is too large, an answer given while a group is open, leaving, a cut. Only then the end is recorded, outside the group.
- **f. With a number the group has the turn** from before its `BEGIN` until its commit is settled. No other commit of the table may be asked for in between.
- **g. Two limits.** *Time:* one second from `BEGIN` to the sending of the commit; at the limit the server rolls back itself, long before Rivet does. *How many wait:* the server lets at most about 100 of an actor's requests stand in Rivet's queue at once and keeps the others in a line of its own. Rivet has room for 128. The rest of the room is for requests that must not stand behind the others: the save of (d), the record of (e), the repeating job. A request that Rivet refuses because its queue is full was certainly not carried out: it is sent again and does not count as a failure of the storage.
- **h. A commit that the database refuses is told to the program at once**, saved as in (d), and does not count as a failure of the storage. How it is recognised stands [below](#a-refusal-or-a-doubt).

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

In the second and third row "insert 3" was stored on its own, without a place, and after a stop it is there twice (`GoesOnAfterAnUndo`). **Through Rivet it is the same** (ran, §35.2): the statement after it is carried out on its own and stays. All three failures come as `core.internal_error`, and the C interface cannot be asked whether the transaction is still there. So the server has to take every failed statement for the end. In the kit a program may catch "key is taken" and go on. `ON CONFLICT` in the statement does the same without an error.

**A rollback that the program asks for (d, A7, A22).**

1. The group reads "none left" and rolls back. Nothing is saved. The call sends the event "sold out".
2. The server stops. Another call adds one.
3. The call goes on from the place before the group, reads "one left" and orders. Two contradicting events are out (`UndoIsNotSaved`).

For a call whose first request is the group it is worse: an old owner reads old data, undoes its group and answers "sold out", and no commit was needed that could have been refused (P9, `OldOwnerSaysNoneLeft`). **The engine does let it** (ran, 3.1.4 and 3.1.5, §35.8): an old owner reads and writes in its open group, rolls back, and even a read *after* that rollback gives old data without an error. Only a commit is refused. That reads of an old owner fail, which other pages lean on, does not hold inside a group and right after one. The save costs one commit for each undone group.

**A second call that writes in between.** Without a number it cannot: Rivet holds it back until the group is over (read; ran for reads, §29). Proved: no change of another call is overwritten, and none sees a group that is not committed. **With a number the server blocks itself (f, P1):**

1. A call opens its group. No commit is on its way, as `decide.c` sees it.
2. A new call arrives. Its accept is sent, and has the turn. Rivet holds it back, because the group is open.
3. The group is ready to commit, and needs the turn. Both wait, until Rivet undoes the group after 60 s (`NeighbourTakesTheTurn`).

**The computing time is used up (e, P1, P8).** The server records the failure, as today, with a statement outside the transaction. That waits for the group, and nobody ends the group: 60 s of silence for the whole actor (`FailureWaitsForItsOwnGroup`). Recorded in the open transaction it would commit half a group (`FailureInTheGroup`). A crash, too much memory and an answer that is too large go the same way. The limit stays what it is: one second for the whole call, not for the group.

**Leaving during the group (e, A17).** Today a call that is in a transaction is not handed on, which is right for a step of a few milliseconds (`too_late`). For a group it can last. Dropping the call is no way out: `drop` releases the handle without a rollback, and the actor is held (`LeavesTheGroupOpen`). Rivet does not roll back when it is told to leave: it waited until the engine's own limit, 7.0 s there (ran, §35.7). With a number, `on_cut` stops nothing while a commit counts as on its way, and with (f) that is the whole group. So the cut has to undo the group, unless its commit has been sent.

**A server stops, or loses the actor.** Nothing of the group is there, and its place is the one before it. An old owner's commit is refused. The next server runs the group again (proved). A committed first group of a new actor was there after a kill right behind the commit, 10 of 10 (ran, §35.10). **A connection that breaks does not end the group**: its commit went through when the connection was back, after 3 s (ran, §35.9), so it needs no rule.

**The commit is in doubt.** The row says it, as for a single statement: the place behind the group, or the one before it. To take the doubt for "done" is wrong (`DoubtIsDone`, the caller hears "ordered" and there is no order). For a first group without a row: no row means that nothing was written, and the caller hears that.

**The database refuses the commit (h, P8, A8).** `DEFERRABLE INITIALLY DEFERRED` begins to mean something with groups: child first, parent later, checked at `COMMIT`. If the parent never comes, `COMMIT` fails, every time. Today's server takes each failed commit for a doubt, reads the row and runs the statements again; after seven it stops the **whole actor**, and the repeating job starts the actor into the same again (`RefusedCommitAgainAndAgain`; ran on the engine without any group, §35.1). The refusal is certain the first time, so the group is undone then and there. But it does not say that the server still has the actor: an old owner that breaks a key hears **the same words** (ran, §35.1). So the refusal is saved before anybody hears of it (`RefusalIsNotSaved`).

**A group that takes long (g).** Rivet undoes a group at its own limit, 60 s by default, and with it **fails every request of the actor that was waiting** (ran, 7 of 7, §35.4). A commit that was sent before that limit is finished. The server's limit has to come first.

**Many calls behind a group (g).** Rivet lets 128 requests of an actor wait and refuses the next one at once, `sqlite.transaction_queue_full`. **One second does not help the 129th:** behind a group of 1 s, 100 waiting statements all worked, and of 200, 72 were refused after 6 ms (ran, §35.5). Today's server takes that for a failing storage and stops the actor after seven tries, also without any group: of 129 calls at the same moment, 25 ms from the engine, none was answered. So the number has to be limited too (`EveryCallAsksAtOnce`), and the limit has to leave room: if it is exactly Rivet's, the save of an undone group is the request that is refused (`NoRoomForTheSave`). Calls with a number ask one at a time (f) and did not reach the limit with 200.

**A group that is too large.** Over 128 MiB every statement still works and only the commit is refused, with `sqlite transaction changes more than 32768 pages`; nothing is stored and the actor goes on (ran, §35.3). That is certain as well. A commit of 100 MiB took 2.0 s, in which the actor stands still, and (g) does not count that time. So the server should count what a group sends and undo it far below 128 MiB; which number is a choice.

### A refusal or a doubt

Told by the error of the commit (ran, §35.1). The metadata is `rk_error_metadata_json`; the message says nothing useful.

| group.code | The metadata | What it is | What the server does |
|---|---|---|---|
| `core.internal_error` | ends with `: FOREIGN KEY constraint failed"}` | refused, certain | (h) |
| `core.internal_error` | names `more than 32768 pages` | refused, certain | (h) |
| `core.internal_error` | ends with `: disk I/O error"}` | an old owner, not stored | a doubt: reads its row, and hears that it is no owner |
| `sqlite.transaction_expired` | `{"timeout_ms":...}` | not stored | cannot happen while (g) comes first; else a doubt |
| `sqlite.remote_indeterminate_result` | `{"operation":"commit"}` | stored or not | a doubt |
| `sqlite.transaction_queue_full` (at `BEGIN`) | | not carried out, certain | again, without counting (g) |
| anything else | | unknown | a doubt |

**Only the end of the text may be compared**, never searched: the actor's key stands in it too, and callers choose that. *Inferred, not run:* with `RUST_BACKTRACE` or `RUST_LIB_BACKTRACE` set, the library may put a backtrace behind the reason. Then the end does not fit and the refusal is a doubt again, which is safe for the data and stops the actor as today. Leave both unset.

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
| a commit that the database refuses | `wall.not_committed`: nothing of the group is there | undone |
| the group is too large | `wall.not_committed` too, or an error at the statement if the server counts for itself | undone |

Whoever asks to **cancel** a numbered call in its group hears "unknown", as today during a commit, for a second at most.

The kit's own rollback after an error (`errdefer`) comes when the group is already undone. It has to be answered, and is the moment at which (d) saves.

## Each promise and assertion

| | The simplest version | With the exceptions |
|---|---|---|
| P1, A1 | **Broken**: the server waits for its own group, or stops the actor | Hold (proved: nobody waits for ever). A group cannot run for longer than its limit, so stops cannot keep it from ending for ever. Nobody is refused behind it (proved, small numbers) |
| P2, P6, A2, A6 | Hold | Hold (one outcome: proved) |
| P3, A3 | **Broken**: half a group after a wait, an event, a failure | Hold (proved) |
| P4, A4 | Hold, and one step is now many statements. The code of the group can run more than once, as all code between two saves | Hold |
| P5, A5 | **Broken** for a call whose first group was undone | Hold with (d) |
| P7, A7 | **Broken**: "sold out" is told, and then it orders | Hold with (d) (proved) |
| P8, A8 | **Broken**: a mistake in one call stops the actor or holds it for 60 s | Hold with (c), (e), (g), (h). "Its earlier writes stay" has to say: those of finished groups |
| P9, A9 | Commits hold: the engine refuses. **An undone first group is broken** | Hold with (d), also though an old owner reads (proved) |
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
- **Tests, each with the mistake that must turn it red:** the seventeen names in `planted/models.txt` under `group`. Those that the stand-in can show: a kill at every moment of a group; `INSERT OR ROLLBACK` and then another statement; an event, a question, a plan and a wait inside; the computing time used up inside; SIGTERM inside; a numbered call that arrives while a group is open; a deferred foreign key, also with its words in the key of the actor; 129, 200 and 1,000 calls behind a group; an undone group, then an event, then a kill.
- **The stand-in for Rivet** (`tests/everypoint/rivet.c`) has to refuse a commit in the engine's words and to have the queue of 128 before the tests of (g) and (h) mean anything. Both are there since `team/stand-in-queue`.
- The tools that write journals must know a commit with several writes.

## What Rivet's engine answered

All of it ran on the engine 3.1.4, with a C server that has no runner in it, one run of each case unless it says more ([RESULTS](../tests/real/RESULTS.md) §35).

| | Question | Answer | For |
|---|---|---|---|
| 1 | A failed `COMMIT` for a deferred key | Can be told from a doubt; Rivet rolls back, the actor goes on. An old owner hears the same | (h), (d) |
| 2 | A statement after `INSERT OR ROLLBACK` | Carried out on its own, and it stays | (c) stays |
| 3 | Over 128 MiB | Only the commit is refused, for certain | (h) |
| 4 | Rivet's own time limit | Comes on time, and everybody who waits hears it too. A commit sent before is finished | (g) stays |
| 5 | 200 calls behind a group | 72 refused at once, whether the group takes 1 s or 3 s | **(g) stricter** |
| 6 | The repeating job | Never lost; about 0.15 s late beside groups of 1 s | nothing to do |
| 7 | Leaving with an open group | Rivet waits for it, up to the engine's limit | (e) stays |
| 8 | An old owner in a group | Reads, writes, rolls back and reads again without an error. Only the commit is refused | **(d) stays, the most important** |
| 9 | The connection breaks | The group is still there after 3 s | nothing to do |
| 10 | The first group of a new actor | 10 of 10 there after a kill behind the commit | nothing to do |
| 11 | Speed, ten statements | One group with one save 10 ms, ten saved statements 54 ms; 5 ms away from the engine 43 and 370 ms. A shared machine: the relation counts | the gain is real |

(b) stays as well: a read of the call outside its own open group waited for it until Rivet's 60 s were over (§35.8).

## Found on the way

- **A deferred foreign key stops an actor today,** without any group (ran on the engine, §35.1, and at the stand-in). (h) cures that too.
- **More than 128 calls of one actor at the same moment stop it today** (ran, §35.5). No slow commit is needed for it. (g) cures that too.
- A statement that fails is not saved for a call without a number. If it is the first request and the program ends with the error, its caller hears it without any commit, also from an old owner. It is the story of (d) in small, and exists today (read).

## Not covered

**The model:** one call with one group, one other call, two servers, two moves, stops or orders to leave, two lost commits. The queue is a model of its own, with room for 4 and 7 calls, one group and one server; time and retries are not in it. The time limit, cancel, plans and questions are arguments from the source. In the model an undone group and the commit that saves it are as large as any other.

**Still only read or inferred:** the way of (f), a numbered call that takes the turn while a group is open; Rivet's own saving of the actor beside a group; a connection that is broken for longer than the 7 s after which the engine moves the actor; the backtrace behind the reason. Nothing ran on Apple's hypervisor. Nothing of the design exists yet, so nothing of it ran.
