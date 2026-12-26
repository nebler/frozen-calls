# What the real engine did

**The version of Rivet's engine.** Sections 0 to 26 ran on **engine 3.1.4**, each of them, on both machines; every history names the version in its first line, and no other version is in them. **Sections 27 and 28 are the only ones on 3.1.5.** The library in our servers is commit `cfa0e60` throughout, whose source calls itself 3.1.4.

**Two servers were tested.** Sections 1 to 6 are about the first one (`main` f373981 and before), called "today's runner" there. The next section is about its successor, split into files (`integration` 90ba153), with the same scenarios.

## 0. The split server: what changed

24 December 2026, `lab/all.sh`, the same engine, kit and Mac. 67 scenarios; 64 gave the verdict written next to them in `run.py` at once. The other three were mistakes of the lab, were corrected and gave it in a second run. Six more (`first-save`) were added. A2 is broken in every run, because the outcome of a call that succeeded is not kept yet; nothing else is excused any more.

| | First server | Split server |
|---|---|---|
| Server killed, nobody visits (`wake-ships`, 7 s loss deadline) | 0 of 4 calls went on | **4 of 4**, the actors were back after 62 s. The server sets a repeating job every 60 s. Without that job (`wake-none`): 0 of 4 |
| The same with `FROZEN_WAKE_MS` 5, 15 and 30 s | not possible | 4 of 4 each, after 18 to 19 s, 16 to 17 s and 30 to 32 s |
| The answer and the end of the call (`reply-first`, `reply-stored`) | the answer left first (A5) | the end is stored first. A5 is judged in full in every run, and no run breaks it |
| Paused before the last commit, back after the takeover (`false-failure`) | said "failed" for a call that went on | says `wall.unknown`, after six failed attempts to read the row in 1.7 s |
| Told to leave (`leave`, `leave-ships`) | exits after 0.15 s; calls stranded | still exits at once, after 0.03 s. 3 of 40 calls stood still, until the job woke them **after 59 s**. Leaving only when serving has ended (`leave-whole`): 40 of 40, the three long waits after 21 to 23 s |
| Any fault at any moment (`random0` to `random7`) | 150 calls, 40 went on elsewhere, all ended once | 154 calls, 31 went on elsewhere, all ended once |
| One order, then silence (`idle-ships`) | never woken | the job goes at its next beat, not with the last call. So **every actor that was used is started once more**, 60 s later, for nothing |

The takeover times, the engine's refusal of an old owner, and what an old owner sees are the same as below.

**Rivet confirms what a new actor writes at its start before it is stored.** In one run the server was killed 0.02 ms after Rivet had confirmed the first write of a new actor, and the write was gone: the next start was a first start again. (Read, `rivetkit-core/src/actor/task.rs` and `state.rs`:) this is on purpose. Until a new actor is ready its commits stay in memory; then they are stored in one commit in the background, and the answers to callers wait for that. Ran: 189 of 407 first writes of new actors were confirmed within 1 ms, none of 426 for actors that existed. What it means:

- No harm for the wake-up job, the tables and the first load: they are lost together, before any call.
- A saved call was never lost so. In `first-save`, six times, the server is killed at the moment the first save of a new actor is confirmed; each time the call went on. No commit of a call in the full run was confirmed faster than 4 ms, out of 1606.
- (Inferred from the source) the first save could be confirmed early if its transaction began before the background commit. The caller would not be misled, because its answer waits. Something the call has sent outside after that save would be: a request to another actor should wait for more than the first confirmation, or carry a number that survives a repetition.
- The lab allows the loss of a start on which nothing was saved, and calls the loss of a confirmed save broken (rule L4 in `lab/judge.py`; planted, it is noticed).

**A confirmed job is not yet an alarm in the engine, and a kill in between strands the call.** Rivet confirms `rk_cron_every` when the job is in the actor's database. The message that tells the engine of the alarm is only queued then (read: `schedule.rs`, "the acknowledgement does not mean the engine received the alarm"). If the server dies before the engine has it, nobody wakes the actor.

| Ran | Calls stranded |
|---|---|
| `alarm-lost`: the job was removed, a new order sets it again, exactly that message is lost, kill (two runs) | **8 of 8** in each |
| `alarm-lost-first`: the same with the first job of a new actor | **8 of 8** |
| `alarm-arrives`: the same kill, nothing lost (two runs) | none |
| `alarm-lost-keep`: the job is moved to every 12 s instead of removed, then as in the first row (two runs) | none |
| `alarm-lost-first-keep`: that remedy, a new actor | **8 of 8**: there is no older alarm to fall back on |
| `again`: nothing is lost on purpose, killed at a save 5 to 105 ms after the job was confirmed again | first round 6 of 22 actors, second round 0 of 34 |

- The two rounds of `again` differ more than chance allows, and we do not know why (the load of the Mac is a guess). So there is no rate to quote, only that it happens without help. In the second round the unchanged server did as well as the one with the remedy: `again-keep` alone proves nothing, `alarm-lost` does.
- A confirmed save after the job does not prove that the engine has the alarm. One stranded call had its save confirmed 14 ms before the kill.
- What to do about it: [lab/wake-up.md](../../lab/wake-up.md), "The gap that is left".

**The server that leaves in order (`team/runner-2` 00af4c1) against the one in `main`** (three runs each, calls stranded):

| | `main` | 00af4c1 |
|---|---|---|
| `leave` | 5, 3 and 2 of 40 | 0, 0 and 0 of 40; the server ends after 0.8 to 1.2 s |
| `leave-ships`, `leave-whole`, `leave-killed`, `leave-hung` | 0 of 40 each time | 0 of 40 each time |
| `alarm-lost`, `alarm-lost-first` | 8 of 8 each time | 8 of 8 each time |
| `alarm-slept` | 0 of 8 each time | **8 of 8 each time**: it removes the job when the actor falls asleep |

**`main` 14f7c13, with call numbers and leaving in order** (25 December 2026, three runs each, the same engine and kit; `run.py 'leave*' 'false-failure*' second-pause 'owner-*' 'alarm-*'`):

| Scenarios | What happened |
|---|---|
| `leave`, `leave-ships`, `leave-whole`, `leave-killed`, `leave-hung` | 0 of 600 calls stranded; without a second fault the server ends after 0.6 to 1.6 s |
| `false-failure7`, `10`, `13`, `second-pause`, `owner-*` (a server that stands still or is cut off, and comes back) | all pass: one end for each call, and no caller hears "failed" for a call that went on |
| `alarm-lost`, `alarm-lost-first`, `alarm-slept` | 8 of 8 each time: the gap is still there |

The planted fault for the first row is the older server: the same `leave` strands 2 to 5 of 40 there (table above).

**The same with call numbers** (f18e57e merged, five runs each). The callers ask again with their number, as `calls/client.mjs` does. `numbered-leave`: 40 calls, all ended, their lines written once, and every caller got the answer. `numbered-pause3`, `7`, `13`, `30`: the server stands still for that many seconds while six calls wait; no caller heard anything but "unknown" before the recorded answer. Numbered calls are not in the lab's journal. They are judged from the server's own table and from what they wrote (`judge_numbered` in `lab/lab.py`), not by `history/check.py`. The planted fault is `numbered-*-off` below for a stranded call; a line written twice has had no planted fault here.

**The server's own watcher** (`FROZEN_WATCHER=1`, f18e57e). That server has no way to another actor yet, so it refuses to start with it. `lab/post.c` is one, over the engine's gateway, for the lab. Calls stranded, in each of five runs (two of them with a small patch to its proof):

| | without the watcher | with it |
|---|---|---|
| `numbered-lost-first`: the first alarm of a new actor is lost, kill | 8 of 8 | 0 of 8 |
| `numbered-lost`: the job was removed, the new alarm is lost, kill | 8 of 8 | 0 of 8 |
| `numbered-slept`: the actor slept in between | 8 of 8 | 0 of 8 |
| `numbered-kill8`, `12`, `20`: killed at that confirmed row, nothing lost | not run | 0 of 8 |

The calls ended 31 to 32 s after the kill: the watcher visits after 30 s. The watcher died with the server each time and was started by its own alarm. Its table was empty at the end. A pool's first numbered call waited 9 to 17 s, until the watcher took actors.

**The first proof of that watcher did not hold.** It took "the first thing a life hears is its own job" for proof that the engine has its alarm. But Rivet runs an overdue job at every start, whoever caused the start, so a lost alarm looked like one that had arrived: 7 of 7 runs stranded a call. The watcher in `main` proves it in another way; see section 10.

**Requests from server to actor through the gateway** (`route`):

| Trap | |
|---|---|
| Order | none. 100 visits sent at once arrived in another order. Only the numbers in the rows protect the watcher |
| An actor that sleeps | the gateway starts it and then delivers; 81 to 151 ms |
| An actor whose server was just killed, no other there | **no answer at all** within 40 s. The sender needs a limit of its own |
| An actor that does not exist (any more) | 404 `actor.not_found`. The watcher does not look at it: it visits such a row every 10 s, stays awake for it, and never drops it |
| Who may ask | **anybody whose request the gateway lets through.** The lab stored a made-up actor and removed a row, from outside. A removed row is a stranded call; the actions need a secret, or must be closed to callers |
| A visit before the first save | harmless as far as run: `numbered-kill*` ends with every call done and no row left |
| Encoding | `_store` and `_visit` need `x-rivet-encoding: cbor`, body `{"args": [...]}`, answer `{"output": ...}` |

**Deploys and a rollback** (`main` 2698eae with `FROZEN_IMAGES`; `lab/variants.sh`, then `run.py 'deploy*'`; three judged rounds). Builds A, B, C and then B again, one server each. Every server gets four orders that wait 25 s, and goes when the next one is there. Nobody asks again. The answer of an order names the build that wrote it, and `history/check.py` compares it. C has more memory than A and B, so nothing lies where it was.

| | Calls that ended as in their own build |
|---|---|
| `deploy`: old servers told to leave | 16 of 16, three times |
| `deploy-killed`: old servers killed | 16 of 16, three times |
| `deploy-low`: the rollback has B's old version number, 2, not 4 | 16 of 16, three times. But its four new orders went to **C**, as long as C was connected |
| `deploy-alone`, the control: no shared folder | 8 of 16, twice: those of build B. The others stand still |

All 16 ended on the last server, so calls of C went on after the rollback to B. Planted: a history in which one call should have ended in another build is refused for exactly that call. **A rollback needs a higher `RIVET_ENVOY_VERSION` than the build it replaces**: the engine gives new and waking actors to the highest version that is connected. Calls with a number are in section 7.

**Large values** (`big`, two complete rounds and one broken off, server and engine on one Mac, values that cannot be compressed):

