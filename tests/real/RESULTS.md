# What the real engine did

24 December 2026. Rivet engine 3.1.4 (the downloaded program), kit commit `cfa0e60`, Blood 0.0.19 images, macOS 26.6.1, one busy Mac. Command: `lab/all.sh`, 28 scenarios; all 28 verdicts are the expected ones, after two mistakes in the judge's wake-up rule were found in this run's histories and corrected; the histories were judged again, not recorded again. **ran** unless it says **read**. The times come from a machine doing other work: they show the size, they are not benchmarks. "7 s" and "40 s" are `node_lost_threshold`; 40 s is the default, `start-engine.sh` sets 7 s.

## 1. Does a saved call continue when nobody visits the actor?

**No, not with today's runner.** After `kill -9` and a restart, 0 of 4 calls had continued after 32 s (7 s setting). A request to the actor itself continues them; a request to another actor does not. Rivet puts the actors of a lost server to sleep and starts none of them (read: `handle_stopped` in `pegboard/src/actor_machine/mod.rs`).

| Left behind before the stop | Continued without a visit |
|---|---|
| nothing | 0 of 4 |
| `rk_actor_ctx_set_alarm` | 4 of 4 |
| the same, then the actor makes a schedule for later | 0 of 4: the schedule replaced the alarm |
| `rk_schedule_at` or `rk_cron_every`, confirmed half a second before the stop | 4 of 4 each, 18 to 19 s after the stop (7 s setting), 50 to 51 s (40 s setting) |
| `rk_schedule_at` after the save, server killed between the two | the call just saved is stranded |
| `rk_schedule_at`, server killed the moment Rivet confirms it | 1 of 12 stranded: confirmed is not yet known to the engine |
| `rk_cron_every` when the actor starts, before any save; server killed right after a save | 4 of 4 |

- **`rk_actor_ctx_set_alarm` is not safe.** Besides being replaced, it stops healthy actors: when it comes due while the actor is awake, nothing acknowledges it, and after `alarm_ack_timeout_ms` (default 5 minutes, 10 s in the test) the engine stops the actor. The caller hears an error and the call sleeps until a visit. Without an alarm, or with `rk_cron_every`, the same call finishes.
- **`set_run_wake_at`** (read) is stored in the actor's database and combined with schedules. It is in `rivetkit-core`, Node and WebAssembly can call it, and it is missing from the C header. The header does have the event it causes (`rk_ev_run.has_wake`). It sends its alarm the same way, so the gap after a save would remain.
- **Smallest thing that works today:** a repeating job, set and confirmed before the first save and deleted when no saved call is left (the deleting was not tried). Its shortest interval is 5 s (read).

## 2. Is the old owner shut out when another server takes over?

**Yes, in every order of events we ran.** The other server finished the call once, and nothing the old owner tried afterwards is in the database.

| The old owner | sees at its commit | then |
|---|---|---|
| paused (SIGSTOP) just before the commit, released after the takeover | `internal_error`; the log says "envoy channel closed" | 12 more reads and writes over 12 s all fail; after the first, the actor's handle is invalid |
| paused just after a commit | that commit counts; its next write fails with `internal_error` | the same |
| cut off from the engine but running | `remote_indeterminate_result` ("may have completed, but its outcome is unknown"), 5 s after the commit | `closed`, then an invalid handle. Its bytes arrive after the split heals and change nothing |
| its own thread hangs, Rivet's threads go on, the actor is moved by hand | `transaction_closed` | the same error every time |
| paused, stuck or cut off for 2 to 4 s only (control) | success | the caller gets its answer |

- **`internal_error` does not say whether the commit happened.** Treat every commit error as unknown and read the row again.
- **The engine's own fence was not reached.** Rivet's library in the old server, or the dead connection, stopped the commit first. That the engine would refuse it as well is only read.
- The old server's process stays up, and the actor's old handle never works again. A new start of the actor on the same server gets a new handle, which does.
- **A server whose own thread hangs keeps its actors.** Rivet put a moved actor back on the same hanging server once, and no caller got through for 90 s. Another time the move took 60 s.

## 3. How long until another server has the actor?

A caller asks all the time, four actors, three runs.

| `node_lost_threshold` | after `kill -9` | after a pause |
|---|---|---|
| 40 s, the default | 46 s | 59 to 61 s |
| 7 s | 13 s | 26 to 28 s |

So it is the threshold plus about 6 s, and a paused server costs 13 to 15 s more, because its connection must first be found dead. The "15 s" in documents is that connection check (`node_ping_timeout`, read), not the whole time. With nobody asking and no alarm, it never happens.

## Limits

One Mac, one engine process, one clock. A handful of repeats per scenario: enough to see what happens, not how rarely something else does.
