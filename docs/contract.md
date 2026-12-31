# The contract, and how each promise is judged

24 December 2026. This is the target. "Today" says what the prototype does. Labels: **ran**, **read**, **inferred**.

## 1. Terms

- **Call**: one request to an actor, named by a **call number** that the caller chooses. This is an *idempotency key*: sending it again does not do the work again.
- **Accepted**: the call's number, input and first place are committed in the actor's database.
- **Save**: one database transaction that holds the call's write and its new place in the code.
- **Outcome**: the one final record of a call: an answer, or a failure with its reason.
- **Owner**: the server that may commit for an actor now. A server that still thinks so but no longer is, is a **stale owner**. Refusing its commits is **fencing**.
- **Unknown result**: a commit or a call whose reply never came. It may have happened. It is not a failure.

**The short version.** Each saved step takes effect exactly once. Code between two saves may run more than once. An accepted call gets exactly one outcome. We never say "your code runs exactly once", because it does not.

## 2. What we promise

"Today" is `main` on 26 December 2026, 90acb65. Its server is that of bb43c74 with the shorter ending added, which is off unless `FROZEN_JOIN_END=1`. **Stand-in** is a small program in place of Rivet; a name in it is a test of `tests/everypoint/faults.py`, and `run.py` with a mode is `tests/calls/run.py` (`run.py retry`: `tests/everypoint/run.py`). **Engine** is Rivet's engine 3.1.4, § a section of [tests/real/RESULTS.md](../tests/real/RESULTS.md). **Of the engine runs, only §23 to §26 and the entries that name bb43c74 or 14eecd7 are of this server, before the shorter ending came in.** The others were made with earlier commits, named here or there. §23 ran on a Mac behind Apple's hypervisor and on Linux behind the process wall, which is a test wall; §24 to §26 on Linux behind the process wall only.

