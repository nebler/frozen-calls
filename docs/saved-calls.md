# Saved calls that hang, old programs, large calls, and calls that crashed

For whoever runs the server. Everything here is off by default. It was tested with the stand-in for Rivet, and on Rivet's engine 3.1.4 on one Mac (`tests/everypoint/operators.py`, 31 December 2026): the list, ending a call, a crash, the size limit, the count and removing a program, and a deploy from a server without all this and back. Not tried there: the limits for old records, calls with a number, and an engine with several machines.

## The list

A call whose program is gone stays saved, and its actor is woken for it again and again. With `FROZEN_ADMIN=1` the server says which calls an actor has saved:

    export FROZEN_KEY=... RIVET_ENDPOINT=... RIVET_NAMESPACE=... RIVET_TOKEN=...     # as the server has them
    tools/saved.py list counter my-key

    call:5120984460195561233:0c4f...
        can go on here  no: its program is not here  [other_build]
        started 2026-12-30 09:12:44   last saved 2026-12-30 09:12:45   due 2026-12-30 09:22:45
        program 38b7e7f16f2731e6   5416 bytes

- It needs `FROZEN_KEY`. Without a key it stays off, and the log says so. Only whoever has the key can ask: question and answer are sealed ([seal.md](seal.md)).
- It shows calls without a number (`_frozen`) and open and planned calls with one (`_calls`). Of a number it shows only the SHA-256, because whoever knows a number can fetch the answer.
- Asking changes nothing that is saved. It does wake the actor, and never creates one.
- "Can go on here" speaks of the server that has the actor now.
- `unknown` is a time that nobody wrote down: a row of an older server, or of a server without the setting. The times are for people. They have no seal, so whoever can write to the database can change them.
- At most 50 calls in one answer. The tool fetches the next ones by itself.

With the setting on, an actor's first start adds the column `noted` to `_frozen`: when the call came, when it was saved, and the end of the row that this belongs to. Older servers read, continue and write such rows. What they write over shows no time of its last save. Switched off again, the column stays and is not used.

## Ending a call

    tools/saved.py end call:5120984460195561233:0c4f... counter my-key

The first line of a call in the list names it **in the state that was shown**. If it has gone on since, nothing happens and the tool says so.

- What the call wrote before stays. Nothing brings the call back.
- Whoever waits for it hears an error: `wall.ended_by_operator`, or `call.ended_by_operator` for a call with a number.
- The database keeps the same words, in `_frozen_failed` or in the line of the number. They say that a person did it, not who.
- A call that this server cannot judge (another build, another key, a newer form) may still end well on another server. It is ended only with the word that the list shows: `--although other_build`.
- A call that is computing or writing, or is about to start, answers `busy`. A call of another actor, in a copied database, is not ended.
- After the last such call the repeating job goes, and the actor is not woken any more.
- When the tool says that it is not known, list again.

## Which old programs are still needed

A saved call goes on only in the program that it began in ([runner/README.md](../runner/README.md), "Programs of older builds"). So the folder `FROZEN_IMAGES` grows with every build. This says what in it is still needed:

    export FROZEN_KEY=... FROZEN_IMAGES=... RIVET_ENDPOINT=... RIVET_NAMESPACE=... RIVET_TOKEN=...
    tools/programs.py count count-1

    38b7e7f16f2731e6  last ran 2026-12-02 10:15:00
        12 saved calls in 3 actors; the oldest started 2026-11-30 09:12:44; the last is due 2027-01-04 09:00:00
    5ed538cd60bcd210  runs
        no saved call needs it
    90aa31c07be2f5d4  NOT IN THE FOLDER: its calls wait
        1 saved call in 1 actor; the oldest started 2026-10-01 08:00:00; the last is due not known

Every server needs `FROZEN_ADMIN=1`, `FROZEN_KEY` and `FROZEN_IMAGES`. The tool needs the key, a token that may list actors, and the folder.

- **It asks every actor, one after the other.** The rows are in each actor's own database, and we found no way in Rivet to read that without starting the actor. The file `count-1` keeps every answer. Stopped, the same command goes on from there.
- **An actor that did not answer makes the count "not known", never zero.** The next run asks it again.
- "Due" is when the wait ends that is saved now. The call may wait again after that.
- Not counted: planned calls, because they start in the program of the server that finds them due; and calls in a copied database, which never go on there. Kept rows of crashed calls have a line of their own.
- A row of a form that the server does not know may need any program. Then no program can be removed.

**What it costs.** An actor that sleeps is started: against the stand-in that is 20 requests to its database, and the question is 2 more. Like after any start, its repeating job starts it once more to remove itself, unless `FROZEN_SLEEP_REMOVES_JOB` is 1. The usual pause between two actors is 200 ms (`--pause`): 10,000 actors take 33 minutes and the time that they need to start.

