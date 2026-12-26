# What we rest on in Rivet's engine

Our promises (P1 to P14 in [contract.md](contract.md)) hold only while Rivet behaves as listed here. Rivet documents few of these behaviours as promises, and nobody at Rivet has confirmed them to us. Each row says how we know it.

- **Versions.** Engine 3.1.4 (the downloaded program); Rivet's kit and library at commit `cfa0e60`, whose source also calls itself 3.1.4. That the program was built from exactly this source is assumed. On **engine 3.1.5** only row 2, the late commit of row 1 (§27) and the notice of row 19 (§28) were repeated, with the same library; every other row stands for 3.1.4. `patches/rivet-kit.patch` only makes the kit link on macOS.
- **Ran** means seen on the real engine: one Mac, one engine process, a handful of repeats. § is a section of [tests/real/RESULTS.md](../tests/real/RESULTS.md), which has the counts and commands. **Read** means found in the source at `cfa0e60`.
- **Short paths:** `machine` = `engine/packages/pegboard/src/actor_machine/mod.rs`, `gate` = `engine/packages/pegboard-envoy/src`, `client` = `engine/sdks/rust/envoy-client/src`, `core` = `rivetkit-rust/packages/rivetkit-core/src/actor`.

What each error of Rivet's library means and what our server does with it: [rivet-errors.md](rivet-errors.md). That page also has to be read again after a change of version.

After every change of version: `lab/all.sh`, then the scenarios named in the sections.

## One owner, and the database

| # | Rivet's behaviour | What rests on it | How we know | If it changes |
|---|---|---|---|---|
| 1 | It refuses the commits of an actor's old owner, also when they arrive after the move | P2, P9; that a wrong notice of the keeper does no harm | Ran: §2, §5 (154 calls under random faults), §12 (22 wrong notices); on 3.1.5 §27, 3 of 3. Read: `gate/sqlite/mod.rs`, `HeadFenceMismatch` | Two servers can write for one actor, and a call can end twice. The life number of our own that the contract proposes (R1) is not built, so nothing else stops it |
| 2 | A server that gets an actor back starts it afresh, and the handle of the old copy stays dead: every read and write by an old owner fails | P2, P9. **A5** when the end of a call is saved with its last write (`FROZEN_JOIN_END=1`) | Ran: §2, all later reads and writes of the old owner fail; §13, 13 of 13; **on 3.1.5** §27, 402 of 402 fail, 30 of 30 runs. Read: `client/commands.rs`, `handle_commands` | The old copy could go on from old memory. **If only the reads worked again, a caller could hear a wrong answer:** A's last commit is lost, B runs the last write again and gets another answer, A finds no row, takes the call for done and tells the answer it had. So **for every new version of the engine, before it is used:** `run.py 'owner-*' refused`. A read that works after the move is reported as `L1` |
| 3 | A confirmed commit is kept and is whole | P3, P4, P5 | Ran: every kill in §5, §8, §13. Loss of power was not run | Saved places and writes come apart |
| 4 | Until a **new** actor is ready its commits are confirmed before they are stored; answers to callers wait for the storage | P5; that nothing is sent outside on the strength of the first save alone | Ran: §0, one lost start; `first-save` 6 of 6 kept the call. Read: `core/state.rs`, `run_startup_commit`, `wait_startup_commit` | If answers stopped waiting, a caller could hear of a call that is gone |
| 5 | After a commit with an unknown outcome the database can be read again, or its handle is closed for good | P5, P7: we read the row before we say "failed" | Ran: §2, `false-failure` | We could report a failure for a call that goes on |
| 6 | One transaction changes at most 128 MiB | The size of a call and its write | Ran: §0, 127 MiB saved, 128 MiB refused whole; one of 120 MiB failed inside the engine. Read: `MAX_COMMIT_DIRTY_PAGES` in `engine/packages/rivet-sqlite-types/src/lib.rs`, `max_transaction_bytes` in `engine/packages/config/src/config/depot.rs` | A lower limit ends large calls with an error |
| 32 | A statement outside a transaction waits until the actor's open transaction has been committed or taken back, so it never sees what is not committed. Not so in the first moments of a new actor (row 4), nor after a `BEGIN` that was sent as an ordinary statement | A3, if a plain `SELECT` is no longer saved and runs outside a transaction | Ran: §29, 6,572 reads in 119 runs; the start of a new actor, 225 of 225 saw a write that was never stored. Read: `core/actor/sqlite/tx.rs`. **It is the library's doing, not the engine's:** run `reads-*` again with every new library | A call could act on a write that never happened |
| 7 | A namespace fork keeps the actor IDs of the original | P13: rows carry the namespace too | Read: `engine/packages/pegboard-gateway/src/routes.rs`, comment on `actor.not_found`. Not run | With other IDs our check would refuse the copies; they stand still either way |
| 27 | When very many actors are **started at once**, the engine's storage can fail for some (`storage_failed`), and the engine stops those actors | How fast a deploy or a restart may start actors. Our lab starts at most 16 at a time | Ran: §18, on a busy Mac with a nearly full disk: 25 to 53 of 1,000 new actors failed with 64 on their way at a time, 10 to 26 with 16. The cause is not known, and a good machine was not tried. We did not look at whether such an actor can be started again | If it also happens on a good machine, starts need a limit |