| # | Promise | Today |
|---|---|---|
| P1 | **Accepted calls end.** Once servers run and storage answers, every accepted call reaches an outcome, even if nobody asks again. | **Mostly.** The repeating job wakes the actor without a visitor. Stand-in: `run.py nobody`. Engine: 4 of 4 with each setting of `FROZEN_WAKE_MS` (§0), and the random faults (§5); with bb43c74 no planned call was stranded by a kill, also with the actors asleep (§23). **Known gap, by default:** a server that dies before the engine has the actor's alarm strands the call until a visit (engine, provoked: 8 of 8, §0). Without provoking it, under heavy load: kills at an actor's first save or first wait stranded 13 of 41 calls, up to 3.2 s after Rivet had confirmed the job; with less load 0 of 45, and with `FROZEN_ALARM_STORED=1` under heavy load 0 of 128 (engine, §32; that the alarm is the cause is inferred from that, the message was not watched). Two settings close it: `FROZEN_ALARM_STORED=1`, which needs a patch to Rivet's library (engine, 43 of 43 points, §13), and for calls with a number `FROZEN_WATCHER=1` with a key (engine, §0 and §10). A call whose program image is missing, or whose key is, waits until it is there again; so does one that a build before today's cannot judge (§24) |
| P2 | **One outcome.** A call number has at most one outcome, and it never changes while it is kept. | **Yes for a call with a number**, no setting needed. The outcome is kept for 7 days. Stand-in: `run.py again`, `stops`, `twins`. Engine: 42 of 42 runs on two servers (d8c9051, `tools/pool/README.md`); with bb43c74 every call ended once in 10 of 10 runs with events (§25) and in 12 of 12 where two versions take turns (§24). A call without a number has no kept outcome; only its failure after a write is recorded |
| P3 | **Write and place together.** After any stop, a write is in the database if and only if the saved place is after it. | **Yes.** Stand-in: a stop at every moment, 1,862 stories, 0 wrong (`tests/everypoint/run.py`, 9eb3702, Linux); with a number `run.py stops`. Engine: kills, pauses and splits at random moments (§5); with bb43c74 kills at 25 points of a planning and a planned call, 75 of 75 on each wall (§23). Loss of power was not run. For a call without a number it needs `DURABLE=1`, like every promise about saved calls here |
| P4 | **Continue, not restart.** A stopped call goes on from its last save with the same local variables. | **Yes**, as P3 |
| P5 | **Told means recorded.** No caller hears an answer or a failure before that outcome is committed. | **Yes for calls with a number, and for the end of a call that has saved something.** Stand-in: `run.py told`, `nobody hears of an end that is not committed`. Engine: A5 is judged in every run of the lab since the split server, none broke it (§0). A call without a number that never wrote leaves no record, so its caller hears something that is recorded nowhere |
| P6 | **Repeats are safe.** Same number and same input: the same outcome, for as long as outcomes are kept. Same number and other input: an error, nothing runs. | **Yes for a call with a number**, for 7 days; after that the number is refused as `gone` and nothing runs. Stand-in: `run.py repeat`, `other`, `kept`. Engine: the same number again, and another input under it (`outcomes.py`, d8c9051, `tools/pool/README.md`); the end of the 7 days with the servers' clock set ahead, no days passed: the kept outcome after 6 days, `gone` after 8, 24 of 24, and nothing ran again (14eecd7, §26). Without a number a repeat runs again: wrong in 84 of 111 (`run.py retry`) |
| P7 | **Not knowing is said.** A lost connection or a time limit gives "unknown, ask again with this number", never "failed". | **Yes for a call with a number whose caller asks for values, as `calls/client.mjs` does**: whatever is not a recorded outcome means "ask again". Stand-in: `run.py lost`, `told`. Engine: paused servers, no caller heard "failed" for a call that went on (§0). Without a number the caller hears `wall.unknown` and can only look at the data |
| P8 | **A failure stays in its call.** A bug, too much computing or too much memory ends that call with a recorded failure. Its earlier writes stay. Other calls are unaffected. | **Yes for a bug, an error of the author and too much computing.** With a number the failure is always recorded, without one only after a first write. Stand-in: `run.py fails`, `a call that fails after a write is recorded`. Engine: one error and one crash (`outcomes.py`, d8c9051), one crash among 3,072 calls (§14); too much computing, 6 of 6 runs with and without a number: the call ended after 1.4 s with a recorded failure, its write stayed, and neighbours were answered within 19 ms (14eecd7, §26). Where processors are short neighbours wait: up to 3 s with eight such calls on one and a half processors. **Too much memory: not checked** by a test of its own |
| P9 | **One owner counts.** With two servers that both believe they own an actor, only one can commit; the other's work leaves no trace and reaches no caller. | **Rests on Rivet**, there is no guard of our own between servers. Engine: held in every order of events that was run, also where the engine itself had to refuse (§2, §12), and with bb43c74 when two living servers both had the actor: the counter was right in 12 of 12 runs (§25). The stand-in has no second owner that writes |
| P10 | **Calls between actors.** The receiver runs a request once per number; the sender gets that one outcome. | **Yes with `FROZEN_ASKS=1` and a key**, off by default, and only from a call that has a number itself. Stand-in: `tests/calls/between.py`. Engine: 72 kills around saves and 8 wrong notices, every order done once (80f49eb, §11) |
| P11 | **Waits.** A wait never ends before its time on the clock of the server that wakes it. Elapsed time inside a call never goes backwards. | **Yes.** Stand-in: `a wait of 25 hours ...`, `the clock never runs backwards`, `run.py clock`. Engine: no wait ended early in the judged runs (A11), and no planned call began early (§23, bb43c74, on both walls); elapsed time never went back in 12 of 12 runs, also when the time of day went back by 27 s, in 3 of them (14eecd7, §26). If two servers' clocks differ, a wait that moves is shorter or longer by the difference (engine, §0). **With `FROZEN_JOIN_WAIT=1`, off by default,** a wait that is saved with the write before it counts from when the call asked for it: after the write was answered and before its commit was sent. While the server lives, it is still never shorter than asked, counted from the confirmation of that commit. After a restart, a move or a lost reply the time in the row decides. The wait can then end earlier than its time counted from the confirmation, by at most what saving the place and the commit took. The program cannot notice, because reading the clock between write and wait prevents the joining; an observer outside can (engine, §32; [join-wait.md](join-wait.md)). A single wait over `FROZEN_MAX_WAIT_MS`, one hour, ends the call with an error |
| P12 | **Deploys.** A saved call continues only on the build that made it. If that build is gone, the call stays, is listed, and can be ended. It is never skipped in silence. | **Yes with `FROZEN_IMAGES`; the list only with `FROZEN_ADMIN=1` and a key.** Another build continues the call on the call's own image. Stand-in: `run.py deploys`. Engine: 16 of 16 without a number (2698eae, §0), 12 of 12 with one (578d92e, §7), servers told to leave or killed. Without the folder, or when the image is missing, the call stays, is named in the log, and its actor goes on being woken. With `FROZEN_ADMIN=1` `tools/saved.py` lists an actor's saved calls and ends one, with or without a number ([saved-calls.md](saved-calls.md); stand-in, `tests/everypoint/admin.py`). `tools/programs.py` counts over all actors which old programs are needed, and removes one only by a person's command (stand-in, `tests/everypoint/programs.py`). Nothing checks that changed tables still fit an old program. A call with a number can be ended with `_cancel` (stand-in, `run.py cancel`) |
| P13 | **Copies stand still.** A fork does not continue the original's calls unless its author says so. | **Yes with a copied database, against the stand-in**: `saved calls belong to one actor`; with a number `run.py copy`, where the copy answers `refused`. A real fork on the engine was not run. An author cannot allow a copy to go on yet |
| P14 | **Damage is contained.** A damaged saved call is refused and reported. It harms neither the server nor other calls. | **Yes, with one gap.** Stand-in: `every damaged byte of a row`, `a damaged row harms nobody else`, `run.py damaged`. It ends as the recorded failure `wall.damaged`, with a number `call.damaged`. Without `FROZEN_KEY` this finds accidents only; with it also a change on purpose (`run.py sealed`). A row that this build cannot judge is not damaged: it stays as it is (engine, 12 of 12 runs, §24). Engine: 42 calls damaged in 6 of 6 runs, none ran on, all 42 neighbours ended and the server stayed up (14eecd7, §26). A saved call without a number that is cut short ends too, also with a key (engine, fb06361: cut or made longer, 21 of 21, §26). **The gap:** a changed `state` can hide a call with a number until somebody asks for it, and a damaged number loses its call ([calls/README.md](../calls/README.md), "A damaged value must not hide a row"). A line of the table of calls with a text cut short, also to nothing, ends as damaged (stand-in, `run.py sealed`) |

