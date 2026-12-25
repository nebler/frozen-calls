# One pool, two machines

The test: servers on two machines register with one Rivet engine for the same pool. A call is saved on one machine, that machine's server is stopped, Rivet starts the actor on the other machine, and the call continues there. Both directions. `history/check.py` judges the history.

**State (2026-12-24):** ran on Rivet's engine 3.1.4, first with both servers on one Linux machine, then between a Mac (Apple's hypervisor) and Linux (the process wall), with the same program image.

**Between the Mac and Linux, one run:** every call that was open when its server was stopped or paused went on and ended on the other machine: 50 of 50. Six more had been answered before that.

| Scenario | Linux to Mac: moved, actor back after | Mac to Linux |
|---|---|---|
| Stopped while calls wait | 4 of 4 open calls, 19 s | 6 of 6, 13 s |
| Stopped right after a commit | 6 of 6, 14 s | 6 of 6, 13 s |
| There and back | 8 of 8, 13 to 20 s | 10 of 10, 13 s |
| Paused, let go on later | 4 of 4, 28 s | 6 of 6, 27 s |

After the paused server went on, it committed nothing more.

**Both servers on one Linux machine, two runs:**

| Scenario | Both directions | Actor back on the other server |
|---|---|---|
| Stopped while calls wait | 24 of 24 calls continued there | 13 to 20 s after the stop |
| Stopped right after a commit | 24 of 24 | 13 to 14 s |
| There and back | 39 of 40; the last one had ended before the stop | 13 to 20 s |
| Paused, let go on later | 24 of 24, and each commit the old server then tried failed (looked at in the first run) | 27 s |

These tables are of the server before format 4. The history of each run was judged by `history/check.py`; only A5 was broken. These are few runs on busy machines: they show that it works and how long it roughly takes, not how often it fails. The engine gives up on a server after 7 s here, 40 s by default. Two controls were red (A1), as they must be: a server that ignores the saved calls, and one with another build of the program, which refused them by name.

In those runs the test asked the actors something after every stop, which wakes them. The driver of today asks nothing until every call has ended.

**Rehearsals of today's driver, both servers on one Linux machine** (one to six runs per scenario and direction): nothing lost, repeated or stranded, and nobody visited. Actors were back after 13 to 21 s when the engine gives up a silent server after 7 s, and after 58 to 64 s with Rivet's default of 40 s; after a pause 27 to 35 s and 60 to 66 s. The planted server that says "failed" about calls that go on was red (A5).

The server of row format 4 exited at once when it was told to leave, so its actors come back only after the engine has given it up: 12 to 19 s, or 46 to 61 s with the default. With the default, calls that arrive in that time can get `guard.request_timeout` after 45 s without ever reaching a server. With a patch that let it stay until its actors were gone, half of the actors were back within 6.4 s, and the server finished most waiting calls itself.

## Running it
On the machine with the engine, one command that can be left waiting:

    tools/pool/two.sh FOLDER 20

On the other machine, at any time, also left running:

    VIA=ssh-name IMAGE=waiter.elf tools/pool/machine.sh NAME

`two.sh` waits for the other machine before it starts anything. Then it runs 20 rounds with an engine that gives up a silent server after 7 s, and 20 with Rivet's default of 40 s. A round is every scenario in both directions, all at the same time. A round in which a machine went away does not count, is repeated, and is reported. Every history stays in `FOLDER`, one line per run is in `results.jsonl`, and a table comes at the end. `LOCAL=1` is a rehearsal with both servers on one machine. Both machines need the same `waiter.elf`; the driver refuses two different ones.

The scenarios are described at the top of `pool.py`, which starts, stops and pauses the servers of both machines through `agent.py`. `agent.py` runs only this one program. `with-engine.sh` runs any command beside an engine and agents, and `engine.sh` the engine alone (port 7640; its program, data and log stay in its folder).

A run passes when `history/check.py` finds no broken rule, no saved call is left, no call was *stranded* (ended only after somebody asked the actor something), and no caller heard "nothing was written" about a call that was.

**Servers that come and go:** `load.py` keeps a steady load on one pool of up to four servers on one machine for ten minutes, takes servers away at random and lets new ones join. It prints how many calls finished, were made twice or were lost, and how long they were held up.

    tools/pool/with-engine.sh FOLDER 7 linux python3 tools/pool/load.py -o FOLDER/load

**Ten minutes of that, once with each server, before row format 5** (Linux, process wall, engine 3.1.4 giving up a silent server after 7 s, 40 actors, 2 calls a second, up to four servers; 10 servers killed, 5 told to leave, 15 joined):

