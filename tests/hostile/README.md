# The hostile program

`tests/hostile/run.sh` plays a program that attacks on purpose against the wall (`runner/wall.c`), and judges each try. The promise: no call sees another's memory or state, and a failure stays in its call.

| Command | What |
|---|---|
| `tests/hostile/run.sh` | Everything. On a Mac it uses Apple's hypervisor, with one process and pages not locked; on Linux the imitation of it, once more with `FROZEN_LOCK_PAGES=1`. If the test server is built (`tests/everypoint/build.sh`, on Linux `tools/server/everypoint.sh`), also `server.py`, with at most four servers at a time |
| `SANITIZE=1 tests/hostile/run.sh` | The wall under the address and undefined-behaviour checkers |
| `tests/hostile/run.sh faults` | On Linux: mistakes planted in the wall and the server. Each must be found |

It exits with 1 if it finds something that is not listed below; what is listed is printed as `known`.

## How it judges

Before the first instruction of the next call, the test compares every general and vector register, every system register that the hypervisor lets the outside read, and all of its memory with what the first call of a new machine had. Then the call itself reports its registers and sums over its memory, code and constants. The computer's memory lies between two pages that nobody may touch, so an access outside it in the server's process ends the test.

## What it tries

- **Every way to leave:** it ends, crashes, is stopped by the clock (dropped, or comes back), asks and leaves, asks and stays (then displaced, written down and displaced, or dropped), and leaves by other doors and traps. Each with the same and with a second program next, and also after an honest request.
- **Leaving something:** it fills all of its memory and sets the registers. It writes to code, constants, page tables and places around the computer.
- **Lies:** the lengths, `used`, `low`, `parked`, the parked word and the stack pointer hold values at the edges of what is allowed, or nonsense. Honest calls wait beside it and check their memory. After each step the test works out by itself what the wall may have cleared, and compares what it wrote down.
- **System registers, one by one:** each one a program may name is written with four values, by a call that ends and by one that is displaced, and read by the next call.
- **Only on a Mac:** a timer that rings, page tables of its own (does the next call see memory through an old translation?), and the matrix unit left on.
- **Locked pages:** pages that close after 1,000 computers, then a call that comes back into them and a long input from outside.
- **The whole server** (`server.py`): an actor sends damaged requests and answers in five settings, two of them with locked pages (not on a Mac). Honest calls beside it must be answered and have written what they always write.

## Found

(a) breaks the promise for honest code with a bug, (b) only for a program that attacks on purpose, (c) the server's own memory is read or written wrongly.

| Kind | What | Shown by | A fix |
|---|---|---|---|
| b | A program chooses the reason of its own crash: trap -1000, -1001 or -1002 is taken for "out of memory", "damaged frame" or "another program's frame". With saved calls, -1002 leaves the call's row for good, and each start reads it again | `run.sh`, `server.py` | `wall_step` takes a trap of the program as a reason only if it isn't one of the wall's own numbers |
| b | A program that lets its virtual timer ring leaves in a way that the wall takes for a failure of the machine. The server then tries the call again, and for calls with numbers it finally stops the actor. On Linux the test only says that the timer rang; a Mac has to show the rest | `run.sh` | `run()` treats a timer as the call's crash, not as a failure of the machine |

Nothing of kind (a) or (c) was found on Linux.

## What a run cannot show

- The imitation shows nothing about what a real processor keeps: translations, the timer, the matrix unit, debug and pointer-authentication registers. A green run on Linux says nothing about them.
- Caches, branch predictors and timing are not tried anywhere.
- Apple's private registers (CRn 11 and 15) are left out, because a write to an undocumented one could upset the Mac. `HOSTILE_PRIVATE=1` includes them; use it only on a Mac that may restart.
- A register that the outside cannot read is judged only if a program can read it.
- This is a test, not a proof, and no replacement for an examination by people who attack such walls for a living.