## 3. What we do not promise

- **The database connection is not part of a call.** What a saved call cannot rely on is refused with an error: `last_insert_rowid()`, `changes()`, `total_changes()`, transactions of its own and most settings. A few uses are not noticed (`runner/README.md`, "The connection").
- **A whole call is not one transaction.** Other calls of the same actor can run between any two of its requests. Each request alone is *serializable* (as if requests ran one after another).
- **No undo.** A call that fails after its second write keeps the first two.
- **Nothing outside the database happens exactly once.** HTTP requests and events may repeat; we hand the outside service a fixed number to recognise repeats. Events to connected clients can also be lost.
- **No transaction across actors**, and no order between messages of different calls.
- **No upper limit on lateness.** Rivet by default needs about 45 seconds to give up on a lost server (read).
- **Nothing after a restored backup.** Calls accepted after the backup are gone, and their outside effects may repeat. From inside the database we cannot detect a restore.
- **No protection from a hostile actor author**, until the isolation has been reviewed.
- **`peek` may be out of date** if a stale owner answers it. `attach` may not.

## 4. What rests on Rivet, and how we would notice

The full list, with what was run on the engine and what was only read, is in [rivet-assumptions.md](rivet-assumptions.md): 26 behaviours, the promise that rests on each, and what breaks if it changes. The table below is the plan from before those runs.

| # | Rivet must | Read in the source (kit commit `cfa0e60`) | Our alarm |
|---|---|---|---|
| R1 | allow one writer per actor | Ownership numbers and fenced storage (`pegboard-envoy/src/sqlite/mod.rs`). The C interface does not hand us that number | None of our own. A life number checked inside every save was the plan; it would not guard across servers, because each server keeps the database's pages in its memory (see "Two writers: one guard, not two" below). We rest on the engine refusing the old owner's commits, and the lab's runs with a second owner notice if it stops doing so |
| R2 | keep what it confirmed | Replies after storage has it | The test driver keeps its own list of confirmed outcomes and compares at the end |
| R3 | make a transaction whole | SQLite on Rivet's storage | The journal (section 6) is written in the same transaction and must match the data |
| R4 | say when a commit is unknown | It has a separate error, "may have completed, but its outcome is unknown", and closes the database | Treat **every** commit error as unknown: drop the call from memory and read its row again |
| R5 | wake a sleeping actor | `set_run_wake_at` is missing from the C header; one-time schedules are deleted before they run, so they run at most once | An outside watcher lists saved calls that are overdue |
| R6 | not confirm too early during a start | A fork's start holds commits in memory until the start completes, so a confirmation there is not final | Continue no call before the start is complete |
| R7 | name actors uniquely | A normal fork gets a new ID and `onFork`. A **namespace fork keeps the same actor IDs** and does not run `onFork` | Store namespace *and* actor ID in each row and compare on load |

