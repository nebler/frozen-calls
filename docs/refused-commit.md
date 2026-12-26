# A commit that the database refuses

For calls with a number of their caller (`calls/`) and without one (`runner/step.c`). The two have their own ways through the storage; the rule for what is a refusal is one function for both. Labels: **ran** (stand-in, Linux ARM64), **read** (Rivet's library at the commit of `setup.sh`), **by others** (seen by the engine team).

## The mistake

A program inserts a child without a parent, in a table with `DEFERRABLE INITIALLY DEFERRED`. The statement succeeds and the commit is refused, each time. The same happens when one statement changes more than one commit can hold.

**With a number:** the table of calls took every failed commit for a doubt: it began a new life, read its rows, ran the write again, and stopped the actor after the seventh (`failed` in `calls/calls.c`). So one call with a mistake kept all numbered calls of its actor from an answer. By others, on the engine: 15 stops in 35 s, 11 of 11 callers without an answer.

**Without one:** the server read the call's row, found the old place and ran the statement again. After the seventh failure it stopped the whole actor, and the call did the same at every start until somebody inserted the parent. By others: 9 stops in 35 s.

## Now

The program hears `wall.not_committed` from the write. It may catch it and go on, for example insert the parent and try again. If it does not, the call ends with that error under its number, once; whoever asks again hears the same. Writes before it stay. Other calls go on, and nobody hears "unknown".

**With a number**, what the table holds: the refusal is a step like any statement that failed: step + 1, and a place whose answer is the error. If that ends the call, the next step is `state` 2 with `wall`, `not_committed` and the text. After a stop the call goes on from the saved error and does not write again.

**Without one:** the call's computer still stands at the statement, with all its variables, and gets the error instead of the answer. Its row is written first, as the place at the statement with the error as its answer (`AT_SAVE_REFUSED`), and only when that is committed does the program hear it. After a stop it goes on from there in the same way. If the call ends with the error, that is its recorded failure. A call whose first statement is refused used to end with `wall.not_saved` for its caller; now its program hears the error, and its first save is the refusal. In an actor whose calls are not saved, a statement is its own commit and fails with the database's error, as before.

## How a refusal is told from a doubt

1. **By the error.** `commit_refused` in `runner/store.c`: group and code are `core.internal_error`, and the metadata **ends** with `: FOREIGN KEY constraint failed"}`, or with the second ending below. The function gives the sentence for the program. The message alone says only "An internal error occurred". The end is compared and the text is not searched, because the actor's key stands in it, and callers choose that. Everything else is a doubt, as before: an unknown result (`sqlite.remote_indeterminate_result`), an old owner whose commit reaches the engine (the same group and code, but `disk I/O error`). If Rivet changes the words, we are back at the old behaviour. By others: the engine team ran these commits on engines 3.1.4 and 3.1.5, once each.
2. **By the save.** The refusal comes from the server's own SQLite, before any engine has confirmed that the actor is still here. By others (3.1.4): an old owner hears the same words. They prove "not stored", not "still the owner". So the refusal is saved before anybody hears it. An old owner fails at that save, and tells nobody. With a number the save names the step from before the write: if the commit happened after all, no row matches, nobody is told, and the next request or the repeating job reads the rows again. Rivet rolls back itself after a failed `COMMIT`, so nothing can be committed later. That is why the call without a number needs no such check: its next row simply replaces the old one.

**Backtraces are off for this reason.** Rust's error library (anyhow 1.0.104) writes a backtrace behind the text of an error if `RUST_BACKTRACE` or `RUST_LIB_BACKTRACE` is set, tried with a small program and seen by others on the engine, where the actor then stopped as before. The words would then no longer be the end, and a refusal would be a doubt again, without a line in any log. So the server sets `RUST_LIB_BACKTRACE=0` before anything else. Rust asks that variable first. A panic still prints its backtrace if `RUST_BACKTRACE` asks for one (the same small program).

**A time limit is a refusal too.** `sqlite.transaction_expired` has a code of its own, so no text is compared: Rivet ends a transaction after 60 s and keeps nothing of it. The program hears that it took too long and should be split. Ran in the stand-in ([rivet-errors.md](rivet-errors.md), story 8).

**The second ending.** A transaction that changes more than one commit can hold (128 MiB in Rivet's library) is refused at each commit too, under the same group and code. The metadata then ends with `, so it only runs while the database's in-use pages fit under this limit"}` (run by others on engines 3.1.4 and 3.1.5, on Linux). The program hears that the write changes too much and should be split. The numbers in that text are settings of the library, so they are not compared. In an actor whose calls are not saved, the statement itself hears the database's error.

## The first time, not the second

The page about transactions (`transactions-judged.md`, exception h) asks for the second refusal in a row, because there the row read back is the proof. Here the save is the proof, at once. Waiting for a second one would begin a new life of the table for each mistake of one program, and every other caller of the actor would hear "unknown". Without a number a second try would only be refused again.

A refusal is an answer: the storage works. So the count of its failures begins again, in both paths. Otherwise a few failures before a refusal could stop the actor although the program was about to hear why.

A program that tries the same write for ever is not stopped by this. Each try is a saved step, so other calls go on, and its computing time ends it at some point.

## Tests

With a number, `tests/calls/run.py refused`: the refused write as first request, in the middle and as the last; a program that gives up and one that goes on; another call beside it and one after it. Stopped at every moment and once more in the restart, every commit in doubt, a commit that happened under the error of a refusal, the error of an old owner with the words of a refusal in the actor's key, cancelled, told to leave, and moved to another owner at every moment. And a write refused for its size, which hears that reason and not the other. With the server of before most stories go wrong. The stand-in now rolls back when a `COMMIT` fails by itself, as Rivet's library does.

For both, in `tests/everypoint/faults.py`: `a refused commit stops nobody`, also with the environment asking for backtraces, and `a commit that failed in another way stays a doubt`. Without a number, in the same file: `a commit that is always refused is told`; `a refused commit is stopped at every moment`, and once more during the restart, with the wait and the end joined to the refused write and not; `a refused commit and a failing storage`; `a refusal leaves only when it is saved`; `a failed commit that names nothing`, also with an actor's key that contains the words of a refusal. `steptest` has the rules for the decision alone. Thirteen planted mistakes in `mutants.py`.

**On Rivet's engine** (by others; 3.1.4, Linux, one run each, with the foreign key): without a number the actor stopped 9 times before the change and never after it, with one 15 times and never. The program heard `wall.not_committed`, also from its first request, and ten other calls were answered. An old owner whose commit was refused told nobody: its save of the refusal failed seven times, then its caller heard "unknown". Not run there yet: a write that is too large, and the server with backtraces turned off.
