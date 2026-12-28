# The hostile program

`tests/hostile/run.sh` plays a program that attacks on purpose against the wall (`runner/wall.c`), and judges each try. The promise: no call sees another's memory or state, and a failure stays in its call.

| Command | What |
|---|---|
| `tests/hostile/run.sh` | All parts on Linux, the mild ones on a Mac (see below). On a Mac it uses Apple's hypervisor, with one process and pages not locked; on Linux the imitation of it, once more with `FROZEN_LOCK_PAGES=1`. If the test server is built (`tests/everypoint/build.sh`, on Linux `tools/server/everypoint.sh`), also `server.py`, with at most four servers at a time |
| `SANITIZE=1 tests/hostile/run.sh` | The same under the address and undefined-behaviour checkers |
| `tests/hostile/run.sh faults` | Mistakes planted in the wall, and on Linux also in the server and the test's own trace. Each must be found. On a Mac only six: three in forgetting translations, one in the debug registers and two in the numbers that a call could leave |

## On a Mac: which parts, the trace, and slices

The mild parts have run on a Mac; `matrix` and `registers` have not. `HOSTILE_PARTS=` names the parts to run, with commas. On Linux all of them run. **On a Mac `matrix` and `registers` run only if you name them**; the others do what any guest system does.

| Part | What | On a Mac by default |
|---|---|---|
| `leave` | Every way to leave, and writes to the code and outside | yes |
| `lies` | False lengths, stack pointers and crash reasons | yes |
| `timer` | The virtual timer rings | yes |
| `tables` | Page tables of its own, and memory used past the cache | yes |
| `debug` | One debug register, `DBGBVR0_EL1`, is written with the 0 that it already holds | yes |
| `keys` | A number is written into each half of the keys for signed pointers, and into `TPIDR2_EL0`, `SCXTNUM_EL0` and `SCXTNUM_EL1` | yes |
| `server` | `server.py` | yes, if the test server is built |
| `matrix` | The matrix unit, turned on and left on | **no** |
| `registers` | The sweep over the system registers | **no** |
| `pages` | Locked pages, only with `FROZEN_LOCK_PAGES=1` | never: `run.sh` turns the setting off there |

