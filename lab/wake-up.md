# The wake-up: how a saved call continues when nobody visits

Rivet starts an actor when somebody asks it something, when an alarm is due, or when its server leaves in good order. It does not start an actor again because its server died. So a saved call on a dead server stays saved, and nothing happens, until somebody asks. The runner must leave an alarm behind. This page says how. Everything marked *ran* was run in this lab with the scenario named; the rest was read in Rivet's source (commit `cfa0e60`).

## What the server has now

The split server has such a job of its own: `FROZEN_WAKE_MS`, 60 s unless set. It differs from this page in two ways. It sets the job at every start of an actor, not before the first save; and it removes it at the job's next beat, not when the last call ends. So it needs no count of the saved calls, and an actor that was used is started once more for nothing. The scenarios named here now test that job; `LAB_OWN_WAKE` switches it off or plants the two mistakes. What it did: [RESULTS.md](../tests/real/RESULTS.md), section 0. The rest of this page is the design as it was first tried in the lab.

## The rule

> **While an actor has a saved call, or is about to save one, it has a confirmed repeating job. When the last saved call is gone, the job goes.**

The job is `rk_cron_every(ctx, "wall", 15000, action, no arguments, max_history 0)`. Its action does nothing: starting the actor is all that is needed, because a starting actor loads its saved calls.

## The states

One variable for each actor that is awake: `OFF`, `SETTING`, `ON`, `REMOVING`. Two more: `busy`, the transactions that have begun or are waiting to begin, and the queue of transactions that wait for the job.

| Moment | What to do |
|---|---|
| A transaction wants to begin | `ON`: begin it. Otherwise put it in the queue, and if the state is `OFF`, set the job and go to `SETTING` |
| The job is confirmed | `ON`; begin everything in the queue |
| Setting the job failed | `OFF`; begin the queue all the same. A call without an alarm is better than no call |
| A call ended and its row is gone, or the job's action arrives, or the actor starts and finds no saved call | Ask the database how many saved calls there are |
| The answer is 0, and `busy` is 0, the queue is empty and the state is not `SETTING` or `REMOVING` | `rk_cron_delete`, `REMOVING` |
| The removal is answered | `OFF`; if the queue is not empty, set the job and go to `SETTING` |
| The actor starts and finds saved calls, state `OFF` | Set the job again. It replaces the one with the same name, so this is safe |

A state is known only for one life of the actor. A new life starts with `OFF`, whatever the database holds.

## Why each part is there

- **Before the first save, not after it.** Between the two a server can die. Scenarios `wake-gap`, `guard-late`: the call is stranded. `guard-save`: it is not.
- **Confirmed, not only sent.** An unconfirmed job is one more thing that can be lost. Confirmed is still not enough: see the gap below.
- **The queue during a removal.** A call can be saved while the job is being removed. If it did not wait, the removal could win and the call would have no alarm. `guard-removed` and `guard-remove` kill the server on both sides of that moment, while second orders arrive.
- **Ask for the number of saved calls; do not infer it from one call's end.** `guard-early` removes the job when any call ends and strands the others.
- **The removal needs no life number.** An owner that was replaced cannot remove the job of the next one: Rivet shuts it out (`stale-remove`).
- **A stop between the last end and the removal** leaves a job without a call. It costs one start: the actor wakes, finds nothing and removes the job.
- **A repeating job, not one alarm.** One alarm is used up when it fires. If the server dies again before the next save, nothing is left. The repeating job writes its next time before it runs its action.
- **Not `rk_actor_ctx_set_alarm`.** An actor has one alarm in the engine, and any schedule or job of the actor's own code overwrites it (`wake-clobber`). The engine also stops a busy actor that does not answer such an alarm (`awake-raw`).

## The gap that is left

"Confirmed" in the rule above means: stored in the actor's database. The engine wakes the actor by an alarm of its own, and the message for it leaves the server a little later. A server that dies in between leaves a job that nobody looks at. Ran, with exactly that message lost: every call is stranded, both after a removal (`alarm-lost`) and with an actor's first job (`alarm-lost-first`). It also happens without help (`again`).

A beat of a running job does not have this gap: the engine repeats an alarm until the actor answers it, and the answer is sent after the new alarm.

**Removing the job when the actor falls asleep makes the gap wider.** `alarm-slept`: an order, 45 s of silence, a second order whose alarm is lost, kill. The server that leaves the job in place (`main` 6ec0229) still has the first order's alarm: 0 of 8 stranded, three times. The one that removes it (00af4c1): 8 of 8, three times. How many orders need a new alarm (`alarm-use`, no fault): with one order every 20 s, 3 of 18 with the first and 18 of 18 with the second; every 40 s, 6 of 9 and 9 of 9.

### Ways to close it

| | An actor's first call | Cost | Needs from Rivet |
|---|---|---|---|
| (a) The job is never removed, only moved to a long interval | **not closed**: 8 of 8 stranded (`alarm-lost-first-keep`) | one start of every idle actor per interval, for ever | nothing |
| (b) No step begins before the engine has the alarm | **closed**: with all alarms lost nothing is saved (`safe-stored-lost`); killed at the 1st, 3rd and 8th confirmed save and four times at a random moment, no call stranded (`safe-stored*`) | one wait for each new alarm, together with the first step; none while the job stays | `patches/rivet-alarm-stored.patch` |
| (c) No step begins before a watcher actor has stored the actor's name; it visits every actor it knows | **closed**, with no job on the actors at all and the watcher dying with them (`safe-watcher*`, the same seven kills). Registering without waiting strands calls (`safe-watcher-late`) | one request with a commit for each idle actor that gets a call, one to forget it, one visit per round while a call is open. If the watcher's server dies, no idle actor can begin a call until the watcher is back | nothing |

