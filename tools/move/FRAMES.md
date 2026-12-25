# Payload kind 2: a paused Blood function

A compiler can split a function at a wait. It then saves the values needed after the wait in a **frame**, a few bytes in its own layout, and continues from them in a new process. No memory and no registers are saved.

```sh
tools/move/frame.py layout CODE.ll                       # what a frame of this code may look like
tools/move/frame.py build CODE.ll OUT                    # the providers, on Linux and on a Mac
tools/move/test.py       OUT/frame OUT/frame             # without a wall
tools/move/test-frame.py OUT/frame OUT/frame
tools/move/test.py       OUT/frame-wall OUT/guest.elf    # every step in a fresh wall
tools/move/test-frame.py OUT/frame-wall OUT/guest.elf
tools/move/move.py export OUT/frame OUT/frame 1000 FILE  # and `import` on the other machine
OUT/frame-wall sizes OUT/guest.elf
```

`CODE.ll` is the generated code of one function, made by an experimental compiler. It is not in this repository, and a released Blood cannot make it yet. It defines `start_sum(seed)`, calls `host_wait(request)`, and reserves frames with `blood_rt_cont_scratch_reserve`.

## The payload, format 1

| At | Bytes | Field |
|---|---|---|
| 0 | 4 | Number of frames: 1 |
| 4 | 4 | Length of the open request: 8 |
| 8 | 8 | Wait number: 1 for the first wait of the call |
| 16 | 8 | The open request |
| 24 | 8 | Function: the first 8 bytes of the SHA-256 of its name in the generated code |
| 32 | 4 | Length of the frame |
| 36 | – | The frame: position (2), gap below it (2), then its fields |

**The build number** in the label is the SHA-256 of the generated code and of the rules of `frame-run.c`. Lines that name the system or the processor model are left out, so Mac and Linux get the same number for the same code. The layout alone is not enough: a loop to 5 in place of 4 has the same frames and another meaning.

**The table of positions** is read out of the generated code: length, fields and unused bytes of every position. The build stops if saving and continuing disagree, if a field is a pointer, if two functions share a position number, or if the code has a form the reader does not know. A description from the compiler itself should replace this reader.

## What is checked before a frame is continued

| | Check | Refused as |
|---|---|---|
| 1 | Damage, and with a key any change | `length`, `checksum`, `seal` |
| 2 | Same generated code and rules | `build` |
| 3 | The payload has its fixed part, and one frame | `cut_short`, `frame_count` |
| 4 | There is an open request, of the right length, and a wait number | `request` |
| 5 | The function is in the table | `function` |
| 6 | The length is the one of this function and position | `frame_length` |
| 7 | The position is in the function's table. A wrong one hits a trap instruction | `position` |
| 8 | No gap where none can be, zeros where no field lies | `padding`, `unused_bytes` |

`test-frame.py` damages one thing at a time with a correct checksum, and takes each check out once to see that the test notices.

## What cannot be checked

- **The values.** A changed total, a changed round, another open request, or the frame of another call at the same wait pass every check above. The call ends with a wrong answer. `test-frame.py` shows all four.
- **Whether a number is really a number.** The generated code shows pointers, but a program can keep an address in a whole number.
- **An older frame of the same call.** It was correct when it was saved.

## What a saved row should carry

1. Format, and "this is a frame", so that an older server refuses it by name.
2. Namespace, actor and call number. A frame has no trace of whose it is.
3. The build number, all 32 bytes, of the generated code and not of the image.
4. The wait number, and the open request itself or the time it is due. The server compares both with its own record of the call.
5. Function, length and frame.
6. **A seal over all of the above: HMAC-SHA-256 with a key that is not in the database**, and the number of the key, so that it can be changed.

The sum in today's rows (format 5) finds accidents. Whoever can write to the database can compute it again; a keyed seal stops that. `move.py` has it (`MOVE_KEY`), and the four changes above are then refused as `seal` before anything runs. Cost: 32 bytes and one hash.

The seal does not help against two things. An **older row** of the same call has a correct seal, so the wait number must be compared with something outside the row, and nothing in the database helps if all of it is set back. And **a guest gone wrong** returns a wrong frame, which the server then seals. The key must stay outside the wall, and the frame must be continued inside one, so that it harms only its own actor.

## Without a hypervisor

A frame needs none. `frame` runs each step in a normal process, `frame-wall` in a fresh wall, which on Linux is the process wall and on a Mac the hypervisor. Both make the same bytes, and each continues the other's. So a call can start behind one kind of wall and go on behind another, or behind none.

- **No wall** is for trusted code only. One bad position ended the whole process and the calls beside it. Nothing limits computing time, and the code can read everything the process can, also the key.
- **A wall** then has one job, isolation. It starts from the warmed image at every step, and its memory is thrown away at every wait. The same bad position ended one call.

The process wall is still not locked down and is for tests.

## Size

The same generated function with the same seed, at each of its four waits, the same on Linux and on a Mac:

| | Bytes |
|---|---:|
| Frame | 24 |
| Payload: frame, request, function | 60 |
| Memory row, format 1, bare guest without Blood's runtime | 1,464 |

A memory row of format 1 holds 808 bytes of registers. For comparison, rows of a real Blood actor with its runtime, another program, had 5,652 to 7,429 bytes (158 rows, format 5). The label and seal of `move.py` add 196 bytes to either kind. A frame grows with the values that are needed after the wait; this function has two.

## Results

Generated code with build number `eefe72c2…`, Linux ARM64 with clang 21.1.8, and a Mac:

- **Mac to Linux and Linux to Mac:** 1,000 calls saved on each side without a wall and 1,000 in the wall. Each file was continued on the other machine without a wall and in the wall (Apple's hypervisor on the Mac, the process wall on Linux): eight imports, each `right=1000 wrong=0 lost=0 refused=0`.
- The payloads in all four files were equal byte for byte.
- `test.py` and `test-frame.py` passed on both machines, with and without a wall. The sizes above were the same on the Mac.
- Code with another position number refused all 1,000, also those of the Mac, as `build`.

## Open

1. More than one frame: nested functions. The runtime is told the position, not the function.
2. Strings, records and anything with a pointer.
3. A second processor family. A frame holds no registers, but only ARM64 has run, so the label says ARM64.
4. The compiler could say which field is the open request. Then the server could compare the two.
