# The lab: the runner on Rivet's real engine, with faults on purpose

```sh
lab/all.sh 'wake-*'                           # build and run; or do it in two steps:
lab/build.sh                                  # build/lab/server; needs the kit and the images (./setup.sh and ./build.sh)
python3 tests/real/run.py 'wake-*' 'owner-*'  # scenarios, side by side; it wants at least one name
python3 tests/real/run.py owner-paused        # one scenario
python3 lab/show.py  build/lab/runs/RUN/owner-paused.jsonl        # what happened, as a timeline
python3 lab/judge.py build/lab/runs/RUN/*.jsonl                   # judged by history/check.py
python3 lab/judge.py --planted build/lab/runs/RUN/owner-paused.jsonl   # can the judge see mistakes?
python3 lab/export.py build/lab/runs/RUN/owner-paused.jsonl FOLDER     # the run in the format of history/FORMAT.md
```

`LAB_BIN` and `LAB_IMAGE` name another server and its image, to compare two. `FC_BUILD=folder` takes the kit, and the image if there is none here, from another checkout's `build` folder. The image (`waiter.elf` and its `.map`) has to be linked from this checkout's `runner/`: `tests/everypoint/build.sh` does that in seconds. `LAB_FLAGS` is handed to the compiler by `build.sh`, for example `-DALARM_STORED` with a patched library. `LAB_FRAMES` names a folder in `build/lab/` with `a.elf`, `b.elf` and `c.elf` for `frames-*`. `LAB_OLD` names a folder (whole path) with an older `server` and its `a.elf`, for `frames-before*`; `oldway.elf` in the folder of `LAB_FRAMES` is a program that asks for its answer without naming the request, for `frames-old-way`. The lab starts engines of its own on 23 ports from 27420 (`LAB_PORT=number` moves them), refuses to start if those ports are in use, and deletes their data at the end. The histories stay in `build/lab/runs/`.