**How it finds the actors.** Rivet lists them by kind, also those that sleep, and starts none for that (`GET /actors?name=`). We read this in Rivet's source. On the engine a count of 1,029 actors, most of them not running, 30 made meanwhile, took 63 s with a pause of 20 ms, and none was missing:

- `list_actors` in `engine/packages/api-public-shim/src/routes.rs`: a name is needed, 100 actors at most in one page.
- `list_actors` in `engine/packages/pegboard/src/index.rs`: the parts of the list are read at different moments, so an actor can be missing in one list. The tool makes a new list until nobody new is in it.
- `actor_names` in `routes.rs`: Rivet's list of names has **only the kinds that a server serves right now**, although its documentation says "that have been created". So every server writes the names of its actors into the folder. A kind that only older servers had has to be named: `--names shop,cart`. **If you forget one, its calls are not counted.** The count prints the kinds that it asked.
- We did not look into engines in several datacenters.

**Why nobody just keeps a list.** Each server or actor could write down what it needs. But that would not be in the same commit as the row, so after a crash it can be wrong, and a wrong list looks like zero. Only the rows are right.

## Removing an old program

    tools/programs.py remove 38b7e7f16f2731e6 count-1      # moves it aside
    tools/programs.py back   38b7e7f16f2731e6              # moves it back
    tools/programs.py delete 38b7e7f16f2731e6 count-2      # 30 days later, after another count

No server ever does this by itself. `remove` does it only if all of this is true:

- The count is complete and not older than 7 days, for every namespace in which the program has run. Give one file for each.
- No saved call needs it, and no kept row of a crashed call. For the kept rows there is a word: `--although crashed`.
- No row may need just any program.
- No server has run it since ten minutes before the count began.

**A mistake only makes calls wait.** A call without its program stays saved, and its actor is woken for it again and again. After `back` it goes on. After `delete` only the same file brings it back, so keep a copy if you can.

**How it knows whether a server runs.** With `FROZEN_ADMIN=1` a server writes `<program>.<namespace>.names` beside its image and touches it every minute. If its image is gone it puts it back. Older servers, and servers without the setting, leave no such file. Then you have to say that none of them runs: `--although no_note`. **So set `FROZEN_ADMIN=1` on all servers, or none of this protects those without it.**

What can happen at the same time, and why it does no harm:

| What | Why |
|---|---|
| A call of the old program is saved again after it was counted | It was counted. Its row stays until it ends, so there is no moment without one |
| A server has the old program in memory and writes rows for it | Only for calls that have a row already. A new call starts in the server's own program |
| A new call of the old program | Only a server of that program starts one. Then its file is newer than the count, and nothing is removed |
| An actor starts, sleeps or moves during the count | Its rows are in its database and go with it. Every answer comes from one statement |
| An actor is created during the count | It can only have calls of programs that run now. New lists are made all the same, also by `remove` |
| A call with a number, open | Counted, also before its first save: it starts in the program that accepted it |
| A planned call | Needs no old program |
| A rollback: the old server comes back | It puts its own image back before it takes a call |
| A server of it starts while it is moved | It first writes its file and then looks for its image. `remove` moves first and then looks at the file again. One of the two sees the other |
| Two tools at once | Only one can move the file; the other says so. Two counts cannot write the same file |
| The tool dies in between | The file is in its place or aside, and `back` works |
| A backup with old rows is put back | Its calls wait until `back` |

**In memory a server keeps every program that it has loaded, until it ends.** That is 0.8 to 1.4 MB for each of our programs (measured, `phys_footprint` on a Mac), and 0.3 ms to load one. Letting go of one would need a count of all calls, copies and examples that use it, and a mistake there would crash the server. So we left it.

## A limit for the size of a saved call

| Setting | Usual | |
|---|---|---|
| `FROZEN_SAVE_BYTES` | 0: none | the most bytes that a saved call may have |
| `FROZEN_SAVE_WARN_BYTES` | 0: never | from so many bytes on there is a line in the log, at most one in a second. Nothing else happens |

`tools/saved.py list` shows how large calls are. A call that would be larger than the limit ends:

- **The write of that step is undone.** The write and the save are one commit, so one is not there without the other. What was committed before stays.
- Its caller hears `wall.save_too_large`. The record, in `_frozen_failed` or in the line of the number, says how many bytes it would have been, and so does the log. As after any error, Rivet may hide the text from the caller of a call without a number.
- If it had not saved anything yet, nothing of it is there. A call with a number still has its line.
- With `FROZEN_CRASHED` its last row is kept, as after a crash.
- With `FROZEN_JOIN_WAIT=1`: if the write fits and only the wait after it does not, the write stays, and the call ends at the wait. That is the same as without the setting.
- An answer of another actor that would make the call too large is not taken. The program hears `wall.save_too_large` in its place, because the other actor has done its work already.
- **A call that was larger already when a server read it goes on.** It was saved under a higher limit. But if it gets small, is saved, and another server takes it, then it is a call like any other.
- The input of a call with a number, and of a planned one, has its own limit of 65,472 bytes. This one counts from the first save on.

