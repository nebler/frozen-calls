# Payload kind 2: a paused Blood function

A compiler can split a function at a wait. It then saves the values needed after the wait in a **frame**, a few bytes in its own layout, and continues from them in a new process. No memory and no registers are saved.

```sh
tools/move/frame.py check CODE.ll LAYOUT.json            # the two numbers of a program
tools/move/frame.py build CODE.ll LAYOUT.json OUT        # the providers, on Linux and on a Mac
tools/move/test-layout.py CODE.ll LAYOUT.json
tools/move/test.py       OUT/frame OUT/frame             # without a wall
tools/move/test-frame.py OUT/frame OUT/frame
tools/move/test.py       OUT/frame-wall OUT/guest.elf    # every step in a fresh wall
tools/move/test-frame.py OUT/frame-wall OUT/guest.elf
tools/move/move.py export OUT/frame OUT/frame 1000 FILE  # and `import` on the other machine
OUT/frame-wall sizes OUT/guest.elf
```

`CODE.ll` is the generated code of one program and `LAYOUT.json` the compiler's description of its frames. Both come from an experimental compiler and are not in this repository; a released Blood cannot make them yet. The code defines `start_sum(seed)`, calls `host_wait(request)`, and reserves frames with `blood_rt_cont_scratch_reserve`.

## The payload, format 1

| At | Bytes | Field |
|---|---|---|
| 0 | 4 | Number of frames |
| 4 | 4 | Length of the open request: 8 |
| 8 | 8 | Wait number: 1 for the first wait of the call |
| 16 | 8 | The open request |
| 24 | 8 | The outermost function: the first 8 bytes of the SHA-256 of its name in the generated code |
| 32 | 4 | Length of all frames together |
| 36 | – | The frames, the outermost function first. Each: position (2), gap behind it (2), its fields, the gap |

A frame does not say whose it is. The position of one frame says which function comes next, down to the one that waits.

## The two numbers of a program

| In the label | What | Refused as |
|---|---|---|
| `build` | SHA-256 of the compiler's layout file: every function's positions, sizes, fields, types, and the next function | `build` |
| `start` | SHA-256 of the generated code and of the rules of `frame-run.c`, without the lines that name the system or the processor model | `start_state` |

Mac and Linux get the same two numbers. **Both are needed.** The layout is not the program: a loop to 5 in place of 4 has the same frames and another meaning, and only the second number differs. The first one says why a frame does not fit, and it could be used one day to let calls go on in a newer build on purpose.

`frame.py` reads out of the generated code what is really saved and read back, and stops if the layout says anything else. It also stops at an address, at a field that owns something, and at a type it does not know.

## What is checked before a frame is continued

| | Check | Refused as |
|---|---|---|
| 1 | Damage, and with a key any change | `length`, `checksum`, `seal` |
| 2 | Same layout; same generated code and rules | `build`; `start_state` |
| 3 | The payload has its fixed part, and as many frames as it says | `cut_short`, `frame_count` |
| 4 | There is an open request, of the right length, and a wait number | `request` |
| 5 | The outermost function is the one this program starts with | `function` |
| 6 | Each position is one of its function. A wrong one hits a trap instruction | `position` |
| 7 | The frames have exactly the lengths of these functions and positions | `frame_length` |
| 8 | No gap is larger than needed, zeros where no field lies | `padding`, `unused_bytes` |

`test-frame.py` damages one thing at a time with a correct checksum, and takes each check out once to see that the test notices.

## What cannot be checked

- **The values.** A changed first or last value, another open request, or the frame of another call at the same wait pass every check above. The call ends with a wrong answer. `test-frame.py` shows all four.
- **Whether a number is really a number.** The layout names addresses, but a program can keep an address in a whole number.
- **An older frame of the same call.** It was correct when it was saved.

## What a saved row should carry

1. Format, and "this is a frame", so that an older server refuses it by name.
2. Namespace, actor and call number. A frame has no trace of whose it is.
3. The numbers of the layout and of the code. The number of the image covers both and is stricter.
4. The wait number, and the open request itself or the time it is due. The server compares both with its own record of the call.
5. Function, length and frames.
6. **A seal over all of the above: HMAC-SHA-256 with a key that is not in the database**, and the number of the key, so that it can be changed.

The sum in today's rows (format 5) finds accidents. Whoever can write to the database can compute it again; a keyed seal stops that. `move.py` has it (`MOVE_KEY`), and the four changes above are then refused as `seal` before anything runs. Cost: 32 bytes and one hash.

The seal does not help against two things. An **older row** of the same call has a correct seal, so the wait number must be compared with something outside the row, and nothing in the database helps if all of it is set back. And **a guest gone wrong** returns a wrong frame, which the server then seals. The key must stay outside the wall, and the frame must be continued inside one, so that it harms only its own actor.

## Without a hypervisor

A frame needs none. `frame` runs each step in a normal process, `frame-wall` in a fresh wall, which on Linux is the process wall and on a Mac the hypervisor. Both make the same bytes, and each continues the other's. So a call can start behind one kind of wall and go on behind another, or behind none.

- **No wall** is for trusted code only. One bad position ended the whole process and the calls beside it. Nothing limits computing time, and the code can read everything the process can, also the key.
- **A wall** then has one job, isolation. It starts from the warmed image at every step, and its memory is thrown away at every wait. The same bad position ended one call.

The process wall is for tests ([docs/process-wall.md](../../docs/process-wall.md)).

## Size

The same generated function with the same seed, at each of its waits, on Linux with the process wall:

| Program | Frames | Payload: frames, request, function | Memory row, format 1, bare guest without Blood's runtime |
|---|---:|---:|---:|
| Loop with a total, four waits | 24 | 60 | 1,472 |
| Two wait sites | 16 | 52 | 1,464 |
| A wait in a called function | 16 + 16 | 68 | 1,488 |
| A record of two numbers | 24 | 60 | 1,472 |

A memory row of format 1 holds 808 bytes of registers. For comparison, rows of a real Blood actor with its runtime, another program, had 5,652 to 7,429 bytes (158 rows, format 5). The label and seal of `move.py` add 196 bytes to either kind.

## Results

**All four programs on Linux ARM64** (clang 21.1.8), without a wall and in the wall: `test.py`, `test-frame.py` and `test-layout.py` passed. The code for the Mac gives the same two numbers. Two more programs, which keep a text or a list over the wait, are refused by `frame.py`: their frames hold an address.

**Moved between a Mac and Linux: the loop**, with an earlier `frame.py` that had one number, the one of the code. 1,000 calls saved on each side without a wall and 1,000 in the wall, and each file continued on the other machine in both ways: eight imports, each `right=1000 wrong=0 lost=0 refused=0`. The payloads in all four files were equal byte for byte.

**Not run yet:** the other three programs, and the two numbers, between the machines.

## Open

1. Text, lists and anything else with an address.
2. A second processor family. A frame holds no registers, but only ARM64 has run, so the label says ARM64.
3. The compiler could say which field is the open request. Then the server could compare the two.
