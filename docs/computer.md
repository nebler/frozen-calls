# What the tiny computer costs

Every call runs in a computer of its own: its own memory and registers, without an operating system, kept apart by the processor. A server process makes one virtual machine when it starts and gives it to one call after the other. This page says what that costs and how each number was measured.

Measured on 2026-12-27 on one Mac (Apple M4 Pro, 8 fast and 4 slower cores, 24 GB, macOS 26.6.1) with Blood 0.0.23. Five rounds; a value is the median, the range is the lowest and the highest round. The Mac was not idle: the load before each part was 4.6 to 5.0, and the rows with many processes raise it themselves. It ran on battery for a part of the time; one call measured again on mains power took the same 19.6 to 19.8 µs, and the rows with several processes were not repeated. Every round, with its load, is in [tests/computer/results-2026-12-27.json](../tests/computer/results-2026-12-27.json).

To measure again: `tools/blood.sh ./build.sh`, `tests/computer/build.sh`, then `python3 tests/computer/measure.py`. It takes about seven minutes and needs no engine. A part can be run alone, for example `measure.py 5 call`; the headings below name the parts.

"Can be quoted" means: as it stands here, together with the words beside it. No row includes Rivet's engine, a network or a disk.

## Making one: `make`

Once for each server process, not for each call.

| What | Median | Range | Can be quoted |
|---|---|---|---|
| all of it, with reading the program from its file | 1.14 ms | 1.10 to 1.18 | yes |
| the virtual machine (`hv_vm_create`) | 47 µs | 47 to 49 | yes |
| its processor (`hv_vcpu_create`) | 563 µs | 547 to 581 | yes |
| the program's first start, whose state every call then begins with | 64 µs | 63 to 67 | yes |

Method: `cost boot` in a fresh process, 20 processes a round, the median of the 20. The clock is around Apple's calls. The start of the process itself is not included.

## Running one call: `call`

Two methods of the server's test program. `increment` is Rivet's counter: a statement, an event, the end, 3 steps. `order` writes, waits and writes again, 4 steps. This program answers in place of the database, at once.

