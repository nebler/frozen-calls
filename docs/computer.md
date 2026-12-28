# What the tiny computer costs

Every call runs in a computer of its own: its own memory and registers, without an operating system, kept apart by the processor. A server process makes one virtual machine when it starts and gives it to one call after the other. This page says what that costs and how each number was measured.

Measured on 2026-12-27 on one Mac (Apple M4 Pro, 8 fast and 4 slower cores, 24 GB, macOS 26.6.1, on mains power, macOS's low power mode on) with Blood 0.0.23. Five rounds; a value is the median, the range is the lowest and the highest round. The Mac was not idle: the load is beside each table. Every round, with its load, is in [tests/computer/results-2026-12-27-default.json](../tests/computer/results-2026-12-27-default.json).

**The setting `FROZEN_LOCK_PAGES`.** "Now" is the server as it is by default. The column "Pages locked" is the same version with `FROZEN_LOCK_PAGES=1`, measured earlier on the same day ([results-2026-12-27-in-place.json](../tests/computer/results-2026-12-27-in-place.json)). The setting was on when a Mac that ran our tests reset itself once; the cause is not known, and for that reason it is off by default. Quote a number of that column only together with this.

"Before" is the version of the same morning (ab6fd2d), which put the computer back after every request and looked through all of its memory. Its rows were measured again here, each right before the same row of the new version. In the run with the setting they came out the same to within 4 %, so one column stands for both. Its own first measurement is in [results-2026-12-27.json](../tests/computer/results-2026-12-27.json).

To measure again: `tools/blood.sh ./build.sh`, `tests/computer/build.sh`, then `python3 tests/computer/measure.py`. It takes about ten minutes and needs no engine. `BEFORE=folder` adds an older version (the head of the script says what the folder holds). A part can be run alone, for example `measure.py 5 call`; the headings below name the parts.

"Can be quoted" means: as it stands here, together with the words beside it. No row includes Rivet's engine, a network or a disk.

## Why a call is cheap

- **It stays in place.** While a call asks for something and nobody else runs, its memory and registers stay in the machine. It goes on there when the answer comes. If another call wants to run first, the waiting one is written down and the machine is put back, as before.
- **A saved call is written down first.** With `DURABLE=1` the server still notes everything that the call changed, and sends that with the write in one transaction, before the call goes on. Only putting the machine back is skipped.
- **Writing down and putting back share one look.** To find what a call changed, the server compares the computer's memory with the start. It used to do that at every request, now only when a call is written down or ends.
- **The unused stack is cleared from outside,** and only when a call is written down. Nothing that an earlier function left there gets into a saved call.
- **With `FROZEN_LOCK_PAGES=1`, pages that nobody wrote to are not looked at.** The program may only read a page of its memory (16 KiB) until it first writes there; the processor stops it, the server notes the page and lets it write. All other pages are as at the start. Without the setting the server looks at all of the computer's memory.

What this does not change: every call begins with the same fresh memory, a fault ends one call, and after a fault or between two calls the machine is put back completely.

One thing to know: a program that reads its own stack before it has written there, which is a mistake in C, can find other leftovers of its own than before; never those of another call. With `FROZEN_LOCK_PAGES=1` there is a second: after one very large call the server looks at the pages which that call used, until 1,000 computers in a row have left them alone.

## Making one: `make`

Once for each server process, not for each call.

| What | Median | Range | Can be quoted |
|---|---|---|---|
| all of it, with reading the program from its file | 0.85 ms | 0.82 to 0.91 | yes |
| the virtual machine (`hv_vm_create`) | 40 µs | 38 to 41 | yes |
| its processor (`hv_vcpu_create`) | 446 µs | 442 to 498 | yes |
| the program's first start, whose state every call then begins with | 43 µs | 41 to 45 | yes |

Load 4.9 to 5.0. Unlike the rest of this page, measured on 2026-12-28 on battery with low power mode off. In low power mode, and with `FROZEN_LOCK_PAGES=1`, all of it took 1.13 ms (1.06 to 1.17).

Method: `cost boot` in a fresh process, 20 processes a round, the median of the 20. The clock is around Apple's calls. The start of the process itself is not included.

## Running one call: `call`

Two methods of the server's test program. `increment` is Rivet's counter: a statement, an event, the end, 3 steps. `order` writes, waits and writes again, 4 steps. This program answers in place of the database, at once.

| `increment` | Before | Now | Range | Pages locked | Can be quoted |
|---|---|---|---|---|---|
| **all, not saved** | 19.9 µs | **11.0 µs** | 10.9 to 11.1 | 7.3 µs | yes, as "without the server and the database" |
| entering: memory and registers in | 2.4 µs | 0.8 µs | 0.8 to 0.9 | 0.8 µs | yes |
| in the processor | 7.8 µs | 5.3 µs | 5.2 to 5.3 | 5.1 µs | yes |
| of that, the program's own work | 5.2 µs | 3.2 µs | 3.2 to 3.2 | 3.1 µs | yes |
| leaving: finding and keeping what changed, and resetting | 9.6 µs | 4.7 µs | 4.7 to 4.8 | 1.2 µs | yes |
| **all, written down at its statement, as with `DURABLE=1`** | 19.9 µs | **15.4 µs** | 15.3 to 15.4 | 9.4 µs | yes, with these words: the database's own time is not in it |
| all, when another call runs while it waits for the statement | 19.9 µs | 17.9 µs | 17.9 to 18.1 | 11.6 µs | yes |
| all, with a heap of 32 KiB | not measured again | 9.4 µs | 9.3 to 9.6 | 7.2 µs | with its limit ([Smaller computers](../runner/README.md#smaller-computers)) |
| all, with `GUEST_OPT=z` | not measured again | 11.6 µs | 11.6 to 11.7 | 7.9 µs | yes |
| all, with both | not measured again | 10.1 µs | 10.1 to 10.2 | 7.9 µs | with its limit |

| `order` | Before | Now | Range | Pages locked | Can be quoted |
|---|---|---|---|---|---|
| all, not saved | 34.0 µs | 20.2 µs | 20.1 to 20.3 | 13.8 µs | yes, as "without the server and the database" |
| entering | 3.8 µs | 2.1 µs | 2.1 to 2.2 | 2.0 µs | yes |
| in the processor | 11.0 µs | 7.3 µs | 7.3 to 7.4 | 7.2 µs | yes |
| leaving | 18.8 µs | 10.4 µs | 10.3 to 10.5 | 4.3 µs | yes |

Load 4.8 to 4.9; with the pages locked 3.8 to 4.1. The program's own work got shorter because it no longer clears its unused stack at each request.

Method: `cost increment`, `cost saved`, `cost away` and `cost order`, 10,000 calls a round after 500 to warm up, every answer checked. It compiles the server's own `runner/wall.c` with a clock around each run of the processor. "The program's own work" is the time that Apple's framework reports for the virtual processor. The clocks are part of the total.

**A smaller box was tried and left out.** With 1 KiB for each request in place of 64 KiB, a stack of 16 KiB and a heap of 8 KiB, the same call took 0.3 to 0.4 µs less (one trial with `FROZEN_LOCK_PAGES=1`, load 4 to 6, not to be quoted). That is not worth a limit of 1 KiB for every statement and answer.

## Forgetting translations

The processor remembers how a program's addresses lead to memory. A program that loads page tables of its own could leave such translations behind, and the next call was then run with them ([tests/hostile](../tests/hostile/README.md)). So before every computer the processor now forgets all of them, on all cores. The rows above were measured before that. This is what it adds:

| | Before | Now | Range | A variant, **not safe** |
|---|---|---|---|---|
| `increment`, not saved | 10.5 µs | **11.4 µs** | 11.2 to 11.6 | 10.5 µs |
| `increment`, written down at its statement | 14.8 µs | 15.7 µs | 15.5 to 15.9 | 14.8 µs |
| `order`, not saved | 19.5 µs | 21.1 µs | 20.9 to 21.7 | 20.4 µs |
| calls a second, 4 processes, not saved | 145,000 | 140,000 | 134,000 to 144,000 | 144,000 |
| calls a second, 4 processes, saved | 76,800 | 76,500 | 75,000 to 78,400 | 77,800 |

Measured on 2026-12-28 on the same Mac, on mains power with low power mode on, pages not locked, load 2.3 to 3.0. Eight rounds, all versions in turn within each round; a value is the median. Can be quoted, with these words. The Mac was quieter than for the tables above, so compare only within this table. Every round is in [results-2026-12-28-translations.json](../tests/computer/results-2026-12-28-translations.json).

It costs about 0.85 µs each time a computer is started. `order` pays twice, because it leaves the machine once and starts again. A call that stays in place while it asks doesn't pay again. The time is spent in the program, which has to look its addresses up anew: forgetting on this core only was not faster.

**The variant** forgets only when another program ran before, or when the call before did not end well. It is not safe: a program can load its own page tables, put the usual ones back, and end well. The test shows that the next call of the same program then runs with the wrong memory. The variant would only keep different programs apart, not two calls of one program.

## Beside Wasmtime: `tests/computer/wasm/run.sh`

The same counter written in C, compiled once for the computer and once for WebAssembly. Wasmtime 52.0.1 makes an instance of its own for each call from a pool, with fresh memory (copy-on-write, imports linked beforehand).

| One counter call | Median | Range | Pages locked | Can be quoted |
|---|---|---|---|---|
| in C, in a computer of its own | 9.2 µs | 9.2 to 9.3 | 5.6 µs | yes, together with the next row and the limits below |
| in C, in a fresh Wasmtime instance | 12.0 µs | 11.9 to 12.4 | 11.4 µs in that run; the setting does not concern it | the same |
| in Blood, in a computer of its own | 10.9 µs | 10.8 to 10.9 | 7.2 µs | the same |

Load 4.8; with the pages locked 3.8. Five rounds of 10,000 calls, in turn. Both sides include: fresh memory for each call, copying the input in, one statement and one event answered by the same code in the same process, checking the result, and taking the memory away again. Neither includes a server, a database or saving. Making the virtual machine and compiling the module happen once and are not included.

The limits: this is one Mac and a call of a few microseconds. Of Wasmtime's 12.0 µs, 5.0 go into making the instance and 4.5 into dropping it, which on macOS means calls to the system; on Linux this can be quite different and was not measured. A call that computes for longer pays these costs once, and then only the speed of the code counts. Wasmtime also works on systems and for programs that this experiment does not. The counter in C skips the general conversions of Blood's kit, so the first two rows compare the two walls, not Blood with anything.

The script downloads Wasmtime's C library into `build/` and checks its sum. It is not a part of any check.

## Memory: `make` and `memory`

One computer, once for each server process:

| Program `waiter` | Shared by all calls (code and constants) | The computer's own memory | Can be quoted |
|---|---|---|---|
| as built | 432 KiB | 272 KiB | yes, exact |
| `GUEST_OPT=z` | 288 KiB | 272 KiB | yes, exact |
| heap of 32 KiB | 432 KiB | 176 KiB | yes, exact |
| both | 288 KiB | 176 KiB | yes, exact |

A call that waits has no computer. The server keeps what it changed. Bytes for each waiting `order`:

| Its text | `FROZEN_EXAMPLES` | as built | `GUEST_OPT=z` | heap of 32 KiB | both |
|---|---|---|---|---|---|
| 7 letters | off (default) | 6,824 | 7,848 | 6,824 | 7,848 |
| 7 letters | 8 | 334 | 300 | 334 | 300 |
| 200 letters | off (default) | 10,920 | 10,920 | 10,920 | 10,920 |
| 200 letters | 8 | 2,223 | 2,223 | 2,223 | 2,223 |

The same in all five rounds, and the same as before. Can be quoted with these words: *in the server's memory, for calls that wait at the same place*. The saved row in the actor's database comes on top. With `FROZEN_EXAMPLES` calls share what they have in common, so calls of many kinds share less. The letters are random and differ from call to call.

Method: the real server with a stand-in for Rivet (`tests/everypoint`), saving on, 1,000 calls of one actor that all wait. The bytes are what the allocator has set aside for the calls and their examples, as it rounds them.

**How many fit in 1 GB.** The same with more calls, compared with what the system says about the whole process:

| Its text | `FROZEN_EXAMPLES` | Calls held | Our count, each | The process grew by, each | Range | In 1 GB (10⁹ bytes) |
|---|---|---|---|---|---|---|
| 7 letters | off | 5,000 | 6,824 | 7,160 | 7,143 to 7,170 | about 140,000 |
| 7 letters | 8 | 20,000 | 328 | 434 | 398 to 437 | about 2.3 million |
| 200 letters | off | 5,000 | 10,920 | 11,882 | 11,846 to 11,895 | about 84,000 |
| 200 letters | 8 | 5,000 | 2,217 | 2,431 | 2,422 to 2,454 | about 411,000 |

Load 5.8 to 38.6: other work ran beside it. The counted bytes were the same in every round and the same as on a quiet Mac.

The last column is **calculated**, not tried: 1 GB divided by the growth of the process. Quote it only as that. An actor also has limits, 10,000 calls and 256 MiB unless you raise them (`FROZEN_ACTOR_CALLS`, `FROZEN_ACTOR_BYTES`). The calls came one after the other; many at the same moment need more for a while.

## Calls a second: `many` and `side`

The real server with the stand-in: `FROZEN_PROCESSES` processes, each with one actor, which gets `increment` again and again, the next when the last is answered. The database is SQLite in memory.

| Processes | Not saved: before | Now | Range | Saved (`DURABLE=1`): before | Now | Range | Can be quoted |
|---|---|---|---|---|---|---|---|
| 1 | 26,000 | 35,000 | 32,800 to 35,200 | 17,300 | 19,000 | 18,200 to 19,200 | yes, as "with a stand-in database in memory" |
| 4 | 92,900 | 138,000 | 121,000 to 139,000 | 64,700 | 74,700 | 73,900 to 75,200 | the same |

Load 4.5 to 5.4. More than 4 processes were not measured with the default.

The same with `FROZEN_LOCK_PAGES=1`, with its own "before":

| Processes | Not saved: before | Pages locked | Range | Saved: before | Pages locked | Range | Can be quoted |
|---|---|---|---|---|---|---|---|
| 1 | 26,000 | 40,100 | 35,000 to 41,100 | 17,600 | 21,500 | 20,900 to 21,600 | with the words about the setting above |
| 4 | 95,200 | 157,400 | 155,900 to 159,500 | 67,000 | 81,800 | 80,700 to 84,700 | the same |
| 8 | 182,800 | 297,800 | 242,400 to 302,100 | 131,500 | 161,000 | 157,300 to 164,000 | the same, with its range |
| 12 | 155,200 | 321,100 | 311,700 to 334,500 | 155,500 | 181,600 | 124,100 to 189,400 | **no** for the saved row: the rounds differ too much |

Load 3.8 to 9.9; the rows with many processes raise it themselves.

Method: all processes begin at the same moment; the rates of the processes are added; the first tenth of the calls does not count.

Here the server and SQLite take most of the time, not the computer, and for a saved call even more so. That is why a call that costs little more than half gives only 1.3 to 1.5 times as many calls a second, and 1.1 to 1.2 times as many saved ones.

**The computers alone,** without the server, beside a loop of plain arithmetic on the same cores (`side`). **Measured only with `FROZEN_LOCK_PAGES=1`:**

| Processes | One `increment` | The program's own work | The rest: in and out | Computers alone, calls a second | Plain arithmetic, against 1 process |
|---|---|---|---|---|---|
| 1 | 7.2 µs | 3.1 µs | 4.1 µs | 138,400 | 1.0 |
| 4 | 7.3 µs | 3.2 µs | 4.1 µs | 548,200 | 4.1 |
| 8 | 8.9 µs (7.4 to 9.4) | 3.4 µs | 5.1 µs | 899,900 (851,000 to 1,080,600) | 7.7 |
| 12 | 9.2 µs (9.2 to 13.6) | 3.5 µs | 5.7 µs | 1,303,800 (880,300 to 1,314,900) | 9.9 |

Load 4.3 to 8.7. The rows for 1 and 4 can be quoted, those for 8 and 12 only with their range, all with the words about the setting. In the version before, 12 processes did less than 8, because getting in and out became 3.6 times as slow. That has gone. More processes than fast cores still gain little.

## A call that crashes costs one call: `crash`

20,000 calls in one machine, every tenth divides by zero.

| What | Result | Can be quoted |
|---|---|---|
| calls that crashed | 2,000 of the 2,000 that divided by zero, in each round | yes |
| the 18,000 others, each run between them | 18,000 right answers, in each round | yes |
| virtual machines and processors made for all of it | 1 and 1 | yes |
| time of a call that crashes | 7.2 µs (7.2 to 7.3); before 6.9 µs; pages locked 3.6 µs | yes |
| time of a call beside them | 10.9 µs (10.8 to 10.9), the same as without crashes; pages locked 7.2 µs | yes |

Load 4.7 to 4.9; with the pages locked 3.8 to 4.0.

Method: `cost crash`. The processor reports the trap, the call's memory is dropped and the machine is reset for the next call. `build/bin/hello` shows the same with one crash. This is about faults in your own code. It is not a proof against an attacker ([README](../README.md#known-problems)).
