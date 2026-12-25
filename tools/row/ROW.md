# Row format 1: one saved call as bytes

Complete rules for a reader. All numbers are unsigned and little-endian. A reader returns exactly one verdict: `ok`, or the name of the **first** rule below that fails, in this order. It never repairs anything.

A row is: labels (200 bytes), registers (808 bytes), changes, request, answer, seal (32 bytes), with nothing between or after them.

## Labels

| At | Bytes | Field |
|---|---|---|
| 0 | 4 | The letters `FRZN` |
| 4 | 2 | Format |
| 6 | 2 | Size of the labels |
| 8 | 2 | Door rules: how the guest stands when it asks |
| 10 | 1 | Processor family |
| 11 | 1 | Flags |
| 12 | 2 | Processor feature profile |
| 14 | 2 | Key number |
| 16 | 32 | Program number |
| 48 | 32 | Start number: the guest's memory after warming up |
| 80 | 16 | Actor's namespace |
| 96 | 16 | Actor |
| 112 | 8 | Life number of the actor |
| 120 | 16 | Call number |
| 136 | 8 | Save counter |
| 144 | 8 | Computing time used, ns |
| 152 | 8 | Deadline, 0 = none |
| 160 | 8 | Clock value the guest saw last |
| 168 | 8 | Time of the save |
| 176 | 4 | Stage: 0 asked, 1 answer present, 2 waiting for a time |
| 180 | 4 | C: bytes of changes |
| 184 | 4 | Q: bytes of the request |
| 188 | 4 | A: bytes of the answer |
| 192 | 4 | D: size of the guest's data memory in words of 8 bytes |
| 196 | 4 | Reserved |

## Rules, in order

1. `not_a_row`: there are at least 8 bytes and they start with `FRZN`.
2. `format`: format is 1 and the size of the labels is 200.
3. `length`: there are at least 232 bytes.
4. `door_rules`: door rules is 1.
5. `processor`: family is 1 (ARM64) and the profile is 1.
6. `key`: flags is 0 and key number is 0.
7. `length` (the same name as rule 3): Q and A are each at most 65472; D is from 8192 to 8388608, both included; and the row has exactly 200 + 808 + C + Q + A + 32 bytes.
8. `seal`: the last 32 bytes are the SHA-256 of all bytes before them.
9. `format` (the same name as rule 2): reserved is 0.
10. `other_stage`: stage is 0, 1 or 2.
11. `stage`: if stage is not 1, A is 0. (Stage 1 with A = 0 is good: an empty answer.)
12. `changes`: the C bytes are a sequence of runs that uses them up exactly. A run is: first word S (4 bytes), number of words N (4 bytes), N words of 8 bytes. N is at least 1. S + N, computed without wrapping round, is at most D. The first run has S at least 8192 (the words before are the box, which is never saved). Every later run has S greater than the S + N of the run before it, so that runs neither overlap nor touch. An empty sequence is allowed.
13. `registers`, see below.

**Whose call is it then?** After `format`, `door_rules`, `processor`, `key`, `other_stage`, `image_missing` and `start_state` the row is not damaged but unknown here. Another build or machine may continue it, so its call stays as it is and nobody ends it (`row_stays` in `runner/walls/row.h`). The other verdicts are damage. So whatever is new in a row needs a mark that older readers do not know: a format, a label that was 0, or a stage.

All other labels are free and are reported, not judged.

## Registers
101 words of 8 bytes: x0 to x30 (words 0 to 30), sp (31), pc (32), flags (33), thread register (34), FPCR (35), FPSR (36), then v0 to v31 as two words each, low half first.

Rule 13 holds if: sp is a multiple of 16; pc is a multiple of 4; flags has no bit outside `0xf0000000`; FPCR has no bit outside `0x07c80000`; FPSR has no bit outside `0x0800009f`. Each is judged as a whole word of 64 bits.

## What only a wall can judge
`image_missing` (another program number), `start_state` (another start number), a change whose value equals the fresh memory (`changes`), and a pc or sp that does not fit the program (`registers`).

## What a reader prints
For a stream of rows (each preceded by its length in 4 bytes), one line per row: the name of the verdict, and for a good row

`ok runs=R words=W request=Q answer=A stage=T cpu=N call=H sum=X`

R runs with W words in total; H is the call number as 32 hex digits in the order of the bytes; N is decimal; X is the sum over all changed words of (its place × its value), modulo 2^64, as 16 hex digits. The place is counted in words from the start of data memory, box included: S for the first word of a run. A stream that ends inside a row or inside a length is an error.