## Why a call crashed

With `FROZEN_CRASHED=n` (1 to 100) each actor keeps the last saved row of its latest n calls that crashed: a trap, the computing time used up, no memory left, a damaged row. Not of calls that failed with an error of their own, and not of those that a person ended.

    _frozen_crashed (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, computer BLOB NOT NULL)

- `computer` is the row as it was in `_frozen`, byte for byte ([seal.md](seal.md)). It is the state of the last save **before** the crash. The copy is made in the commit that removes the call.
- `id` is also the `id` in `_frozen_failed`. `at` is in nanoseconds since 1970.
- No server continues anything from this table.
- If the storage does not take the copy, the call ends without it.
- **Calls with a number are not kept.** Neither is a call that crashed before its first save: there is no row.

The message in `_frozen_failed` then also says what Blood says about the crash:

    the actor crashed in its own computer: division_by_zero in careless:careless.go_wrong at wall/careless/careless.blood:46

It has at most 1,018 letters, and every byte that is not a plain letter becomes `?`. The program has to be built with this version. The caller does not hear it, because such a text can hold data. For a call with a number the record is what callers get, so there the text is only in the server's log.

## Who can read this, and how long it stays

**A crashed call is a copy of the program's memory: inputs, answers of the database, anything that it had read, secrets too.** It is not encrypted. The seal only shows changes.

- Whoever can read the actor's database can read it: whoever Rivet lets query the actor's database, whoever has the engine's storage or a backup or a fork, and **the actor's own program**, which can select from the table like from any other. So do not switch it on where the program shows tables to its callers.
- `tools/saved.py` does not show it, and `FROZEN_KEY` is not needed to read it.
- The text of a crash in the server's log can be read by whoever reads the log, for as long as the log is kept.
- It stays for 7 days (`FROZEN_CRASHED_KEEP_MS`), or until n newer ones came. **An actor that nobody uses keeps it longer:** no actor is woken to delete something.
- Deleting removes the row. The bytes can stay in free pages of the database file until SQLite uses them again, and in backups for as long as those are kept.
- Setting `FROZEN_CRASHED` back to 0 keeps no new ones, and does not delete the old ones. Leave `FROZEN_CRASHED_KEEP_MS` set until they are gone.

## Limits for old records

| Setting | Usual | |
|---|---|---|
| `FROZEN_FAILED_KEEP_MS` | 0: for ever | lines of `_frozen_failed` that are older go |
| `FROZEN_FAILED_MOST` | 0: all | only so many lines stay, the newest |
| `FROZEN_CRASHED_KEEP_MS` | 7 days with `FROZEN_CRASHED`, else 0: no limit | the same for `_frozen_crashed` |

An actor looks when it starts, and after that when a call ends or its job fires, at most once a minute. It removes at most 500 failures and 10 crashed calls each time for each limit, so a long list takes some minutes in which the actor is used. Between two looks there can be more than the limit. No actor is woken for this. Calls with a number have their own time, `CALL_KEEP_MS`.

## The messages

For other tools. The seal and the envelope are those of [seal.md](seal.md), "In a message". The sender is the first 16 bytes of SHA-256("an operator"). Bodies are CBOR.

| Action | Body | Answer |
|---|---|---|
| `_saved` | `[table, after, limit]`. table 0: `_frozen`, 1: `_calls`. limit: 1 to 50 | `{rows, after}`. `after` is null on the last page |
| `_end_saved` | `[table, id, state, number, word]`. number: its hash, or "" | `{end}`, and `here` with `needs_word` and `not_ours` |
| `_programs` | `[1]` | `{own, needs}`. own: the program of the server that answers |

A row has `id`, `started`, `saved`, `due`, `build`, `size`, `state`, `here`; one of `_calls` also `number` and `planned`. `here` is `yes`, `stopped`, `damaged`, or the reason in the log for a row that stays. `end` is `ended`, `not_there`, `changed`, `busy`, `needs_word`, `not_ours` or `unknown`.

An entry of `needs` has `kind` (`call`, `numbered`, `planned` or `crashed`), `program` (`""` if the row does not say it in a form that is known), `calls`, `oldest`, `due` (the latest), `dated` (how many have a `due`) and `copied` (they belong to another actor).

A message that is sent again by somebody who has recorded it does no harm: the list is sealed for its first sender, and ending needs the same state, which is gone.