| | |
|---|---|
| Largest transaction | 32,768 changed pages of 4 KiB, 128 MiB (read, and it is the limit that was met). 127 MiB were saved and came back the same; 128 MiB of data were refused as a whole. Rivet's C interface says only `core.internal_error`; the reason is in the server's log |
| Largest value | no smaller limit was met: one value of 127 MiB was saved. (Rivet's own key-value store takes 128 KiB, read) |
| Large is not safe | one transaction of 120 MiB failed with `QuorumUnavailable` in the engine, right after another of that size. Nothing of it was there afterwards |
| Write 0.7 MB | 93 to 362 ms as its caller sees it |
| Read 0.7 MB, actor awake | 3 to 50 ms |
| The same, the actor has to start on a new server | 7 to 279 ms, the query itself 4 to 60 ms |
| The same, the engine is new too | 1.3 to 2.7 s. **An actor with 100 bytes takes as long** (median 2.1 against 2.0 s). The query itself takes 5 to 26 ms, against 1 to 3 ms. A brand-new actor started in 60 ms then, so the 2 s belong to actors whose server was killed; why was not looked into |

The first actor after a kill waited 6 to 9 s, for the engine to give up the old server. What this cannot say: a read from object storage over a network. Here all files lie on the Mac, and its own file cache was not emptied.

**Binding an actor to a kind of machine** (`steer`):

- **By name: yes.** A server gets only actors whose names it has registered. Two servers in one pool, one without the name: 16 of 16 actors went to the other. Control, both have it: 8 and 8.
- **By pool: only if every request names the right pool.** A start that a request causes by key uses the pool in that request; a request by ID, an alarm or a repeated try uses the pool the actor was created in (ran for key and ID; alarm and repeated try read, `actor_machine/executor.rs`). Ran: an actor of pool `x` slept, was asked for by key under pool `y`, and **the same actor started on the server of `y`**. While it was awake in `x`, such a request reached it there. When its server was killed while it was awake, and `x` had no other, requests under `y` got `actor.no_nodes` (503) after 45 s, although `y` had a server; with a new server in `x` it went on there.
- So: separate names for separate kinds of machines, and pools beside them where all callers are ours.
- Regions: `rvt-region` is accepted and ignored (read).

Three ways to close that gap were built and run; two of them do: [lab/wake-up.md](../../lab/wake-up.md).

**Stopped again just after the second server wrote `woke`** (`second-stop1` to `3` killed, `second-pause` paused): the calls go on in the next life without a visit.

**A server whose clock is wrong** (`clock-*`; only the server and Rivet's library in it see the wrong time, the engine does not):

| Clock of the server | What happened |
|---|---|
| right | a wait of 30 s took 30.0 s; back 14.6 s after the kill |
| 20 s ahead, and the next server's is right | a wait of 5 s took 25 s |
| 20 s behind, and the next server's is right | a wait of 60 s took 40 s |
| 40 s ahead, the job left behind | back after 43.8 s: the alarm carries the server's time and fires on the engine's |
| 40 s behind, the job left behind | a wait of 30 s took 19.9 s; back after 15.9 s. No storm of messages: 30 to 60 bytes in 4 s |

**A server can learn the engine's time, but not through the C header.** The engine sends its time in milliseconds with every ping, every 3.0 s here, and it was right to about 1 ms (`engine-time`, read off the wire). Rivet's library only echoes it. Without a change to the library there is the `date:` header of `/health`, in whole seconds. `lab/patches/rivet-engine-time.patch` adds `rk_registry_engine_time`: the time in the last ping and its age by a clock that nobody sets. Ran, `told-time*`: with the server's own clock right, 60 s ahead and 60 s behind, 49 readings were 0.3 to 2.5 ms behind the engine's time, up to one ping old.

**Five calls that ended twice in an earlier run were a mistake of the lab.** It created its journal table and the trigger on it at the same time, Rivet carried out the trigger first, and it failed; the row of the ended call was then not deleted, and the next life ended it again. All of them had that failed statement; none of 301 calls without it ended twice. Corrected. Since then a second end cannot hide: rule L5 in `lab/judge.py` compares the ends that the servers saw confirmed, and it notices a planted one.

**Another answer that means "perhaps":** Rivet's `ups.consumer_closed`, "the consumer closed without replying; the operation may have executed". It came once, when an order arrived within milliseconds of a kill. Callers must treat it like `request_outcome_unknown`.

24 December 2026. Rivet engine 3.1.4 (the downloaded program), kit commit `cfa0e60`, Blood 0.0.19 images, macOS 26.6.1, one busy Mac. Commands: `lab/all.sh`, and for section 5 `python3 tests/real/run.py 'run-wake*'` with a patched library. **ran** unless it says **read** or **inferred**. The times come from a machine doing other work: they show the size, they are not benchmarks. "7 s" and "40 s" are `node_lost_threshold`; 40 s is the default, `start-engine.sh` sets 7 s.

**All verdicts come from `history/check.py`.** The full run had 63 scenarios. 61 gave the verdict written next to them in `run.py`. Two (`guard-armed`, `guard-removed`) did not count, because the kill missed the moment they are about; with that moment made explicit they passed in a second run. The histories of the full run were judged once more after the expected values were made stricter; no verdict changed. They were judged a third time by the checker of `main` f026e67, which wants the end of each wait in the history: the same verdicts. `stale-remove`, its two variants and `false-failure` were added after that and ran by themselves.

**Today's runner breaks two rules in every run.** It keeps no outcomes (A2), and it answers the caller before it stores the end of the call (A5). They are counted apart so that they do not hide anything else. `reply-first` shows the second one by itself: the caller had its answer, the server was stopped, and 19 s later another start ended the same call. The answer was the same only because this program computes the same one again.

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
- **What works today:** a repeating job, set and confirmed before the first save, removed when no saved call is left. The design, its races and its cost are in [lab/wake-up.md](../../lab/wake-up.md).

## 2. Is the old owner shut out when another server takes over?

**Yes, in every order of events we ran.** The other server finished the call once, and nothing the old owner tried afterwards is in the database.

| The old owner | sees at its commit | then |
|---|---|---|
| paused (SIGSTOP) just before the commit, released after the takeover | `internal_error`; the log says "envoy channel closed" | 12 more reads and writes over 12 s all fail; after the first, the actor's handle is invalid |
| paused just after a commit | that commit counts; its next write fails with `internal_error` | the same |
| cut off from the engine but running | `remote_indeterminate_result` ("may have completed, but its outcome is unknown"), 5 s after the commit | `closed`, then an invalid handle. Its bytes arrive after the split heals and change nothing |
| its own thread hangs, Rivet's threads go on, the actor is moved by hand | `transaction_closed` | the same error every time |
| paused, stuck or cut off for 2 to 4 s only (control) | success | the caller gets its answer |

- **The old owner says "failed" for a call that goes on** (`false-failure`, three pauses of 7 to 13 s). When it comes back, today's runner answers `internal_error` or `remote_indeterminate_result`, although the call then finishes in another life. That breaks A5. In our runs the caller did not hear it: Rivet's gateway had already said `request_outcome_unknown`, which is the honest answer. Do not rely on the gateway: after a failed commit the runner must not report a failure that is not recorded.
- **`internal_error` does not say whether the commit happened.** Treat every commit error as unknown and read the row again.
- **The engine refuses an old owner by itself.** In `refused` the old owner's commit is held back on the wire, the actor moves, the other server finishes the call, and only then does the engine get the commit. Its answer is `depot.head_fence_mismatch`, "actor is not running on this envoy", and the database has one finish. The control `refused-not` holds the same commit back for a second without a move: it is accepted.
- **An old owner cannot remove the newer owner's wake-up job.** The removal names no life, but it does not get through. In `stale-remove` the old owner is paused just before `rk_cron_delete`; the other server takes over, saves a call and sets the job; the old one goes on and removes. It gets `transaction_closed`, the job is still in the table, and after the new owner is killed the call goes on in a third server without a visit. In the control the new owner removes its own job by mistake, and the call is stranded. (Read: an alarm message from an old owner is ignored too, because the engine applies it only to the life it names.)
- **A hung server can get its actor back** (`owner-back`: paused for 35 s, nobody else there). It starts a second life of the actor in the same process. The first life's handle stays dead, its 12 further reads and writes fail, and the call finishes once.
- The old server's process stays up, and the actor's old handle never works again. A new start of the actor on the same server gets a new handle, which does.
- **A server whose own thread hangs keeps its actors.** Rivet put a moved actor back on the same hanging server once, and no caller got through for 90 s. Another time the move took 60 s.

## 3. How long until another server has the actor?

A caller asks all the time, four actors, three runs.

| `node_lost_threshold` | after `kill -9` | after a pause |
|---|---|---|
| 40 s, the default | 46 s | 59 to 61 s |
| 7 s | 13 s | 26 to 28 s |

So it is the threshold plus about 6 s, and a paused server costs 13 to 15 s more, because its connection must first be found dead. The "15 s" in documents is that connection check (`node_ping_timeout`, read), not the whole time. With nobody asking and no alarm, it never happens.

### Where the seconds go

One actor with a saved call, a caller that asks for stored state all the time, `kill -9`, a second server connected already. Twelve kills per row, times in ms after the kill: the middle value, and the largest in brackets. `run.py 'steps-*'` with the lab's server of main 2698eae, engine 3.1.4, then `lab/steps.py`. The Mac was shared with other jobs, so these numbers show the order of size and are not for publication.

| Engine settings | The engine asks the dead server to stop | It gives the server up | Another server starts the actor | Database open | Saved call read | Saved call finished | **The caller has stored state** |
|---|---|---|---|---|---|---|---|
| default (40 s) | 4 (19) | 45,007 (45,021) | 45,053 (45,062) | 45,061 (45,072) | 45,069 (45,079) | 45,091 (45,104) | **45,096 (45,110)** |
| 7 s | 16 (92), 10 of 12 | 12,022 (12,401) | 12,102 (13,435) | 12,119 (13,451) | 12,139 (13,464) | 12,206 (13,548) | **12,212 (13,558)** |
| lowest: 1 s | 14 (262), 11 of 12 | 6,030 (7,075) | 6,199 (7,210) | 6,260 (7,240) | 6,291 (7,278) | 6,381 (7,337) | **6,383 (7,341)** |
| the same, and the next server is only started after the kill | 68 (1,347), 11 of 12 | 6,065 (7,352) | 6,235 (7,498) | 6,261 (7,520) | 6,288 (7,578) | 6,348 (7,637) | **6,361 (7,641)** |
| default, and the engine is told | told at 80 (121) | 99 (143) | 2,111 (2,277) | 2,120 (2,318) | 2,142 (2,337) | 2,183 (2,410) | **2,187 (2,464)** |
| two waits lowered, and told | told at 83 (171) | 106 (192) | 249 (396) | 277 (454) | 300 (464) | 356 (499) | **356 (508)** |
| the same, and the next server is only started after the kill | told at 70 (124) | 106 (188) | 556 (837) | 568 (847) | 586 (859) | 623 (896) | **624 (902)** |

- **Nearly all of it is waiting to be sure.** The engine sees the broken connection within milliseconds. A closed connection does not prove a dead process, so it waits `node_lost_threshold` and a fixed 5 s more (read: `STOP_LOST_MARGIN_MS` and `ENVOY_GONE_MARGIN_MS` in `pegboard/src/actor_machine/mod.rs`). Our own part, from the actor's start to the finished call, is 40 to 180 ms. The image is not a step: a server loads it once, when it starts.
- **With settings alone the floor is about 6 s.** The threshold can go down to about 1 s, the 5 s cannot. A threshold of 1 s also has a price that was not measured: a server or a network that pauses for a second loses all its actors.
- **Telling the engine** (`tools/keeper/notice.py`) needs no change to the engine. Whoever started the server learns from the system that the process has ended. It connects once under the dead server's name, says "I hold nothing, I am stopping" and hangs up. These are messages that every server sends when it leaves. The engine then has its proof and moves the actor for the next request. The two waits are `actor_stop_resend_ms` 200 and `gateway_start_poll_after_ms` / `_interval_ms` 100; without them the gateway looks again only after 2 s.
- **What the notice cannot do:** when the whole machine or its network is gone, nobody can tell, and the threshold applies. It is an internal message of engine 3.1.4 (envoy protocol 14), not a promised interface. Nobody has asked Rivet about it.
- **A wrong notice** and the keeper that sends the right ones: section 12.
- **An engine patch** that makes the 5 s a setting would bring the floor of the settings from about 6 s to about 1 s (inferred, not built). For a killed process the notice is better, and for a lost machine the threshold, not the 5 s, decides what is safe. So no patch was written.

## 4. What happens when a server is told to leave?

Ten actors, orders arriving, seven actors with short waits and three with waits of 12 s; SIGTERM to one of two servers; nobody visits.

| | Calls that ended without a visit | Next start elsewhere, after SIGTERM |
|---|---|---|
| Today's runner (`leave`) | 36 of 40; **4 stranded** | only where a caller asked: 12 s |
| The same, but it leaves when Rivet says that serving has ended (`leave-whole`) | 39 of 39 | seven actors: 0.5 to 3.2 s; the three with a long wait: 21 to 23 s |
| Killed half a second later, with the guard (`leave-killed`) | 39 of 39 | already given up: 2 to 3 s; the others: 13 to 15 s |
| Hung half a second later, with the guard (`leave-hung`) | 40 of 40 | already given up: 2 to 3 s; the others: 31 to 34 s |

- **Today's runner leaves too early.** It exits at `RK_REGISTRY_SHUTDOWN_DONE`, which came 0.15 s after SIGTERM and does not mean that its actors are gone. `RK_REGISTRY_SERVE_ENDED` does. One line in `runner/server.c`: exit only for that event.
- **Rivet starts the actors elsewhere by itself**, without a visit and without an alarm. This holds only for an orderly leave.
- **A call that waits should not hold its actor back.** Rivet lets an actor finish for up to `ACTOR_STOP_THRESHOLD` (7 s here, 30 s by default). The three actors with a long wait used all of it, were cut off, and came back only after 21 to 23 s. Their calls were already saved. The runner should let go of an actor as soon as all its calls are saved and waiting.
- **"Empty" needs care.** Rivet said that an actor had ended while the answer to its last commit was still on the way. The lab counts an actor as gone when Rivet has ended it and every commit is answered. The runner should do the same before it says "empty" (A15).

## 5. Any fault at any moment

Eight runs with seeds 0 to 7 (`random0` to `random7`): a kill, a pause and a network split in random order, at random moments and for 1 to 15 s, while eight actors get orders; servers with the guard, no visits. 150 calls were accepted, 40 of them went on in another life, and all ended once. Four more seeds (`guard-random`) kill the server around the moment when the guard is removed.

## 6. What the engine does not keep: requests to the outside, and jobs

`run.py 'outward-*' 'fires-*'`, lab's server of main 2698eae, engine 3.1.4 with the 7 s threshold. A call sends one event to a connected client and asks for one scheduled job; the server is killed around that moment, and another server continues the call. Four runs per row, all four the same.

| The kill | Event sent | Client saw it | Scheduled jobs in the table |
|---|---|---|---|
| none | 1 | 1 | 1 |
| after sending, before the step is recorded | **2** | 1 | **2** |
| the same, job under a fixed name (`rk_cron_every`) | 2 | 1 | 1 |
| after the step is recorded, before sending | 1 | **0** | 1 |

- **Both kinds of request repeat.** That the client saw the event once is luck: the second one went out about 11 ms before the client was connected again. A call that takes longer to send again can show it twice (inferred). In the last row the client was not there when the event went out, and nobody sends it later. So an event is a hint: a client that comes back has to read the state, and a number in the event lets it drop a repeat.
- **No request number** (read): `rk_schedule_after` and `rk_schedule_at` make a random id for every request. A repeating job with a fixed name replaces the one before. The smallest change would be `rk_schedule_at` with an id from the caller and "insert, or ignore". That would not help once the first job has fired, because its row is gone by then.
- **A one-time job can be lost.** Rivet deletes the job and only then starts its action (read: `take_due_schedule_dispatches`).

| `fires-*`, 8 actors each | The action ran | Jobs left in the table |
|---|---|---|
| server killed after Rivet handed the job over, before the action (two rounds) | **0 of 8, 0 of 8** | 0 |
| server killed before the job is due (two rounds) | 8 of 8, 8 of 8 | 0 |
| as in the first row, but a repeating job with a name (two rounds) | 8 of 8, 8 of 8 | 8, it repeats |

- So a scheduled call belongs in a row of our own with its due time, written in the transaction of the step that asks for it, and the job only wakes the actor.
- `has_scheduled_fire` was false for a request from outside (one such call per scenario; also read) and true for a job's action. It tells the two apart.
- The runner has no operation for schedules yet. In these runs the lab's shim made the request at the moment of the broadcast.

## 7. Numbered calls across three builds, and two machines

**A to B to C** (`abc*`, server of 578d92e, images that answer with the name of their build): calls that wait while two deploys happen. Each accepted call has to end once, with the answer of the build that began it, and its caller has to hear it.

| | Ended with the answer of their own build |
|---|---|
| servers told to leave | 12 of 12 |
| servers killed | 12 of 12 |
| control: killed, without the image store | 4 of 12, the other 8 stranded |

**Two machines** (a Mac and a Linux server, recorded by the team that runs them, judged here with `history/check.py`): of 602 complete histories 601 pass, and 1 does not count, because the moment it was meant to test never came. 3,571 of the 4,873 calls ran on both machines. Five mistakes planted in the passing histories (a lost row, a double row, a changed answer, a call that never ended, a wrong answer heard) were noticed 2,767 of 2,767 times. Another 22 recordings broke off and cannot be judged: 14 times a server had not registered with the engine, 3 times an actor could not be read, and 5 never got to the moment they were made for. They are no passes. 22 of the 602 were made with a build that had uncommitted changes.

## 8. Calls saved as frames

`run.py 'frames-*'`, server of commit 0fa8e2a with `FROZEN_FRAMES=1`, engine 3.1.4 with the 7 s threshold, one run each. The images are three builds of a small compiled program that is not in this repository. Each kill run sends four calls to four actors; the server is killed at the point named, a second server with the same build has to finish the calls, and nobody visits. "Accepted" counts the calls that were saved before the kill; the others were answered with an error and left nothing behind.

| `kill -9` | Accepted | Continued on the second server | Ended once |
|---|---|---|---|
| all four are waiting | 4 | 4 | 4 |
| before the third call begins to wait | 3 | 3 | 3 |
| the first call has just begun to wait, its frame is stored | 1 | 1 | 1 |
| the third call has just begun to wait | 4 | 4 | 4 |
| before the sixth commit | 4 | 4 | 4 |
| after the sixth commit | 4 | 4 | 4 |
| before the third call ends | 4 | 2, the other two had ended | 4 |
| **together** | **24** | **22** | **24** |

- **Another build refuses, by name.** Build B without the image store met four frames of build A. It wrote `refused a saved call: other_build (number ...)` for each, and the four rows were the same to the last byte afterwards. When A came back it finished 4 of 4.
- **With the image store**, A to B to C and back to B with a kill at each change: 16 of 16 ended. The control without the store stranded 8 of 16.
- With `FROZEN_FRAMES=0` the same server saves the whole memory, and 4 of 4 went on. That the rows really were frames, or memory, was read from their first bytes in three runs (`waiting`, `other`, `memory`); in the others it follows from the setting.
- The 16 planted mistakes were noticed in all ten passing histories.
- Not run: frames under a pause or a network split, more than one run per point, and a call that was saved as memory and goes on as a frame.

## 9. Planted mistakes

`python3 lab/judge.py --planted` damages a passing history in 16 ways; `history/check.py` notices each of them. Two mistakes are planted in the server itself: `guard-early` and `guard-late` strand calls, and A1 says so. Of the 11 damages that the lab's own old judge knew, all have a counterpart there. What the shared format cannot carry is listed in [lab/README.md](../../lab/README.md).

## 10. The watcher's proof that the engine has its alarm

The watcher sets its job, asks to sleep, and calls itself ready only when Rivet puts it to sleep. The reasoning, from reading Rivet's source: the alarm and the wish to sleep go through one connection in this order, so an engine that acts on the wish has the alarm. Ready means: if this server dies now, the engine starts the watcher elsewhere without anybody asking.

Server of `main` 80f49eb, engine 3.1.4 with the 7 s threshold, `run.py 'proof-*'`. After the kill nobody asks. "Ready" is read from the watcher's own table.

| | Runs | Ready was stored, and no alarm |
|---|---|---|
| killed at the moment when ready is stored | 6 | 0 |
| killed 0 to 1000 ms after its job is confirmed | 7 | 0 |
| its first alarm is held on the way and lost with the server | 3 | 0: it never said ready |
| the alarm of its second life is lost | 4 | 0: the engine repeated the first one |
| the alarm is held and the engine sends the actor away, which also puts it to sleep | 1 | 0: it did not take that for proof |
| the connection breaks with the held alarm, the server connects again and is killed 0 to 300 ms later | 7 | 0: Rivet sends it again |
| the whole promise: a call is accepted on the next server, that is killed, nobody asks | 3 | 0: the call ended each time |
| **planted mistake**: ready is stored together with the job | 3 | **3** |

Where its alarm was lost and it had not said ready, nothing started it again. That is allowed: it accepts no number before it is ready, and the next request starts it. One engine process; the order of messages inside an engine of several machines was not tried.

## 11. Requests between actors

`run.py 'asks*'`, server of `main` 80f49eb with `FROZEN_ASKS=1` and libcurl, 7 s threshold. Four buyers on one server each ask a waiter on another one, over the engine's gateway; a third server is there afterwards. Each order has to be done once at both ends, and its caller has to hear one outcome.

| | Runs that count | Every order done once |
|---|---|---|
| nothing fails; with a deadline that passes; without kept answers | 3 | 3 |
| the asking server, the asked one, or both killed while all four requests are out | 3 | 3 |
| the asking server killed at each of the first 20 saves, just before it and as soon as it is sent | 40 | 40 |
| the asked server killed at each of the first 16 saves, the same | 32 | 32 |
| **the engine is told that the asking or the asked server is dead, and it lives** | 8 | 8 |
| **planted mistake**: a repeated request gets another number | 2 | **0**: orders were done twice, and A3 says so |

- After a kill the same request goes out again under the same number and gets the kept answer.
- In three of the kills of the asking server the thanks for one answer were lost with it, and after a passed deadline four answers were still kept. This is as designed: the receiver asks after ten minutes whether such an answer is still needed. The runs end before that; section 13 has the question itself, with a shortened time.
- The engine's token and the key of the requests were in no row and no log of the runs searched.

## 12. The keeper, and wrong notices

[tools/keeper](../../tools/keeper/README.md) tells the engine that its server died. Engine 3.1.4 with Rivet's default threshold of 40 s and the two settings `actor_stop_resend_ms` 200 and `gateway_start_poll` 100, `run.py 'kept*' 'told-*' 'replayed*' 'wrongly-told-*'`. All verdicts are from `history/check.py`. Busy Mac, 30 scenarios at a time: the times show the size.

One call waits, `kill -9`, a caller asks for stored state all the time. Milliseconds after the kill, the middle value and the range:

| | Kills | Engine told, after the server's end | The caller has stored state | Call ended once |
|---|---|---|---|---|
| the keeper's next server takes over | 15 | 129 (108 to 252) | **1,640 (905 to 2,593)** | 15 of 15 |
| two more servers are in the pool, each with its keeper | 15 | 150 (111 to 303) | **524 (422 to 718)** | 15 of 15 |
| the keeper is killed together with its server | 3 | nothing told | 45,869 (45,275 to 46,045) | 3 of 3 |

The first row contains the start of a new server on a busy machine. When the keeper is asked to leave, its server leaves in order, and it says that there is nothing to tell. In earlier rounds the keeper did not know the server's name if the engine was still starting; it now waits up to 10 s for the engine before the first start. Some kills of those rounds did not count, because the call had ended before the kill or the lab stopped looking too early.

Planted: 79 of 79 damages in five of these histories were noticed (one of the 80 is not possible in its run). Six mistakes planted in the keeper itself are noticed by `tools/keeper/test.py`, with a pretended engine.

**With the keeper's present wait** (the version that keeps a name for 1 s, 26 December, `run.py 'kept-among-[0-4]'`, server of bb43c74, Linux, process wall): two more new servers in the pool, five kills. The engine was told 131 to 150 ms after the server's end (middle 149), the caller had stored state again after 335 to 379 ms, and each call ended once, 5 of 5. Not to be compared strictly with the table: another machine.

**A second notice, or an old one.** Three notices at once for one dead server were all taken, and one more later changed nothing (5 of 5). An old notice for a name that is in use again (3 of 3) is a wrong notice, with the same effect. Rivet makes a new random name for every process (read), so this cannot come from a new server, only from one that was alive when it was reported.

**What a living server notices when it is reported as dead** (3 runs of `replayed`, 6 of `told-quiet`):

- It is not told, does not end and is not replaced. Its connection breaks, and it connects again under the same name in about half a second.
- From then on the engine gives it actors as before: alone in its pool it got 8 of 8 new ones, beside another server 3 or 4 of 8.
- An actor it had moves only if somebody asks for it in that half second. If nobody asks, it stays and its call ends there: 36 of 36.
- It learns that it has lost an actor when it is asked to stop it, or when its next commit is refused.

**A wrong notice at nine points of a call** (waiting, before and after commits, before the end and before the answer): 22 runs, each accepted call ended once. The other server took over every time; in two runs the end was stored before the notice, in the others it finished the call. The living server's late commits were refused and it said "unknown" to its caller, never a wrong answer. In one run the next start took 45 s: the reported server stood still, and the engine probably waited for it anew (inferred). Two repeats took 0.3 and 0.4 s.

**What a receiver sees** when the reported server is held just before or just after it sends an event and asks for a scheduled job (8 runs):

| | Sent by the reported server | By the one that took over | Events the client saw | Scheduled jobs | The counter |
|---|---|---|---|---|---|
| held after its save, before it sends; the other server took over (3) | 1 | 1 | 0 | 1 | 1 |
| held after it has sent; the other server took over (3) | 1 | 1 | 1 | **2** | 1 |
| no takeover (2) | 1 | 0 | 1 | 1 | 1 |

These events had no numbers (`FROZEN_EFFECTS` was off). For two servers that both have the actor, with numbered events, see section 25.

So the state stays right, and what goes outside can go out twice. That is the same as after a kill at this point (section 6). Requests between actors carry a number, and there nothing was done twice (section 11).

## 13. Frames, the stored alarm and numbered events on one server

Server of commit 5e8fd5b, engine 3.1.4 with the 7 s threshold. Busy Mac, no times published.

**Frames with kills** (`run.py 'frames-*'`, four calls to four actors, a second server with the same build finishes them, nobody visits). Killed just before commits 5 to 12 and just after commits 1 to 12, at each of the four moments when a call begins to wait, just after it waits, before its end and before its answer, and at six of the points of section 8: 41 runs that count, and every call that was accepted ended once. Kills just before commits 1 to 4 leave no accepted call and are not counted. A to B to C and back to B with a kill at each change: 16 of 16 ended; the control without the image store stranded 8 of 16, and A1 says so. All four waiting, a server that is told to leave, a build that refuses the other's frames, and whole memory instead of frames: one run each, all pass.

**Frames under the keeper** (`kept-frames-*`, Rivet's default threshold): 10 of 10 calls ended once. The caller had stored state after 498 to 704 ms when the keeper's next server took over (5 runs) and after 289 to 459 ms with two more servers in the pool (5). A first verdict on these ten was wrong: the lab had not told the judge that this program saves one step more. The recordings were judged again with that said.

**`FROZEN_ALARM_STORED=1`**, which needs `lab/patches/rivet-alarm-stored.patch` in Rivet's library and a server built with `LAB_FLAGS=-DALARM_STORED`: the server waits until the engine has the alarm before it says that a call is saved. Killed or cut off at 43 points (`server-*`): no saved call was left without an alarm. Three controls without the protection (`alarm-lost`, `alarm-lost-first`, `server-slept-off`) stranded calls, as they should; `server-beat-off` was expected to pass and did. For an actor that sleeps while its call waits, 8 kills with the setting pass; without it, 4 of the same 8 strand a call (`server-slept-off-waiting*`, together with `FROZEN_SLEEP_REMOVES_JOB=1`).

**`FROZEN_EFFECTS=1`** (`run.py 'effects*'`), with a client that stays connected. Each event carries a number as its last argument. The calls themselves had no number of their caller; for events of such calls see section 25. The client is the lab's own, not `client.mjs`:

| `kill -9` | Attempts to send | Bytes of the attempts |
|---|---|---|
| after the save, before the event is sent (6 runs) | 1, by the next server | |
| after it is sent, before that is recorded (9 runs) | 2, one by each server | the same, with the same number |

Of the 9 numbers that were sent twice, the client saw 4 never, 2 once and 3 twice. The 6 that only the next server sent it never saw, because it was still reconnecting. The 3 are `effects-twice1` to `effects-twice3`, in which the next server waits with its sending until the client is back. The first server is dead by then, so this does not show two living owners. Twice only if it was connected both times; never is possible because an event sent right before the kill may not leave the process, and because a client that is reconnecting misses what is sent meanwhile. The counter was equal to the count of numbers. Without the setting the events have no number, and a receiver cannot tell a repetition from a new event.

**A late "no alarm" from the old server** (`run.py 'late-clear*'`): the message of the old owner is held, the actor moves, the new owner sets its alarm, and then the old message goes to the engine. The new owner is killed half a second later and nobody asks. 6 of 6: its alarm started the actor on another server, and the call ended once. The engine applies such a message only to the life of the actor that it names (read).

**An actor that comes back to its old server** (`run.py 'back-*'`). A is reported dead while it lives, B gets the actor, B is killed or leaves, and the engine gives the actor to A, which still has the old one in memory. 13 of 13 (a call waiting 5, A held just before a commit 5, B leaving in good order 3): A starts the actor afresh from the database, with the saved call as B left it. The database of the old one is closed, so its late commit fails, and its caller is told "unknown". Every accepted call ended once and the numbers of the orders have no gap.

**The question about answers without thanks** (`run.py 'needed-*'`), with its ten minutes shortened to 20 s in the build; the real ten minutes were **not run**. After a passed deadline (1 run) and after lost thanks (4 runs that count) 10 answers were left; the receiver asked 10 times, and all 10 were released. A fifth kill left no such answer and does not count. The receiver looks only when a new numbered call reaches this actor or when the actor starts. With neither, no question went out in 100 to 130 s, and the answer stays.

## 14. The demo under the keeper, and the keeper dying alone

`tests/real/dots.py`, the server, driver and checks of [`demo/still-here`](../../demo/still-here/) unchanged, engine 3.1.4 with Rivet's default threshold. 48 actors with 3,072 waiting calls on one server, `kill -9`. Milliseconds after the kill until an actor starts on the new server:

| | First | Middle | Last of 48 |
|---|---|---|---|
| the keeper tells the engine, and every actor is asked for (2 runs) | 720; 670 | 1,028; 921 | **1,066; 938** |
| the keeper tells the engine, nobody asks (1 run) | 1,450 | 4,552 | **6,915** |
| the keeper tells nothing, every actor is asked for (1 run) | 45,222 | 45,911 | **47,229** |

One notice is enough for all 48; it was sent 160 to 180 ms after the server's end. If nobody asks, each actor waits for its own alarm, which this demo sets every 5 s. In all four runs all 3,072 calls were loaded and ended: 3,071 right pixels and the one crash that the demo plans. Busy Mac: the times show the size.

**The keeper is killed and its server lives** (`run.py 'keeper-dies-*'`, 3 of 3): the call that waits there goes on and ends once. A new keeper starts a server of its own beside the first; when that dies it names the right one, 79 to 86 ms after the end, and the first server stays connected. When the first server dies later, nobody tells the engine, and stored state is back after 45.7 to 46.2 s.

Planted damage in seven histories of sections 13 and 14: 112 of 112 noticed (16 each).

## 15. The repeating job, set again

`run.py 'every-*'`, server of commit 5e8fd5b with Rivet's library as it is, engine 3.1.4 with the 7 s threshold, one run. The lab sets a job of its own; the server's job is switched off.

**In the job's table** (`every-table`, 5 actors, all the same):

| Set again with | The next time |
|---|---|
| the same period, 3 s later | stays as it was, to the millisecond |
| a shorter or a longer period, or one that differs by 1 ms | counts from now |
| 4,999 ms, 1 ms, 0 or less | refused (`schedule.invalid_interval`), and the job stays as it was |
| 5,000 ms | taken; it beats every 5 s |
| the same period, after a beat | stays: the old time and one period |

**At the engine.** The server is killed 2 s after the last setting, another one is there, nobody asks. 8 actors each, seconds after the first setting:

| Set to | Due | Started on the other server |
|---|---|---|
| 60 s | 60 | 61.1 to 62.7 |
| 60 s, and 3 s later 25 s | 28 | 29.2 to 30.6 |
| 25 s, and 3 s later 60 s | 63 | 64.3 to 65.9. The earlier alarm is gone |
| 30 s, and 10 s later 30 s again | 30 | 31.6 to 33.0 |

Planted: a scenario that expects another period to keep the old time fails, as it should (due 75, started after 76.2 to 78.0).

- **Set again every 2 s for 32 s:** with 10 s each time it beat 3 times in 3 of 3 actors; with 10,000 and 10,001 ms in turn **never**, 3 of 3. Each change starts the wait again.
- **Two settings without waiting for the first answer: the last one does not always count.** In 1 of 20 actors Rivet answered the second first, and the period of the first stayed. So wait for each answer before the next request.
- So the next beat can be moved to any time at least 5 s ahead, earlier or later, by setting the period to the time that is left. The new period has to be counted from the earliest row of all, because the old beat is gone. It repeats from then on, until it is set again.

## 16. Frames that are bound to their request

Server and images of commit cf6064b, engine 3.1.4, `FROZEN_FRAMES=1`, one run each. There the server gives a frame's stored answer only to the request that the frame names. `run.py 'frames-*' 'kept-frames-*'`, with `LAB_OLD` naming a server and an image of 5e8fd5b, from before that.

| | Calls accepted | Ended once |
|---|---|---|
| killed at 43 points (the points of section 13); a second server goes on, nobody visits | 170 | 170, of these 143 on the second server |
| builds A to B to C and back to B, killed at each change, frames open | 16 | 16 |
| the same without the image store (control) | 16 | 8; the others are stranded, and A1 says so |
| told to leave; met by another build; saved as memory; all waiting | 16 | 16 |
| under the keeper, Rivet's default threshold | 10 | 10; stored state after 244 to 736 ms |

**A frame row of an image from before the commit**, on a new server that gets the old image from the store:

| Saved by the old server as | Continued by | |
|---|---|---|
| a frame | the new server | **4 of 4 end as `wall.damaged`, `frame`**, once each. Nothing was saved or sent for them, no row is left, and each actor answered a new call |
| a frame | the old server (control) | 4 of 4 end as usual |
| memory | the new server | 4 of 4 end as usual |

So a call that is a frame does not survive this change of server, and its caller gets no result. Before such a deploy the frames have to be finished on the old server. `FROZEN_FRAMES` is off by default, and calls saved as memory are not touched. A call with a number was not tried here; its recorded outcome would be the failure (read).

**A program that asks for its answer the old way:** with `wall_late_answer` it does not link (`undefined symbol`). With the bare `hvc #5` and no request named it runs until its first wait; 4 of 4 calls ended as `wall.damaged`, their callers heard that, nothing was done after the wait, and the server went on.

Planted damage in six of these histories: 96 of 96 noticed. Not run: frames under a pause or a network split.

## 17. The job that wakes an actor for planned calls

Server of commit cd25f6b with `FROZEN_PLANS=1` and `FROZEN_WAKE_MS=15000`, engine 3.1.4. The table of planned calls is the stand-in of `tests/everypoint`, which starts none of them, so only the job is looked at: no planned call was run. `run.py 'plan-*'`; the servers are in `build/lab/servers/plans` (the comment at `planner` says how they differ).

| | Seen |
|---|---|
| The job at each stage: a call is open; a planned one waits; its time comes while a call is open; none is left; only one in 2030 is left | as it should be, in 10 of 10 actors, 5 of them with `FROZEN_ALARM_STORED=1`. When a call ends the job changes only at its next beat |
| Killed while a call is open, while only a planned one waits, and with a planned one sooner than the usual beat; nobody asks | 48 of 48 actors started elsewhere, 1.1 to 3.3 s after the time that counts |
| Many calls and plans at once, every message to and from the engine 40 ms late | 1,965 changes in 50 actors, never two at the same time; the last one asked for is the one that stays |
| Rivet refuses a period: at the start once and three times, for a planned call once, at a beat once | 24 of 24 refusals are in the log; every call was answered; the job is right again before the planned time |
| A caller from outside asks for the action `_frozen` | 30 of 30 times "no action named", as for any unknown name; the job stays |

**A planned call whose time has come can be passed over, again and again.** When the job is set again, the server looks for the earliest call that is not yet due. One that is due and has not had its beat is not among them, and the job can move later. 5 of 5 actors each:

| Rounds of two further plans, 3 s before a planned time and 0.7 s after it | First beat after the first planned time |
|---|---|
| 0 | 0.0 to 0.1 s |
| 1 | 9.8 s |
| 3 | 29.4 s |

In the runs with many calls, 59 of 1,280 planned calls got their beat more than 5.5 s late, at worst 11.9 s. `plan-pushed-1` and `-3` expect this failure; they have to pass when it is repaired.

After the last planned time has passed with a call still open, the job keeps its short period (9 s instead of 15 s in these runs) until that call ends. That costs beats and nothing else.

Planted: a server that sends two changes of the job at once (seen in 31 of 40 actors), one whose job does not know what is planned (it started the actors 27.0 to 28.6 s late), and the server of cf6064b, which carries out the outside call. All fail, as they should.

## 18. Giving back the actors of a server that leaves

One waiting call per actor; SIGTERM to its server while another one is connected. Server of commit cd25f6b, engine 3.1.4, both with their default settings. `run.py give-100-0` and so on, one at a time, three runs each. **Two servers, the engine and the callers shared one Mac that was busy with other work (load 7 to 20).** So these are not speeds of Rivet or of the server; what counts is their shape.

| Seconds after the signal, for the last actor | 100, nobody asks | 100, all asked for at once | 1,000, nobody asks | 1,000, all asked for |
|---|---|---|---|---|
| it has left its server | 0.5 to 0.9 | 0.5 to 0.8 | 5.4 to 10.4 | 9.0 to 11.3 |
| it is started on the other | 3.5 to 3.9 | 3.0 to 3.5 | 15.7 to 18.2 | 13.8 to 17.6 |
| its call is known there | 3.5 to 4.0 | 3.1 to 3.5 | 15.7 to 20.5 | 16.4 to 20.5 |
| **One actor, middle:** from leaving to its start | 2.3 to 2.6 | 2.0 to 2.3 | 5.6 to 10.9 | 8.4 to 9.8 |

- Every call ended once: 600 of 600 with 100 actors, 5,903 of 5,903 with 1,000 (974 to 990 in each run, see below). The calls that waited until later were at most 0.2 s late with 100 actors, and 0.9 to 1.5 s with 1,000, which were due almost together.
- The actors are told to leave one after another. An actor whose calls only wait leaves within milliseconds of being told.
- Most of the time lies between leaving one server and starting on the other. When the engine itself has the actor back was not seen.
- **Waiting actors do not wait for busy ones:** with 10 more actors whose calls still ran, the 100 others were started after 3.5 to 4.0 s. With 1,000 it was not shown: only 19 to 26 of the 100 further calls were running at the signal.
- **Putting an actor to sleep until its call is due** instead of giving it back is not something this server can do.
- Of 1,000 actors started with 64 on their way at a time, the engine's storage failed for 25 to 53 (`storage_failed`), and the engine stopped them. With 16 at a time it was still 10 to 26. They are not counted above.

### Two servers that take the actors

Do the starts come faster if two servers are there to take them? Commit 7ec1d01, engine 3.1.4, one waiting call per actor, nobody asks: `run.py give-100-to1-0`, `give-100-to2-0` and so on, one and two servers in turn within 12 minutes. Everything shared one busy Mac (load 33 to 46), so again only the comparison counts.

| Mean time between one start and the next, each of three runs | One server takes them | Two servers take them | Each of the two |
|---|---|---|---|
| 100 actors | 19.8, 19.8, 23.9 ms | 20.2, 19.4, 19.8 ms | 32 to 48 ms |
| 400 actors | 7.7, 35.2, 9.7 ms | 10.7, 34.2, 42.8 ms | 16 to 86 ms |

- **A second server does not make it faster.** With 100 actors the starts come at the same pace, and each server gets about half of them (57, 61 and 59 of 100 on the first). So the receiving server does not set the pace.
- **What does set it was not separated:** the engine, the server that leaves and the machine are shared by both. A receiving server on a machine of its own is below.
- **It is not a fixed pause between two starts.** With 400 actors the mean went down to 7.7 ms, and in that run half of the starts came within 0.1 ms of the one before. The runs with 400 differ too much among themselves to compare one server with two.
- Every call ended once: 1,500 of 1,500 with one server, 1,500 of 1,500 with two.

**One of the two on another machine.** Commit bb43c74, engine 3.1.4, 100 actors, `run.py give-100-to1-0`, `give-100-to2-0`, `give-100-far`, one run each within three minutes. The engine, the server that leaves and the caller stayed on the Mac (load 20 falling to 7). The far server ran on a Linux server and reached the engine through an SSH tunnel; the time of a round trip was not measured.

| Time between one start and the next | Mean | Middle | Started by each |
|---|---|---|---|
| One server takes them, on the Mac | 19.9 ms | 11.1 ms | 100 |
| Two, both on the Mac | 21.4 ms | 9.8 ms | 51 and 49 |
| Two, one on the Mac and one on Linux | 23.8 ms | 14.7 ms | 36 on the Mac, 64 on Linux |

- **A receiver on a machine of its own does not make it faster either.** So the machine of the receiving server does not set the pace, as far as one run can say.
- The engine and the server that leaves still shared the Mac. Which of the two sets the pace stays open.
- Every call ended once: 300 of 300.

## 19. Planned calls from the save to their run: a first try

**A smoke run on a commit that nobody had reviewed** (64bb9b3, the table of `calls/` with planned rows, `FROZEN_PLANS=1`), engine 3.1.4, once each, with no planted fault. It says that the way through exists, not that it is safe. The scenarios were called `later-*`; section 20 has their successors. Image: `tests/everypoint/guest.c`, whose action `later` writes two lines, so a second run would be seen. Each call is planned 9 s ahead, if nothing else is said; nobody asks for the actors after a kill.

| | Planned calls that ran once | When, after it was planned |
|---|---|---|
| nothing happens | 4 of 4 | 9.0 s |
| planned by a call with a number, asked for twice | 4 of 4, planned once | 9.0 s |
| planned 75 s ahead; all actors sleep; their server is killed 30 s before the time | 4 of 4 | 75.1 s |
| killed at save 1, 2 or 3 of the planning call. 2 lies between the save of the plan and the change of the job | 3 of 3 | killed after the plan was saved: 16.5 and 17.5 s |
| the same for a call with a number, at the rows 1 to 5; the fifth is a save of the planned call itself | 5 of 5 | killed after the plan was saved: 16.7 and 16.8 s; at the fifth 25.8 s, 16.8 s after the kill |

The lateness after a kill is the time until the engine starts the actor elsewhere. Killed before the plan was saved, the planning call went on there and planned anew.

## 20. Planned calls and sealed rows, judged

**On a commit whose own tests were still running** (7ec1d01: planned calls, the table of `calls/`, sealed rows), engine 3.1.4 with `node_lost_threshold` 7 s, on a busy Mac. Servers and program: `lab/planned.sh 7ec1d01 8354942`; scenarios: `run.py 'timed-*' 'pushed-*' plan-pushed-3`. A planned call writes a line, waits 3 s and writes another. Nobody asks for the actors again. If nothing else is said, `FROZEN_KEY` is set and the call is planned 9 to 12 s ahead.

`history/check.py` judges the runs with its rules for planned calls (A22, A11, A2). The lab records them with triggers in the actor's database, in the transaction of each commit (`lab/planned.py`). `lab/test_planned.py` damages such a history in eight ways, and each is named. Not seen: a start up to 1 ms too early.

| | Planned calls that ran exactly once | Began after their time |
|---|---|---|
| 30 s ahead: without a number, with one, without `FROZEN_KEY` | 24 of 24 | 0.04 s at most |
| 20 min ahead, the actors asleep in between; in one of two runs their server is killed half-way | 16 of 16 | 0.35 to 0.45 s |
| 75 s ahead, all actors asleep, their server killed before the time: the same three kinds | 12 of 12 | 0.1 s |
| 12 calls for each of 4 actors, almost together; without and with a number | 96 of 96 | 0.02 s |
| killed at 25 points, three times each: before, at and after every save of the planning call and of the planned one, between the save of the plan and the change of the job, and after that change | 75 of 75 | 46 within 1 s; 29 later, at most 19.9 s |
| killed as the time comes: 0.1 s before it, at it, 30 ms, 100 ms and 1 s after it | 96 of 96 | up to 20.0 s |

- **Killed before the first save**, nothing is there and nobody was told otherwise: 3 of 3. Killed while the first save of a call with a number was on its way: nothing in 5 of 6; in 1 the save had arrived, and the call was planned and ran.
- **The push-back is gone.** With the stand-in table of section 17, further plans made close to the time no longer move the job: it came 2.0 to 2.1 s after the time (0, 1 and 3 rounds, 5 actors each). The same scenario on cd25f6b still fails.
- **Planted faults:** a table that starts calls 0.2 s early breaks A11, 4 of 4; a start that does not look for planned rows breaks A22, 4 of 4.

### Going back to the build before, and forward

The other server is `main` 8354942, which knows neither planned calls nor sealed rows. 4 actors in each run.

| | With `FROZEN_KEY` | Without |
|---|---|---|
| planned call, back to `main` | **lost**: ended as `call.damaged`, 4 of 4, and never ran | waits, 4 of 4 |
| planned call, back to `main` for 60 s, then the newer build again | **lost**, 4 of 4 | ran once, 4 of 4, 61 to 64 s late |
| an open call with a number that waits, back to `main` | **lost**: `call.damaged` after its first write, 4 of 4 | ran to its end, 4 of 4 |
| the same, forward from `main` to 7ec1d01 | **stands still**: "refused: no_seal; it stays as it is", 4 of 4, still so 30 s after its time | ran to its end, 4 of 4 |

- **Why it is lost** (read, and it fits the log): `main` computes a plain sum over the row, and a sealed row has another one. It takes the row for damaged, and a start is where such calls end. The newer build leaves a row alone that it cannot judge.
- `docs/seal.md` says this, and gives the order that avoids it: first a build that knows sealed rows everywhere, without a key; then the key with `FROZEN_UNSEALED=1`; then `FROZEN_UNSEALED=0`. These runs skip the first two steps on purpose and show what that costs. The order itself was not run here.
- **The contract** (section on rolling back past scheduled calls) speaks of rows that are stranded. That is so without a key. With one they are lost, and nothing can bring them back. It also expects them to stay stranded when the newer build returns; here the actors still had their repeating job, and all 4 ran.
- The setting `FROZEN_PLANS=0` on the same build does not strand what is planned already: 4 of 4 ran, 1.2 to 2.6 s after their time, although their server was killed 15 s before.

### What was wrong with the lab first

The first run of the rollback for open calls killed the server after the calls had ended, so its four passes said nothing. The first planted early start had no effect. Six runs at the due time did not begin, because of a wrong pool name. All were corrected and run again; the numbers above are from the corrected runs. Not run: a stop of the engine itself, planned calls on two machines, a change of the key.

## 21. What one commit costs in the engine

Engine 3.1.4 and a server that does nothing but save (`lab/commits.c`, no runner), measured with `lab/commits.py`. The steps come from the engine's own counters. Three rounds; within a round the variants took turns. A commit is a row of 100 bytes in a transaction of its own, if nothing else is said. **The times are for comparing, not for publishing:** both machines had other work.

- **Linux:** an ARM server with 1.5 CPUs allowed to us, load 7 to 18. In the first two runs engine, server and callers shared **one** CPU (`--pin one`).
- **Mac:** load 40 to 95.

### One commit after the other

| | Linux, one CPU | Mac |
|---|---|---|
| commits | 600 | 600 |
| what the server waits for, mean | 2.7 ms | 8.4 ms |
| of that: the request to the engine's log | 1.6 ms | 6.1 ms |
| in it, writing the file | 0.3 ms | 1.1 ms |
| in it, the sync to the disk | 0.9 ms | 4.7 ms |
| CPU time of the engine / of the server | 1.2 / 0.6 ms | 1.4 / 0.5 ms |

- **Every commit has a sync of its own here:** 600 commits, 1.0 per sync. Nothing else is there to share it with.
- **The sync is the largest step.** The rest is mostly CPU time of the two processes.
- `BEGIN`, two statements and `COMMIT` as four requests: 0.2 ms for each of the first three on Linux, then the commit. The statements run in the server's own SQLite; only the commit goes to the engine.

### Many actors at once: the engine does group

Commits of different actors share a sync. One batch is being filled while the one before it is written; there is no timer (read: the log shard in the engine's source).

| Commits per sync, each round | 8 actors | 64 actors | Mean wait at 64 |
|---|---|---|---|
| Mac | 2.6, 3.0, 2.5 | 14.9, 17.6, 11.2 | 43 ms |
| Linux, 1.5 CPUs | 2.2, 2.2, 2.1 | 4.6, 4.2, 3.5 | 54 ms |
| Linux, one CPU | 1.8, 1.6, 1.7 | 1.8, 1.5, 1.9 | 94 ms |

(1,200 commits at 8 and 3,840 at 64 in each row.)

- **How much is shared depends on the CPU.** The less CPU the engine has, the more its commits reach the log one by one, and each gets its own sync. This is probably why another measurement on that server saw almost no sharing.
- **With 64 actors on one CPU the wait is CPU time and not the disk.** Engine and server used 1.47 ms of CPU for a commit; 64 of those are 94 ms, and 94 ms is what was measured. The same sum fits the three other settings below within 2 ms.

### Settings

64 actors, one statement, Linux on one CPU, 3,840 commits each. The first two and the last two were measured in two runs, a minute and a half apart.

| Engine setting | Commits per sync | CPU for a commit, both processes | Mean wait | Safety |
|---|---|---|---|---|
| default (two requests to the log under way per worker) | 1.5 to 1.9 | 1.47 ms | 94 ms | |
| `STORAGE__LOG_CLIENT_INFLIGHT_PER_WORKER=1` | 2.3 to 2.4 | 1.23 ms | 80 ms | the same: the answer still waits for the sync (read) |
| the same, `=8` | 1.5 to 1.6 | 1.46 ms | 91 ms | the same |
| `STORAGE__LOG_SHARD__PREALLOCATE_SEGMENTS=false` | 3.5 to 4.3 | 1.08 ms | 68 ms | the same, but a single commit waits longer: its sync took 2.3 ms and not 1.6 |

- **With 1 instead of 2, more commits share a sync on both machines** (Mac: 19.9 to 24.6 for 11.2 to 17.6), and a single commit does not wait longer. It is the one setting worth trying. It was not run together with our server.
- No setting was found that leaves the sync out. We would not recommend one.
- **Planted fault:** the script is told to count one save more than there was; the run turns red.

### The way through the gateway

An action that saves nothing, Linux on one CPU, three rounds of 400 requests one after the other; the middle request of each round.

| | Connection kept | A new one each time | CPU of the caller |
|---|---|---|---|
| the engine's `/health` | 53 to 56 µs | 194 to 207 µs | 22 / 95 µs |
| an action, caller written in C | 962 to 1,009 µs | 1,167 to 1,289 µs | 40 / 138 µs |
| the same, caller written in Python | | 1,983 to 2,159 µs | 793 µs |

- **A new connection costs about 0.2 ms.** The way through the engine to an actor and back costs about 1 ms, nearly all of it CPU time: 0.5 ms in the engine and 0.5 ms in the server.
- **A caller in Python adds about 0.9 ms to every request.** That is the measuring, not the system.
- **A CPU of its own for the caller** did not make single requests faster: 1,260 to 1,310 µs with a kept connection. With 64 callers the middle request took 51 to 54 ms, and 52 to 63 ms on the shared CPU. On the Mac this cannot be set: macOS does not let a program choose its CPU.
- With 64 callers on one CPU, 64 times the CPU time of one request is 54 ms: again a queue for the CPU.

## 22. The end of a call in the commit of its last write

`FROZEN_JOIN_END=1` on commit 42105e4 (a branch, not in `main`), engine 3.1.4. Built with `lab/ending.sh 42105e4`. On this branch 1 is the default; 0 is the ending as before.

### Is it safe on the engine?

`run.py 'ending-*'`: 4 calls in each run, a write, a wait of 4 s and two more writes. The server is killed before or after each commit, before the wait, while waiting, before the end and before the reply; another one finishes the calls.

- **All 78 runs pass:** 37 with the ending as before, 37 with the shorter one, and 4 with the shorter one and saved frames.
- **Two planted faults are found:** a server that takes a call for ended one write too early (its last write is missing, 4 of 4 calls), and one that tells the end and keeps the row (the calls never end, 4 of 4).
- **The first fault passed at first.** The kill had taken every caller with it, so nobody was left to hear the empty answer. `lab/judge.py` now also looks for the last write of every order that ended. That names no other run among 414 histories.
- **The other scenarios with the shorter ending:** 190 as expected and 12 not. **None of the 12 is the ending's doing.** They ran again after the corrections below, on commit 4ebd52d, with both settings within five minutes:

  | | What was wrong the first time | Again: ending as before | Again: shorter |
  |---|---|---|---|
  | `safe-watcher1`, `3`, `8`, `safe-watcher-busy0` to `3` | the lab's own requests carried an old token, so no call was ever saved | pass, 7 of 7 | pass, 7 of 7 |
  | `safe-watcher-late` (planted mistake) | the same | found | **not found**, see below |
  | `guard-early`, `stale-remove-control` (planted mistakes) | the lab planted them only at an end with a commit of its own | found | found |
  | `alarm-slept` (either result is allowed) | 15 s were too short on the busy machine; now 40 s | calls stranded | calls stranded |
  | `owner-split` | a new check of the judge asked for something that this scenario does not do | pass | pass |

  `safe-watcher-late` lets a call be saved before its actor is registered with the watcher, and kills the server at the first confirmed save. That was a race: in the second run the actors whose calls were saved had been registered 0.1 s earlier, so nothing was stranded. The server was dead before any call ended, so the ending could not matter. The registration now comes 3 s late on purpose, and with that the stranded call is found with both endings (26 December, 4ebd52d, on Linux behind the process wall).

**Again on the final commit 4f596f3** of the branch, which has the scheduled calls of bb43c74 in it and 0 as the default: `lab/ending.sh 4f596f3`, `run.py 'ending-*'`, 25 December, Linux, ARM64, **behind the process wall, a test wall**. **78 of 78 runs pass** (37 as before, 37 shorter, 4 shorter with frames), and both planted faults are found.

**A part of it on a Mac, behind Apple's hypervisor, the real wall** (4f596f3, 26 December, load 12 to 18): `run.py 'ending-1*' ending-0 'ending-planted-*'`, that is the whole list with the shorter ending, with and without frames, and one run with the ending as before. **42 of 42 pass**, and both planted faults are found. The 36 stops with the ending as before were not repeated there on this commit.

### A call planned in the last write

`main` **90acb65**, `lab/ending.sh 90acb65`, `run.py 'last-plan-*'`, `FROZEN_PLANS=1`, 25 December, Linux, **the process wall (a test wall)**. A call without a number writes twice; the second write plans a call for 5 s later, and with the shorter ending that commit also holds the end. Three runs of each:

| What happens to that commit | Actors in a run | Planned calls that ran once, shorter ending | The latest start after the time | The same, ending as before |
|---|---|---|---|---|
| nothing | 4 | 12 of 12 | 0.01 s | 12 of 12, 0.01 s |
| it happens, but the server hears that the storage failed (`LAB_LOSE=2`) | 4 | 12 of 12 | 0.01 s | 12 of 12, 0.01 s |
| the server is killed before it; another one goes on from the row | 1 | 3 of 3 | 0.01 s | 3 of 3, 0.01 s |
| the server is killed after it | 1 | 3 of 3 | 11.6 s | 3 of 3, 11.0 s |

- **24 of 24 runs pass.** In the second case each server lost the reply, asked for the row and, with the shorter ending, found none.
- The late start after a kill is the time until the engine gives the actor to another server.
- **Planted:** the fix 4ebd52d taken out. All 4 planned calls are found missing.
- **That mistake does more harm than a late start.** In 90 s none of the 4 calls began. The server's repeating job came every 5 s all that time, and the server did not start a call that was overdue in its table: a server starts planned calls by a time that it keeps in memory (`t->first` in `calls/calls.c`), and the job does not read the table for it. By reading the code, a new start of the actor would find them; that was not run. No such case is known without the planted mistake.

### Is it faster?

`lab/commits.py --only ending --rounds 4 --variants default,inflight-1`: a call of three rounds of "write, wait 1 ms", without a number, on the server without the lab in it. The four combinations took turns within two minutes. A Mac with other work (load 28 at the start), so only the comparison counts.

| | Ending as before | Shorter ending | |
|---|---|---|---|
| syncs for a call, one at a time (400 calls) | 4.03 | 3.05 | one less, as designed |
| time of a call, mean | 43.3 ms | 33.3 ms | 23 % less |
| the middle call, each round | 29.2, 28.7, 45.8, 42.9 ms | 26.9, 24.1, 35.0, 25.5 ms | less in 4 of 4 rounds |
| CPU time of the engine for a call | 6.2 ms | 4.6 ms | |
| 64 at once (2,560 calls): mean | 126 ms | 110 ms | 13 % less |
| the middle call, each round | 107, 95, 100, 115 ms | 82, 76, 106, 114 ms | less in 3 of 4 rounds |

**Together with `STORAGE__LOG_CLIENT_INFLIGHT_PER_WORKER=1`** (section 21):

| Mean time of a call | Ending as before | Shorter ending |
|---|---|---|
| one at a time: setting 2 (default) / 1 | 43.3 / 49.0 ms | 33.3 / 38.0 ms |
| 64 at once: setting 2 (default) / 1 | 126 / 136 ms | 110 / 104 ms |

- **The two gains do not clearly add up.** The setting saves syncs with 64 at once (0.28 to 0.21 for a call, and 0.23 to 0.19 with the shorter ending), but no gain in time shows here. One round of it was far slower than the others (middle 183 ms).
- One at a time the setting can save no sync, and it was slower in the mean. Whether it causes that or the machine did was not separated.

## 23. Scheduled calls on the merged version

`main` **bb43c74**, engine 3.1.4 with `node_lost_threshold` 7 s, 25 and 26 December. The scenarios of section 20: `run.py 'timed-*' 'pushed-*' plan-pushed-3`, servers and program from `lab/planned.sh bb43c74 8354942`. Three runs:

| | Wall | Scenarios | As expected |
|---|---|---|---|
| Mac | **Apple's hypervisor, the real wall** | all but the two that plan 20 minutes ahead (that job was stopped to free the machine) | 114 of 114 |
| Linux, ARM64 | the process wall, **a test wall** | all but `plan-pushed-3`, whose old server was not built there | 115 of 115 |
| Linux, with `FROZEN_FRAMES=1` | the process wall, **a test wall** | a part, see the table | 39 of 39 |

So the 20 minutes and `FROZEN_FRAMES=1` have run behind the test wall only. The planned call of the test program offers no frame, so with that setting too it is saved as memory; what the runs show is that the setting does no harm.

Planned calls that ran exactly once, and the latest start after the time:

| | Mac | Linux | Linux, `FROZEN_FRAMES=1` |
|---|---|---|---|
| 30 s ahead: without a number, with one, without `FROZEN_KEY` | 24 of 24, 0.08 s | 24 of 24, 0.04 s | 24 of 24, 0.04 s |
| 20 min ahead, the actors asleep; in one of two runs their server is killed half-way | not run | 16 of 16, 0.26 s | not run |
| 75 s ahead, all actors asleep, their server killed before the time | 12 of 12, 0.19 s | 12 of 12, 0.17 s | 12 of 12, 0.51 s |
| 12 calls for each of 4 actors; without and with a number | 96 of 96, 0.02 s | 96 of 96, 0.18 s | 96 of 96, 0.08 s |
| killed at 25 points, three times each (frames: 10 points once, 3 points three times) | 75 of 75, 16.3 s | 75 of 75, 18.5 s | 19 of 19, 7.2 s |
| killed as the time comes, from 0.1 s before it to 1 s after it | 80 of 80, 20.0 s | 80 of 80, 15.7 s | 80 of 80, 17.2 s |

- **Nothing was stranded** where all servers were of this version. A late start is the time until the engine gives up a killed server and starts the actor elsewhere.
- **Going back to 8354942,** from before sealed rows, does the harm of section 20 again, with the same counts: with a key the calls end as damaged, without one they wait.
- **Planted faults:** calls that start 0.2 s early and a start that does not look for planned rows were found in all three runs. `plan-pushed-3`, the old table, fails as it should (its job came 29 s after the time); on this version it comes after 2.0 to 2.1 s (Mac).
- Both machines had other work. The times are for the shape, not for publishing.

## 24. An older version meets newer rows, and the order for the key

Linux, ARM64, **the process wall (a test wall)**, engine 3.1.4, 25 and 26 December.

### The rule "a row that this build cannot judge stays as it is"

`main` **b83f0d9**, the first version with the rule, and **bb43c74** take turns: old, new, old, new. `run.py 'rule-*'`, servers from `lab/rollback.sh bb43c74 b83f0d9 8354942`. The newer version has `FROZEN_PLANS=1` and `FROZEN_FRAMES=1`. In each stage each of 3 actors gets two calls of 5 s, two of 50 s, two whose places are frames, and from the newer version a planned one. The long ones end in the next stage. `next` is bb43c74 changed so that every place it saves carries a stage that no other build knows. Each case ran with the servers killed and with the servers told to leave.

Of the 15 calls that were open when the older version came back (5 kinds, 3 actors each):

| The newer version | Key | Went on on the older version | Stayed, named in its log, until the newer one was back |
|---|---|---|---|
| bb43c74 | none | with a number, without one, frames without a number | planned, frames with a number |
| bb43c74 | both the same | without a number, frames without a number | planned, both kinds with a number |
| bb43c74 | only the newer one | none | all 15 |
| `next` | none, the same, only the newer one | none | all 15 |

- **12 of 12 runs pass.** No row that the older version could not judge was ended or changed: its row is the same at the end of the stage. Each has a line in the log with its number and the reason.
- **The actor's other calls went on:** the short calls of each stage ended in that stage.
- **Every call ran exactly once** when the newer version was back: 78 in each run.
- **Planted:** with 8354942, from before the rule, in the place of the older version, planned calls and calls with a number end as `call.damaged` (2 of 2 runs, found).
- So b83f0d9 is a version one can go back to from bb43c74. **Safe does not mean unnoticed:** the calls in the last column stand still until a newer server has the actor again, and with a key that is every call with a number.

### The order of `docs/seal.md`

On bb43c74 with 8354942 as the build before; 3 actors, each stage with calls that end in the next one; servers killed and told to leave.

| `run.py` | | Result |
|---|---|---|
| `seal-order-*` | the order as it is written: a build that knows sealed rows and has no key; the key with `FROZEN_UNSEALED=1`; `FROZEN_UNSEALED=0` | every call ran once, 2 of 2 runs |
| `seal-keyed-*` | the build before had a key already | the same; its calls wait during the stage without a key, and are named |
| `seal-skipped-*` | straight to the key with `FROZEN_UNSEALED=0`, then `=1` | the same; the old calls wait until `=1` |
| `seal-back-*` | one step back while sealed calls are open | the same; the sealed calls wait during that stage, and are named |
| `seal-newkey-*` | a key is replaced as "Replacing a key" says | every call ran once, none waited, 2 of 2 runs |
| `seal-early-*` (planted) | `FROZEN_UNSEALED=0` while old rows are left | the old rows stand still, 9 of 9, each named as `no_seal`; found, 2 of 2 |

### What was wrong with the lab first

The first run of `rule-*` was red in all 14 scenarios, for reasons of the lab: a commit without a write counted as a missing step; the test program answered a call taken up from a frame with bytes that are no CBOR, which Rivet does not pass on (the caller got `internal_error`, the row had the answer); and the check of what stays had left out the calls with a number. The numbers above are from the run after that.

## 25. Numbered events: two living owners, and calls with a number

`FROZEN_EFFECTS=1` on bb43c74, Linux, ARM64, **the process wall (a test wall)**, engine 3.1.4, 26 December. The client is the lab's own; the events it got were then given in order to `onceEach` of `calls/client.mjs`.

**Two servers that both have the actor** (`run.py 'wrongly-told-events-*'`): A lives and is reported dead. It is held just before or just after it sends the event of a call; B takes the actor over and sends the event of the same call; then A goes on.

| | Runs | Sent by A | By B | The client got | Behind `onceEach` | The counter |
|---|---|---|---|---|---|---|
| A held before it sends | 4 | 1 | 1 | 0 | 0 | 1 |
| A held after it has sent | 4 | 1 | 1 | 1 | 1 | 1 |
| the same, and B sends only when the client is connected again | 4 | 1 | 1 | **2** | **1** | 1 |

Both attempts had the same number and the same content in 12 of 12 runs. In the first row the client missed both: it was reconnecting when B sent, and what A sent after it had lost the actor reached nobody. **A number makes a repeat visible; it does not bring back what was missed.**

**Calls with a number of their caller** (`run.py 'effects-numbered*'`): three writes, each a call with a number whose caller asks again until it has the answer; the server is killed at the 1st, 2nd or 3rd event.

| Killed | Runs | That event was sent | The client got it | Behind `onceEach` |
|---|---|---|---|---|
| never | 1 | once | once | once |
| before it is sent | 3 | once, by the next server | never: it was still reconnecting | 0 |
| after it is sent, before that is recorded | 3 | twice, with the same number | 1, 0 and 1 times | the same |
| the same, and the next server sends only when the client is connected again | 3 | twice, with the same number | **2, 2 and 2 times** | **once each** |

In 10 of 10 runs the three calls ended once, the callers got their three answers and the counter was 3. **Control:** `effects-off`, without the setting, is found: its events have no number.

## 26. Too much computing, damaged rows, elapsed time, the end of the 7 days

Four promises of `docs/contract.md` that only the stand-in had shown (P8, P14, P11, P6). `main` **14eecd7**, engine 3.1.4 with `node_lost_threshold` 7 s, Linux, ARM64, **the process wall (a test wall)**, 25 December. Servers and program: `lab/promises.sh 14eecd7`. After the first faults of the lab were corrected, every run was as expected:

| | `run.py` | Runs that must pass | Planted faults, all found |
|---|---|---|---|
| P8 | `cpu-*`, one at a time | 12 of 12 | 2 |
| P14 | `damaged-*` | 6 of 6 | 2 |
| P11 | `elapsed-*` | 12 of 12 | 2 |
| P6 | `week-*` | 6 of 6 | 1 |

### Too much computing (P8)

A call writes a line and then computes without end, three runs with a number and three without. Meanwhile one caller asks the same actor again and again, and another one a second actor of the same server.

- **The call ended after 1.35 to 1.38 s** as the recorded failure `user.actor_crashed`, "the call used up its computing time". Its caller heard that, and its line stayed.
- **The neighbours answered all the while:** 35 or 36 times each, the middle answer after 7 to 9 ms, the slowest after 19 ms.
- The server was killed afterwards. The next one had the same record, and gave the same failure for the same number.
- **Planted:** a limit of 60 s (no end within 12 s), and turns of 1 s in place of the short ones (the neighbours waited up to 2 s).
- **Several loops in one server** (`cpu-together*`, one server on one and a half processors; three runs each, and for one loop the six above):

  | Loops at once | The loop that was timed ended after | Neighbours: middle answer | Slowest answer |
  |---|---|---|---|
  | 1 | 1.4 s | 7 to 9 ms | 19 ms |
  | 2 | 2.7 to 3.2 s | 7 to 8 ms | 33 ms |
  | 8 | 10.3 to 10.7 s | 8 ms | 69 ms |

**What a user can take from this:** a call that loops is stopped after it has computed for `FROZEN_CPU_MS` (1 s), and other calls of the same server hardly notice it, also when eight loop at once. The loops share the server's computing time among themselves, so each takes longer to reach its limit: eight of them kept the server busy for about ten seconds. The limit is computing time, not time on the clock. Not measured: neighbours that compute much themselves.

**What does make neighbours wait is a machine with too few processors.** When all eight runs of the first list were started side by side, one engine and eight servers, one loop in each, shared one and a half processors, and neighbours took up to 3 s. Turns are taken within one server; between servers the operating system decides. Those runs do not count above.

### Damaged rows (P14)

In each actor two calls wait, one with a number and one without. One of them is changed in the database while its server lives; then the server is killed. In all, 42 damaged calls beside 42 good ones.

| What was done to the saved call | Without `FROZEN_KEY` | With a key |
|---|---|---|
| one bit of one byte changed | ends as a recorded failure, 6 of 6 | the same, 6 of 6 |
| cut in half | the same, 6 of 6 | with a number: the same, 3 of 3. Without one: refused and named in the log, but it stayed open, 3 of 3. **Corrected since, see "A row that is cut"** |
| one bit of its sum or seal changed | the same, 6 of 6 | the same, 6 of 6 |
| a seal of a key that is not here | – | stays, named in the log, 6 of 6; that is the rule of section 24 |

- **None of the 42 ran on.** The record is `call.damaged` with a number and `wall.damaged` without one.
- **No harm to others:** all 42 good calls ended once, every actor took a new call, and the server stayed up.
- **What stays is not lost:** with their own bytes put back, all 9 such calls went on and ended once.
- **Planted:** a server that believes every sum and seal runs damaged calls on, with and without a key.

**A column cut to nothing** (26 December, `main` **95a2359**, the rest as above; `lab/promises.sh 95a2359 5f941e7`, then `run.py 'damaged-*'`, two rounds of six runs). In the open line of a call with a number, `owner` or `build` is emptied. The other damage of the table was done again in the same runs, with the same outcome.

| | 95a2359, without a key | 95a2359, with a key | 5f941e7, before the fix, without a key | 5f941e7, with a key |
|---|---|---|---|---|
| `owner` emptied | recorded failure, 6 of 6 | the same, 6 of 6 | recorded, but its caller heard "refused" | **the server ended with signal 11** |
| `build` emptied | recorded failure, 6 of 6 | the same, 6 of 6 | never ended: SQLite refused the record (`NOT NULL constraint failed: _calls.build`), again and again | the same error, until the server was dead |

- With the fix the server stayed up in all 12 runs, the callers heard "failed", and the good calls beside them ended once.
- **The scenario would have caught both faults:** `damaged-before-key` and `damaged-before-nokey` run against 5f941e7 and must be found. Each verdict comes from one run. In an earlier run with a key the scenario waited for an answer of the dead server until its time was up, and gave no verdict; now it watches for the end of the server.
- That it is `owner` which kills the server is what the calls team found on the stand-in; here both columns were emptied in the same run.

**A row that is cut** (26 December). A sealed row without a number that was cut short stayed open for ever: what then stands at its end names no key, so the server took it for a row of another key. The contract says that a damaged call ends, so the code was changed. Server **fb06361**: `main` 74f7fa9 together with the runner's change **db0c81f**; the rest as above. `lab/promises.sh fb06361 5f941e7`, then `run.py 'cut-*' 'damaged-*'`. Three runs of `cut-*`, all with a key:

| What was done to the saved place | Without a number | With a number |
|---|---|---|
| cut to 60 bytes | ends, `wall.damaged` with the reason `too_short`, 3 of 3 | ends, `call.damaged`, 3 of 3 |
| cut to its half; cut by its seal; cut by one byte; one byte longer | ends, `wall.damaged` with the reason `length`, 12 of 12 | ends, `call.damaged`, 12 of 12 |
| made into a row without a seal, then cut to its half or by one byte | ends, `wall.damaged` with the reason `length`, 6 of 6 | – |
| made into a complete row without a seal | stays, `no_seal`, 3 of 3 | – |
| complete, with the seal of a key that is not here | stays, `other_key`, 3 of 3 | stays, 3 of 3 |

- The server stayed up in every run, the 45 good calls beside them ended once, and every actor took a new call. The 9 that stayed went on once their own bytes were back.
- **With a number it is `call.damaged`, and it was so before the change too:** the seal of the call's own line covers the place and is looked at first.
- The rows without a seal were made by the lab from sealed ones, with the format and the sum that `runner/row.c` writes without a key. No server without a key wrote them.
- `damaged-*` on the same server: 6 of 6, and the row that was cut in half now ends with a key as well, 3 of 3.
- **Found, as they must be:** the server from before the change (5f941e7), where the six cut or longer rows without a number stay open; and a planted server that takes every row of another key for a cut one, which ended the complete row too.

**A damaged value that hides a call or stops its actor** (26 December, `main` **c3258f9**; for comparison 20988bf, the build before the change; the rest as above). `lab/promises.sh c3258f9 5f941e7 20988bf`, then `run.py 'damaged-hid*'`: three runs with a key and three without, and one of each on the older build. Every actor has four calls: the damaged one and three good ones, which are open with a number, open without one, and planned. One value of the table is changed, the server is killed, and the next one gets one request for each actor.

| Damaged value | c3258f9, open call | c3258f9, planned call | 20988bf, after 100 s |
|---|---|---|---|
| `number` empty, or a blob | recorded failure, 12 of 12 | the same, 12 of 12 | not ended, and one or two good calls of the actor stood still too |
| `step` is no number | the same, 6 of 6 | **runs, once,** 6 of 6 | the same as above |
| `due` is 0 | – | recorded failure, 6 of 6 | not ended, and the good planned call never started |
| `owner` cut, or its last byte changed | recorded failure, 12 of 12 | the same, 12 of 12 | open: ends as damaged. Planned: not ended, hidden for good; the good calls ended |

- **On c3258f9 all 234 good calls ended once,** every actor took a new call, the server stayed up, and the log names each damaged call. With a damaged `step` or `owner` the caller of an open call hears "failed". What a caller hears after the number itself is damaged was not looked at: that gap is known (`calls/README.md`).
- **A planned call whose `step` is no number is not reported.** It is read as step 0, which is what it was, so nothing wrong runs.
- **20988bf is found with and without a key.** With an empty `number`, or an open call whose `step` is no number, the actor took no new call within 10 s either.
- Actors with nothing damaged, two in every run, are the control: all four calls end, on both builds.
- In a first round one of the six runs on c3258f9 was red, through the lab: it "changed" the last byte of an `owner` to the value it already had, so the call went on, rightly. Now the lab checks that each value is another one than before. The table is the second round; apart from that run the first one gave the same.

### Elapsed time (P11)

Two calls, with and without a number, read their own clock and the time of day around eight waits of 1.5 s. Their server is killed, and later the next one too.

- **It never went back,** with the second server's clock right, 5 s behind and 5 s ahead, three runs each.
- **A waiting call cannot see the time of day go back:** it goes on only when the new server's clock is past its time. So in `elapsed-back-*` the second server, 45 s ahead, was killed right after a write between two waits. Then the time of day went back by 27 s in 3 of 3 runs, and the call's own clock stood still for that step (0.0 s) and went on from there.
- So it never goes back, but it can be short by what the clocks differ, as the contract says.
- **Planted:** a clock that starts again on each server, and one that follows the time of day back.

### The end of the 7 days (P6)

**The clock of the servers was set ahead; no days passed.** A call that succeeded and one that failed, both with a number; then the server is killed, and two more follow, one after the other, with a clock 6 or 8 days ahead. Each is asked for the first number three times and for the second once.

- **6 days ahead,** 3 runs: every time the kept answer, and the kept failure.
- **8 days ahead,** 3 runs: every time `gone`, 24 of 24. Nothing ran again, and a new number ran.
- The rows are kept without their answers, so the number stays known.
- **Planted:** a server that deletes the row after 7 days. The old number ran again, which was found.

### What was wrong with the lab first

- The lab gives every server a key by itself, so the first runs "without a key" had one.
- The lab's way to read the database cuts long values. Damaged bytes made from such a piece were no test.
- A caller who hears "unknown" for a call that stays was taken for one who had heard an end.

## 27. An old owner on engine 3.1.5

`docs/rivet-assumptions.md`, row 2, asks for this at every new version of the engine. `run.py 'owner-*' refused refused-not`, server of `main` 90acb65, Linux, ARM64, the process wall (a test wall), 26 December. The engine is Rivet's own program from npm (`@rivetkit/engine-cli-linux-arm64-musl` 3.1.5). **Only the engine is new:** the library in the server is the one of the other sections.

| Engine | `FROZEN_JOIN_END` | Runs that pass |
|---|---|---|
| 3.1.5 | 1, twice | 20 of 20 |
| 3.1.5 | 0 | 10 of 10 |
| 3.1.4, within the same ten minutes, to compare | 1 | 10 of 10 |

- **An old owner on 3.1.5 can neither read nor write.** All 201 reads and 201 writes that the lab tried after a move failed, and so did all 72 times that the server itself asked for its row again.
- **It is told the same, scenario by scenario:** the same errors, the same number of times, on both versions.
- A commit of the old owner that arrives late is refused with `depot.head_fence_mismatch` (3 of 3). The control `refused-not`, the same commit without a move, is accepted (3 of 3).
- The keeper on 3.1.5 is section 28. Nothing else was run on that version.

## 28. The keeper on engine 3.1.5

**Read:** the message has not changed. From 3.1.4 to 3.1.5 the folder `engine/sdks/rust/envoy-protocol` is the same, file for file, with 14 as the newest protocol, and so is the code in `pegboard-envoy/src/connection.rs` that takes "this server is stopping" and that marks a server as drained. Around it, 3.1.5 counts connections and locks its lists of servers more finely.

**Ran:** server of `main` 90acb65, engine 3.1.5 with the settings of section 12, Linux, ARM64, the process wall (a test wall), 26 December. One call waits, `kill -9`, a caller asks for stored state all the time:

| `run.py` | Kills | Engine told, after the server's end | The caller has stored state | Call ended once |
|---|---|---|---|---|
| `kept-[0-4]` | 5 | 84 to 347 ms | **0.4 to 1.6 s** | 5 of 5 |
| `kept-among-[0-4]`, two more servers in the pool | 5 | 211 to 800 ms | **0.7 to 2.5 s** | 5 of 5 |
| `kept-both-0`, the keeper is killed too | 1 | nothing told | 46.4 s | 1 of 1 |
| the keeper before this change, which knew only 3.1.4 | 2 | nothing told, and it says so | **45.3 and 45.4 s** | 2 of 2 |

- **A wrong notice is as harmless as before:** 20 of 20 `wrongly-told-*` runs pass (while a call waits, before and after commits, and while an event is sent), and so do `told-often` (2), `replayed` (1) and `told-quiet` (2). Every accepted call ended once.
- `kept-leaves`: a server that leaves in good order is not reported.
- Twelve of these runs went side by side on one and a half processors, so the times show the size only.
- The keeper now speaks to 3.1.4 and 3.1.5. The last row is what a user gets on any other version, with a line in the keeper's log.

## 29. Does a read outside a transaction see what another call has not committed yet?

**No, on an actor that has been stored once. One exception: in the first moments of a new actor a read can see what Rivet has confirmed and not yet stored.**

The question comes from a plan to leave out the save after a plain `SELECT`, which would then run outside a transaction. That is only safe if it never sees a write that is later not there (A3).

**Read** (`rivetkit-core/src/actor/sqlite/tx.rs`): a transaction holds a lock of its actor from `BEGIN` until its `COMMIT` has been answered or has failed. A statement outside a transaction waits for that lock. All statements of an actor also go one by one over one connection, so a write without a transaction keeps a read waiting as well. When the outcome of a commit is unknown, or the engine refuses it to an old owner, the connection is closed for good.

**Ran:** server fb06361, engine 3.1.4 with `node_lost_threshold` 7 s, Rivet's library as in the other sections, Linux, ARM64, the process wall (a test wall), 26 December. `lab/promises.sh fb06361`, then `run.py 'reads-*'`. Something writes one line, and its commit is held back between the server and the engine. Meanwhile plain `SELECT`s of the same table reach the same actor, five a second. The writer is the first write of a real call, one `INSERT` without a transaction, or a transaction that has stood open for a second. Each case ran with a server that had the actor for a while, and with one that had just taken it over from a dead server. What counts is what the server is told, not what the caller hears.

| What becomes of the commit | Runs | Reads that waited for it | Reads later |
|---|---|---|---|
| it goes on after 3 s | 18 | answered only after it, **with the line** | with the line, 467 of 467 |
| the server is killed | 20 | never answered | on the next server the line is not there |
| the connection breaks, outcome unknown | 18 | error | without the line |
| it hangs for 45 s, then arrives | 18 | error after about 30 s: Rivet gives up and starts the actor again | without the line, also after it has arrived |
| the actor has moved, then it arrives | 15 | error | without the line, on the new server too |
| the server is cut off, another one takes the actor over, then it arrives | 18 | error | the same |
| the transaction is taken back | 6 | answered after that, without the line | without the line |
| the server is killed before it commits | 6 | never answered | without the line |

- **6,572 reads in 119 runs. None saw the line before its commit had come through, and none was given any data while the commit was held.** They wait, and then they get the truth or an error.
- **Refused while server and engine are well:** a transaction of 130 MiB, which Rivet's library refuses. Four reads beside it saw the table as it was. One run.
- **Planted:** a `BEGIN` sent as an ordinary statement. Rivet does not take it for a transaction, so there is no lock, and all 15 reads of each run saw the line, which was then taken back. Found in 6 of 6 runs. So whoever opens a transaction in this way shows its neighbours what is not committed.

**New actors.** Until a new actor is ready, Rivet keeps its commits in memory and confirms them (near the top of this file: "Rivet confirms what a new actor writes at its start before it is stored"). In nine runs no commit of 25 new actors ever reached the engine:

- **A read by the server during the start saw a write that was never stored, 225 of 225.**
- **It did not happen to a call here:** 1,350 reads were sent to these actors together with a write; none was answered before the server was killed. That does not rule it out: in earlier runs some first writes of new actors were confirmed within 1 ms.
- (Inferred, not run:) if a call did read in that window, and the start was lost, then everything the actor had written since would be lost with it, the call too. What the call has already sent outside would not. That gap is the one of the first save, and it is there today.

**What this means for the plan:**

- As far as A3 goes, a plain `SELECT` may run outside a transaction. It waits exactly as one with its own transaction does.
- The exception is the first moments of a new actor. If nothing may go outside on the strength of an unsaved read, as the plan already demands, it adds no new case (inferred).
- An error is no answer. The call has to be told nothing on the strength of it, as today.
- This is a property of Rivet's library, not of the engine: it has to be run again when the library changes. Only this library was run.

**What did not count:** 39 runs of `moved`, because the lab did not wait long enough or the engine gave the actor to the same server again, and one with only two reads. In the lab's first version `moved` tested nothing new, because its commit had been given up before the move.

## 30. A planned call whose time the server has forgotten

**The repeating job now starts it. With the mistake of section 22 planted, all 48 calls ran, each once, 4.6 to 8.2 s after their time; without the new way none of 16 did.**

The change is in [overdue.md](../../docs/overdue.md): the job's question for the earliest planned row also gives that time back to the table of calls, and two things make an old answer harmless.

**Ran:** server dae8eec (`main` 5853c9d with the change), engine 3.1.4 with `node_lost_threshold` 7 s, Linux, ARM64, the process wall (a test wall), 26 December. `lab/overdue.sh dae8eec`, then `run.py 'overdue-*'`, twice. In the scenarios of the first table each of 4 actors loses the reply to the commit that plans a call and ends the one that plans it.

| Mistake planted in the server | Scenario | Runs | Planned calls that ran once | Began after its time |
|---|---|---|---|---|
| the plan is forgotten (fix 4ebd52d taken out) | nothing else to do in the actor | 6 | 24 of 24 | 4.6 to 8.2 s |
| the same | beside a call that waits 50 s | 6 | 24 of 24 | 4.7 to 7.3 s |
| the same | the server is killed around the job, 23 points, alone and beside a waiting call | 92 | 368 of 368 | up to 29.3 s |
| none | alone and beside a waiting call | 4 | 16 of 16 | 0.01 s |
| the plan is forgotten, **and the job does not pass on what it finds** | alone and beside | 4 | **0 of 16** | never, in 40 to 50 s |
| the plan is forgotten, **and the job asks only if it knows of a plan** | beside a waiting call | 2 | **0 of 8** | never, in 50 s |

- **How late:** the calls were planned for 5 s ahead, and the job came at its next beat, every `FROZEN_WAKE_MS` (15 s). So up to 15 s is possible; these runs saw 8.2 s, and an earlier try of the same scenario 9.5 s. That the delay can reach `FROZEN_SLOW_WAKE_MS` (10 min) is only read in overdue.md, not run.
- **The kill points** are the arrival of the job, its question for the earliest row, the answer, the read of the rows that are due, and that answer, each at the first to fifth time in the process (the last two up to the fourth: there is one for each actor). They count only after a reply was lost. A late start after a kill holds the time until the engine gives up the server, and then the wait for the row on the next one.

### An answer that comes late

From outside nobody can hit the moment in which the rows are read. The lab does it from inside: it keeps Rivet's real answer back and hands it over later (`LAB_LATE`). The engine, the rows and the commits are real; only the order is made. Whether Rivet ever produces it by itself was not seen.

| What happens before the answer arrives | Runs | Result | With the mistake planted |
|---|---|---|---|
| another call is planned, for 0.8 s later | 6 | 24 of 24 began 0.01 s or less after their time | the time planned meanwhile is not kept: 1.2 to 1.3 s late, at the next beat; found 2 of 2 |
| a call that the answer shows as waiting starts and ends | 6 | the rows are read again; 48 of 48 calls ran once, the next one within 0.01 s after the answer (measured in 3 of the 6 runs) | guard 2 taken out: found, see below |

- **Without guard 2 nothing ran twice in the database here,** as overdue.md says. The second start was refused at its first save. But then the server closes the actor's table of calls until the job's next beat, and the other call that was due began 3.9 s after the answer instead of at once. The first version of the scenario looked only for an actor that is given up and did not notice this; now it measures the wait, and has found it 1 of 1.
- **Not run:** a planned call that sends an event, which could go out twice without guard 2.

### The scheduled calls of section 23 and the last writes of section 22, again

Servers from `lab/planned.sh dae8eec 8354942`, `run.py 'timed-*' 'pushed-*'`: **115 of 115 as expected**, as in section 23. Planned calls that ran exactly once, and the latest start after the time:

| | Now | Section 23, Linux |
|---|---|---|
| 30 s ahead | 24 of 24, 0.11 s | 24 of 24, 0.04 s |
| 20 min ahead | 16 of 16, 0.39 s | 16 of 16, 0.26 s |
| 75 s ahead, asleep, the server killed before the time | 12 of 12, 0.39 s | 12 of 12, 0.17 s |
| 12 calls for each of 4 actors | 96 of 96, 0.01 s | 96 of 96, 0.18 s |
| killed at 25 points | 75 of 75, 18.4 s | 75 of 75, 18.5 s |
| killed as the time comes | 80 of 80, 16.7 s | 80 of 80, 15.7 s |

- **The first run of this list gave 106 of 115, and that was the lab.** In the other nine, every planned call had also run once, but one of the lab's own triggers was missing in some actors, so the journal had a gap. The machine was busy, and Rivet had refused the lab's first write to these new actors. The setup had not looked at the answer. Now it does, and sends a refused write again.
- **That nothing confirmed was lost** has its own check, `first-writes-*`: 360 new actors on the busy machine, four first writes each. 12 writes were refused with `core.internal_error`, always the first one. All 1,428 that were confirmed were there, in the same life and on the next server after a kill. That the nine runs had the same cause is concluded from the same missing trigger; their answers were not kept.
- `lab/ending.sh dae8eec`, `run.py 'last-plan-*'`: 24 of 24 pass, and the planted mistake is found.
- **Two older planted mistakes had to be made larger.** A start that does not look for planned rows, and the forgotten plan of section 22, are now repaired by the job. `lab/planned.sh` and `lab/ending.sh` take the new way out of these two servers as well.
- The lab read the number of a call from the wrong column, since the table writes the owner too. This made correct runs fail; it hid nothing.

### Foreign keys

**They are enforced on the engine, with saving on and off.** `run.py 'foreign-*'`, same server: a saved call, a saved call with a number and a call without saving each insert a row that refers to a name that is not there. All three hear an error (`core.internal_error`, so not which rule was broken), and the row is not in the table. `PRAGMA foreign_keys` reads 1. **Control:** with the check switched off on the connection, the row goes in all three times, and the scenario fails as it should. One run of each.

## 31. What a saved call may not ask of the database connection

**On the engine every refused statement fails with the error named in [runner/README.md](../../runner/README.md), nothing else in the actor is disturbed, and `RETURNING` gives the values that the error promises.** Two runs, both as described here.

**Ran:** server 24cc54b, engine 3.1.4 with `node_lost_threshold` 7 s, Linux, ARM64, the process wall (a test wall), 26 December. The program is `lab/returning.blood`: Rivet's real kit inside the wall. `lab/returning.sh program` (Mac), `lab/returning.sh servers 24cc54b`, then `run.py 'connection-*' 'returning-*'`. Each statement has an actor of its own. The call writes a line and three rows and then sends the statement. Another call waits beside it, and one more comes afterwards.

| Statement | Saved; numbered; numbered with saving off | Neither saved nor numbered |
|---|---|---|
| `last_insert_rowid()` | `wall.use_returning` | 103, the last of the three rows |
| `changes()` | the same | 3 |
| `total_changes()`, before and after two more rows | the same | 2 more |
| `BEGIN`, `COMMIT`, `END`, `ROLLBACK`, `SAVEPOINT`, `RELEASE`, each alone | `wall.no_transactions` | not run alone |
| two rows between `BEGIN` and `ROLLBACK`, `BEGIN` and `COMMIT`, or taken back to a savepoint | the first statement fails, the rows are not written | gone, there, gone |
| `PRAGMA foreign_keys = OFF`, `recursive_triggers = ON` | `wall.no_such_setting` | reads 0 and 1 afterwards |
| `PRAGMA defer_foreign_keys = ON` | the same | accepted; its effect was not looked at |
| `PRAGMA query_only = ON` | the same | not run: it would close the actor's database for every call |
| `PRAGMA user_version = 77`, and reading `foreign_keys` | work: 77 and 1 | the same |

- **Caught:** the program hears the code and the whole advice, writes it down and goes on to its end. 48 of 48 in each run (16 rows of statements, three kinds of call).
- **Not caught:** the call ends there with that code, and what it wrote before stays. 48 of 48. With a number the failure is recorded: the same number again gives the same code and text. **Without a number the caller gets the code, but Rivet replaces the text** by "An internal error occurred".
- The call that waited beside it and the one that came afterwards ended normally in every actor, and no actor was started again.
- **Planted:** a server that lets `changes()` through in a saved call. The program hears **1** instead of 3, with and without a number; found 4 of 4.

**`RETURNING`** through the kit: an insert of three rows, an update of two, an update of none, a delete, and an insert that meets a row which is there and updates it. All five give the right rows and values, in all four kinds of call. The same when the server is killed between the second and the third statement and another one goes on: right for a saved and for a numbered call. (In the first run the lab then repeated the number with another input and was told `conflict`, as it should be; that was corrected for the second.)

**`rivet.transaction() { ... }`,** the kit's own way, does not work inside the wall in any call, also without saving: `wall.no_such_door`, "this server does not offer that yet". It is loud, but it is another error than for a written `BEGIN`, and it does not say what to do instead.

## 32. The wait in the commit of the write before it

**With `FROZEN_JOIN_WAIT=1` every call ended once, every write was there once, and no call skipped its wait. While the server lives, no wait was shorter than asked, counted from the reply to the commit. After a restart, a move or a lost reply it can be shorter, by about the time that the commit took: 6 to 432 ms here, up to 804 ms on a slow connection.** This is what [docs/join-wait.md](../../docs/join-wait.md) says, but not the condition "never shorter, counted from the reply" word for word. A call with three rounds of write and wait takes 4 commits instead of 7.

**Ran:** server e203ad6 (a branch, not in `main`), engine 3.1.4 with `node_lost_threshold` 7 s, Linux, ARM64, the process wall (a test wall), 26 December. `lab/joinwait.sh e203ad6`, then `run.py 'joinwait-*'` and, alone, `'joincount-*'`. The kill points and the runs with an old owner count from lists with 8 scenarios at a time (`LAB_ROOM=8`), the rest from lists with up to 30. Calls without a number. "Each setting" means the joined wait off and on, each with the shorter ending off and on. Unless noted, a run has 4 actors, and a call is a write, a wait of 4 s and two more writes. The rows are memory; 18 more runs with the joined wait use frames, and pass.

| Where the server is killed | Runs for each setting | |
|---|---|---|
| before a commit, the 1st to the 12th | 12 | in 7 of the 48 the kill came before any call was saved, so nothing is there to judge |
| after a commit, before the server hears of it: between commit and start of the wait | 12 | |
| at the start of the wait | 4 | |
| during the wait, for 4 s, for 40 s, and for 40 s on a slow connection (100 ms more each way) | 3 | |
| as the wait ends, before the next write | 4 | |
| after the end is stored, before the answer | 4 | |

- **All of them pass, in these runs.** The first list, with 30 scenarios at a time, had stranded calls, see below.
- **While the server lives** (all kill points and the runs without a kill, joined): the next write began 4,000.1 to 4,005 ms after the reply in the lists with 8 at a time, up to 4,050 ms under more load, never earlier. On the slow connection too.
- **When the row is read before its time** (kill, move, lost reply): the call went on 0.2 to 47 ms after the time in the row, never before.
- **By how much that is shorter than asked,** counted from the reply that the first server had: killed 16 to 432 ms, on the slow connection 254 to 804 ms, moved 26 to 305 ms, cut off 6 to 79 ms, reply lost 37 to 295 ms. With two commits: never. The size is that of a commit on a busy machine, not a benchmark.

### The other cases

| Case | Result, joined wait on |
|---|---|
| The server is told to leave during a wait of 20 s | the other one kept the time in the row; what stayed was finished by the first. Nothing twice |
| The old owner stands still (SIGSTOP) as the wait begins, or between commit and wait, or is cut off from the engine. Another server waits out the 20 s and finishes. Then the old one comes back | 6 of 6, and 6 of 6 with two commits: the old owner got nothing saved. With the joined wait it did not even try: Rivet had ended its actor by then. With two commits it tried in four runs and was refused |
| The time is over when the row is read (12 s stop, and most kills above) | the call went on 10 to 77 ms after the read and did not wait again; on the slow connection 2.0 to 2.4 s, the same as with two commits |
| A call planned for 40 s later beside a call that waits 70 s, planned before it or after it | 48 of 48 planned calls began within 0.04 s of their time, 24 of them after a kill 30 s before. Nobody asked for the actors, so the repeating job was there. The same with two commits (48 of 48, 0.05 s). Killed only 8 s before the time, they began 5 to 8 s late with either setting: the next server had the actor 13 to 16 s after the kill |

### Commits

20 calls of three rounds "write, wait 150 ms":

| | Commits a call, counted at the border to Rivet | Records in the engine's log a call |
|---|---:|---:|
| as it is | 7 | 7.4 |
| joined wait | **4** | 4.4 |
| with a number, joined wait off or on | 8 | 8.2 to 8.4 |

The shorter ending changes nothing for this call, because it ends after a wait and not after a write. The engine writes a few records of its own, so its number is not whole.

### Planted, and found

| Mistake | What was seen |
|---|---|
| the time in the row is forgotten after a restart | with a wait of 40 s the call went on 20 to 22 s too early; found with and without the joined wait |
| the wait counts from the write and not from the reply | 51 to 306 ms too short, 377 to 810 ms on the slow connection; three runs each, every call |
| the repeating job is removed while a call waits, then a kill | all planned and waiting calls stranded until somebody asked for the actor, 61 to 68 s later |

### Stranded calls when the server dies soon after an actor's first save

**This is not the joined wait's doing, but it was seen here without help.** With 32 scenarios at a time on this machine, a kill at an actor's first commit or first wait left calls that nobody started again until somebody asked for the actor. It is the known gap of `lab/wake-up.md`: Rivet confirms the job before the engine has the alarm.

| 32 runs | Calls stranded, two commits | Joined wait |
|---|---|---|
| 10 scenarios at a time | 0 of 45 | 0 of 29 |
| 32 at a time | 13 of 41 | 4 of 24 |
| 32 at a time, `FROZEN_ALARM_STORED=1` and Rivet's library with `lab/patches/rivet-alarm-stored.patch` | 0 of 64 | 0 of 64 |

The stranded calls' job had been confirmed 2.0 to 3.2 s before the kill, so under load this gap is seconds long and not milliseconds. That the missing alarm is the cause is concluded from the last row; the message itself was not watched. The numbers do not show that one setting strands fewer: the kills do not fall at the same moment.

### What cannot be hit from outside

- **"Between the commit and the start of the wait"** is one moment with the joined wait: the server hears of the commit and the call waits, with nothing in between that Rivet's library sees. The kill is after the engine's reply and before the server hears it.
- **"As the wait ends"** is the first request after the wait, not the timer itself. A wait with no write after it ends in the call's end; that is the kill before a commit or before the answer.
- Not run: Apple's hypervisor, numbered calls that join (not built), and the kit's own programs with this setting.

## 33. A server and programs built with Blood 0.0.23

**The same verdicts as with Blood 0.0.19 in every scenario that was run. A call saved by the one build goes on under the other, in both directions, if the old program's image is in `FROZEN_IMAGES`. Without that image it stays as it is, byte for byte, the log names it, and it ends once when the first build is back.** The saved row of a waiting order is 240 to 300 bytes (4 to 5 %) larger.

**What the compiler can change here:** only the program inside the computer. The server is C and Rivet's library, the same source with both. The guest of `timed-*`, `last-plan-*`, `damaged-*` and `cut-*` is C too, so those runs say something about the changed guest kernel and nothing about Blood.

**Ran:** 26 December, engine 3.1.4 with `node_lost_threshold` 7 s. 0.0.19: server and programs of 448ee70. 0.0.23: b4fd216. Built with `lab/compilers.sh old 448ee70`, `new b4fd216`, `variants`. Linux, ARM64, the process wall (a test wall), 8 to 12 scenarios at a time; a part of it on a Mac behind Apple's hypervisor, 5 at a time.

| Scenarios, programs built with 0.0.23 | Linux | Apple's hypervisor |
|---|---:|---:|
| `cross-*`: a deploy from one compiler to the other | 34 | 18 |
| `ending-*`: kill points of a plain saved call, both endings | 76 | 20 |
| `joinwait-*`: kill points of the joined wait, moves, old owners, plans beside it | 213 | 8 |
| `numbered-*`, `wake-*`, `takeover-*`, `owner-*`, `route` | 30 | 4 |
| `connection-*`, `returning-*` | 12 | 2 |
| `effects-*`: events with numbers | 30 | |
| guest in C: `timed-*`, `last-plan-*`, `damaged-*`, `cut-*` | 153 | |

- **Every one has the verdict it should have,** 548 on Linux and 52 on the Mac, among them the planted mistakes and controls. In some, the kill comes before anything is saved, so there is nothing to judge: 8 of `joinwait-*`, 6 of `timed-*`, and `effects-before-commit1` in most of its runs.
- **Four entries were not right at the first run, none because of the compiler.** `joinwait-00-before-commit9`: the server needed 25 s to start among 12 scenarios, so the ninth commit, where the kill was to come, was not reached within the test's 30 s; it was working normally, and two reruns pass. `ending-planted-early` passed, with both compilers: since the joined wait a variable in `runner/ahead.c` has another name, and the planted line did nothing. `lab/ending.sh` plants it again, and it is found. `effects-*` ran first with an image that has no saved requests (the counter it needs is in `waiter.elf`). `effects-before-commit1` read a row that was never written, with both compilers.

### A deploy across the compilers

Four actors, each with a call that waits 15 s; its server is killed, the next one is of the other build. Three runs of each on Linux, one on the Mac, in both directions.

| | Calls without a number | With a number of the caller |
|---|---|---|
| old image kept | all went on in the old program and ended once | the same |
| old image missing | rows unchanged after 25 s, a new call of the same actor was served; ended once when the first build came back | rows unchanged; ended once when the first build came back |
| the log then says | `refused a saved call: other_build (number …)`, once for each call. The number is the row's | `saved call o-k1 refused: build …, this server runs …` |

`cross-deploy-*` does the same while callers keep calling, with three servers one after the other (0.0.19, 0.0.23, 0.0.19, and the reverse), told to leave or killed: 8 of 8 on each machine. **Control:** `cross-alone*`, without the old images, strands calls and is found.

### What differs from 0.0.19

| | 0.0.19 | 0.0.23 |
|---|---:|---:|
| saved row of a waiting order, Linux | 5,840 bytes | 6,080 bytes |
| the same, on the Mac | 5,780 bytes | 6,080 bytes |
| image of the waiter, Linux | 662,432 bytes | 698,568 bytes |
| image of the waiter, Mac | 685,712 bytes | 722,456 bytes |
| warnings while building the programs | 0 | 0 |

The kinds of lines in the servers' logs are the same. The time from a kill to the next start is the same (engine and threshold decide it, 13 to 20 s). Speed was not measured.

### Not run

- **Frames** (`*-frame-*`, `frames-*`): they need a private adapter and a patched compiler, which exist for 0.0.19 only.
- `server-stored*` and `joinwait-*-stored-*` (a patched library of Rivet), `damaged-before*`, `damaged-hiding*` and `cut-before` (servers from before those rules), the 20 minute waits, `joinwait-*-early-*` (the known gap of section 32 under load). None of them depends on the compiler, except that they run the same programs.
- A deploy between two machines, and an engine with more than one node.

### Several builds with one compiler cache

`lab/bloodcache.sh`: four checkouts on one Mac build the waiter at the same time with one `FROZEN_BLOOD_CACHE`, three rounds, with an empty cache, an edited source, the old source again, and after two builds were killed on the way. 48 results compared with a build on its own: 48 the same bytes. Not tried: clearing the cache while others build.

## 34. A program with Rivet's kit under `FROZEN_JOIN_WAIT=1`

**The setting holds for a program in Blood as it does for the C guest of section 32: every wait lasted at least as long as asked, also after a kill, and every call ended once.**

**Ran:** 26 December, Linux, ARM64, the process wall (a test wall), engine 3.1.4 (`node_lost_threshold` 7 s), Blood 0.0.23, server of 5f3e6cb. `lab/kit.blood` has seven writes and six waits of 1.5 s; four waits come straight after a write, before one there is an event, before one the program asks for the time. `tests/real/run.py 'kitjoin-*'`: 121 scenarios, one run each, 121 as expected.

- **Where the server was killed:** before and after each of the seven commits, in each of the six waits, after each wait, before the answer. In all four combinations of `FROZEN_JOIN_WAIT` and `FROZEN_JOIN_END`; also with a next server that has the other setting of `FROZEN_JOIN_WAIT`.
- **Without a kill:** 10 commits instead of 14. The four waits after a write are in its commit, the other two are not. Without the setting none is.
- **The shortest time from one write to the next was 1,506 ms** of the 1,500 asked. With the server down in between it was that or longer.
- **Planted:** a next server that skips the wait after a kill. Found (19.8 s from write to write, where 25 were asked).

**Not run:** Apple's hypervisor, engine 3.1.5, two machines, more than one call for each actor.

## 35. Transactions: what Rivet's engine does

Asked by [docs/transactions-judged.md](../../docs/transactions-judged.md), which judges a design that is not built. The letters (a) to (h) are its exceptions.

**Two mistakes of today's server came out, without any group: a commit that the database refuses for good (question 1), and more than 128 calls of one actor at the same moment (question 5). For the design: (a) to (f) and (h) are needed as they stand, (d) most of all; (g) needs a limit on how many wait, not only on time.**

**Ran:** 26 December, Linux, ARM64, engine 3.1.4 (`node_lost_threshold` and `actor_stop_threshold` 7 s), Rivet's library at `cfa0e60`; questions 1, 8 and 9 also on 3.1.5, with the same outcome (there without the rows of the table in 1 for an old owner that breaks a key, for 128 MiB and for the time limit). Questions 1 and 5: `lab/stops.py` on the plain server of 5f3e6cb, a program built with Blood 0.0.23, the process wall (a test wall). Everything else: `lab/groups.py` with a C server that has no runner in it. One run of each case unless it says more. **Not run:** Apple's hypervisor, anything of the design itself.

### 1. A commit that the database refuses: a mistake of today's server

Repaired since, see section 37.

A saved call writes a row and inserts a child without a parent (`DEFERRABLE INITIALLY DEFERRED`, checked at `COMMIT`). Watched for 35 s, then the parent is inserted.

| | The actor stopped | Callers |
|---|---:|---|
| no number | 9 times | the bad call: `unknown` after 1.6 s; 8 new calls and one that was waiting: all answered, one 4.3 s late |
| with a number | 15 times | 11 of 11 `unknown`, among them 9 new calls |
| the child is the first request, no number | 0 | `not_saved` after 33 ms |
| not saved; or a key that is checked at once | 0 | the program hears the error |

It does not end by itself. After the parent came, the call went on and ended, nothing twice.

**What the server hears** from `rk_sql_tx_commit`:

| The commit | group.code | `rk_error_metadata_json` | Stored |
|---|---|---|---|
| refused by the database | `core.internal_error` | ends with `: FOREIGN KEY constraint failed"}` | no |
| of an old owner | `core.internal_error` | ends with `: disk I/O error"}` | no |
| of an old owner, and it breaks a key | `core.internal_error` | **as in the first row** | no |
| over 128 MiB | `core.internal_error` | `sqlite transaction changes more than 32768 pages` | no |
| after the time limit | `sqlite.transaction_expired` | `{"timeout_ms":2000}` | no |
| in doubt: the request was lost, or the answer | `sqlite.remote_indeterminate_result` | `{"operation":"commit"}` | no; yes |

`rk_error_message` says "An internal error occurred" for the first four. So a refusal can be told from a doubt, by the end of that text and by nothing else. The text holds the actor's key as well, which callers choose: compare the end, do not search. With `RUST_BACKTRACE=1` or `RUST_LIB_BACKTRACE=1` in the server's environment a backtrace follows (`\n\nStack backtrace:\n   0: …`) and the end no longer matches; `RUST_LIB_BACKTRACE=0` beside `RUST_BACKTRACE=1` brings the short text back. After a refusal Rivet has rolled back, and the actor goes on. After a doubt its database is closed. **An old owner hears the same refusal**, because SQLite decides it on the server. So it proves that nothing was stored, not that the server still owns the actor: save it before anyone hears of it (d).

### 5. More than 128 at once: a mistake of today's server

Repaired since, see section 37.

Each call writes, waits 1 s and writes. The engine is near, or every message comes 25 ms later in each direction, or it is silent for a moment.

| Calls at the same moment | Engine | "the actor stops" in the log | Callers |
|---|---|---:|---|
| 100 | near; near and silent for 3 s; 25 ms | 0 | all answered |
| 129 | 25 ms | 1 | none answered (107 `unknown`, 22 `shutdown_timeout`); all 129 ran to their end, once |
| 200 | near | 72 | 128 answered, 72 `unknown` |
| 200 | near, silent for 1 s; for 3 s | 72; 37 | 128; 163 answered |
| 200 | 25 ms | 71 | none answered; 130 calls ran |
| 1,000 | near | 871 | 129 answered |
| 200, with a number | near, silent for 3 s; 25 ms | 0 | all answered, the last after 50 s |
| 200, not saved | 25 ms | 0 | 129 answered, 71 `transaction_queue_full` |

Rivet lets 128 requests of an actor wait and refuses the next one at once, `sqlite.transaction_queue_full`. The server takes that for a failing storage, tries seven times within 1.6 s and stops the actor, also for the others. No call ran twice.

Straight at Rivet, a transaction held open for 1 s: 100 statements behind it all worked; of 200, 72 were refused after 6 ms. Held for 3 s: also 72. **So (g) has to limit how many wait. One second does not help the 129th.**

### 2. A statement that ends the transaction

| Between the first and the last insert | `COMMIT` | In the table |
|---|---|---|
| `INSERT` of a key that is there | ok | first and last |
| `INSERT OR ROLLBACK` of it | refused, `cannot commit - no transaction is active` | **only the last** |
| a trigger with `RAISE(ROLLBACK)` | the same | **only what came after it** |
| the trigger, then `rollback` instead of `COMMIT` | (rollback: ok) | **only what came after it** |

Rivet does not refuse the statement after it. **(c) cannot be relaxed** by the error alone: the three failures all come as `core.internal_error`. The statement after a failed one must never be sent.

### 3. Over 128 MiB

140 inserts of 1 MiB, or 9,000 of 16 KB: every statement works, only the commit fails (table in 1), after 0.3 s. Nothing is stored, the actor goes on. One single statement of 140 MiB does the same: it works, and the commit is refused; outside a transaction the statement itself hears it. The text ends with `fit under this limit"}`, the same on 3.1.5; `sqlite.transaction_too_large` was never heard. 100 MiB is stored, and that commit took 2.0 s. **The server has to count for itself, or take this refusal as definite like the one of a key** (h); a commit near the limit is much longer than the second of (g).

### 4. Rivet's limit on time

`rk_sql_begin_transaction` with 2 s and nothing after it, four ways to go on later.

- It ends after 2.0 s, by itself. The handle then hears `sqlite.transaction_expired` for a statement, commit or rollback. Nothing is stored.
- **Everyone who was waiting hears the same error**, 7 of 7 requests, though it was not their transaction. Requests that come later work.
- A commit that was sent before the limit is finished: ten commits over a slow way (0.1 s there and back), sent between 1.40 and 2.00 s. The nine sent up to 1.98 s are stored, also the last ones, which ended after the limit; the one sent at 2.005 s is not. What each heard was true.

So the server's own limit has to come first (g).

### 6. What else waits

| | Seen |
|---|---|
| repeating job, every 5 s, beside 30 groups of 1 s | never lost, 8 of 8; about 0.15 s late each time |
| the same beside two groups of 12 s | comes when the group ends, one instead of the two or three that were due |
| no groups | every 4.99 to 5.01 s |
| going to sleep after 2 s, a group of 8 s in a call | waits for the call |
| the same after the caller has its answer | told to stop after 2 s; the group could still write and commit at 8 s; afterwards a statement hears `sqlite.transaction_closed` |

Rivet's own saving of the actor was not looked at apart.

### 7. Leaving with an open group

| When the server is told to leave | Empty after |
|---|---:|
| nothing open | 0.04 s |
| a group that is rolled back 1.4 s later | 1.4 s |
| a group that nobody ends | **7.0 s, the engine's limit, not Rivet's own decision** |

Nothing of the open group was there at the next server. **(e) is needed as it stands**: Rivet does not roll back when it is told to leave, it waits. It does undo the group in the end.

### 8. An old owner with an open group

The server sleeps after two of three statements, for 30 s; the actor moves and the new owner writes; the old one goes on.

| Next in the old owner | hears |
|---|---|
| write, or read, inside the group | **ok**, from its old data |
| commit | refused, `disk I/O error`; nothing stored |
| rollback | ok |
| **a read after that rollback** | **ok, old data**: it does not see the new owner's row |
| a read after a refused commit | `disk I/O error` |
| a read outside, with the group still open | waits 29.5 s for its own group, until Rivet's 60 s are over |

Only a commit finds out. **An undone group followed by an answer is exactly the case where nobody does, so (d) must not be relaxed**, and (b) neither: the last row is a call that waits for itself. The same on 3.1.5.

### 9. The connection breaks during a group

All connections cut after two statements, a new one possible at once or after 3 s. **The group is not gone.** Statements work without the engine, and the commit goes through when the connection is back (0.01 to 0.3 s; 2.35 s after the cut of 3 s). Everything was stored, or after a rollback nothing. A break before the commit needs no rule; a break during it is the doubt of question 1. Not run: a break longer than the 7 s after which the engine moves the actor.

### 10. The first group of a new actor

The first action of a new actor is a group; the server is killed (`SIGKILL`) as soon as the commit is answered: 10 of 10 have the rows at the next server, and the tables were not made again. Killed before the commit: 10 of 10 have none. No gap was seen.

### 11. Speed, as far as it can be seen without the design

15 calls each, in turns, on a machine with other work: the relation counts, not the numbers. "Saved" is an update of a 4 KB row in the same transaction. Median, and what a neighbour's read waits.

| Ten statements | commits | near | 5 ms away in each direction | longest wait of a neighbour, near |
|---|---:|---:|---:|---:|
| in one group with one save | 1 | 10 ms | 43 ms | 26 ms |
| each with its save | 10 | 54 ms | 370 ms | 15 ms |
| each alone, not saved | 10 | 44 ms | 348 ms | 9 ms |

A group is about five times as fast near the engine and eight times farther away, because it is one commit instead of ten. The neighbour's typical read waits longer (4.9 ms against 0.5 near). Not in it: the program's own turns between the statements, and the real server.

### The exceptions

| | |
|---|---|
| a | not touched here |
| b | keep: a request of the call outside its own group waits until the time limit (8) |
| c | keep: Rivet carries out the statement after an automatic rollback on its own (2) |
| d | **keep, the most important one**: an old owner reads, rolls back and hears refusals without noticing (1, 8) |
| e | keep: Rivet waits for the open group when it is told to leave (7) |
| f | keep; its own path was not run. What it rests on was seen: whoever waits is held until the group ends (4, 5) |
| g | **stricter**: one second, and a limit well under 128 on what the server lets wait (5); a group near 128 MiB needs seconds for its commit (3) |
| h | keep, and today's server needs it without groups (1). It can be **more direct**: this refusal is certain the first time, so "twice in a row" is not needed for it. The size limit (3) and a full queue (5) are certain as well |

## 36. What is missing in the kit says so, on the engine

`main` 432a4ce, engine 3.1.4, Linux, the process wall (a test wall), 26 December. An actor in Blood (`tests/everypoint/nosy.sh`, one action added by `lab/doors.sh`) reaches for everything of Rivet's kit that the server does not offer. `lab/stops.py 'doors-*'`, one run each: saved, not saved, with a number of the caller.

- **`rivet.transaction()` hears `wall.no_transactions`, and nothing in its braces ran. The twelve others hear `wall.not_offered`** (`create_new`, `resolve`, `gateway_url`, `connect`, `events`, `fetch`, `fetch_stream`, a socket, a streamed answer, `Context.info`, the connections, the list of plans). The call then went on and ended; the actor never stopped.
- **Planted:** the same actor with the kit's own answers. Eight wrong ones are found, three of them silent.
- **Not run:** `wall.no_plans` (a planned call without the setting), Apple's hypervisor.

## 37. A refused commit, and many calls at once: before and after the two fixes

26 December, Linux, ARM64, the process wall (a test wall), engine 3.1.4, Rivet's library at `cfa0e60`, `lab/stops.py`, **one run of each case**, on a machine with other work. "Before" is the table in section 35, from 432a4ce's server. Built from 59f86f8 (the refused commit), f7be178 (that and the limit of 64) and 93d83ff (both on `main` with `Context.info()`). The two fixes are in `main` since 6a1ed7b.

### The refused commit (`orphan-*`, server 59f86f8)

| Case | Before: the actor stopped | After | The program hears after the fix |
|---|---:|---:|---|
| no number | 9 times | 0 | `wall.not_committed` |
| with a number | 15 times | 0 | `wall.not_committed` |
| the child is the first request, no number; with one | 0; not run | 0; 0 | `wall.not_committed` |
| not saved; a key that is checked at once | 0 | 0 | Rivet's own error, as before |

- After the fix the call that waited beside it and all nine new calls were answered.
- **An old owner:** it slept during the wait, or was stopped between the statement and its commit. It told nobody of the refusal that comes from its old data; the caller hears "unknown". In these runs the parent came too late for the new owner as well, which was then rightly refused too. So they show that the old owner said nothing, not that its silence made a difference.
- **Backtraces hid the refusal at 59f86f8.** With `RUST_BACKTRACE=1` in the server's environment the actor stopped 9 times (no number) and 15 times (with one), as before the fix. The server now switches them off (`RUST_LIB_BACKTRACE=0`); that this works in the library is in section 35, and on the engine in the next table.

**The same cases on the code that is in `main`** (d56521e; `main` d2e7d1d differs from it only in texts), `lab/stops.py 'orphan-*'`, one run of each of 15 cases:

| Case | The actor stopped | The program hears |
|---|---:|---|
| no number; with a number | 0; 0 | `wall.not_committed` |
| the same two with `RUST_BACKTRACE=1` | 0; 0 (9 and 15 at 59f86f8) | `wall.not_committed` |
| the child is the first request, no number; with one | 0; 0 | `wall.not_committed` |
| a write of 140 MB, no number; with one | 0; 0 | `wall.not_committed`: "it changes more than one commit can hold; nothing of it is there; split it into smaller ones" |
| not saved; a key that is checked at once | 0; 0 | Rivet's own error, as before |

- In all ten the call beside it and all nine new calls were answered, and nothing ran twice. The write of 140 MB has no run on a server from before the fix to compare with.
- **An old owner, five cases:** the caller hears "unknown" in all five, and the new owner never stopped. The old owner itself stopped once in the two saved cases without a number, and not in the other three. The two calls with a number, asked again, heard `wall.not_committed` from the new owner: the parent came too late there too, so the limit named above stays.

### Many calls at once (`queue-*`, server f7be178)

Each call writes, waits 1 s and writes. "Far": every message 25 ms later in each direction. **No actor stopped and no call ran twice, in all 19 cases.** Seconds until the last answer:

| Calls at the same moment | near | near, with a number | far | far, with a number |
|---|---:|---:|---:|---:|
| 100 | 5.0 | | 25.8 | |
| 129 | 3.6 | 4.5 | 32.7 | 37.0 |
| 200 | 10.3 | 5.7 | 50.0 | 50.0 |
| 1,000 | 32.7 (935 answered) | 38.9 | 246.4 | 274.3 |

| Other cases | Seconds until the last answer |
|---|---:|
| 200, not saved, far | 26.0 |
| 200, silent for 1 s; for 3 s; for 3 s with a number | 10.0; 8.3; 5.3 |
| 100, silent for 3 s | 1.4 (16 answered) |

- **All callers were answered, except in two cases.** With 1,000 near, 65 heard `service_unavailable`, an HTTP 503 of the engine; with 100 and a silence of 3 s, 84 did. Their calls never started. Both happened in the same second, with five cases side by side. **Each run again alone: all answered** (1,000 in 25.7 s, 100 in 2.1 s; 1,000 with a number in 33.2 s). That fits an overloaded engine; it is not proved.
- Compared with before: 129 far stopped the actor and none was answered; of 200 near 128 were answered, of 1,000 near 129.

**Nine of these cases on the code that is in `main`** (d56521e), one run each, three side by side: no actor stopped, no call ran twice, and **every caller was answered, the 1,000 as well**. Seconds until the last answer:

| Calls at the same moment | near | near, with a number | far | far, with a number |
|---|---:|---:|---:|---:|
| 129 | 5.3 | 6.4 | | |
| 200 | 10.7 | 11.7 | 50.0 | 50.0 |
| 200, silent for 3 s | | 6.7 | | |
| 1,000 | 39.2 | 37.9 | | |

The load of the machine was 19 to 27, from other work. So a difference in seconds from the table above says nothing about the code.

### What the limit of 64 costs

`burst-*`: all callers at once, once per round, the servers in turns on one engine. Middle of 5 rounds near and 3 far, seconds until the last answer. Before is efcf504, the others are f7be178 with another constant:

| At once | before | 64, as it is | 96 | 112 |
|---|---:|---:|---:|---:|
| 100 near | 2.79 | 2.72 | 2.68 | 2.49 |
| 128 near | 2.69 | 2.84 | 2.93 | 2.74 |
| 100 far | 23.9 | 24.5 | 23.7 | 24.1 |
| 128 far | 3 stops, 127 of 384 not answered | 30.8 | 30.7 | 30.5 |

The rounds of one server differ by up to 1.8 s, more than the servers do, so **no cost was seen and no reason for a higher limit**. 128 at once far away already broke before the fix. Records in the engine's log for each call: 4.1 near for all four; far 4.8 to 4.9, and 5.2 with 64.

`speed-*`: each caller asks again as soon as it has its answer; 12 rounds of 3 s; the old server entered twice to show the noise. Saved calls each second, mean:

| At once | efcf504 | efcf504 again | 93d83ff |
|---:|---:|---:|---:|
| 16 | 34.3 | 33.7 | 35.5 |
| 64 | 35.1 | 36.3 | 34.2 |

A first series of six rounds had shown 7 % less at 16 and 15 % less at 64 (f7be178). **The longer one does not confirm it**; a few per cent at 64 cannot be excluded. In the first series one caller, calls with a number and calls that are not saved differed by about 5 % at most, in both directions. The load of the machine was 13 to 17 in the second series, and all rates half of the first: only the relation within a table counts, and none of these numbers is a benchmark.

**Not run:** 64 and fewer callers far away; Apple's hypervisor.

## 38. Texts that are not UTF-8, and a page that cannot be read

Stories 1 to 4 of Team 2's list of errors that the server takes wrongly; they had run in the stand-in only. Same day, machine and versions; the program is `probe` of `tests/everypoint/guest.c`, `lab/stops.py 'text-*'`, one run each. **Rivet's engine can say all of them.**

| | Today (93d83ff, and again d56521e) | With the repair for calls with a number (dc20878, not in `main`) |
|---|---|---|
| A program fails with a broken text after a write, no number | 7 stops in 25 s and no end; the caller `unknown`, others answered | the same |
| before any write, no number | no stop; **the caller hears nothing for 75 s**, when it gave up | the same |
| after a write, with a number | 12 to 13 stops in 25 s and no end; **everybody at this actor hears `unknown`** | 0 stops; the caller hears the error with U+FFFD in place of the broken byte, the others are answered |
| before any write, with a number | 11 to 12 stops, the same | the same as above |
| One caller's number is not UTF-8, sent with the encoding `bare` | the call that waits beside it hears `unknown`; asked again, it has its answer | `bad_number`, nothing was run; the neighbour is answered |
| seven such numbers | 1 stop, the neighbour `unknown` | 0 stops, the neighbour answered |

- **Controls:** a proper text and a proper number through `bare` are right before and after. Through `cbor` Rivet refuses the broken number itself (400).
- **The net under it.** With the repair of the text taken out on purpose (never for `main`), Rivet refuses the text, the one call ends with `wall.not_saved`, the actor does not stop and everybody else is answered: after a write, with two calls waiting, and before any write. The same number asked again hears the same.

### A page that cannot be read (`lab/groups.py 'page-*'`, `hang-read-lost`)

Rivet's library without our server. A statement reads 8 MB (30 MB in two runs) that are not in the memory of a server that has just started.

| What happens during the read | The statement hears | The actor |
|---|---|---|
| **one request for a page is lost, all else passes** | after 30 s `core.internal_error`, ends with `sqlite storage get_pages timed out before storage answered"}` | **lives on, later writes work** |
| the actor has moved, the old owner reads | `core.internal_error`, ends with `disk I/O error"}` | is told to stop, as every later statement and commit fails |
| the engine's words are lost, or its files are gone | the same | the same |
| all connections break, at once or for 5 s; the engine is killed and started again | nothing: it waits 28 to 59 s and succeeds | lives on |

So a program can be told that its statement was wrong when only a page did not come, at an actor that goes on. There are two endings to look for, not one.

**Not run:** what our own server saves after such an error; that is read and seen in the stand-in.

## 39. `Context.info()` on the engine

Server efcf504, `lab/info.blood`, `lab/stops.py 'info-*'`, one run each, Linux, engine 3.1.4. The program asks who it is, waits, asks again, and writes down each part of the answer. Compared with the engine's own list of actors and with the key that was asked for.

- **Right for all 11 keys in each of five ways** (14 of 14 where the three keys below were tried too): saved, not saved, with a number, and saved and with a number at another server after a kill during the wait. Keys: 200 parts, several parts, quotes, slashes and commas, an empty part, brackets, line breaks and control characters, other scripts and emoji, words that look like code, spaces; once also no key at all, 1,015 letters, and 250 emoji.
- These are the numbers of the second run. In the first the test program ran out of its 256 KB of memory when it read the 406 rows of the key of 200 parts back at once; it reads them in pages now.
- **A server from before it** (432a4ce) answers `wall.not_offered` both times for all 11 keys. That is also the check that the comparison can fail.
- **The datacenter** is always the empty text, on purpose: it would change under a call that moves.

## 40. A request that hangs, and the end of an actor

Questions 1 and 4 for the design of a limit on how long an answer may take; nothing of that limit is built. Rivet's library without our server (`lab/groups.py 'hang-*' 'end-*'`), engine 3.1.4 with **its default limits** (a server counts as lost after 40 s), Linux, one run each.

**The connection is held for 100 s** (nothing passes, it is not closed). Every request is answered, with an error:

| Request | Answer after | |
|---|---:|---|
| a write, a commit, a change of the repeating job | 30 s | `sqlite.remote_indeterminate_result` |
| a `BEGIN` behind that commit | 29.8 s | `sqlite.closed` |
| a read of a page | 30 s | `core.internal_error`, see section 38 |
| a statement behind an open transaction | 58 s at most | `sqlite.transaction_expired` |
| whatever comes after that | at once | `sqlite.closed` or `sqlite.transaction_closed` |

The actor is told to stop after 37 to 40 s. If only the one request is lost, a write or a commit hears the same after 30 s, and the actor is told to stop at that moment. If the connection comes back after 15 s, the write hears "indeterminate" then.

**The end of an actor is not always reported.** The actor is asked to stop (`rk_actor_ctx_stop_with_error`):

| An action of it is busy for | Told to stop | `RK_EV_ACTOR_ENDED` | A new life at the same server |
|---|---|---|---|
| nothing | at once | at once | after 1.1 s |
| 5 s | at once | when the action ends | 1.2 s later |
| **40 s, on a healthy connection** | at once | **never** (watched for 65 s) | **after 16.1 s, beside the old action** |
| 30 s, a write or commit whose request is lost | at once | **never** (145 s) | not looked at |
| the connection is held | only after 37 to 40 s, or when it comes back | at the same moment, if no action is left | |

Read in the library: 15 s after "stop" it aborts the task that would have sent the event. So nothing may wait for the end of an actor without a limit of its own, and a new life can already be there.

**Not run:** the other five questions (order of requests, 64 slow commits, a full queue of completions, the job deleted and set again, how the pauses between starts grow); the same through our server.

## 41. The stop between two machines, with compiler 0.0.19 and 0.0.23

26 December, engine 3.1.4, `demo/one-line`, the setup of [the timings page](../../demo/TIMINGS.md): A on a Mac under Apple's hypervisor, B with the engine and the driver on Linux behind the process wall (a test wall). One server is killed in the middle of a call of 3,072 saved points, the other goes on. Programs from both compilers in turns, with the same places for the kill. The same native server for both; **it is older than the two fixes of section 37.**

The pause runs from the kill to the first point that the next server saved. Seconds, median (all values):

| Killed, goes on | 0.0.19, with the keeper's notice | 0.0.23, with the notice | 0.0.23, without |
|---|---|---|---|
| Mac, Linux | 4.9 (1.8, 3.4, 4.6, 5.3, 7.5, 14.2) | 5.3 (2.7, 3.1, 4.9, 5.8, 7.5, 13.4) | 13.6, 14.4 |
| Linux, Mac | 6.4 (4.2, 6.2, 6.4, 6.4, 6.9, 7.7) | 5.8 (4.2, 5.6, 5.7, 5.8, 6.8, 8.1) | 14.8, 18.7 |

- **28 of 28 matched:** all 3,072 points, in order, each once; the call was loaded once by the next server. The checker names only the known rule that the outcome of a finished call is not kept.
- **No difference between the compilers was seen.** The medians differ by 0.4 s one way and by 0.6 s the other way round, the values of one compiler by several seconds.
- Compared with the earlier runs with 0.0.19 on the timings page (3.6 and 5.3 s with the notice, 15.0 and 17.4 s without): the medians with the notice are higher now, with the old compiler too, so it is not the new one. The ranges overlap. Why was not looked at; both machines had other work.
- **The notice did not help in 1 of 12 runs of each compiler** (14.2 and 13.4 s), both with the same place for the kill. The earlier runs had 2 of 20.
- One notice per kill, 68 to 240 ms after the end on Linux and 318 to 382 ms on the Mac; none in the four runs without.

One more run was cut off by a broken connection of the script that started it, and was run again from the start. Without the notice there are two runs each way and none with 0.0.19. These are times of busy machines and no benchmark.

## Limits

One Mac, one engine process, one clock (sections 21 to 40 also on one Linux server, 27 to 32 and 34 to 40 only there; 41 between the two). A handful of repeats per scenario: enough to see what happens, not how rarely something else does.