| What | `increment` | Range | `order` | Range | Can be quoted |
|---|---|---|---|---|---|
| all | 19.8 µs | 19.7 to 19.9 | 33.5 µs | 33.1 to 33.8 | yes, as "without the server and the database" |
| entering: memory and registers in | 2.4 µs | 2.4 to 2.5 | 3.7 µs | 3.7 to 3.9 | yes |
| in the processor | 7.8 µs | 7.7 to 7.8 | 10.9 µs | 10.7 to 10.9 | yes |
| of that, the program's own work | 5.2 µs | 5.2 to 5.3 | 7.4 µs | 7.3 to 7.5 | yes |
| leaving: finding and keeping what changed, and resetting | 9.5 µs | 9.5 to 9.6 | 18.5 µs | 18.3 to 18.8 | yes |
| all, with a heap of 32 KiB | 16.6 µs | 16.5 to 16.7 | 27.2 µs | 27.1 to 27.3 | with its limit ([Smaller computers](../runner/README.md#smaller-computers)) |
| all, with `GUEST_OPT=z` | 20.3 µs | 20.3 to 20.4 | 34.2 µs | 33.9 to 34.4 | yes |
| all, with both | 17.2 µs | 17.1 to 17.3 | 27.8 µs | 27.6 to 27.8 | with its limit |

Method: `cost increment` and `cost order`, 10,000 calls a round after 500 to warm up, every answer checked. It compiles the server's own `runner/wall.c` with a clock around each run of the processor. "The program's own work" is the time that Apple's framework reports for the virtual processor. The clocks are part of the total.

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

The same in all five rounds. Can be quoted with these words: *in the server's memory, for calls that wait at the same place*. The saved row in the actor's database comes on top. With `FROZEN_EXAMPLES` calls share what they have in common, so calls of many kinds share less. The letters are random and differ from call to call.

Method: the real server with a stand-in for Rivet (`tests/everypoint`), saving on, 1,000 calls of one actor that all wait. The bytes are what the allocator has set aside for the calls and their examples, as it rounds them.

**How many fit in 1 GB.** The same with more calls, compared with what the system says about the whole process:

| Its text | `FROZEN_EXAMPLES` | Calls held | Our count, each | The process grew by, each | Range | In 1 GB (10⁹ bytes) |
|---|---|---|---|---|---|---|
| 7 letters | off | 5,000 | 6,824 | 7,147 | 7,143 to 7,173 | about 140,000 |
| 7 letters | 8 | 20,000 | 328 | 424 | 419 to 429 | about 2.3 million |
| 200 letters | off | 5,000 | 10,920 | 11,865 | 11,849 to 11,875 | about 84,000 |
| 200 letters | 8 | 5,000 | 2,217 | 2,425 | 2,425 to 2,438 | about 410,000 |

The last column is **calculated**, not tried: 1 GB divided by the growth of the process. Quote it only as that. An actor also has limits, 10,000 calls and 256 MiB unless you raise them (`FROZEN_ACTOR_CALLS`, `FROZEN_ACTOR_BYTES`). The calls came one after the other; many at the same moment need more for a while.

## Calls a second: `many` and `side`

The real server with the stand-in: `FROZEN_PROCESSES` processes, each with one actor, which gets `increment` again and again, the next when the last is answered. The database is SQLite in memory.

| Processes | Not saved | Range | Saved (`DURABLE=1`) | Range | Can be quoted |
|---|---|---|---|---|---|
| 1 | 26,400 | 21,500 to 26,700 | 17,600 | 17,400 to 17,900 | yes, as "with a stand-in database in memory" |
| 4 | 103,600 | 78,700 to 104,700 | 67,900 | 65,000 to 69,000 | the same, with its range |
| 8 | 128,500 | 108,800 to 195,700 | 75,800 | 68,400 to 129,200 | **no**: the rounds differ too much |
| 12 | 120,800 | 115,500 to 144,700 | 97,400 | 87,900 to 141,200 | **no**, for the same reason |

Method: all processes begin at the same moment; the rates of the processes are added; the first tenth of the calls does not count.

Four processes do four times the work of one. Eight processes need all eight fast cores, and other work on this Mac probably took some of them. These rows need an idle Mac.

**What goes wrong at 12.** The computers alone, without the server, beside a loop of plain arithmetic on the same cores (`side`):

| Processes | One `increment` | The program's own work | The rest: in and out | Computers alone, calls a second | Plain arithmetic, against 1 process |
|---|---|---|---|---|---|
| 1 | 19.7 µs | 5.2 µs | 14.5 µs | 50,800 | 1.0 |
| 4 | 20.0 µs | 5.2 µs | 14.8 µs | 200,500 | 4.0 |
| 8 | 23.0 µs (20.6 to 30.7) | 5.8 µs | 17.1 µs | 348,100 (260,800 to 388,900) | 7.2 |
| 12 | 60.2 µs (55.2 to 63.0) | 7.9 µs | 52.3 µs | 199,500 (190,900 to 217,600) | 9.1 |

With more processes than fast cores, plain arithmetic still gains a little. The computers lose: the program's own work becomes 1.5 times as slow, but getting in and out 3.6 times, so 12 processes do less than 8. Why getting in and out suffers that much has not been found. So do not run more server processes than the Mac has fast cores. The direction can be quoted; the numbers for 8 and 12 cannot.

## A call that crashes costs one call: `crash`

20,000 calls in one machine, every tenth divides by zero.

| What | Result | Can be quoted |
|---|---|---|
| calls that crashed | 2,000 of the 2,000 that divided by zero, in each round | yes |
| the 18,000 others, each run between them | 18,000 right answers, in each round | yes |
| virtual machines and processors made for all of it | 1 and 1 | yes |
| time of a call that crashes | 6.7 µs (6.7 to 6.8) | yes |
| time of a call beside them | 19.8 µs (19.7 to 19.8), the same as without crashes | yes |

Method: `cost crash`. The processor reports the trap, the call's memory is dropped and the machine is reset for the next call. `build/bin/hello` shows the same with one crash. This is about faults in your own code. It is not a proof against an attacker ([README](../README.md#known-problems)).
