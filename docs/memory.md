# Memory inside a call

A call has 128 KB of working memory. Usually `free` in `runner/kernel.c` does nothing: memory is not given back before the call ends. `GIVE_BACK=1 ./build.sh` builds programs that use it again (`runner/memory.h`). It is off unless you set it.

How long can a call go on in a loop, and how large does its row get? Measured on 31 December 2026 with a Blood actor made for it (`tests/everypoint/actor/looper`), on the wall of an M4 Pro, with answers from the test program and not from a database. In a round it sends a statement with a text, gets the same text back, works on it a little and waits. It keeps 200 bytes. "Joining" builds the text with `"$text $word"`, a new text for each word; the other way is one buffer that grows. "Largest row" is one that is saved after a statement: the answer of the database lies in it, and the text a second time in the call's memory.

| Bytes a round | As it is: ended | Row at a wait, rounds 1, 10, 100, 1,000 | Largest row | `GIVE_BACK=1`: ended | Row at a wait, rounds 1, 10, 100, 1,000 | Largest row |
|---|---|---|---|---|---|---|
| 100 | done, 10,000 rounds | 7,992, 9,264, 10,476, 10,524 | 10,779 | done, 10,000 | 5,508, 5,796, 5,916, 5,928 | 7,671 |
| 1,000 | done, 10,000 | 18,864, 21,864, 23,184, 23,184 | 24,291 | done, 10,000 | 5,508, 5,820, 5,928, 5,928 | 13,971 |
| 3,000 | done, 10,000 | 39,840, 50,988, 52,296, 52,296 | 55,403 | done, 10,000 | the same | 27,947 |
| 4,000 | **out of memory after 6** | 54,984 | 135,072 | done, 10,000 | the same | 34,971 |
| 10,000 | **out of memory after 1** | | 130,670 | done, 10,000 | the same | 76,947 |
| 16,000 | **out of memory after 1** | | 190,671 | done, 1,000 | the same | 118,947 |
| 20,000 | **out of memory in the first** | | | **out of memory after 1** | | 145,961 |
| 1,000, joining | done, 10,000 | 23,868, 25,368, 26,208, 26,280 | 27,411 | done, 10,000 | 5,544, 5,856, 5,964, 5,964 | 13,995 |
| 10,000, joining | **out of memory in the first** | | | done, 10,000 | the same | 76,995 |

A row can be larger than the memory: 12 bytes are saved for each 8 that differ, and the answer of the database comes on top.

## Who takes the memory

Blood gives a value back at its last use, not at the end of the action. But its runtime keeps small blocks for itself and uses them again: with texts of 1,000 bytes it called `malloc` 31 times and `realloc` 10 times in ten rounds, and `free` never. It does so with blocks of up to about 4 KB. Larger ones go to `free`, and those were lost. So a loop with small texts could always go on for ever, and one with larger texts ended after a few rounds.

`mmap` is called once, for 2 MB, which a computer does not have; then the runtime never asks again. `munmap`, `madvise` and `posix_memalign` were not called at all.

What the runtime keeps stays as it was. So old text lay in the row of every later save, although the program had given it back.

## What GIVE_BACK=1 does

1. **Blocks and holes.** What is given back becomes a hole, holes side by side become one, and the next block goes into the first hole where it fits. What is given back is filled with zeros. A saved call holds only the words that differ from its start, so it costs nothing in the row and cannot be read there.
2. **The runtime gives back every block at once.** It does that when an address checker watches the memory, and it finds out by asking for the name `__asan_init`. The kernel says yes. Now `malloc` was called 356 times in the same ten rounds and `free` 349 times. No compiler is changed. This is a habit of Blood 0.0.23 and not a promise: if a later Blood asks in another way, small blocks are kept as before, large ones still come back, and the test `every piece goes back` fails.
3. **A block that is given back twice, or an address that is no block, ends the call** as a crash. It is noticed before anything is changed. Without the switch nobody would hear of it. An address that has been given out again in the meantime cannot be told from the new block.

Without step 2 the loops of 10,000 bytes also go on, and a call costs the same as before. But the row at the wait stays at 10 to 68 KB, with old text in it.

## What it costs

`memory.py cost`, 40 pairs of 3,000 calls, one way and then the other. The Mac was busy with other work (load 28), so only the differences count.

| Call | Computing in the program | Difference within a pair | Slower in |
|---|---|---|---|
| Rivet's counter | 6.2 → 8.0 µs | +1.9 µs (middle half +1.7 to +2.0) | 40 of 40 pairs |
| the counter, saved | 6.5 → 8.4 µs | +1.9 µs (+1.8 to +2.0) | 40 of 40 |
| a write, a wait, a write | 9.7 → 12.0 µs | +2.2 µs (+2.1 to +2.4) | 40 of 40 |

The whole call took 0.8 to 2.9 µs longer in the median, but there the noise was larger than that. The row of a short call does not get smaller: the two of `order` had 6,157 and 5,952 bytes and have 6,637 and 5,988, because each block has 16 bytes of its own. The gain is in calls that go on for long or use larger texts. The longest text that `order` of `packages/waiter` can take grows from 4,060 to 16,261 letters.

Joining a long text word by word gets slower, because each step copies everything and clears the old copy: 540 µs a round for 10,000 bytes, against 43 µs with one buffer.

## What an author should know

- **As it is:** a loop may go on for ever if each piece of text or data in it has less than about 4,000 bytes. Larger pieces are lost, each time. `"$text $word"` in a loop makes a new piece for every word.
- **With `GIVE_BACK=1`:** only what is in use at one time has to fit into 128 KB. A round that sends and reads back a text needs about eight times the text at its fullest: 16,000 bytes went well, 18,000 did not.
- **Both ways:** what you still need after a wait is saved with every save. Keep a summary, not the conversation. Use a value for the last time before the wait, and it is not in the row.
- An address or a number that the program keeps stays in the row, of course. So does what it handed to the database: that is the database's.

## Deploying it

It makes another program of it, with another image, as any new build does. Nothing changes in the server or in the form of a row, so any server that can run the program can run it.

- A call that is saved goes on in the image that it began in, with that image's way of using memory. So set `FROZEN_IMAGES` and let every server have put its image there **before** the deploy. Without the old image a saved call stays as it is, and its actor is woken again and again, until a server of the old build has it.
- Only calls that begin after the deploy give memory back. A long loop that runs out of memory today is not saved by it.
- Going back is the same in the other direction: calls of the new image need the new image.

## Tests

`tests/everypoint/looper.sh`, then `memory.py`. `memorytest.c` runs the allocator alone, with the address checker: random `malloc`, `calloc`, `realloc`, `posix_memalign`, `mmap` and `free` against a list of the blocks, and after each step every byte has to be in a block, in a hole, or above everything. The others run the real server with the stand-in for Rivet: a kill at every moment of a loop, one call over dozens of servers, old text in a row, a deploy in both directions. `mutants.py` plants 28 mistakes in `runner/memory.h` and the image choice; each was noticed.
