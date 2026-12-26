# The real server on Linux, and its database on the move

`tests/everypoint` stops the real server (`runner/server.files`) at every moment against a stand-in for Rivet. These scripts build it on Linux for ARM64 too, with the locked-down process in place of Apple's hypervisor (through `tests/conformance/pretend-apple`), and use it to move an actor's database between machines.

| Command | What it does |
|---|---|
| `LAB=1 RIVET=LIB.a RIVET_H=rivetkit.h tools/server/build.sh` | On Linux, the server of the lab (`lab/README.md`), for `tests/real/run.py`. With a library that has the patches of `lab/patches/` also for the scenarios that need them. `RIVET_ENGINE` names the engine, `LAB_PORT` its first port |
| `tools/server/everypoint.sh LIB.a` | On Linux, builds what `tests/everypoint/build.sh` builds on a Mac: the images `waiter` (from Blood's library `LIB.a`, compiled on a Mac) and `probe`, the server against the stand-in, the same with the address checker, `rowtest`, `steptest` and `queuetest`. Then `run.py`, `test_run.py` and `faults.py` in `tests/everypoint` work as on a Mac. |
| `tools/server/build.sh [PATCH]...` | One server: against the stand-in, or with `RIVET=librivetkit_ffi.a` with Rivet's real library. Patches go into a copy; they are for planted faults. |
| `tools/server/image.sh LIB.a OUT.elf [PATCH]...` | Links a library with the guest side of the runner. |
| `tools/server/exchange.sh FOLDER` | One machine's part of a move. Run it on each machine with the other's files in the folder. It needs the program in `FOLDER` as `waiter.elf`, another build of it as `other.elf`, and their `.map` files. |
| `tools/server/move.py` | The single steps: `save`, `continue`, `refuse`, `format`. |

## What a move is here
For each of the 111 moments: two orders and a tour run, the server is stopped at that moment for good, and the folder with the database goes to the other machine (with SQLite's open journal, where there is one). A server there, on a machine that has been up for another time, continues every call, and the checks of `tests/everypoint` judge the database: every order finished once, every tour step written once with the right totals, no saved call left behind.

`refuse` first gives each database to three servers that must not continue it: one with another build of the same program (same memory layout, other code), one that runs another actor, one in another namespace. Each must name its reason once for each saved call and leave the rows as they are, byte for byte. After that the right server finishes them. `format` does the same with databases whose saved calls are in an older format.

## Limits
- The stand-in is not Rivet, and one server runs at a time.
- An open journal was there in 36 of 107 stories of an earlier version, but the result is the same without it: SQLite had not yet written to the database file. A journal that matters was not produced.
- `notx`, a control, gives a slightly different count each time, because saved calls have random numbers and continue in the order of these numbers. With fixed numbers and no turns by the clock, two runs agree in all 1,284 stories.
- The process wall is there to test moves. [docs/process-wall.md](../../docs/process-wall.md) says what it was tested against. No outside review.