| File | What it is |
|---|---|
| `shim.c`, `shim.h` | sit between the server (`runner/server.files`), which is not changed, and Rivet. They write the server's side of the history, add one journal row to every saved step in the same transaction, and stop or hold the server at an exact point. The settings are listed at the top of `shim.c` |
| `post.c` | carries requests between actors over the engine's gateway, for the server's watcher (`FROZEN_WATCHER=1`, `calls/post.h`). For the lab only: no TLS, 127.0.0.1, one thread per request. Linked only if the server has `calls/post.h` and no `calls/post.c` of its own; the scenarios `numbered-*` with a watcher, `proof-*` and `route` need such a server |
| `variants.sh` | three builds of the waiter that name themselves in their answers, for `deploy*`; with other arguments also for `abc*` and `frames-*` (see `ABC` and `FRAMES` in `run.py`) |
| [`../tools/keeper/`](../tools/keeper/README.md) | tells the engine that a server is dead, so that it does not wait for the threshold. `Kept` in `lab.py` runs a server under it |
| `told.py` | the keeper's notice for one server of a test, without a next server. `far.py` uses it with `told=True`: the machine that started the process tells the engine. `test_told.py`: when it may, and four planted mistakes |
| `beat.py` | the actor's own beat falls between its server's death and the keeper's notice: how long until the actor is back, if nobody asks and if a caller does. See below |
| `planted.sh` | builds a server with one mistake in it: `ready` (the watcher says that it is ready as soon as it sets its alarm; `proof-stall*` must notice), `attempt` (each attempt of a request between actors has another number; `asks-asker` and `asks-asked` must notice) |
| `commits.py`, `commits.c`, `knock.c` | what one commit costs in the engine and what the gateway adds: a server that only saves, a caller written in C, and the engine's own counters before and after (section 21 of the results) |
| `ending.sh`, `rollback.sh` | build the servers for `ending-*` and `last-plan-*` (a call's last write holds its end, and there may be a plan in it) and `rule-*` (an older build meets rows it cannot judge) from other commits, also with planted mistakes |
| `steps.py` | the table of the times after a kill, from the runs `steps-*` |
| `peek.c` | reads the outcome of a call from the server's memory, for the journal |
| `clock.c` | gives the server and Rivet's library in it a wrong time of day (`LAB_CLOCK`); the history keeps the right one |
| `lab.py` | engine, servers, callers, faults and the history file |
| `export.py` | turns the lab's raw notes into the shared history format |
| `judge.py` | gives that history to `history/check.py`; adds the few checks that format cannot carry, and 16 planted mistakes |
| `planned.py`, `test_planned.py` | record planned calls with triggers in the actor's database and turn them into the shared format (`timed-*`); the test needs no engine and damages a history in eight ways |
| `from.sh` | sourced by `planned.sh`, `overdue.sh`, `returning.sh`, `rollback.sh`, `ending.sh`, `joinwait.sh` and `promises.sh`: takes another commit's files and builds from them, on a Mac or on Linux for ARM64 (process wall, a test wall) |
| `promises.sh` | builds the servers and the program for `cpu-*`, `damaged-*`, `cut-*`, `elapsed-*` and `week-*` (four promises of `docs/contract.md`) and for `reads-*`, also with planted mistakes. Run the `cpu-*` one at a time: they measure how a neighbour is served, and each of them keeps a processor busy |
| `joinwait.sh` | builds the servers for `joinwait-*` and `joincount-*` (the commit of a write also holds the wait after it, docs/join-wait.md), also with planted mistakes |
| `compilers.sh` | the server and the guests of two commits side by side, built with the version of Blood that each commit names, for `cross-*` (a call saved by one build and met by the other) and for running any scenario on the newer build |
| `bloodcache.sh` | builds from several checkouts at the same time with one shared compiler cache, also with builds killed on the way, and compares every result with a build on its own |
| `kit.blood` | a program with Rivet's kit, seven writes and six waits, for `kitjoin-*`: the wait in the commit of the write before it, with kills. Built by `compilers.sh` |
| `stops.py`, `doubt.blood` | on the server as it is, without `shim.c`: a saved call whose commit the database refuses each time (`orphan-*`), many calls behind a slow commit (`queue-*`), and whether everything of the kit that is missing says so (`doors-*`; `doors.sh` builds the server and the images). Counts how often the actor stops and what each caller heard |
| `info.blood` | the program for `stops.py info-*`: it asks who it is, before and after a wait, and writes down every part |
| `groups.py`, `groups.c` | what Rivet does with a transaction that stays open: a C server without a runner carries out the steps it is told, and a driver disturbs it. `1-*` also checks the words by which a refused commit is told from a doubt; run it with every new library of Rivet. `page-*`: a page cannot be read; `hang-*`, `end-*`: a request hangs, and is the end of an actor reported (`LAB_LOST=default` for the engine's own limits) |
| `overdue.sh` | builds the servers for `overdue-*` (a planned call whose time the server has forgotten, and answers that come late) and `foreign-*`, also with planted mistakes |
| `returning.blood`, `returning.sh` | a program with Rivet's kit that sends what a saved call may not have, and uses `RETURNING`; the program and the servers for `connection-*` and `returning-*` |
| `planned.sh` | builds the servers for `timed-*` and `pushed-*` from other commits, also with planted mistakes |
| `wake-up.md` | the design by which a saved call continues without a visit |
| `patches/` | small additions to Rivet's library and C header for commit `cfa0e60`, sent to nobody: `rivet-alarm-stored` (wait until the engine has an actor's alarm), `rivet-engine-time` (the engine's time), `rivet-run-wake`. Each applies by itself; the first two also together; the first and the last add a function at the same place and need a merge by hand. Test: `cargo test -p rivet-envoy-client --lib events::`, then the scenarios `safe-stored*`, `stored-order*`, `told-time*` with a server built from the patched library (`RIVETKIT_FFI`) |
| `../tests/real/SETTINGS.md` | the engine settings that matter for tests |
| `show.py` | prints a history |
| `../tests/real/run.py` | the scenarios, a few lines each |
| `../tests/real/dots.py` | the demo `demo/still-here` under the keeper, killed with all its calls waiting; needs the demo built in `build/still/` |

## Writing a scenario

A scenario is an async function that gets a `Lab`: start servers with `Server(l, "A", LAB_HOLD="before_commit:2:stop")`, send calls with `l.order(...)`, wait for a moment with `l.h.until("fault", 15, server="A")`, and use `server.fault("stop" | "pause" | "heal" | "go")`. Moments are lines in the history, never guessed delays. `Wire` is a network between a server and the engine that can be cut, hold one message back, or lose an actor's new alarm. A control that never fails proves nothing: give each remedy a scenario without it that must break. Name what must have happened in `l.plan(expect=[...])`, with the words of `history/check.py`; a run that never got there does not count.

## A beat between the death and the notice

`python3 lab/beat.py` repeats the numbers that the keeper's README quotes about this case: 41 stops, five at a time, about eight minutes. `python3 lab/beat.py lost-1500-0 'retry-*'` runs some of them; the names are explained at the top of the file. It needs what `tests/real/run.py` needs, a server from `lab/build.sh` and the image, and takes the same ports (`LAB_PORT`; only the last three that `run.py` can use). Each stop prints a line `GAP` with the beat, the notice and the moment the actor was back, and is red if the actor was back soon where it must be late, or late where it must be soon, or if the call did not end exactly once. The number of programs has a hard limit: one engine for each round of five, and for each stop two servers and four short commands that ask for versions. The engine and one of the commands count twice, because Python reports their start twice, so the limit is 37 for five stops and 305 for all; the next start is refused (`tools/atmost.py`), and so are more than 60 stops in one command. Two planted mistakes must turn it red: `BEAT_MISTAKE=early python3 lab/beat.py lost-1500-0` and `BEAT_MISTAKE=deaf python3 lab/beat.py retry-1500-0`. Raw notes: `build/lab/runs/`. The times are from a shared machine and are no measurement of speed.

## Limits

- Calls with a number (`l.numbered`, scenarios `numbered-*`, `proof-*`, `route`) are not in the journal; `judge_numbered` in `lab.py` judges them from the server's own table. For all other scenarios: calls have no number, and the runner keeps the outcomes only of calls that failed. The driver puts a number in the text of each order. A6, A8, A10, A13 and A14 have nothing to check, and every run breaks A2 (no kept outcome of a call that succeeded). `judge.py` counts that as a known gap and shows how often.
- What the shared format cannot carry, and `judge.py` checks from the raw notes: an old owner that can still **read** (it writes no line), a repeating job left behind, how often an actor was woken for nothing, and times.
- The journal makes every saved step one row longer, and the server slower. Do not measure speed here.
- One Mac: all clocks are the same clock, except in the `clock-*` scenarios.
