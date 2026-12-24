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
- **Confirmed, not only sent.** An unconfirmed job is one more thing that can be lost.
- **The queue during a removal.** A call can be saved while the job is being removed. If it did not wait, the removal could win and the call would have no alarm. `guard-removed` and `guard-remove` kill the server on both sides of that moment, while second orders arrive.
- **Ask for the number of saved calls; do not infer it from one call's end.** `guard-early` removes the job when any call ends and strands the others.
- **The removal needs no life number.** An owner that was replaced cannot remove the job of the next one: Rivet shuts it out (`stale-remove`).
- **A stop between the last end and the removal** leaves a job without a call. It costs one start: the actor wakes, finds nothing and removes the job.
- **A repeating job, not one alarm.** One alarm is used up when it fires. If the server dies again before the next save, nothing is left. The repeating job writes its next time before it runs its action.
- **Not `rk_actor_ctx_set_alarm`.** An actor has one alarm in the engine, and any schedule or job of the actor's own code overwrites it (`wake-clobber`). The engine also stops a busy actor that does not answer such an alarm (`awake-raw`).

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
