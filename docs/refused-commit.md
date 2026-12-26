# A commit that the database refuses

**Calls with a number of their caller only (`calls/`).** Calls without one take another path (`runner/step.c`) and are not changed here. Labels: **ran** (stand-in, Linux ARM64), **read** (Rivet's library at the commit of `setup.sh`), **by others** (seen by the engine team).

## The mistake

A program inserts a child without a parent, in a table with `DEFERRABLE INITIALLY DEFERRED`. The statement succeeds and the commit is refused, each time. The table of calls took every failed commit for a doubt: it began a new life, read its rows, ran the write again, and stopped the actor after the seventh (`failed` in `calls/calls.c`). So one call with a mistake kept all numbered calls of its actor from an answer. By others, on the engine: 15 stops in 35 s, 11 of 11 callers without an answer.

## Now

The program hears `wall.not_committed` from the write. It may catch it and go on, for example insert the parent and try again. If it does not, the call ends with that error under its number, once; whoever asks again hears the same. Writes before it stay. Other calls go on, and nobody hears "unknown".

**What the table holds:** the refusal is a step like any statement that failed: step + 1, and a place whose answer is the error. If that ends the call, the next step is `state` 2 with `wall`, `not_committed` and the text. After a stop the call goes on from the saved error and does not write again.

## How a refusal is told from a doubt

1. **By the error.** `commit_refused` in `runner/store.c`: group and code are `core.internal_error`, and the metadata **ends** with `: FOREIGN KEY constraint failed"}`. The message alone says only "An internal error occurred". The end is compared and the text is not searched, because the actor's key stands in it, and callers choose that. Everything else is a doubt, as before: an unknown result (`sqlite.remote_indeterminate_result`), an old owner whose commit reaches the engine (the same group and code, but `disk I/O error`), a time limit (`sqlite.transaction_expired`). If Rivet changes the words, we are back at the old behaviour. By others: the engine team ran these commits on engines 3.1.4 and 3.1.5, once each.
2. **By the row.** The refusal comes from the server's own SQLite, before any engine has confirmed that the actor is still here. By others (3.1.4): an old owner hears the same words. They prove "not stored", not "still the owner". So the refusal is saved before anybody hears it. An old owner fails at that save, and tells nobody. The save names the step from before the write: if the commit happened after all, no row matches, and it is a doubt. Rivet rolls back itself after a failed `COMMIT`, so nothing can be committed later.

## The first time, not the second

The page about transactions (`transactions-judged.md`, exception h) asks for the second refusal in a row, because there the row read back is the proof. Here the save is the proof, at once. Waiting for a second one would begin a new life of the table for each mistake of one program, and every other caller of the actor would hear "unknown".

A program that tries the same write for ever is not stopped by this. Each try is a saved step, so other calls go on, and its computing time ends it at some point.

## Tests

`tests/calls/run.py refused`: the refused write as first request, in the middle and as the last; a program that gives up and one that goes on; another call beside it and one after it. Stopped at every moment and once more in the restart, every commit in doubt, a commit that happened under the error of a refusal, the error of an old owner with the words of a refusal in the actor's key, cancelled, told to leave, and moved to another owner at every moment. With the server of before most stories go wrong. The stand-in now rolls back when a `COMMIT` fails by itself, as Rivet's library does.