## Waking an actor

| # | Rivet's behaviour | What rests on it | How we know | If it changes |
|---|---|---|---|---|
| 8 | It does **not** start the actors of a dead server by itself; a request or a due alarm does | The reason for our repeating job | Ran: §1, 0 of 4 without a job, 4 of 4 with one. Read: `machine`, `handle_stopped` | If it did start them, our job would only be superfluous |
| 9 | `rk_cron_every` with the same name replaces the job (upsert). The same period keeps the next time; another period counts from now | P1; one job per actor | Ran: §6, one job after two requests (4 of 4); §15, the next time in 5 of 5 actors, and what the engine does after a kill in 32 of 32. Read: `core/schedule.rs`, `cron_every` | Jobs pile up, or setting the job at every start pushes it away for ever |
| 10 | A repeating job writes its next time before its action runs | P1 after a second kill | Ran: §6, 16 of 16; `beat-unanswered` in [wake-up.md](../lab/wake-up.md). Read: `core/schedule.rs`, `take_due_schedule_dispatches` | A kill at the beat strands the call |
| 11 | A **one-time** job is deleted before its action runs | Why scheduled calls are rows of ours and never one-time jobs | Ran: §6, killed at the handover 0 of 16 ran. Read: the same function | If it were kept until done, one-time jobs would become usable |
| 12 | The shortest period is 5 s | How late a scheduled call can be | Ran: §15, 4,999 ms refused and 5,000 ms taken, 5 of 5. Read: `core/schedule.rs`, `MIN_INTERVAL_MS` | A longer minimum makes our setting fail with an error |
| 13 | A confirmed job is **not yet** an alarm in the engine | The known gap: a kill in between strands the call unless the watcher or patch 14 is used | Ran: §0, 8 of 8 stranded. Read: `core/schedule.rs`, `wait_for_pending_alarm_pushes` | |
| 14 | *Our patch*, `lab/patches/rivet-alarm-stored.patch`: a wait until the engine has acknowledged the alarm. It rests on the library's list of unacknowledged events | P1 with `FROZEN_ALARM_STORED=1` | Ran: §13, 43 of 43 points. Read: `client/events.rs`, `handle_ack_events` | Not part of Rivet. A new version may need a new patch; without it the setting cannot be used |
| 15 | An actor's messages to the engine are applied in order, and are sent again after a reconnection until acknowledged | The watcher's proof that it is safe (alarm, then sleep) | Ran: §10, 0 of 31 false proofs; wake-up.md, `stored-order`, 42 of 42. Read: `gate/connection.rs`, `ActorHandle`; `client/events.rs`, `resend_unacknowledged_events` | The watcher calls itself ready too early, and a call can strand |
| 16 | An alarm or "no alarm" counts only for the life of the actor that sent it | P1 after a move | Ran: §13, 6 of 6. Read: `machine`, the comparison `event.epoch == state.epoch` | A late message of the old owner takes the new owner's alarm away |
| 17 | `has_scheduled_fire` is true for a job's action and false for a request from outside | An actor's program can tell its own job from a caller; the runner hands the flag on (`runner/dispatch.c`). Our own wake-up action looks at it since cd25f6b; before that a caller could set it off | Ran: §6, both ways. Read: `rivetkit-rust/packages/rivetkit-ffi/src/payloads.rs` | A program that keeps an action for its jobs would let outsiders in, or refuse the job |

## Servers that die, leave or change

