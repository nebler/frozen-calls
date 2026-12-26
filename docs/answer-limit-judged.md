# A limit on how long Rivet's answer may take, judged against the contract

26 December 2026, before anything is built. The wish: no request of ours waits for ever for an answer of Rivet's library ([story 6](rivet-errors.md)). After a limit the server acts, although the request may have been carried out, may still be carried out, and may still be answered. Question: what may it do then, so that P1 to P14 and A1 to A22 of the [contract](contract.md) hold?

Labels: **proved** in [model/limit](../model/limit/limit_tests.blood), a small setting: one call with two writes, up to two limits and one lost answer. **Read** in our source at d56521e and in Rivet's library at `cfa0e60`. **Ran** where a source is named. **Inferred**: everything else that is marked so. No limit has been built, only what an actor leaves behind at its end ([the late answer](#the-late-answer)); a rough patch was tried in a copy, see [the test bed](#for-the-teams-that-build-it).

## Answer

**One rule for every request to the database and to the repeating job: at the limit the actor stops, and its next start reads what is true.** It is the only choice that is safe for every kind of request, in whatever order Rivet carries them out (proved), and it needs one piece of code instead of eight. Its price is a start of the actor. On the engine a lost request to the storage brings an error after 30 s, not silence ([below](#what-the-engine-showed)); an answer lost inside Rivet's library has not been seen there.

Six things have to be right:

- **a. The clock does not count from the sending.** A `BEGIN` may rightly stand behind 63 others for minutes. It counts from the last answer to a request that stood *before* it ([below](#the-clock)).
- **b. The limit is 120 s**, and never below Rivet's limit for a transaction plus 30 s.
- **c. Nobody is told "failed".** The callers hear "unknown", the program hears nothing: its computer is let go, and it goes on from its saved place after the start.
- **d. A late answer changes nothing** except that it frees what was kept for it.
- **e. What the request held is given back at the limit**, not at the answer: the place among the 64, the computer, the region that keeps the actor awake. The small record itself has to stay, because Rivet still has its address.
- **f. The stop itself needs a limit**, because its end is also only an answer.

Today's behaviour, no limit, breaks P1 and A1 (planted `NoLimit`; ran in the stand-in, story 6).

## What the server could do instead

| At the limit | Safe for | Breaks elsewhere | How we know |
|---|---|---|---|
| **Stop the actor** | everything | nothing; rests on Rivet closing the old database handle, and on the engine refusing old commits ([rivet-assumptions.md](rivet-assumptions.md), rows 1 and 2) | proved, with and without a number |
| A new life of the number table, as `failed` does after a doubt | calls with a number: each of their changes names its step and its life, so a late one changes nothing | calls without a number: their row is simply replaced, there is no guard | proved, in any order |
| The same request again | calls with a number, for the same reason | without a number: **the write is there twice**, P3, A3 | proved; planted `WriteAgain` |
| The save of a wait again (no write in it) | without a number only if Rivet keeps the order of requests | otherwise the old place arrives last and lies over a newer one: the call repeats steps, **P3, P4, A3, A4** | proved with order; planted `SaveAgainOutOfOrder` |
| Read the row, then go on | the same condition | the read overtakes the write, the call writes again: **P3, A3** | proved with order; planted `ReadOvertakesTheWrite` |
| Tell the program that the statement failed | nothing | the write is there or still comes: **P7, A7**, and P3 for what the program does next | planted `TellsFailed` |
| End the one call | reads for a caller | the call was accepted and has no outcome: **P1, A1**. Recording a failure is a write too, and stands in the same silent queue | inferred |

Rivet promises no order between two requests, and once it was seen otherwise: of 20 pairs of job changes one was carried out the other way round ([RESULTS](../tests/real/RESULTS.md) §15). So the choices that need the order are out.

For calls with a number the new life would do and would spare the start. Not worth it at first: the step from doubt to new life is itself a request that can stay without an answer, so the stop is needed anyway.

## Each kind of request

"Now" is what the request may have done when the limit comes.

| Request | Now | At the limit | The caller hears | The program |
|---|---|---|---|---|
| **Begin** | Nothing of ours is written. If only the answer is lost, Rivet holds the transaction open until its own 60 s are over, and everybody behind it hears `transaction_expired` (read) | stop. (Asking again would be safe here: nothing was written. An exception of its own is not worth it) | unknown | goes on from its place |
| **Statement inside our transaction** | Written in the open transaction at most; that can no longer commit without us | stop | unknown | runs the step again |
| **Statement without a transaction** (a call that has saved nothing) | **Written or not, and no row says which** | stop. Never again, never "failed" | unknown. The call is over; that is what "unknown" is for | ends |
| **Commit, save of a place** | Done, not done, or done later | stop | unknown | goes on from whichever place is in the row |
| **Accept, end of a numbered call** | the same | stop | unknown; the same number again hears the recorded outcome | the same |
| **Change of the repeating job** | the same, and **a late `DELETE` can hit the job of the next call** | stop, before any new call relies on a job. Without it a call is open and nothing wakes its actor: P1, A1 (planted `LateDeleteAfterANewJob`) | unknown | the same |
| **Event** | sent, or lost: Rivet never tells | nothing to limit: the function returns at once. The save before it is a commit like any other | | |
| **Request to another actor** | accepted there or not; the receiver knows the number | nothing new: 15 s or 60 s for each attempt, then the same number again until the call's deadline (read, `calls/post.c`) | | |
| **Fetching an answer**, a look at a number | only a read | tell this caller "unknown" at once, then stop like the rest | unknown | not touched |
| **Cancel** | recorded or not | stop | unknown, never "cancelled" | |
| **Thanks, sweeping, looking for planned calls** | done or not, both harmless | stop too. Harmless as data, but the waiting request keeps the actor from sleeping and from leaving (read: `a->calls`) | nobody waits | |
| **Rollback** | the transaction ends by itself after 60 s | we do not wait for most. Where we do: stop | | |
| **The start** (tables, `_life`, rows) | anything; all of it can be repeated | leave it to Rivet, which gives up a start after 30 s (read). `stop` is refused at that time (`actor.starting`) | Rivet's error | not started |

## The stories

**Asked again (P3).** A call without a number adds one to a counter and saves. The commit is done, its answer is lost. The server sends the group again: two are there. With a number the second one finds another step in the row and changes nothing.

**The read that was faster (P3).** The commit is slow and the limit comes. The server reads the row: the old place, so "it was not done". It sends the write again. Now both are carried out.

**The old place that came last (P3, P4).** A call waits, and the save of the wait gets no answer. The server saves it again, hears "done", goes on and writes. Then the first save arrives and puts the row back to the wait. After the next stop the call writes a second time.

**"Failed" that was not (P7).** The program hears an error for its `INSERT`, and tells the caller "not ordered". The order is there.

**The late `DELETE` (P1).** The last call has ended, and its job is being deleted: no answer. A new call comes and sets the job; that is answered, and the call starts. Now the `DELETE` is carried out. The server stops, and nobody wakes the actor. Stopping helps because the new life sets its own job *after* the handle of the old one is closed.

**The answer from the life before (P3).** The save of a wait gets no answer, and the actor stops. The new life reads the row, which has that save, and sends the next write. The write is done. Now the late answer to the *save* arrives and is taken for the answer to the write: the call believes that it stands right behind the wait, and writes again (planted `LateAnswerCounts`).

## The late answer

| It finds | It does |
|---|---|
| the call let go, the actor still here | frees the record. A late `BEGIN` that worked is rolled back and its handle released |
| the actor ended, or a new life of it on this server | frees the record, and with the last one the small rest of its own actor. It must not look at the new life: that is another one |
| the place among the 64 | given back at the limit already. **Not a second time**, or 65 are let through |
| a numbered request of an older epoch | ignored, as today |
| that its request failed | nothing. The next start has read the row |

Most of that existed (read): `drop` marks a call whose request is under way as `dead`, and `completed_one` then rolls back and lets go; `calls/` compares the epoch. Three things did not fit. **The first two are built, for an actor that has ended;** the limit itself is not:

1. `drop` returned **before** it released the region that keeps the actor awake, the transaction and the computer. With an answer that never came they stayed for ever. *Now they go at once.* Only the transaction of an actor that goes on still waits for the answer, because it is rolled back then; at the limit it has to go too.
2. `actor_gone` waited until no call was left. With a lost answer the actor's memory and its handle stayed for ever, though it had ended. *Now the handle and nearly all memory go at its end, and the actor is no longer found under its handle.* A small rest stays, and the record points to it: `calls/` compares the epoch there, so its late answers need no rule of their own. This helps only where the end is reported.
3. The record of an answer that never comes is lost memory, some hundred bytes each. That is right: freeing it would let a late answer write into somebody else's memory. Count them in the log. *Done for actors that have ended:* when the server ends, it prints how many of them still miss an answer, if there are any.

**After the limit the server must not send a request for this life of the actor any more**, except the stop.

## The clock

Rivet serves an actor's transactions one after the other, first come first served, and a `BEGIN` has **no time limit while it waits** (read). We let 64 of them ask at once. If each takes 3 s, the last one waits for more than three minutes and nothing is wrong.

| The clock of a request starts again at | Result |
|---|---|
| nothing (it counts from the sending) | stops healthy actors when they are busy (planted `ClockFromTheSending`) |
| any answer | the lost answer is never noticed as long as others get theirs (planted `AnyAnswerSetsItBack`) |
| **an answer to a request that stood before it** | no false alarm as long as each single request is faster than the limit, and a lost answer is noticed one limit after its turn (both proved, up to four waiting) |

"Before it" means: sent earlier. Every answer inside a transaction counts for all whose request was sent after that transaction's `BEGIN`. In code: each request gets a number when it is sent, a transaction keeps the number of its `BEGIN`, and an answer with number *n* sets back the clock of every waiting request with a number above *n*.

**Changes of the job are the exception.** One change consists of several statements, and each of them queues anew, also behind requests that were sent later (read). For them take the age since the sending and a limit of 300 s. That is a choice, not a measurement; a false alarm costs one start.

Checking once a second is enough. The clock must be the one that nobody sets. After a pause of the whole process (a laptop that slept) all limits seem to be over at once: when the server notices that its own beat was late by more than a few seconds, it should start all clocks again (inferred).

## The value

| Rivet's limits, all read unless noted | |
|---|---|
| one request to the engine (a page, a commit) | 30 s, then an **error**, not silence |
| a transaction, from its `BEGIN` | 60 s. An operation that is running then is finished first, so up to about 90 s |
| waiting for the turn | none |
| an action | 60 s by default; then the caller hears `action_timed_out` and the call goes on |
| the engine gives up a server | 40 s without a sign of life, and about 5 s more |
| a start | 30 s |
| a stop | 15 s for the actor to finish, then it is torn down; 5 s to close the database. If an action is still open then, **the end is never reported** (ran) |

- **120 s** = 60 s for a transaction in front whose answer was lost, 30 s for a commit still running at that moment, 30 s in reserve. If the limit for a transaction is raised, ours has to follow: it is that limit plus 60 s.
- **Below 90 s it would stop healthy actors**: a request behind a transaction that just reaches Rivet's own limit has to wait that long.
- **A healthy but busy engine:** statements waited 28 to 59 s through a broken connection and then worked (ran, by the engine team, 3.1.4). That is below the limit and above every limit of 30 s that looks tempting.
- **An engine that is away gives errors, not silence** (ran, [below](#what-the-engine-showed)): everything was answered within 58 s, less than half the limit. So the limit should not fire for all actors at once in an outage.
- **One statement can rightly take longer:** each page it reads has its own 30 s, and there is no limit for the whole. Outside a transaction a statement that reads thousands of pages from a slow engine could reach 120 s. It would be stopped, run again and be stopped again. Such a call is far beyond the action's time, but its actor starts again and again. So the log line must name the request and its age.
- **Callers rarely see the limit.** With the default of 60 s for an action they have heard Rivet's own error before. The limit is for the calls that go on without a caller, and for those behind them.
- **A server that leaves** has less time than 120 s. When its time to finish is over, whatever has no answer is treated as if its limit had come. That is allowed: a limit that comes too early is safe at every moment (proved). Without it the lost answer keeps the actor here until the whole server ends at `FROZEN_LEAVE_MS` (read), against the spirit of A17.

## The stop, and when it is not answered

1. Tell all who wait at this actor "unknown". Take no new requests.
2. `rk_actor_ctx_stop_with_error`. **Look at what it says**: with `actor.starting`, ask again after a second (story 11).
3. Rivet reports the end of the actor. That is a completion too. If one was lost because the queue was full, this one can be lost as well, although a tenth of the queue is kept for such messages (read).
4. **A new start of the same actor counts as the end of the old one**, whatever its clock says. On the engine the new life began on the same server 16.1 s after the stop, beside an action of the old one, and no end was ever reported. So the second life is the usual sign, and the 60 s are for the case that the actor starts elsewhere or not at all.
5. If neither the end nor a new start comes within **60 s**, let go of the actor here: no request of it is sent any more, its records stay. Print it. Do not end the process: other actors are well. With a held connection Rivet's own message to stop came only after 37 to 40 s, and 15 s to finish follow, so the end can still come after our 60 s. That is harmless if a late end finds nothing to do, and it has to.

**At the limit, answer the callers before asking for the stop.** Rivet does not report the end if an *action* is still open after 15 s. With every caller told "unknown" and the regions given back, no action is open, and the end should come at once. That is inferred, see question 8.

**The old life must be told apart by its handle, never by the actor's name or id**: for a while both lives exist in this process, with the same id. Requests of the old one must not count against the 64 places of the new one, and its late answers must not reach it.

**This needs no fault.** A call that may run for longer than Rivet's 15 s after a stop is enough: one without `DURABLE` that runs on, or a saved one with `FROZEN_FINISH_MS` above 15,000. Before the rule of point 4 the old life then stayed in the server's memory for good, and a call in it went on until its next request was refused. Nothing was written twice (ran in the stand-in; Rivet closes the old database, read). **So this rule is built, before any limit.** It helps where the actor starts again on the same server; elsewhere the 60 s of point 5 are still needed.

If this happens at several actors within minutes, Rivet's library is the likely cause and only a new process helps. The server should then say so in one clear line. Whether it should leave by itself is a decision for later, with a real case at hand.

## Each promise and assertion

| | With "stop the actor" |
|---|---|
| P1, A1 | Hold, and only now: a lost answer no longer blocks (proved). Later by the limit and one start. A request that is lost *every time* would stop the actor without end, as every failure of the storage does |
| P2, A2 | Hold: the outcome is in the row, and the start reads it (proved: no call ends twice) |
| P3, P4, A3, A4 | Hold (proved), on Rivet's closed handle and the engine's refusal |
| P5, A5 | Hold: nothing is told at the limit except "unknown" |
| P6, A6 | Hold for numbers. Nothing changes without one |
| P7, A7 | Hold. Also for a call that had saved nothing: its write may be there, and "unknown" says so |
| P8, A8 | The limit is no failure of the call and is not recorded as one. **The neighbours feel it**: their callers hear "unknown", their calls go on. Without the limit they stood still |
| P9, A9 | As before: the engine refuses the old life |
| P10, A10, A20, A22 | Hold: a request to the outside was saved before with its number, and is sent again with it |
| P11, A11 | Hold: a wait can become longer, never shorter |
| P12, P13, A12, A13, A18, A19, A21 | Not touched: the next start asks the same questions as any other |
| P14, A14 | Not touched. A damaged row is found by an answer, not by silence |
| A15, A16 | Hold only if a late answer writes nothing about an actor that has ended |
| A17 | Holds if the time to leave also ends the waiting, see above. Today it rests on the end of the whole server |

## For the teams that build it

**Settings:** `FROZEN_ANSWER_MS`, 120,000 by default, at least 90,000 outside of tests. The other two times (300 s for the job, 60 s for the stop) need no setting, but tests have to be able to shorten all three.

**One place for all requests.** Runner and `calls/` hand every request to the library with an address. A small header in front of it (number, time, kind, actor, "given up") is enough for the clock, for the late answer and for the log.

**The log line:** the actor, the kind, the age, how many requests stand before it, how many have been given up since the server started.

**The test bed is there** (`tests/everypoint`, Linux for ARM64). The stand-in has five new switches, explained at the top of `rivet.c`:

| Switch | What it does |
|---|---|
| `FAIL=kind:n:late`, `LATE_MS` | the request is carried out now, its answer comes later (300 s), also after the end of the actor |
| `FAIL=kind:n:held`, `HELD_MS` | the request is carried out only later, and what was sent after it goes first. If the actor ends before that: never |
| `NOEND=n` | the first n ends of the actor are not reported. The next life starts beside the old one |
| `STOP=n`, `GRACE` | only this actor is told to stop. If it has not finished after 15 s, the next life starts beside it and the end is never reported, as on the engine |
| a lost or late `BEGIN` | holds up all others for 60 s, then they hear `transaction_expired`, as the engine does (§35.4) |

A life whose end was not reported can still ask; it hears `sqlite.closed`, as Rivet's closed database says (read).

`rivet_errors.py` has 17 stories with them. "Today" is what the server does with the repairs of c15282d. "Stops" is a rough patch that stops the actor after 120 s, tried in a copy and only for calls without a number. "Asks again" is the same patch, but wrong on purpose.

| Story | Today | Stops | Asks again |
|---|---|---|---|
| a commit whose answer is five minutes late; also with a number | the caller waits for 300 s | right | caught by the address checker: the late answer finds a call that is gone |
| a commit that is carried out five minutes late; also with a number | the same | right | caught in the same way |
| a first statement whose answer is late | the same | right | caught: the write is there twice |
| a begin whose answer is late | one call waits for 300 s, its neighbour for 60 s | right | caught in the same way |
| the job is deleted five minutes late | the next call waits for 300 s | right | still waits: the patch does not reach it |
| 64 answers that never come | **the actor is blocked for good** for every call without a number | right | right |
| a server leaves while an answer is missing; also with a number | it stays until Rivet cuts it off after 15 s | still wrong: the patch has no rule for leaving | still wrong |
| the end of the actor is not reported; also with a number | was wrong, see below; **right now** | still wrong | still wrong |
| **a new life starts beside a busy one** (no fault, `FROZEN_FINISH_MS=60000`) | the same: **right now** | still wrong | still wrong |
| a late answer to a life beside the new one; also with a number | **right today** | right | right |
| a late answer to a life that is over; also with a number | **right today** | right | right |

A story that is repaired says "right"; then its note in the file has to change. Both "with a number" stories of the first two rows stay "wrong" with the rough patch, because it leaves `calls/` alone.

**An end that is not reported (repaired).** The new life started and did all the work, but the calls of the old one lived on in the server. Each woke at its time and sent its requests into a life that was over. Rivet refused them, so nothing was written twice; after seven tries the old life asked to be stopped. **The repair needs no clock:** when an actor starts here that this server still has, the old one has ended. The start says so as surely as the missing report (the engine starts the new life here while the old one still has an action, [below](#what-the-engine-showed); both have the same `actor_id`). The server finds the old life by that ID, tells its callers "unknown", gives back what it held and prints one line. An end that is reported after all finds nothing to do.

Not written yet, each a test that the repair needs: other calls that go on all the time while one answer is missing (the clock that any answer sets back); 64 `BEGIN`s each just below the limit (the clock from the sending); 100 lost answers and then 64 calls at once with `QUEUE=64`, where "queue full" in the log shows a place that was given back twice. All three can be written with the switches above, but only against a real limit.

**Order of work:** first items 1 and 2 of [the late answer](#the-late-answer), which are right without any limit (done); then the clock with only the log line; then the stop. The second step shows on real engines whether the clock gives false alarms, before it can hurt anybody.

## What the engine showed

By the engine team, Rivet 3.1.4 with its default limits, Rivet's library alone without our server, one run for each case. These were questions 1 and 4.

| Case | Seen |
|---|---|
| Write and commit, the request lost, then `stop_with_error` | "told to stop" at once, **no end in 145 s** |
| A healthy connection, a stop, an action that is busy for 40 s | **no end**; a new life on the same server at 16.1 s, beside the old action |
| The same, idle or busy for 5 s | the end at once, or with the end of the action |
| A stop while the connection is held | "told to stop" itself only after 37 to 40 s |
| A request that hangs | its answer always came, after 30 s |
| The connection held for 100 s: a write, a commit, a change of the job | after 30 s, `remote_indeterminate_result` |
| … a `BEGIN` behind that commit | after 29.8 s, `sqlite.closed` |
| … statements behind an open transaction | after up to 58 s, `transaction_expired` |

Why no end comes (read): when the 15 s are over, the library aborts the very task that would send the message.

So **120 s stand**, and the second limit is needed, with a new life beside the old one as the normal case.

## Questions for the engine team

1 and 4 are answered above.

- **2.** Can a request that was sent later be carried out before an earlier one of the same actor: two statements without a transaction, and a `BEGIN` against a statement?
- **3.** 64 calls of an actor at once, commits slowed to 1 s: how long does the last `BEGIN` wait, and does the clock above stay quiet? The same through a connection that breaks for 30 s.
- **5.** A server that does not drain its queue of 4,096 completions for a while: which completions are missing afterwards? Is the end of the actor among them?
- **6.** Job `DELETE` and `SET` directly after each other, 1,000 times, with a stop in between: is the job always there after the next start?
- **7.** After `stop_with_error`, how long until the actor runs again, the first time and the tenth time in a row? Read: pauses of 1 s that grow to 30 s.
- **8.** The first case of [what the engine showed](#what-the-engine-showed) once more, but the action is answered before `stop_with_error`: is the end reported then, although the database request still hangs?

An answer other than expected changes this: to 6, the rule for the job; to 8, how often the 60 s are needed. The answer to 2 can only make more allowed, never less.
