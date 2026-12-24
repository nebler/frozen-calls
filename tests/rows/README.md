# Kept rows

Saved calls that every later version must either continue or refuse by its rule. Nothing here is ever changed or removed; a new format, program or machine adds a folder.

| Folder | What | Continued by |
|---|---|---|
| `f1-guest-linux` | Format 1, the conformance guest (`guest.elf`, kept beside its rows), saved behind the Linux process wall | `tests/conformance/suite/run.sh kept "$PWD/tests/rows/f1-guest-linux"` |
| `f1-counter-linux` | Format 1, the Blood counter, same wall | `tools/move`, on a machine that has that counter image |
| `f1-counter-mac` | The same calls, saved in Apple's hypervisor. Equal to the ones above but for computing time and seal | the same |
| `f4-guest-linux` | Format 4, today's server (`tools/row/ROW4.md`), saved by the program of `tests/everypoint/guest.c` (`probe.elf`, kept beside its rows) on Linux | `test4.py`: each row goes into an actor's database and the server brings the call to its end |

`MANIFEST`: file, SHA-256, and the line both readers must print. `test.py` checks that, then compares the two readers on damaged rows: `test.py 250000 SEED`. New rows: `run.sh keep DIR`, then `test.py add SET`.

`MANIFEST4` and `test4.py` do the same for format 4. New rows: `test4.py keep SET`.