| | That server | With that patch |
|---|---|---|
| Accepted calls that finished | 1200 of 1200 | 1199 of 1199 |
| Accepted and lost, or a saved step made twice | 0 | 0 |
| Never accepted, the caller does not know | 0 | 1 |
| Went on on another server | 32 | 20 |
| The caller got the answer | 1168 (97.3 %) | 1179 (98.3 %) |
| More than 1 s late | 14 % | 10 % |
| Late by: 90 % / 99 % / longest | 5.6 / 14.0 / 18.6 s | 1.1 / 12.5 / 17.8 s |

One run each on a busy machine: it shows that nothing was lost here, not how often something is. The share of late calls depends on how often servers go. A control of 60 s with a server that ignores the saved calls lost 7 of 118 accepted calls and was red.

**Patches,** each built into a copy (`RIVET=... JOURNAL=1 OUT=build/bin/NAME tools/server/build.sh PATCH`, then `SERVER=build/bin/NAME`): `faults/` holds servers with a planted fault, which must be found. The patch for leaving is gone: since row format 5 the server leaves in order by itself.

**Row format 5, without numbers** (`team/runner-2` at 00af4c1, both servers on Linux ARM64, `--deadline 7`): `pool.py -n 3` 42 of 42 runs passed, nothing lost or stranded. `load.py`, 600 s, 10 servers killed, 5 told to leave, 15 joined: 1,200 of 1,200 accepted calls finished, none lost or repeated; 17 of them continued on another server. 17 callers got no answer: without numbers they ask only once. In `leave` a server now lets waits of up to 6 s end (`FROZEN_FINISH_MS`), so only 12 of 132 calls had to be handed on. With `FROZEN_FINISH_MS=500` and `-n 5 leave`: 10 of 10 runs passed (and the calm run of each direction), 40 calls handed on, four in each run: the long waits. The short tours all ended on the server that was leaving.

**Calls saved as frames** (`--frames`, `main` at 6eb1f7a with this option, `--deadline 7`): the actor has one action, `split`, whose waits a compiler has split ([docs/frames.md](../../docs/frames.md)). The driver tells both machines whether to save it as frames (the default here) or, with `FROZEN_FRAMES=0`, as memory. Each result is compared with the sum worked out from the numbers of the call's own rows. The actor is not in this repository, so only `test.py` can be run from it; there two such calls are made-up tables, with planted faults.

| Machines | Saved as | Runs passed | Calls | Moved | Size of a moved call |
|---|---|---|---|---|---|
| two servers on Linux ARM64 | frames | 74 of 74 | 575 | 374 | 184 to 233 bytes |
| | memory | 38 of 38 | 287 | 179 | 1,357 to 1,441 bytes |
| a Mac and Linux ARM64 | frames | 74 of 74 | 580 | 397 | 184 to 233 bytes; 6 as memory with 1,165 bytes |
| | memory | 38 of 38 | 294 | 190 | 1,357 to 1,441 bytes |

`pool.py --frames -n 4 first first-third first-sixth commit wait there-and-back pause paused-commit leave`, and `-n 2` as memory. No call was lost, repeated or stranded. The six stood after the program's last write, which is in code that is not split. On Linux the server ran behind the test wall, a process that is not locked down.

**Calls with numbers:** `--numbers` for `pool.py` and `load.py`, with a server that has `calls/` in `runner/server.files`. The callers use `calls/client.mjs` (`caller.mjs`, needs Node): without an answer they ask again with the same number; every second one stops after 8 s and then only fetches the answer. `outcomes.py` kills a server while three calls wait, one of which will succeed, one fail and one crash, and checks what the callers hear then and later, also for a wrong use of numbers. Its control is a client that takes an error for an outcome (`faults/client-errors-are-outcomes.sed`, given as `CLIENT`).

Ran with the server of `t3/durable-call-idempotency` at 734b2de (row format 5) and an earlier caller of this test in place of `client.mjs`, both servers on Linux ARM64, `--deadline 7`:

| Command | Result |
|---|---|
| `pool.py --numbers -n 3` | 42 of 42 runs passed; nothing lost, repeated or stranded; every caller got its answer |
| `pool.py --numbers -n 8 leave commit paused-commit` | 50 of 50 runs passed (with the calm run of each direction) |
| `load.py --numbers`, 600 s, 10 servers killed, 5 told to leave, 15 joined | 1,200 of 1,200 calls accepted, finished and answered; none lost or repeated; 24 callers asked more than once |
| `pool.py --numbers commit wait` with `faults/accept-again.patch` | red, as it must be: `wait` breaks A2 and A4 in both directions |

