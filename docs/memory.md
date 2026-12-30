# Memory inside a call

A call has 128 KB of working memory. `free` in `runner/kernel.c` does nothing. How long can a call go on in a loop?

Measured on 31 December 2026 with a Blood actor made for it (`tests/everypoint/actor/looper`), on the wall of a Mac, with answers from the test program and not from a database: `tests/everypoint/looper.sh`, then `memory.py measure`. A round sends a statement with a text, gets the same text back, works on it a little and waits. It keeps 200 bytes. The largest row counts the answer of a statement that is saved with it.

## As it is

| Text built by | Bytes a round | Ended | Row at the wait after 1, 10, 100, 1,000 rounds | Largest row |
|---|---|---|---|---|
| one buffer that grows | 100 | done after 10,000 rounds | 7,788, 9,444, 10,656, 10,704 | 10,923 |
| | 1,000 | done after 10,000 | 17,484, 20,364, 21,684, 21,684 | 22,791 |
| | 3,000 | done after 10,000 | 35,448, 46,632, 47,940, 47,940 | 51,047 |
| | 4,000 | **out of memory after 6** | 49,104 | 129,048 |
| | 10,000 | **out of memory after 1** | | 130,814 |
| | 20,000 | **out of memory in the first** | | |
| joining: `"$text $word"` | 100 | done after 10,000 | 8,076, 9,852, 11,076, 11,124 | 11,355 |
| | 1,000 | done after 10,000 | 22,284, 23,856, 24,696, 24,708 | 25,827 |
| | 3,000 | done after 10,000 | 49,560, 51,108, 51,948, 51,960 | 55,079 |
| | 4,000 | **out of memory after 6** | 72,468 | 142,464 |
| | 10,000 | **out of memory in the first** | | |

**Who takes the memory.** Blood gives a value back at its last use, not at the end of the action. But its runtime keeps small blocks for itself and uses them again: with texts of 1,000 bytes it called `malloc` 28 times and `realloc` 11 times in ten rounds and `free` never. It does so for blocks of up to about 4 KB. Larger ones it takes with `malloc` and gives to `free`, and those are lost. So a loop with small texts goes on for ever, and one with larger ones ends after a few rounds. `mmap` is called once, for 2 MB, which a computer does not have; the runtime then never asks again. `munmap`, `madvise` and `posix_memalign` are not called.

**What it costs in the row.** What the runtime keeps stays as it was: old text lies in the row of each later save, although the program has given it back.