**The trace.** `HOSTILE_TRACE=FILE` appends one line before each step that could matter: a read or write of a system register with its value, the matrix unit, the timer, the page tables. The line is forced to the disk before the step runs (`F_FULLFSYNC` on a Mac, because `fsync` alone leaves it in the drive's memory). If the line cannot be written, the step doesn't run. After a reset the last line names the step that ran last. `the test is over` and `part server` mean that the test itself had ended. On a Mac `matrix` and `registers` refuse to start without a trace. Choose a file outside a folder that is cleared when the computer starts.

The sweep on a Mac covers 14,336 names. It writes at least 10 lines for each: a read from outside, a read by a program, and eight writes. That is about 145,000 lines, and more for the registers that can be read. One line took 2 to 5 ms on a busy Linux server, which makes 5 to 12 minutes for the lines alone. A Mac's disk may differ; the test prints its own time for one line at the end, so a small slice shows it.

**Slices.** `HOSTILE_REGISTERS=from-to` runs these places of the sweep, both ends included. The places are in a sorted order, the best described first:

| Places | Registers |
|---|---|
| 0-511 | Identity |
| 512-6143 | System control |
| 6144-6591 | Timers |
| 6592-7167 | Performance counters |
| 7168-14335 | Debug |
| 14336-16383 | Apple's own: skipped without `HOSTILE_PRIVATE=1` |
| 16384-32767 | Of higher levels: always skipped |

Names that no description knows lie between the others in each group. The trace gives the place of each register, so after a reset at place N the sweep can go on from N+1. An example: `HOSTILE_PARTS=registers HOSTILE_REGISTERS=0-511 HOSTILE_TRACE=$HOME/hostile.trace tests/hostile/run.sh`.

Without `registers`, the test on a Mac reads from outside only registers that macOS 11 documents, so differences in others show only with that part.

`HOSTILE_AS_MAC=1` goes the way of a Mac on Linux, to try the test itself.

It exits with 1 if it finds something.

## How it judges

Before the first instruction of the next call, the test compares every general and vector register, every system register that the hypervisor lets the outside read (on a Mac see above), and all of its memory with what the first call of a new machine had. Then the call itself reports its registers and sums over its memory, code and constants. The computer's memory lies between two pages that nobody may touch, so an access outside it in the server's process ends the test.

## What it tries

- **Every way to leave:** it ends, crashes, is stopped by the clock (dropped, or comes back), asks and leaves, asks and stays (then displaced, written down and displaced, or dropped), and leaves by other doors and traps. Each with the same and with a second program next, and also after an honest request.
- **Leaving something:** it fills all of its memory and sets the registers. It writes to code, constants, page tables and places around the computer.
- **Lies:** the lengths, `used`, `low`, `parked`, the parked word and the stack pointer hold values at the edges of what is allowed, or nonsense. Honest calls wait beside it and check their memory. After each step the test works out by itself what the wall may have cleared, and compares what it wrote down.
- **System registers, one by one:** each one a program may name is written with four values, by a call that ends and by one that is displaced, and read by the next call.
- **Only on a Mac:** a timer that rings, page tables of its own, memory past the cache, and the matrix unit left on. The page tables swap two pages of the program and put other code where the wall's own page lies. The next call must see none of that, nor a call that was stopped in the middle and goes on. Many pairs of calls run directly one after the other, with one line in the trace for all of them: a write to the disk in between can make the processor forget by chance and hide the fault.
- **Memory past the cache, only on a Mac:** a program maps a page of its memory as uncached, or as a device, and writes and reads there; or it throws the page's lines out of the cache. The server clears memory through the cache. So the test asks: does the server see such a write, does it clear it, and does anything of an earlier call lie under the zeros?
- **Numbers left behind, only on a Mac:** the next call reads each of 13 registers that only carry a number, after a call that ended and after one that was displaced.
- **A debug register, on both systems:** a program that touches one must leave its computer and count as crashed.
- **Locked pages:** pages that close after 1,000 computers, then a call that comes back into them and a long input from outside.
- **The whole server** (`server.py`): an actor sends damaged requests and answers in five settings, two of them with locked pages (not on a Mac). Honest calls beside it must be answered and have written what they always write.

## Found

(a) breaks the promise for honest code with a bug, (b) only for a program that attacks on purpose, (c) the server's own memory is read or written wrongly.

| Kind | What | Shown by | Fixed |
|---|---|---|---|
| b | A program chose the reason of its own crash: trap -1000, -1001 or -1002 was taken for "out of memory", "damaged frame" or "another program's frame". With saved calls, -1002 left the call's row for good, and each start read it again | `lies`, `server` | in df41f84: a program's trap stays a positive number |
| b | A program that let its virtual timer ring left in a way that the wall took for a failure of the machine. The server then tried the call again, and for calls with numbers it finally stopped the actor | `timer` | in df41f84: that is the call's own crash |
| b | **Translations survived.** A program loaded page tables of its own and left. The next call could then find other memory at its addresses than its own page tables say, and so other code too. On an Apple M4 Pro 94 to 99.6 % of 5,760 calls after such a one did, in five runs. | `tables`, only on a Mac | the processor forgets all translations before every computer (`runner/forget.h`) |
| b | The same in the second wall for a Mac, `runner/walls/apple.c`, which the server does not use | the case `translations_are_forgotten` of the [conformance suite](../conformance): red in five of five runs before, green in five of five after | the same instructions, shared by both walls |
| b | **Debug registers were open.** A program could write a breakpoint's address, and the wall did not put it back. Two programs that both want it could pass numbers that way; an honest one never notices | `debug`, on a Mac with the setting taken out again | Apple's setting for it: such a program now leaves its computer and has crashed |
| b | **13 registers kept a number:** the ten halves of the keys for signed pointers, and three numbers of newer systems. Again only for two programs that both want it | `keys`, on a Mac with the wall's lines taken out again | the keys are emptied by the wall's own page inside, the three are put back from outside |

Nothing of kind (a) or (c) was found.

**Tried, and nothing found: memory past the cache.** On an Apple M4 Pro with macOS 26 the program's own map says "uncached" or "device", but 100,000 reads there take as long as usual, 0.11 ms, which is far too fast for memory. So Apple's hypervisor seems to force the cache on, whatever a program asks for. The server saw every word and cleared it, and nothing lay under its zeros, in four runs of 1,000 rounds. Another processor or another version of macOS could behave otherwise; the test then says so.

## What a run cannot show

- The imitation shows nothing about what a real processor keeps: translations, the timer, the matrix unit, debug and pointer-authentication registers. A green run on Linux says nothing about them.
- What can be guessed from the timing of caches and branch predictors is not tried anywhere.
- Apple's private registers (CRn 11 and 15) are left out, because a write to an undocumented one could upset the Mac. `HOSTILE_PRIVATE=1` includes them; use it only on a Mac that may restart.
- A register that the outside cannot read is judged only if a program can read it.
- This is a test, not a proof, and no replacement for an examination by people who attack such walls for a living.
