# Saved calls that move between machines

All numbers are little-endian. The harness (`move.py`) knows this envelope and nothing about its payload. A **provider** makes and continues payloads: a call frozen in a wall, or a paused function of a compiler.

## A file of saved calls
`FRXS`, number of calls (4 bytes), then for each call its length (4 bytes) and its envelope. No bytes may be left over.

## One saved call: envelope format 1

| At | Bytes | Field | On import |
|---|---|---|---|
| 0 | 4 | `FRZX` | else `not_a_saved_call` |
| 4 | 2 + 2 | Envelope format = 1, size of these labels = 164 | else `envelope_format` |
| 8 | 2 | Payload kind: 1 call in a wall, 2 Blood frame, 3 toy | must be equal, else `payload_kind` |
| 10 | 2 | Format of the payload | must be equal, else `payload_format` |
| 12 | 1 | Processor family: 1 ARM64, 2 x86-64 | must be equal, else `processor_family` |
| 13 | 1 | Flags. 1: the last 32 bytes are a keyed seal. Others: 0 | else `envelope_format` |
| 14 | 2 | Processor features the payload needs, one bit each (bit 0: ARM 8.1 atomics) | this side must have them all, else `processor_features` |
| 16 | 4 | 0 | else `envelope_format` |
| 20 | 32 | Build: everything that must be equal for the payload to mean the same | must be equal, else `build` |
| 52 | 32 | Starting state the payload builds on, or zeros | must be equal, else `start_state` |
| 84 | 32 | SHA-256 of the program file that made it | shown only |
| 116 | 32 | Who made it, as text | shown only |
| 148 | 8 | Call number | twice in one file: `length` |
| 156 | 8 | Length of the payload | else `length` |
| 164 | – | Payload | |
| end | 32 | SHA-256 of all bytes before it, or HMAC-SHA-256 with flag 1 | else `checksum`, or `seal` |

The rows of the table are checked in this order: start, format, length, checksum or seal, flags, then kind, payload format, family, features, build, starting state. The checksum finds accidents. It does not stop a forger, who can compute it too. The seal does: `MOVE_KEY=FILE` names a key of 32 bytes or more. A side with a key refuses calls without a seal or with that of another key, and a side without one refuses sealed calls, all as `seal`.

**Build is not the file.** One source compiled for macOS and for Linux gives two files. A provider may give both the same build number only if every address, size and offset that a payload can hold is equal in both. If it cannot show that, it must use the hash of the file, and calls then do not move between the two.

## What a provider is
Any program with three commands. `PROGRAM` is the file whose calls it saves.

| Command | Result |
|---|---|
| `info PROGRAM` | Lines `kind`, `payload_format`, `family` (`arm64`, `x86-64`), `features`, `program` and `start` (64 hex digits), `maker` |
| `freeze PROGRAM FIRST COUNT DIR` | Starts calls number FIRST and up, stops each in the middle, writes the payload to `DIR/<number>` |
| `resume PROGRAM DIR` | Continues each file to its end, compares the answer with that of an undisturbed call, prints `<number> ok`, `<number> wrong TEXT` or `<number> refused NAME`. The name is counted like the refusals above |

The input of a call follows from its number, so the importing side knows the right answer without being told. A provider that dies loses only the calls it did not report; they count as `lost`.

## Payload kind 1, format 1: a call in a wall
A row as in `runner/walls/row.h`: 200 bytes of labels starting with `FRZN`, all registers (101 words: x0 to x30, sp, pc, flags, thread register, FPCR, FPSR, v0 to v31), changed memory as (first word, count, words), the open request, SHA-256. With parked registers the register part goes away; that is payload format 2.

## Payload kind 2: a Blood frame
52 to 68 bytes for the functions tested so far: the frames, the open request and the outermost function. See `FRAMES.md`.

## Test list

| | Test | Where |
|---|---|---|
| 1 | Freeze and continue in a new process of the same machine | `test.py`, each machine |
| 2 | Freeze on A, continue on B | `move.py export` on A, `import` on B |
| 3 | Freeze on B, continue on A | the same, swapped |
| 4 | Each of the eleven refusals, by its name, while the calls beside it continue | `test.py`, each machine |
| 5 | For each of the six identity checks: with the check removed, test 4 fails | `test.py` |
| 6 | A file from a program that was really built differently | import with the other program: `build` |
| 7 | A file from the other machine with one label changed | `test.py` covers it, the labels do not depend on the machine |
| 8 | A call twice, an empty or shortened payload, a file cut short or with bytes left over | `test.py` |
| 9 | Frames: each check inside the payload, what no check sees, and the keyed seal | `test-frame.py` |
| 10 | Frames: a layout that is not what the code does, or that could carry an address | `test-layout.py` |

A move between machines counts only if the last line says `right` = `calls`, `wrong=0 lost=0 refused=0 provider_exit=0`, and the line `from another binary` or `made by` names the other machine's maker.
