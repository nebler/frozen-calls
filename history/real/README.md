# Histories of the real server

`server.py CHECKOUT OUT` runs the real `runner/server.c` (with the stand-in of `tests/everypoint` for Rivet), stops it at chosen moments, starts it again, and writes what happened in the format of [FORMAT.md](../FORMAT.md). `trace.c` is loaded between the server and SQLite, so the server itself is not changed.

```sh
history/real/server.py CHECKOUT out --stories 200
model/replay/replay.py out/* --planted --deviation answers-first
```

`CHECKOUT` holds `build/bin/everypoint` and `build/images/waiter.elf`. The server has no call numbers and no life numbers yet: the call number here is the call's name, the life is the number of the process. The first save of a call also counts as its `accepted`.
