# The real server on Linux, and its database on the move

`tests/everypoint` stops the real `runner/server.c` at every moment against a stand-in for Rivet. These scripts build it on Linux for ARM64 too, with the locked-down process in place of Apple's hypervisor (through `tests/conformance/pretend-apple`), and use it to move an actor's database between machines.

| Command | What it does |
|---|---|
| `tools/server/build.sh tools/server/patches/first-turn.patch` | Builds `build/bin/everypoint`. Then `tests/everypoint/run.py [normal notx nosave retry]` works as on a Mac. It needs `build/images/waiter.elf` and `waiter.elf.map`; copy them from a Mac or link them with `image.sh`. |
| `tools/server/image.sh LIB.a OUT.elf [PATCH]...` | Links a Blood library with the guest side of the runner. |
| `tools/server/exchange.sh FOLDER` | One machine's part of a move. Run it on each machine with the other's files in the folder. |
| `tools/server/move.py` | The single steps: `save`, `continue`, `refuse`. |
| `RIVET=librivetkit_ffi.a tools/server/build.sh PATCH...` | The server with Rivet's real library, for a real engine. See `tools/pool/README.md`. |

## What a move is here
For each of the 107 moments: two orders and a tour run, the server is stopped at that moment for good, and the folder with the database goes to the other machine (with SQLite's open journal, where there is one). A server there continues every call, and the checks of `tests/everypoint` judge the database: every order finished once, every tour step written once with the right totals, no saved call left behind.

`refuse` first gives each database to a server with another build of the same program (same memory layout, other code). It must name the reason once for each saved call and leave the rows as they are, byte for byte. After that the right build finishes them.

## Patches
They are applied to a copy when building. The files in `runner/` stay as they are.

- `first-turn.patch`: the server asks its program one question at the start and gives up if that turn is cut off. A turn is 5 ms of clock time, so on a busy machine the server does not start: "the image does not describe itself".
- `park-registers.patch`: saved calls are memory only. Without it the build number also covers registers of the processor, which differ between kinds of machine.

## Limits
- The stand-in is not Rivet, and one server runs at a time.
- An open journal was there in 36 of 107 stories, but the result is the same without it: SQLite had not yet written to the database file. A journal that matters was not produced.
- `notx`, a control, gives a slightly different count each time (280 to 288 of 1,284), because saved calls have random numbers and continue in the order of these numbers. With fixed numbers and no turns by the clock, two runs agree in all 1,284 stories.
- The process wall is there to test moves. It is not proven to be locked down.