The same again with `integration-3` (d8c9051) and `calls/client.mjs` itself as the caller, both servers on Linux ARM64, `--deadline 7`:

| Command | Result |
|---|---|
| `pool.py --numbers -n 3` | 42 of 42 runs passed |
| `outcomes.py` | passed: the three callers whose server was killed each got their one outcome |
| `load.py --numbers`, 600 s, 10 servers killed, 5 told to leave, 15 joined | 1,200 of 1,200 calls accepted, finished and answered; none lost or repeated; 26 went on on another server; 49 callers asked more than once, 26 of them fetched the answer |
| `pool.py --numbers commit wait` with `faults/accept-again.patch` | red, as it must be |

**Open:** in earlier runs, with an older journal, two server processes went silent for good with open calls (two in about 48 runs). It has not come back in the runs above, and the cause is not known.

An error of the table reaches a caller over HTTP with its group and code, but without its message and the metadata `frozen_call`. So `client.mjs` asks for every outcome as a value. **Open:** an input of more than 65,472 bytes is refused by Rivet's library (`message.incoming_too_long`) before the table sees it; nothing runs, but the client asks again until its time is up.

**Leaving:** which calls end on a server that has to leave, and which are handed on, with the reason: `LEAVING.md`.

**Clean-up:** the scripts stop only processes they started, by number, and delete only temporary folders they made themselves (`mktemp -d`).

## Rivet's library on Linux for ARM64
`setup.sh` is for a Mac. On Linux the library was built from the same commit with `patches/rivet-kit.patch`, in the source folder, with Rust 1.99.0:

    CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_LTO=off CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
        cargo rustc --locked --release -j3 -p rivetkit-ffi --crate-type staticlib

It needs a C compiler, about 3 GB of disk and less than 4.5 GB of memory; no system library beyond the C library. Link-time optimisation is off to save memory. That changes speed, not behaviour, but measure nothing with it. Then `RIVET=librivetkit_ffi.a tools/server/build.sh` builds `build/bin/server`, which `servers.sh` can run. It takes its image from `build/images/waiter.elf`.

## How the history is written
`journal.c` sits between the server's files, which are not changed, and Rivet. The journal in the actor's database is written by SQLite triggers on `_frozen` and on the tables of the test program. So each line is in the same transaction as the change it reports, and the server's own requests stay as they are. At the end `pool.py` copies the journals and tables out.

What is not quite the format's meaning, because today's server does not have it:

| Line | What stands for it |
|---|---|
| `accepted` | The first commit of the call. A call lost before that was never accepted |
| the outcome in `ended` and `final.json` | Computed from the tables, as the program computes its answer. So a caller's answer is checked against the data, and "the kept outcome" (part of A2) is not checked |
| `call` | Without `--numbers`: the number is part of the text the caller sends. Callers ask once; asking twice would be two calls |
| build | Bytes 40 to 47 of the saved call, in the order they are stored |
| `emptied` | Rivet has ended the actor on this server and every commit of it is answered |
| `heard` with a `fault` | The error the caller got, if it says how the call ended. Errors that say "not known" are `gave_up` |
| `replied` with `refused` | The server's `wall.not_saved`: it promises that nothing was written. `pool.py` checks that promise. `wall.unknown` is no outcome and has no line |
| the time of a commit whose server was stopped before it heard of it | Known to the millisecond only; its end is taken |

A5 (no answer before the end is committed) was broken by the server before format 4 and is judged like every other rule now.

**Two clocks.** Rules A15 to A17 compare times of two machines. The driver measures how far each machine's clock is ahead (the quickest of the last 30 answers) and sets the times to its own. What stays unknown counts in favour of the server, so an early start elsewhere is only seen when it is earlier than that.

## Tests without an engine
`python3 tools/pool/test.py` runs the server with the journal against the stand-in of `tests/everypoint` (build it with `JOURNAL=1 OUT=build/bin/journal-sim tools/server/build.sh`, and `journal-early` the same way with `tools/pool/faults/answer-early.patch`). It kills the server after each commit, lets another go on, collects and judges. 33 stories pass, so do nine in which the storage reports a failure and a tenth where the call is refused, and 16 planted faults are each found by their rule, four of them in made-up lines about a server that is told to leave and two in made-up split calls. A11 is only tested with shifted times. Not covered there: what callers hear, a paused server, and everything Rivet does.
