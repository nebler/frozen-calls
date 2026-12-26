# A planned call whose time was forgotten

**State: both parts are built, in `runner/` and in `calls/`.**

## The gap

A planned call is a row in the table of calls. A server starts it by a time that it keeps in memory (`t->first` in `calls/calls.c`). If that time is lost, nothing starts the row while the actor lives: the repeating job asks the table for the earliest row, but it used the answer only to choose its own period. With a mistake planted on purpose, 0 of 4 overdue calls started in 90 s on Rivet's engine, though the job came every 5 s ([RESULTS](../tests/real/RESULTS.md), section 22). One way into that state without a planted mistake was found while guard 2 was built ("A new plan during the read", below), and is closed. This is a second way to the same goal, for the ways we have not thought of.

## The change

**In `runner/`:**

- `plan_earliest_is` in `plan.c` gets the answer to "which row is the earliest". It now passes the time to `planned_saved`. If the memory has an earlier time or the same one, nothing happens. If the row is due, the table reads all rows that are due and starts them. If not, it gets its timer back.
- Not for a question that Rivet waits for (`k->reply`): that is a start, which reads the times itself, or the way to sleep.
- `woken` in `dispatch.c` asks at every beat while planning is switched on (`FROZEN_PLANS=1`), also when another call is open and no plan is known. That is one small read for each beat of such an actor.

So a forgotten row starts at the next beat: at most `FROZEN_WAKE_MS` (15 s) later while a call is open, and `FROZEN_SLOW_WAKE_MS` (10 min) if no call is open and nothing else is known to wait.

**In `calls/`:** two things in `planned_came`, below: guard 2, and a new plan during the read.

## Can a call start twice?

A row keeps its state "planned" until its call has saved something. Until then every read finds it, so two guards are needed.

1. **It is running and has saved nothing yet.** `planned_came` skips a number that is in memory (`kept_find`). This guard is there already. It must stay behind the read and not in front of the question: the earliest row may be one that has to stay as it is, under a key that is not here, and a forgotten one may lie behind it.
2. **It ended while the read was on its way.** Rivet keeps no order between two requests. The table can be read before the call's first commit, and the answer can come after its last one, when the call has left the memory. The answer then shows a row that waits, and guard 1 finds nothing. **This was missing.** The gap is not new: it is there whenever a new plan is due at once while another call starts. Asking at each beat makes it likelier.

What such a second start could do: nothing in the database, because every save names the step from which the call started, an open state and the newest life. But an event could go out twice, and the refused save makes the server give the actor up.

**Measured on the engine** (server dae8eec, engine 3.1.4, Linux ARM64, process wall, a test wall; [RESULTS](../tests/real/RESULTS.md) §30, by the engine team): without guard 2 nothing ran twice in the database. But after the refused save the actor's table of calls stayed closed until the job's next beat, and another call that was due began 3.9 s after the late answer instead of at once (one run). With the guard, 48 of 48 calls ran once, and where it was measured, in 3 of 6 runs, the next one began within 0.01 s after the answer. Not run there: a planned call that sends an event, which could go out twice without the guard.

**Guard 2:** count in the table of calls how many commits have taken a row out of the state "planned" (in `committed`, when the row before the commit had `ROW_PLANNED`). `planned_look` remembers the count when it sends the read. If `planned_came` finds another count, it uses nothing of the answer and reads again. This ends, because each repeat needs a planned call that has made progress since. Commits in doubt need nothing: the table is then read anew in a new epoch, and answers of the old one are not used.

**A new plan during the read.** A call plans another one while the rows are being read. The answer can be older than that commit, and then it does not hold the new row. `planned_came` took the time in memory from the answer alone, so the new time was lost, and the row started only when a later beat found it. Now `planned_saved` notes the earliest time that came during a read, and `planned_came` keeps it.

An old answer to the *question* for the earliest row needs no guard. It brings only a time, and the rows are read afresh after it.

## Tests

In `tests/calls/run.py later`, against the stand-in:

- `forgotten`: the first answer with rows that are due comes back empty, and everything the server knows about plans is wiped (`FORGET=1` in the stand-in). Both planned calls must start, once, within one period of the job. Red without the change, 16 of 16 stories.
- `forgotten, one open`: the same beside a call that waits for 200 s.
- Planted: the answer is not passed on; the job does not ask beside an open call.
- The planted mistake "a later plan pushes back the one that is due" no longer shows alone: the job asks after every plan and brings the earlier time back (4,479 stories, 0 wrong). The test now takes out both, and a due call waits while others are planned.

- `answer late`: the rows that are due are read at once, and the answer comes when one of these calls has ended, or 50 or 150 ms later (`ANSWERLATE` in the stand-in). Each planned call runs once, the server keeps the actor, and what was planned meanwhile starts on time. Without the two things in `planned_came`: 79 of 108 stories go wrong, in 27 the server gives the actor up, in 70 a call is forgotten until the next beat.
- Planted: guard 2 taken out; the time that came during the read is not kept.

On the engine: the case of section 22 with the same planted mistake. All 4 calls must start, none twice.
