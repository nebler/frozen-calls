# Kept rows

Saved calls that every later version must either continue or refuse by its rule. Nothing here is ever changed or removed; a new format, program or machine adds a folder.

| Folder | What | Continued by |
|---|---|---|
| `f1-guest-linux` | Format 1, the conformance guest (`guest.elf`, kept beside its rows), saved behind the Linux process wall | `tests/conformance/suite/run.sh kept "$PWD/tests/rows/f1-guest-linux"` |
| `f1-counter-linux` | Format 1, the Blood counter, same wall | `tools/move`, on a machine that has that counter image |
| `f1-counter-mac` | The same calls, saved in Apple's hypervisor. Equal to the ones above but for computing time and seal | the same |

`MANIFEST`: file, SHA-256, and the line both readers must print. `test.py` checks that, then compares the two readers on damaged rows: `test.py 250000 SEED`. New rows: `run.sh keep DIR`, then `test.py add SET`.
