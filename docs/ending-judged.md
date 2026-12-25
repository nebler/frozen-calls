# The shorter ending, judged against the contract

25 December 2026. `FROZEN_JOIN_END=1` records the end of a call in the commit of its last write (branch `measure/join-end`, 40234c2; its own page there is `docs/ending.md`). Question: do A1 to A22 of the [contract](contract.md) still hold? Labels: **proved** in [model/ending](../model/ending/ending_tests.blood), a small setting; **read** in the source at 40234c2; **ran** by somebody else, with the place.

**Answer: yes, on engine 3.1.4.** No assertion breaks. One defect should be repaired before it is switched on together with planned calls (below), and one property of the engine now carries more than before.

## The three moments

| Moment | What happens | Holds |
|---|---|---|
| A stop between the last write and the answer | Write and end are there, or neither. If both are, nothing goes on after the restart. The caller hears "unknown", as before | proved; killed at every moment in `tests/everypoint` on that branch (read, not run here) |
| The actor moves at that point | The new owner finds the call ended, or finds the row and runs the last write again. The old commit is refused | proved |
| An old owner still answers | If its commit happened, its answer is the recorded one. If it does not know, it reads the row; on engine 3.1.4 that read fails (ran, [RESULTS](../tests/real/RESULTS.md) §2), so it says "unknown" | proved, **with that assumption** |

## What it rests on

For a call without a number the server decides after a doubtful commit: "the row is gone, only my commit deletes it, so it happened". After a move that is not so: the new owner deletes it too. The shortest story, if an old owner could read (`OldOwnerReads`, 10 steps):

1. Server A sends the last write with the end. The commit never arrives, and A does not know that.
2. The actor moves to B. Another call changes the data.
3. B runs the last write again, gets another answer from the database, and ends the call.
4. A reads, finds no row, and tells its caller the answer it had kept. **It is not the recorded one (A5).**

Before, the same read gave the error `wall.lost`, which was wrong too, but not a wrong answer. Two ways to be safe without the assumption, neither needed on 3.1.4:

- Read the number of the actor's life together with the row, and say "unknown" if it is not one's own (proved). `calls/` keeps such a number in `_life`. If an old owner reads its own old copy instead, it still sees the row, and its next commit is refused.
- Repeat the run of RESULTS §2 for every new version of the engine. Row 2 of [rivet-assumptions.md](rivet-assumptions.md) should name A5 for this.

Calls with a number do not need it: their row stays and holds the outcome, so whoever reads it tells the recorded one (proved, also with an old owner that may read).

## A defect: a planned call can start late (read, not run)

If the last write of a call without a number **plans another call**, and the reply of that commit is lost although it happened, nobody is told of the new row. `step` in `runner/dispatch.c` calls `planned_now` only if the row was read back; with the shorter ending there is no row any more. `calls/planned.h` asks for it "also after a commit in doubt".

- **Effect:** the table's own timer does not know the row, and the job is not moved nearer. The call is not lost: the job stays, and its next beat reads the table. So it starts late by up to one usual period, 15 s (inferred). No assertion sets a limit for that, but the longer ending does not have it.
- **Repair:** in that condition, also for `AT_READ_BACK` when `x.act == DO_END`.
- **Why no test finds it:** the test program writes once more after it has planned (`plan`, `soon` in `tests/everypoint/guest.c`), so the plan is never its last write. A test needs an action that ends right after planning, with `FAIL=commit:N:after`.

## The exceptions

| Agreed | Verdict |
|---|---|
| A call with exactly one write keeps its separate commit | **Not needed for the contract.** Without a row before, a doubtful commit can only be told as "unknown", and that is allowed (A7; proved, `one write`). What must not be done is to take "no row" for "done" (planted `NoRowIsDone`). Keeping two commits buys a certain answer; it is a choice, and it costs one commit of two. It is right only for calls **without** a number: with one, the accepted row is there before the first write, and `calls/` joins already |
| With a number, the table may hold the answer back until the wait is over | **Right, and enough by itself**, if it holds the answer back for everybody |
| A second caller may hear the recorded end up to 100 ms early after a restart or a move | **Not needed.** Write into the row when the wait is over, in the same commit, and let every server hold the answer until then (proved, `with a number`). Without that the exception is needed (planted `RecordedEndIsToldAtOnce`). Clocks of two servers can differ, so "early" is then only as good as they are, like every wait (A11 speaks of the waking server's clock) |

The last two are about something that is not built: at 40234c2 `calls/` joins an end only if the call answers without any wait (read, `place_ahead`). As it is, **A11 needs no exception at all**. In the runner, where short waits are joined, nobody else can ask for the call, and its caller hears after the wait (read; planted `TellsBeforeTheWait`).

## Each assertion

| | Verdict |
|---|---|
| A1 | Holds: every call with a row ends (proved). A planned call can be late, see above |
| A2, A3, A4 | Hold: one commit for the last step and the end, so neither is there twice or alone (proved; planted `EndBeforeTheWrite`). The copy that looks ahead sends nothing outside, and its answer is the one that is told: the last part does not run a second time (read) |
| A5, A6 | Hold with the assumption above (proved; planted `TellsBeforeTheCommit`, `DoubtIsDone`) |
| A7, A8 | Hold: doubt is never told as a failure (proved; planted `DoubtIsLost`). An end with an error is not joined without a number (read) and is recorded together with the write with one (read) |
| A9 | As before: the engine refuses old commits |
| A10, A20 | Not touched: only calls with a number ask others or are asked, and their rows stay |
| A11 | Holds, see above. A program that asks for the time after its last write is not joined (read) |
| A12, A18, A21 | Hold: the copy runs on the image of the call, and the joined commit is one more commit of that image (read) |
| A13, A14 | Not touched |
| A15, A16 | Hold: a call whose end is recorded is still counted as here until its caller has heard it (read) |
| A17 | Leaving can take up to 100 ms longer: an ended call is not handed on during its last short wait (read). Count that into a limit |
| A19 | Not touched: a successor is made in a commit of its own |
| A22 | Holds: an event after the last write is a step of its own, so such an end is not joined (read) |

## Not covered

The model has one call, two servers, two moves or stops and two lost replies. The runner's code was read, not run: its tests need a Mac. The shared checker has not judged a history of the real engine with this setting on, for calls without a number.
