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

The driver counts any error as "the caller does not know". So it does not judge that a paused server tells its callers "failed" while the call ends well on the other server; that is a known fault of today's server.

## Running it
1. `tools/pool/engine.sh FOLDER` runs Rivet's engine 3.1.4 on port 7640 (its program, data and log stay in the folder).
2. `python3 tools/pool/pool.py` on the same machine. It waits for two machines, as long as it takes.
3. On each machine `IMAGE=FOLDER/waiter.elf tools/pool/machine.sh NAME`. The image is the same file on both. On a machine that is not the engine's, put `VIA=ssh-name` before it: the script then keeps a tunnel to that machine open. It can be started at any time and left running; it waits for the driver, and after a test for the next one.

`pool.py` starts, stops and pauses the servers of both machines through `agent.py`, which runs only this one program. The scenarios (`calm`, `wait`, `commit`, `there-and-back`, `pause`, `alone`) are described at the top of `pool.py`; each runs in both directions. The histories stay in `build/pool/`.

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
| `call` | The number is part of the text the caller sends. Callers ask once; asking twice would be two calls |
| build | Bytes 40 to 47 of the saved call, in the order they are stored |
| `replied` with `refused` | The server's `wall.not_saved`: it promises that nothing was written. `pool.py` checks that promise. `wall.unknown` is no outcome and has no line |
| the time of a commit whose server was stopped before it heard of it | Known to the millisecond only; its end is taken |

A5 (no answer before the end is committed) was broken by the server before format 4 and is judged like every other rule now.

A caller of a stopped server gets no answer. In every scenario but `alone` the test asks the actors something after a stop. In `alone` nobody does, and the server's own repeating job wakes them.

## Tests without an engine
`python3 tools/pool/test.py` runs the server with the journal against the stand-in of `tests/everypoint` (build it with `JOURNAL=1 OUT=build/bin/journal-sim tools/server/build.sh`, and `journal-early` the same way with `tools/pool/faults/answer-early.patch`). It kills the server after each commit, lets another go on, collects and judges. 33 stories pass, so do nine in which the storage reports a failure and a tenth where the call is refused, and ten planted faults are each found by their rule. A11 is only tested with shifted times. Not covered there: what callers hear, a paused server, and everything Rivet does.