| # | Rivet's behaviour | What rests on it | How we know | If it changes |
|---|---|---|---|---|
| 18 | A silent server is given up after `node_lost_threshold` and a fixed 5 s | How long a call stands still: about 45 s by default, 6 s at the lowest | Ran: §3. Read: `machine`, `STOP_LOST_MARGIN_MS`, `ENVOY_GONE_MARGIN_MS` | Only the times change |
| 19 | *Internal message:* who connects under a server's name and says "I hold nothing, I am stopping" is believed, and the actors move at the next request | The keeper's short takeover | Ran: §12, 30 of 30; §13, 10 of 10; on 3.1.5 §28, 10 of 10. Read: `gate/connection.rs`, `ToRivetStopping`, `drained_at`; protocol 14. Not a public interface | The keeper compares the version, knows 3.1.4 and 3.1.5, and says nothing to any other engine. Row 18 applies |
| 20 | Every server process gets a new random name | An old notice never meets a new server | Read: `client/envoy.rs`, `Uuid::new_v4` | A late notice could hit a healthy server: a needless move, see row 1 |
| 21 | When a server leaves in order, the engine starts its actors elsewhere without a request. `RK_REGISTRY_SERVE_ENDED` comes when they have left | P1 at a deploy | Ran: §0, 0 of 600 stranded; §4 | Calls wait for the next beat of their job |
| 22 | New and waking actors go to the highest `RIVET_ENVOY_VERSION` that is connected | Deploys and rollbacks: a rollback needs a **higher** number | Ran: §0, `deploy-low`. Read: `engine/packages/pegboard/src/index.rs`, `list_active_envoys_handler` | With `FROZEN_IMAGES` saved calls still find their own image; new calls may start in the wrong build |
| 23 | A server gets only actors whose names it registered | Different kinds of machines in one pool | Ran: §0, 16 of 16 | Calls reach a machine that cannot continue them |

## Messages to and from callers

| # | Rivet's behaviour | What rests on it | How we know | If it changes |
|---|---|---|---|---|
| 24 | If the server dies with a request, the caller hears "unknown" (`request_outcome_unknown`, `ups.consumer_closed`) and not "failed" | P7 | Ran: §0, §2, §13. Our client treats every error without an answer as unknown | Callers without a number believe that nothing happened |
| 25 | A broadcast is an attempt. It is not kept for a client that is away, and nobody learns whether it arrived | Why events carry a number, and why a client reads the state when it comes back | Ran: §13, of 9 events that were sent twice the client saw 4 never. Read: `core/context.rs`, `broadcast` returns nothing | |
| 26 | The gateway starts a sleeping actor and hands it the request. It keeps no order between requests | The watcher's visits, and requests between actors (P10) | Ran: §0, `route`; §11, 72 kill points | Sleeping calls are not visited |

## What our speed rests on

No promise depends on these; they decide how long a call takes. Numbers: §21.

| # | Rivet's behaviour | What rests on it | How we know | If it changes |
|---|---|---|---|---|
| 28 | A commit is answered only after a sync to the disk. An actor's commits come one after the other, so each has a sync of its own when nobody else commits | Fewer commits in a call make it shorter by about one sync each | Ran: §21, 600 commits, 1.0 per sync, on two machines | If answers came before the sync, calls would be faster and row 3 would no longer hold |
| 29 | Commits of different actors share a sync: one batch fills while the one before it is written. There is no timer | Many calls at once do not need as many syncs | Ran: §21, 11 to 18 commits per sync with 64 actors on a Mac, 1.5 to 1.9 on one CPU of a small server. Read: the log shard in the engine's source | Each commit would wait for all others |
| 30 | At most two requests to the log are under way per worker (`STORAGE__LOG_CLIENT_INFLIGHT_PER_WORKER`); what comes meanwhile goes together | How many share a sync | Ran: §21, with 1 more of them share it. Read: `engine/packages/depot-volume/src/ups/lanes.rs` | Only the times change |
| 31 | Statements run in the server's own SQLite; only the commit goes to the engine | A statement costs little, a commit much | Ran: §21, about 0.2 ms for a statement and 2.8 ms for the commit after it | Every statement would cost a way to the engine |

## What we must not rest on

- **The order of two requests to the library.** Sent without waiting for the first answer, the second can be carried out first: §15, 1 of 20 settings of a job. Read: `rivetkit-rust/packages/rivetkit-ffi/src/schedule.rs`, `rk_cron_every` hands each request to a task of its own.
- **That the end of an actor is reported.** If an action of it is still open 15 s after it was told to stop, `RK_EV_ACTOR_ENDED` never comes, and a new life can start at the same server beside it: §40, on a healthy connection too. Read: at that deadline the library aborts the task that sends the event (`rivetkit-core/src/actor/task.rs`, `rivetkit-ffi/src/registry.rs`).
- **That `core.internal_error` means a mistake in the statement.** One lost request for a page gives it too, after 30 s, at an actor that goes on: §38.

## Not known

- Whether storage keeps confirmed commits through a loss of power, and how an engine of several machines orders messages. Neither was run.
- How rare a fault is. The runs show what happens, not how seldom something else does.
