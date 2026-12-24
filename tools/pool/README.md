# One pool, two machines

The test: servers on two machines register with one Rivet engine for the same pool. A call is saved on one machine, that machine's server is stopped, Rivet starts the actor on the other machine, and the call continues there. Both directions. `history/check.py` judges the history.

**State:** the parts below were tested without an engine. The test itself has not run yet.

## Running it
1. Rivet's engine runs somewhere, for example on port 7640.
2. `python3 tools/pool/pool.py -e 7640 -p 7610` next to the engine. It waits for two machines.
3. On each machine: `IMAGE=FOLDER/waiter.elf tools/pool/machine.sh NAME`. The image file is the same on both. A machine that is not the engine's reaches both ports through a tunnel: `ssh -N -L 7640:127.0.0.1:7640 -L 7610:127.0.0.1:7610 SERVER`.

`pool.py` starts, stops and pauses the servers of both machines through `agent.py`, which runs only this one program. The scenarios (`calm`, `wait`, `commit`, `there-and-back`, `pause`) are described at the top of `pool.py`; each runs in both directions. The histories stay in `build/pool/`.

## Rivet's library on Linux for ARM64
`setup.sh` is for a Mac. On Linux the library was built from the same commit with `patches/rivet-kit.patch`, in the source folder, with Rust 1.99.0:

    CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_LTO=off CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 \
        cargo rustc --locked --release -j3 -p rivetkit-ffi --crate-type staticlib

It needs a C compiler, about 3 GB of disk and less than 4.5 GB of memory; no system library beyond the C library. Link-time optimisation is off to save memory. That changes speed, not behaviour, but measure nothing with it. Then `RIVET=librivetkit_ffi.a tools/server/build.sh PATCH...` builds `build/bin/server`, which `servers.sh` can run. It takes its image from `build/images/waiter.elf`.

## How the history is written
`journal.c` sits between `runner/server.c`, which is not changed, and Rivet. The journal in the actor's database is written by SQLite triggers on `_frozen` and on the tables of the test program. So each line is in the same transaction as the change it reports, and the server's own requests stay as they are. At the end `pool.py` copies the journals and tables out.

What is not quite the format's meaning, because today's server does not have it:

| Line | What stands for it |
|---|---|
| `accepted` | The first commit of the call. A call lost before that was never accepted |
| the outcome in `ended` and `final.json` | Computed from the tables, as the program computes its answer. So a caller's answer is checked against the data, and "the kept outcome" (part of A2) is not checked |
| `call` | The number is part of the text the caller sends. Callers ask once; asking twice would be two calls |
| build | The first 8 bytes of the saved call, in the order they are stored |

**A5 is broken by every call that is answered, and `pool.py` lets that pass by name.** The server answers first and then removes the saved call, so the answer leaves before the end is committed. When the server keeps outcomes, take A5 out of `KNOWN`.

A caller of a stopped server gets no answer. An actor of a lost server starts again only when somebody asks it something, so the test does that.

## Tests without an engine
`python3 tools/pool/test.py` runs the server with the journal against the stand-in of `tests/everypoint` (build it with `JOURNAL=1 OUT=build/bin/journal-sim tools/server/build.sh` and the two patches). It kills the server after each commit, lets another go on, collects and judges. 33 stories pass apart from A5, and nine planted faults are each found by their rule. A11 is only tested with shifted times. Not covered there: what callers hear, a paused server, and everything Rivet does.