**A bug found while writing R4 (ran), fixed since:** `each request ...` and `mutants.py "lost commit"` in `tests/everypoint`. When a commit's reply was an error, the runner told the program "your write failed" and went on, while the saved row said something else. I made the stand-in lose the reply of each commit in turn: in 9 of 9 cases a caller was told "error" and the call finished anyway after the restart. When the commit was truly refused: 8 of 9. A caller who then sends it again gets it twice. The stand-in closes the database after the error, as I read Rivet does; I did not run this on the real engine.

## 5. What to copy from the best-tested systems

| Method | What it gives | For us |
|---|---|---|
| **Model checking** (TLA+, P, Blood's `verify`): every order of events of a small model | Finds design mistakes before code exists | **Use `pkg/verify`.** It explores all states, checks "eventually", and has a gate for planted bugs. TLA+ adds a second language and no more at our size |
| **Deterministic simulation** (FoundationDB, TigerBeetle): the real code with fake time, disk and network, driven by one seed | Rare orders become common and repeatable. TigerBeetle has a safety mode and a separate mode that heals the faults and checks for progress | **Copy both modes.** The every-moment test is already this, for one server |
| **Blood's own simulation** (`std.sim`: disk with power loss and torn writes, network with splits, clock, one seed) | Whole Blood programs under simulation | Not for the runner, which is C and uses the processor's virtualization. Useful for a Blood client library and for actors' own tests |
| **Antithesis**: a deterministic machine for whole systems | Strongest of its kind | Not possible now: x86-64 only, no virtualization inside. Copy its "sometimes" checks: a run that never reached the interesting moment does not count |
| **Tear** (Anomaly): drives real programs, shrinks failures, demands a planted bug for each check | Shrinking, replay codes, that rule | Take the rule now. Try it as the driver if our own fault lists grow hard to shrink |
| **Jepsen**: outside clients record a history on real machines, a checker judges it | Finds what the makers did not imagine | Copy the shape. Its October 2026 report on the workflow engine Orkes Conductor is our closest precedent: calls that vanished, calls marked complete that never ran, a client that silently sent a start twice |
| **Checkers**: Knossos and Porcupine judge single objects, Elle judges transactions | A search for any legal order, costly in general | We need little of it: each actor writes a journal in the same transaction, so the order is known and one pass is enough. Use `verify.linearizable` for calls whose journal is unavailable; it accepts unknown results |
| **Fault tools**: process stops, pauses, network splits, LazyFS (drops unflushed writes) | Real failures | Pause a server for longer than Rivet waits, then let it go on. That is the cheapest true stale owner |

## 6. One history format, one checker

Every run, simulated or real, writes lines of JSON. Three writers, so that no single one can hide a loss:

1. **Driver**, outside, the truth about callers: `sent`, `heard`, `gave_up`.
2. **Server**, one line before and after each act, written straight to a file or pipe: `woke`, `loaded`, `refused_row`, `accepting`, `accepted`, `saving`, `saved`, `save_unknown`, `fenced`, `trapped`, `ended`, `replied`, `waiting`, `due`, `outgoing`, `incoming`.
3. **Journal**, a table in the actor's own database, test builds only, written inside the same transaction: one row per commit with position, call, step, life. This is the order that really happened.

Fields: `run, seed, writer, seq, mono_ns, wall_ns, server, namespace, actor, life, build, call, attempt, event, step, parent_call, input_hash, value_hash, fault`. Clocks of two machines are never compared, except by a driver's own `mono_ns`. Values are hashes. Fault events (`stop`, `pause`, `split`, `heal`, `deploy`, `fork`) go in the same file. The file starts with versions of everything.

The checker reads all lines plus the final database and applies the assertions A1 to A14 listed at the end of this file. Verdicts: **pass**, **broken** (with the call number and its lines), **does not count** (an expected moment was never reached, or a writer's lines are missing).

## 7. The ladder

Times marked * are estimates from my measured speed: 1,284 stories in 14 s with six workers.

| Rung | Proves | Cannot prove | To build | A run takes |
|---|---|---|---|---|
| 0. Model, all orders | The design keeps P1, P2, P3, P5, P6, P9 within its limits | That the code follows the design | First version exists (in `model/`); add two calls, outgoing calls, deploys, forks, waits | 4 s today; aim below 5 min |
| 1. Every moment, one server | P3, P4 for real code and real frozen computers | Anything with a second server | Exists | 14 s for a ninth, 2 min in full* |
| 2. More callers, several actors, wrong replies | P2, P5, P6, P7, P8, P14 | Handover | Storage and callers in a process of their own; damaged rows; refused, lost and slow replies | 5 min* |
| 3. Two servers, one storage, fake time | P1, P9, P10, P11, P12, P13, with stops during handover | That Rivet behaves like the stand-in | Ownership in the stand-in; pausing one server at each moment; two builds; forks; a healing phase | 10 min fixed, all night with new seeds |
| 4. The same history checker on Rivet's real engine, one Mac | That the stand-in is not a fairy tale | Differences between machines | Driver and fault scripts; the same scenarios as rung 3 | 30 min |
| 5. Two Macs and the engine on a third machine | P4 and P9 across machines, real network splits | Other processors | clocks set apart on purpose | 1 to 2 h |
| 6. Storage under power loss | R2 and R3 for a self-hosted engine | Rivet's cloud | LazyFS under the engine on the Linux box | 1 h |
| 7. Long run and old rows | Leaks, rare orders, rows from every release | Absence of bugs | A store of old rows and images | Days |

Before code: **the table of calls, handover, outgoing calls and the deploy rule must each pass rung 0 first.** The runner's line-by-line behaviour need not be modelled; rungs 1 and 2 test it better.

Joining rungs 0 and 3: replay each recorded history as a path through the model (*trace checking*). A step the model does not allow is a bug in one of the two. This is what stops the model from becoming decoration.

**What the first model covers (ran).** One call with two writes, two servers, three sends, two stops, two takeovers, one lost commit reply, one bug in the call. 27,351 states, 94,406 steps, all checked: P2, P3, P5, P6, P9 hold and accepted calls end. Eight planted mistakes were each found: no fencing, write and save apart, unknown treated as failed, answer before save, no call number, a bug that deletes the record, outcomes forgotten while callers still repeat, no wake-up. The prototype makes the last six, apart from "forgotten early", for which it keeps nothing at all.

## 8. When may we say "correct"?

| Promise | Evidence needed | Honest until then |
|---|---|---|
| P3, P4 | Rungs 1, 4, 5, with planted bugs found on each | "Stopped at each of 107 moments on one Mac against a stand-in database: no lost or repeated write" |
| P2, P5, P6, P7 | Rungs 0, 2, 4 | "Repeating a request can repeat the work" |
| P1 | Rungs 0 and 3 with nobody visiting, then 4 | "Continues when the actor is next used" |
| P8, P14 | Rung 2 plus random damage to rows, 24 hours without a server stop | "Contains ordinary bugs in your own code" |
| P9 | Rungs 0, 3, 4 (paused owner), 5 | "Relies on Rivet's rule of one owner; not tested by us" |
| P10, P11, P12, P13 | Rungs 0, 3, 4 | "Not supported" |

Publish per promise, never "correct" alone: *"P6 held in N histories with these faults, on these versions; here is the checker, the planted bugs it finds, and how to repeat it."* N random runs without a failure only say that the chance per run, under those same faults, is probably below 3/N. "Proved" is for the model only, with its limits beside it. "Exactly once" needs its object: "each saved step takes effect exactly once". Never "survives anything".

## Assertions

After faults stop and servers run again, for every history:

- **A1** Every accepted call has an outcome within a set time, with no visits. *(checks P1)*
- **A2** No call number has two outcomes, or an outcome that changed. *(P2)*
- **A3** The data equals exactly what the journal's steps produce. No step is missing, none is there twice. *(P3)*
- **A4** Each call's steps are 1, 2, 3 without gaps, and each value computed from local variables equals that of an undisturbed run. *(P4)*
- **A5** Every outcome a caller heard is the committed one, and was committed before the reply left. *(P5)*
- **A6** All callers of one number and input hear the same outcome; other input gets an error and adds no step. *(P6)*
- **A7** A caller that hears "failed" can find that failure recorded. All other trouble is "unknown". *(P7)*
- **A8** A call that fails has a recorded reason; all neighbours have the outcomes of a run without it. *(P8)*
- **A9** Life numbers in the journal never go down, and no commit of an old life follows one of a new life. *(P9)*
- **A10** Every request number between actors has at most one accepted call at the receiver, and the sender's recorded reply equals its outcome. *(P10)*
- **A11** No wait ends early on the waking server's clock; elapsed time in one call never falls. *(P11)*
- **A12** Every continued call ran on the build in its row; every other saved call is still listed. *(P12)*
- **A13** After a fork, no step of an original's call appears in the copy unless allowed. *(P13)*
- **A14** A damaged row gives one report and no other change; the server stays up. *(P14)*
- **S (reached)** Each run states which moments must occur, such as "a stop between commit and reply". If one never does, the run does not count.

### Moving on purpose

Added on 2026-12-24. A machine can be told to leave (a drain), or be taken away at short notice. These hold besides A1 to A14.

- **A15** After a machine said "empty" for an actor, it writes no line for that actor.
- **A16** The next start of the actor comes after "empty", unless the old machine stopped or was given up on.
- **A17** From "told to leave" to "empty" is never longer than the limit given with the order.

Today, for a server that gets SIGTERM: A15 and A16 held when it was told to stop at every moment of three calls, against the stand-in (ran, `a server that leaves at once strands nothing`). A17 rests on Rivet's own limit, and on `FROZEN_LEAVE_MS` when Rivet does not answer (ran, `a server ends without rivet`); an order carries no limit of its own yet. For a machine taken away at short notice, nothing was built.

The history records each move from the driver's side as described in `history/FORMAT.md` (`moves`, with the fields `told_ns`, `limit_ns`, `empty_ns`, `next_ns`), and the fields `due_ns` and `elapsed_ns` for waits.

## Rules that the models added

Found while checking the models in `model/`. Code that breaks one of them fails a planted-mistake test.

1. A request to another actor is saved before it is sent. Its number never contains the attempt.
2. The receiver keeps the number of a request after it has dropped the answer, so that a late copy is refused and not run again.
3. Before an old program image is deleted, check for open calls under a newer life of the actor.
4. A saved call names its namespace and its actor. The actor's ID alone would let a forked namespace continue the original's calls.

## Decisions of 2026-12-24

1. A copy of an actor (a fork, or a restored backup) answers `refused` for call numbers it inherited. It does not continue the original's saved calls by itself.
2. A saved call whose program image is missing keeps its wake-up, stays listed, and continues when the image is there again.
3. An answer to a request from another actor is kept until the asker confirms that it has recorded it.
4. A program image is deleted only when no machine of that build is left and every actor has closed the build.
5. A damaged saved call ends as a recorded failure with the reason `damaged`. Its earlier writes stay, and an asker hears that failure.
6. A request to another actor may carry a deadline. When it passes, the asker records the failure `deadline` on its own side and goes on. The request stays known at the receiver and is never run a second time. Without a deadline the asker waits, and the waiting call is listed and can be cancelled.

## Additions of 2026-12-24, evening

- **A7, added:** this also holds for what a server tells, even if the caller has left. A server that was paused and comes back must not tell "failed" for a call that finishes elsewhere.
- **A15, replaced:** after a machine said "empty" for an actor, it writes no line for that actor until it starts it again under a new life.
- **Sleeping:** an actor whose open calls all wait may give its server back, once a wake-up for the earliest due time is confirmed. Until then it accepts nothing. No call may be stranded by this (A1).
- **Time:** machine clocks can differ. In a simulation with clocks 600 s apart, waits ran up to 56 s short or 1,124 s long on the machines' own clocks, and were right to 3 s on the placement service's time. Whether Rivet offers its time to a server is not known yet.

## Deploys (added 2026-12-24, night)

- **A18** No commit of a call finds tables that the call's program image cannot live with. Ending a call by hand is not a commit of the image.
- **A19** A call that was started again on new code has exactly one successor, made in the same commit that ended it.
- **Changing tables:** a change to an actor's tables that an image with open calls cannot live with is refused until those calls have ended or were ended by hand.
- **The image of a new call** is chosen in the transaction that accepts it: the default image if it can live with the tables this actor has, otherwise the newest image that was written for them.
- **Deleting an image** (decision 4 above) also waits for every restorable backup that holds calls of that image.

## Additions of 2026-12-25

- **A20** The answer to a request from another actor is deleted once the asker has recorded it. Answers must not stay for ever. One exception is accepted: if the asker's thanks were lost and the receiving actor never starts again and gets no new call, the answer stays. It costs storage and nothing else.
- **A21** An actor is started only on a machine that can continue all its open calls. A call saved as a memory image needs a machine with the same kind of wall; a call saved as a frame does not.
- **Nothing open:** a server says "nothing is open" for an actor only when no save is on its way.
- **Frames:** a frame is continued only by a program with the same revision and the same frame layout. A newer program continues an old frame only if its author declared the takeover for that position. One commit ends the old call and makes its one successor (A19), and the successor keeps the call's number. The takeover is not built: today a frame of another build waits for its own image.
- **Sealed messages:** messages that only the system may send carry a keyed seal. An ordinary caller is also refused a number that has the form of a system request.
- **Images:** the proposal is one small actor per program image in Rivet's storage, with a cache on each server's disk.

## Additions of 2026-12-25, morning

- **Rolling back:** a rollback is a deploy. The build that replaces a newer one must carry a higher version for Rivet's engine than the build it replaces; otherwise new actors keep going to the newer build while it is connected. Calls of all three builds then end as in their own build (16 of 16 on the engine, `tests/real/RESULTS.md`).
- **Machine kinds:** machines of different kinds register different actor names. Pools alone do not bind an actor: a sleeping actor asked for by key under another pool starts there.
- **Size of one commit:** Rivet's engine refuses a transaction that changes 128 MiB of pages or more, and one of 120 MiB failed inside the engine. A saved call and its write must stay far below that.
- **Outward requests:** every request a call sends outward (a broadcast, a scheduling request, a request to another actor) carries a stable number made of the call's identity and a per-call counter, saved before the request is sent. A resumed call sends the same number again and never a new one. Attempts may repeat; whether the effect happens once depends on the receiver keeping the numbers. Built, each behind its setting: requests between actors (`FROZEN_ASKS`, for calls with a number of their caller) and broadcasts (`FROZEN_EFFECTS`). Without `FROZEN_EFFECTS` a broadcast is sent without a number and can be sent twice after a crash. Scheduling sends nothing any more: it is a row (`FROZEN_PLANS`), and without that setting it is refused.
- **A broadcast is an attempt, not a delivery.** With `FROZEN_EFFECTS=1` an event carries its number as its last argument and a repeat carries the same number and bytes. On Rivet's engine, a server killed between sending and recording made 2 attempts (9 runs), and the connected client saw the number 0 times in 4 of them, once in 2 and twice in 3 (`tests/real/RESULTS.md`, section 13). With two living servers that both had the actor, both sent the event under one number with the same content, 12 of 12 runs, and where the client got both, `onceEach` passed one on, 4 of 4 (section 25). So a receiver must drop repeats by number, and a client that needs the state asks for it after it reconnects.

## Scheduled calls (decided 2026-12-25; built, off unless `FROZEN_PLANS=1`)

In the code they are called planned calls: `runner/plan.c`, `calls/planned.h`, [calls/README.md](../calls/README.md). The merged version, bb43c74, ran on Rivet's engine (`tests/real/RESULTS.md`, section 23): 114 of 114 scenarios on a Mac behind Apple's hypervisor, 115 of 115 on Linux behind the process wall, a test wall. The plans 20 minutes ahead ran with it on Linux only.

- **The row is the truth.** A call that schedules another writes that call as a row with its due time, in the same transaction as the save of its own place after that step. Scheduling is a step of its own: a write before it has its own transaction. Rivet's jobs only wake the actor. On Rivet's engine a one-time job whose server died at the handover never ran (0 of 8), and two attempts made two jobs (4 of 4); neither can lose or double a scheduled call when the row decides.
- **One repeating job wakes the actor**, kept while any row waits, always replaced and never copied. Its period is the time to the earliest waiting row, at least 5 s, Rivet's shortest period, and at most `FROZEN_WAKE_MS` (15 s unless set) while a call is open, else `FROZEN_SLOW_WAKE_MS` (10 minutes unless set). While a row is due and its call has saved nothing, the period is 5 s. With an open call and no such row it is `FROZEN_WAKE_MS`. So a row due in less than 5 s can be up to 5 s late when its actor is not awake, and an actor that only holds rows for later wakes every 10 minutes. An actor that is awake does not need the job: it has a timer for the earliest row. If a server dies after the job has fired and before it is set again, the row waits for one more period, which can be the long one. There is no one-time job: Rivet gives it a random name, so a start could not tell which ones are missing.
- **Numbers** of scheduled calls start with `due:`; a caller cannot use them, so nobody can ask for the outcome from outside.
- **A row that is not due yet does not count as an open call.** From its due time on it does. Whoever wants to remove the job asks for the earliest waiting row first, and for open calls again when that answer is there.
- **The image** is that of the server that takes the row up when it is due. From then on the call stays on it.
- **Not offered:** repeating schedules, and listing or cancelling from a program.
- **Rolling back:** a build with the rule "a row that this build cannot judge stays as it is" leaves a waiting row alone and keeps the job. A build from before scheduled calls may delete the job when no call is open; a waiting row is then woken only by a visit. The watcher does not help: it does not know rows that only wait. With a key such a build ends the row, see "Rolling back past scheduled calls" below.

## Telling the engine that a server has ended (decided 2026-12-25; `tools/keeper`)

After a server process is killed, Rivet's engine waits until it is sure (45 s by default until a caller had stored state again, 6.4 s with the lowest settings). The process that started the server knows at once.

The keeper (`tools/keeper`) starts a server and, when the system says that it has ended with an error, tells the engine under its name that it is stopping. Promise: the next request moves its actors without the 45 s wait. It rests on an internal message of engine 3.1.4 (protocol 14); for another version nothing is told. Without a notice (keeper or machine lost) the engine's threshold applies, and nothing else changes. A wrong notice does not break A1 to A4: the engine refuses the old owner's commits. The reported server lives on, reconnects and gets actors again; what it sends outside can go out twice.

Measured on Rivet's engine on a shared machine (`tests/real/RESULTS.md`): 30 of 30 kills, each call ended once; stored state after 1.6 s (median) when the keeper's own next server takes over and 0.52 s when other servers are there; with the keeper killed too, 46 s and nothing wrong. Wrong notices at nine points: 22 of 22 runs right; while a server was sending, state stayed right in 8 of 8 but an event went out twice in 6 of them.

## Additions of 2026-12-25, later

- **A22** (accepted; `history/check.py` checks it) Every outward request of a call (a broadcast, a request to another actor) has one number, saved before it is first sent. Every attempt to send a number has the same receiver and the same bytes. A receiver that keeps numbers does it at most once. A call that has ended has tried each of its requests at least once. Where the receiver confirms, each was also done. A broadcast is tried, not promised: nobody confirms it. The fields are in [history/FORMAT.md](../history/FORMAT.md).
- **Rolling back past scheduled calls:** roll back to a build from before scheduled calls only when no row waits. Otherwise visit every actor that has waiting rows afterwards; the watcher does not know them. The model shows that such a rollback can strand rows even if the newer build is back before they are due. In the runs on the engine that did not happen: the actors still had their job. **With a key it is worse than stranding** (run on Rivet's engine, 2026-12-25): a build from before sealed rows takes a sealed row for damaged and ends it, so planned calls were lost for good (8 of 8), and so were open calls with a number (4 of 4, confirmed in a repeated run), and the newer build could not bring them back. Without a key they waited, and ran once, about a minute late, when the newer build returned. So no server may be given a key before every server has the build with the rule "a row that this build cannot judge stays as it is"; `docs/seal.md` gives the order; it ran on the engine as written (section 24).
- **Going back to a build that has that rule** loses nothing, but calls stand still until a newer server has the actor again. Run on the engine with bb43c74 and b83f0d9, the first build with the rule, 12 of 12 runs (section 24, Linux, process wall). What waited: without a key, planned calls and calls with a number that are saved as frames; with the same key on both, planned calls and every call with a number; with a key on the newer build only, every open call. If the newer build saves places of a form that the older one does not know, every open call waits, with or without a key.
- **The keeper, what the model adds:** every call ends once whether the notice is true, wrong, doubled, late or missing. All assumptions about the engine behind that have been run on engine 3.1.4 (`docs/rivet-assumptions.md`).
- **Two writers: one guard, not two.** The plan in section 4 (R1) was a life number of our own, checked inside every save. It is not built for calls without a number, and it would probably not work across servers: Rivet opens an actor's database with exclusive locking and keeps pages in the server's memory, so an old owner would compare with its own old copy. The life and place check of numbered calls helps within one server only. Against two servers the only guard is the engine's refusal of the old owner's commits; on engine 3.1.4 every such commit was refused in our runs (`docs/rivet-assumptions.md`).
- **The wake-up action** counts only when Rivet says that it comes from a job. Called from outside, it is an action the program does not have.