**(b) is the recommendation, (c) until Rivet has it.** The wait took 16 to 38 ms in the middle and at most 87 ms for (b), 15 to 78 ms and at most 138 ms for (c), on a busy Mac with a library built without optimisation: sizes, not benchmarks. They do not show that one is faster than the other.

**How to use (b).** `rk_actor_ctx_wait_alarm_stored` completes when the engine has stored every alarm that this actor set before. Call it after `rk_cron_every` has completed and before the first step begins; hold back the actor's steps until then; do it again after each removal and in each new life. Do not wait for it before the actor's start is answered: the alarm leaves after that. It looks at one actor's messages only, unlike `wait_for_events_acked`, which waits for all actors of the server.

**What the watcher needs to be right**, found while building the one in `shim.c`:

- A number for each registration. The watcher forgets an actor only under the number it has seen. Otherwise an actor that says "nothing open" and gets a call a moment later is forgotten after it has registered again.
- "Nothing open" has to come from the actor's server, which counts calls that wait for their registration too, not only rows.
- The watcher's own job must never be removed. Its first alarm has the gap as well. That its own job has run is no proof that the engine has the alarm: an overdue job runs at every start, also one that a request caused, and before that request (ran; the watcher now proves it another way, see section 10 of [RESULTS.md](../tests/real/RESULTS.md)).

### What Rivet guarantees, run on the engine

- **An alarm that nobody answers is repeated.** `beat-unanswered`: an awake actor's job beats, the next alarm and the answer to this one are lost, the server is killed: 6 of 6 actors came back. The control `beat-answered`, where only the next alarm is lost and the answer arrives: 6 of 6 stranded. So a job that stays has no gap at its beats.
- **An actor's own messages keep their order.** `stored-order*`: twenty alarms at once, in turn an hour and 5 s ahead, the last one in 5 s, then the wait of (b) and a kill: 42 of 42 actors with a saved call came back. With the last one an hour ahead (`stored-order-wrong`): 8 of 8 stranded. So the acknowledgement of the last alarm covers those before it.
- **A save and an alarm are not one order.** In an earlier run (`again3`) a call was stranded although its save, begun after the job was confirmed, was itself confirmed 14 ms before the kill. (Read, `pegboard-envoy/src/connection.rs`:) storage and events of an actor have separate queues in the engine. In `passed*`, made to see it again, it did not happen: 0 of 138 saves in six runs without the wait. So a confirmed save says nothing about the alarm; only its acknowledgement does.

## What it costs

Ran on 24 December 2026 with a loss deadline of 7 s, except where it says otherwise. The times come from one busy machine; they show the size, they are not benchmarks.

| | Repeating every 5 s | 15 s | 30 s | 45 s |
|---|---|---|---|---|
| From `kill -9` to the next start elsewhere | 17 to 20 s | 16 to 17 s | 30 to 32 s | 46 s |
| Wake-ups while one call waits 75 s, after such a kill | 13 | 5 | not run | 1 |
| Does the actor sleep while its call waits? (it does after 30 s without work) | no | no | not run | not seen: this wait ended before |

- **An actor with nothing to do is never woken.** `idle-guard`: one order, then 100 s of silence: no wake-up, and the actor sleeps after 30 s. With a job that is never removed (`idle-cron5`) it was woken 20 times and never slept; every 45 s (`idle-cron45`) it slept and was started again twice.
- **Shorter than 15 s gains nothing.** The engine needs about 13 s to give up a killed server and place the actor again. With Rivet's default loss deadline of 40 s that is about 46 s, and any interval up to 30 s is as good.
- **15 s is the choice:** the shortest recovery and a third of the wake-ups of the shortest interval that Rivet allows, 5 s.
- **A call that waits for hours is the expensive case.** Its job keeps the actor awake: four wake-ups a minute, for each actor that has a saved call. Longer than 30 s lets it sleep between them, at the price of a later recovery. If that matters, let the interval grow while all calls only wait. That was not built.
- Setting the job costs one confirmed write before the first save of an actor that had none, removing it one more. Two calls that overlap share one job.

## Rivet's better tool, not in its C header

`set_run_wake_at` in Rivet's core stores one time at which the actor must be running. It shares the alarm with schedules without overwriting them, can be replaced and cleared, and leaves no trace in the actor's list of jobs. The TypeScript binding has it, the C header does not. `patches/rivet-run-wake.patch` adds `rk_actor_ctx_set_run_wake_at` to the C library and its three header copies; it is for Rivet commit `cfa0e60` and has not been sent to anybody.

Ran, with a kit library that has the patch: set at each save, 4 of 4 calls continued without a visit after a kill (`run-wake`), also when the actor then made a schedule of its own for an hour later (`run-wake-clobber`; `rk_actor_ctx_set_alarm` loses all 4 there). Set and at once cleared, 3 of 4 calls stayed asleep (`run-wake-clear`, the control). The fourth was woken: probably because the lab sends both requests without waiting, and Rivet may carry them out in either order. So wait for each answer before the next request. Run these by name, with a server built like this: `RIVETKIT_FFI=patched/librivetkit_ffi.a LAB_BIN=build/lab/server-patched lab/build.sh`, then `LAB_BIN=build/lab/server-patched python3 tests/real/run.py 'run-wake*'`.

With it, the runner can wake an actor at the moment a wait ends, not up to one interval later. It is used up when it fires, so it must be set again at each start that finds saved calls and moved forward while a call runs. The rule and the states above stay the same.
