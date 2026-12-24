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

As of 2026-12-24, evening. The "Results" table above is older than these changes and has not been measured again.

**Fixed since the first review**, each with a test that failed before the fix (`tests/everypoint/`, `tools/server/`):

- A saved call is checked strictly when it is loaded. A damaged one ends as a recorded failure; one of another build or actor is left alone.
- Anything larger than 64 KB is refused with a named error.
- After any commit error the call is dropped from memory and its row is read again.
- A call that fails after a write ends as a recorded failure.
- A wait longer than one hour is refused, not cut short.
- The stop-at-every-moment test exits with failure when a case fails.
- An actor with saved calls leaves a repeating job behind, so its calls continue after a restart with no visit. One gap is known: if the server dies just after it set that job, before Rivet's engine has the alarm, the call waits until its actor is visited (`tests/real/RESULTS.md`).
- The end of a call is stored before the caller is answered.

**Still open**

- **A caller who retries after a crash can make work happen twice**, and cannot fetch the answer afterwards. Call numbers and kept answers are being built.
- **A saved call continues only on the same build of the program.**
- **Saved calls have no checksum yet**, and an actor's own SQL can still reach the table they are stored in. Don't run code you don't trust.
- **A server that is told to leave can strand calls** that were running. Calls that were saved and waiting move.
- **The Linux process wall in `runner/walls/process.c` is not locked down or reviewed.** It exists to test moves between machines. Don't use it to isolate anything.

**Moves between machines so far**, between a Mac (Apple's hypervisor) and a Linux ARM server (an ordinary process), in both directions:

- Saved calls as files: 2,000 each way, all continued with the right result (`tools/move/`).
- The server's database, stopped at every moment: 166 saved calls each way, none wrong (`tools/server/`).
- Through Rivet's engine, with one server on each machine: in one run all 50 calls that were open when their server was stopped or paused continued on the other machine (`tools/pool/`). One run, on busy machines, with a short setting for how fast Rivet gives up on a lost server.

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
