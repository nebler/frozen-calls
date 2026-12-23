# Frozen calls

An experiment: every call of a [Rivet](https://github.com/rivet-dev/rivet) actor written in [Blood](https://github.com/anomalyco/blood) runs in a tiny computer of its own. The computer has no operating system. When the call waits, the computer is frozen into about 4 KB. That frozen call can be saved in the actor's own database, so it survives the server being killed and continues at the line where it stopped.

The actor code is ordinary Blood code for Rivet's kit. It isn't split into steps, and it doesn't know that it was frozen.

This isn't an official Rivet or Blood project. It is a prototype for Apple Silicon Macs and has not been security-tested.

## What happens to one call

1. The call gets a fresh computer: memory of its own, isolated by the processor (Apple's Hypervisor framework).
2. It can reach the outside only by asking for something: a database request, an event, the time, or to wait.
3. While it waits, only the memory that changed since the computer started is kept. No thread is held.
4. With `DURABLE=1`, each database write and the frozen call are saved in one transaction. After a crash the call continues right after its last write.

## Results

Measured on 2026-12-23 on an M4 Pro with Blood 0.0.19 and a local Rivet engine 3.1.4. "Rivet's kit" is the draft in [rivet#6112](https://github.com/rivet-dev/rivet/pull/6112) at commit `cfa0e60`, with a small change so it links on macOS.

| Test | Rivet's kit | Here |
|---|---|---|
| 2,000 orders (write, wait up to 6 s, write) while the server is killed 6 times | 439 of 1,301 started orders stopped halfway | 0 of 1,459, none written twice |
| 3,000 calls that each wait 10 s | 432 answered, the rest refused | 3,000 answered, on one thread |
| One actor divides by zero | the whole process exits; the neighbour's next answer took 18 to 20 s | only that call fails; the neighbour answered in 14 ms |
| One actor loops forever | keeps using a full core | stopped after 1 s of computing |
| Median time of a normal call through the engine | 5.02 ms | 5.02 ms with saving on |

Rivet's kit doesn't promise to continue calls after a crash, and it limits running calls on purpose. The table shows what freezing adds, not faults in the kit. The 18 to 20 s may depend on local engine settings.

Without Rivet, with a stand-in database: 1,000,000 calls frozen at the same time took 3.8 GB, and all finished correctly. 100,000 frozen calls also continued in a different process.

## Limits

- After a crash the caller gets an error, even though the call finishes later. There is no way to fetch the answer yet.
- "Exactly once" holds only for the actor's own database. Events and requests to other services can repeat.
- A frozen call only continues on the same build of the program. A new build skips it and prints a message.
- A frozen call keeps its actor awake. After a crash, it continues only when something wakes the actor.
- The server offers database requests, events, the time and waiting. Transactions written by the user, schedules, connections, HTTP and WebSockets are missing.
- A call has 128 KB of working memory and 64 KB per request. One computer runs at a time per process.

[docs/plan.md](docs/plan.md) says how these could be fixed, and in which order.

## Run it

You need an Apple Silicon Mac, [Blood](https://github.com/anomalyco/blood) 0.0.19, Rust, Zig 0.16, LLVM and LLD (`brew install llvm lld`), Python 3 and about 10 GB of free disk space.

```sh
./setup.sh    # downloads Rivet's kit and builds its library; the Rust build is slow the first time
./build.sh    # about 3 minutes

build/bin/standalone calls 1e5     # needs no engine
build/bin/standalone frozen 1e6    # needs about 4 GB of memory
```

The other tests need a Rivet engine. Running any example of Rivet's kit once with `RIVETKIT_ENGINE_AUTO_DOWNLOAD=1` downloads it.

```sh
./start-engine.sh                                      # terminal 1
DURABLE=1 python3 tests/chaos.py server 600 20 3       # terminal 2: 600 orders, 20 actors, 3 kills
python3 tests/chaos.py waiter-plain 600 20 3           # the same with Rivet's kit
```

For the crash test, run `./servers.sh all-walled` and then `RIVET_ENDPOINT=http://127.0.0.1:6420 RIVET_TOKEN=default RIVET_POOL=all-walled build/bin/risky-client`. Use `all-plain` to see Rivet's kit. `tests/load.py` and `tests/latency.py` describe their use in the first line.

## Where things are

| Path | What it is |
|---|---|
| `runner/wall.c` | starts, freezes and continues computers |
| `runner/kernel.c`, `boot.S`, `link.ld` | the little that runs inside a computer besides the actor |
| `runner/server.c` | the Rivet server with one thread, and saved calls |
| `runner/standalone.c` | the test without Rivet |
| `packages/inside` | Rivet's services inside a computer, as requests to the outside |
| `packages/outside` | runs calls in computers under Rivet's own server |
| other `packages/` | test actors and the programs that host them |

## Related work

Trigger.dev saves and restores whole processes and virtual machines. DBOS writes the result of a step and its checkpoint in one transaction, with the code split into steps. Golem recovers WebAssembly programs by replaying a log. Temporal, Restate and Rivet's own workflows replay recorded steps. A short search found nobody who saves a frozen call of a few KB in the same transaction as the actor's own write. That search was not thorough.

## Licence

`packages/inside/raw.blood` contains conversion code copied and changed from Rivet's kit, which is under the [Apache License 2.0](licenses/rivet-Apache-2.0.txt). No licence has been chosen yet for the rest.
