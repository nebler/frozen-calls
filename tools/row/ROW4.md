# Row format 4: what the server saves

What `runner/row.c` writes into the column `computer` of `_frozen`, as rules for a second reader (`row4.py`). (`ROW.md` is another format, number 1, of the walls in `runner/walls/`.) All numbers are unsigned, 8 bytes and little-endian unless it says otherwise.

| At | Bytes | Field |
|---|---|---|
| 0 | 4 + 4 | The letters `FRZN`, then the format as 4 bytes: 4 |
| 8 | 16 | Namespace: the first 16 bytes of the SHA-256 of its name |
| 24 | 16 | Actor: the same of its ID |
| 40 | 8 | Build: a 64-bit sum (FNV-1a over words of 8 bytes) of the program's addresses and its memory after the start |
| 48 | 8 | Call number, equal to the column `id` |
| 56 | 8 | When its wait ends, equal to the column `due` |
| 64 | 8 | 1: the answer is there. 0: it waits for its time |
| 72 | 8 | Computing time used, ns |
| 80 | 8 | What the call's own clock said last, 0 if it never asked |
| 88 | 8 | The time of day then |
| 96 | 8 | N, the number of changes |
| 104 | 12 N | Changes: a place (4 bytes, in words of 8 bytes of the data memory) and the word there |
| | 8 | A, the length of the answer |
| | A | The answer |

## Rules, in order. The first that fails names the verdict
1. `too_short`: at least 8 bytes.
2. `format`: they are `FRZN` and 4.
3. `too_short`: at least 112 bytes.
4. `other_namespace`, 5. `other_actor`, 6. `other_build`: they are the reader's own.
7. `number`: call number and time equal the columns.
8. `stage`: answered is 0 or 1.
9. `cpu`: computing time is at most 3600 s (`MOST_CPU_S`).
10. `clock`: neither clock field has its highest bit set.
11. `changes`: N changes fit into what is left after 112 bytes.
12. `place`: places rise strictly, are at least 8192 (behind the box) and less than the words of the data memory.
13. `length`: A is exactly what is left.
14. `answer`: answered: 8 to 65,472 bytes, and its first number is 0 or 1. Not answered: A is 0.

After `format`, `other_namespace`, `other_actor` and `other_build` the row stays; any other verdict ends the call as `wall.damaged`. There is no checksum: a changed word of memory or computing time is not noticed.
