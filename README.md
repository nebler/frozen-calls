# Frozen calls

An experiment: every call of a [Rivet](https://github.com/rivet-dev/rivet) actor written in [Blood](https://github.com/anomalyco/blood) runs in a tiny computer of its own. The computer has no operating system. When the call waits, it is frozen: only the memory it changed is kept, about 4.4 KB for a small call. That frozen call can be saved in the actor's own database as a row of about 5 to 7 KB, so it survives the server being killed and continues at the line where it stopped.

The actor code is ordinary Blood code for Rivet's kit. It isn't split into steps, and it doesn't know that it was frozen.

This isn't an official Rivet or Blood project. It is a prototype for Apple Silicon Macs and has not been security-tested. Run only your own code in it, and read [Known problems](#known-problems) first.

## What happens to one call

1. The call gets a computer of its own: memory that no other call can see, isolated by the processor (Apple's Hypervisor framework). There is one virtual machine per server process. It is reset and given the call's memory each time a call runs, so no virtual machine is created per call.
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

Read the first row with two cautions. No order stopped halfway, but 1,082 of the 2,000 callers still got an error, because a caller loses its connection when the server is killed (1,138 with Rivet's kit). And the crash row and the kill row were measured on two different servers: `all-walled` does not save calls, `server` does.

The kit has changed since commit `cfa0e60`, and Blood and the engine have newer versions. These numbers have not been measured again.

Without Rivet, with a stand-in database: 1,000,000 calls frozen at the same time all finished correctly. That test adds up the memory it keeps (3.8 GB) and does not measure the process. Measured later at 100,000 and 500,000 calls, the process used 4,356 bytes per frozen call, which would be about 4.4 GB for a million. 100,000 frozen calls also continued in a different process.

## Limits

- After a crash the caller gets an error, even though the call finishes later. There is no way to fetch the answer yet.
- "Exactly once" holds only for the actor's own database. Events and requests to other services can repeat.
- A frozen call only continues on the same build of the program. A new build skips it and prints a message.
- A frozen call keeps its actor awake. After a crash, it continues only when something wakes the actor.
- The server offers database requests, events, the time and waiting. Transactions written by the user, schedules, connections, HTTP and WebSockets are missing.
- A call has 128 KB of working memory and 64 KB per request. One computer runs at a time per process.

[docs/plan.md](docs/plan.md) says how these could be fixed, and in which order.

## Known problems

Found in reviews on 2026-12-24 and not fixed yet.

- **A saved call is not checked when it is loaded.** A damaged row, or one changed by the actor's own SQL, can make the server write outside the call's memory or stop. This breaks the isolation, so don't run code you don't trust.
- **Anything larger than 64 KB is silently treated as empty**, for inputs and for database answers.
- **A commit whose reply is lost is reported to the actor as a failed write**, although it happened. If a transaction cannot be started, a write can go through without the call's progress being saved.
- **A call that fails on a bug after it has written something loses its saved state**, and nobody is told.
- **A wait longer than one hour returns after one hour.**
- **`tests/everypoint/run.py` can print failed cases and still exit with success.** Read its output, not its exit code.
- **Moves between machines are at an early stage.** On 2026-12-24, 2,000 saved calls of a small counter program moved each way between a Mac (Apple's hypervisor) and a Linux ARM server (an ordinary process, see `runner/walls/`), and all continued with the right result (`tools/move/`). That was at the level of files and test programs. The real server with its database, and Rivet's engine, have not been moved yet.
- **The Linux process wall in `runner/walls/process.c` is not locked down or reviewed.** It exists to test moves. Don't use it to isolate anything.
- **On Rivet's real engine a saved call does not continue by itself after a restart.** It continues when its actor is visited, or when the actor left a repeating job behind (`tests/real/RESULTS.md`).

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

For the crash test, run `./servers.sh all-walled` and then `RIVET_ENDPOINT=http://127.0.0.1:6420 RIVET_TOKEN=default RIVET_POOL=all-walled build/bin/risky-client`. Use `all-plain` to see Rivet's kit. `python3 tests/everypoint/run.py` stops the server at each of 107 moments, and after each restart at each later moment again, and needs no engine (about 4 minutes; `STEP=9` is shorter). `tests/load.py` and `tests/latency.py` describe their use in the first line.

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

- **Trigora** (since September 2026) is the closest. A compiler turns subsets of TypeScript, Python and Rust into programs whose position can be saved, about 4 KB each. Outside work is wrapped in named effects. Its pages don't say that a save shares a transaction with the application's own data.
- **Cloudflare's Agents SDK** has fibers: the developer saves checkpoints and writes the code that continues from them. Its documentation says "The original closure cannot be replayed automatically".
- **DBOS** writes the result of a step and its checkpoint in one transaction, with the code split into steps.
- **Trigger.dev** saves whole processes and virtual machines. **Golem** recovers WebAssembly programs by replaying a log. **Temporal, Restate and Rivet's workflows** replay recorded steps.

What we haven't found elsewhere is the combination: unchanged code, a processor-isolated computer for each call, and a save in the same transaction as the actor's own write.

## Licence

[Apache License 2.0](LICENSE). `packages/inside/raw.blood` contains conversion code copied and changed from Rivet's kit, which is under the same licence ([Rivet's copy](licenses/rivet-Apache-2.0.txt)). `patches/` holds small changes to Rivet's kit that `setup.sh` applies to a fresh download.
