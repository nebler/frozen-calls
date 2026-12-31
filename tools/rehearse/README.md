# Do the sleeping calls survive the new version?

A sleeping call goes on in the program it began in, but on the tables as the new version leaves them. If the new version renames a column, the call breaks when it wakes, perhaps days after the deploy. `rehearse.py` finds that out before, on copies.

```
tools/blood.sh ./build.sh && tools/rehearse/build.sh       # once; a Mac with Apple silicon
python3 tools/rehearse/rehearse.py COPIES IMAGES build/images/NAME.elf
```

`COPIES` is a copy of an actor's database, or a folder of them. Take all of them, not a sample: one call in a thousand can use the column. `IMAGES` is the folder of old programs (`FROZEN_IMAGES`). The last one is the new program, whose migrations are taken from it. Set `FROZEN_KEY` and the other `FROZEN_` settings as your servers have them. `rehearse.py --help` has the options. [docs/deploy.md](../../docs/deploy.md) says where this stands among the steps of a deploy, and how to get copies.

## What you see

A version that renames `total`:

```
SOMETHING GETS WORSE. Do not deploy this version.
3 sleeping calls of till in 1 database: 1 the same, 2 worse, 0 different, 0 not tried.
1 database on which the migrations do not work.

WORSE      copy.db: the actor starts once and then never again, because every start runs all migrations: the second time migration 3 (INSERT OR IGNORE INTO accounts (name, total) VALUES ('cash', 100)) fails. SQLite says: table accounts has no column named total
WORSE      copy.db  4244184585212642381: with the new version a statement fails that works today. It ends with an answer
WORSE      copy.db  6095485289850079119: with the new version it fails: core.internal_error, because SQLite says: no such column: total. Today it ends with an answer
```

The second call is why a finished run is not enough: its program ignores the error and ends well, but the money is not booked. `--details` shows the answers, the rows and the failed statements of both runs. They are your customers' data; `--hide-text` leaves texts and bytes out.

| Exit code | |
|---|---|
| 0 | nothing changed |
| 1 | something got worse: a call or a statement fails that works today, or the migrations fail, or change rows again at every start |
| 3 | nothing got worse, but a person has to look: an answer or a row is different, or a call could not be tried |
| 2 | the command could not do its work |

Whether a difference is wanted only a person can say. The command never does.

## What it does

Each call gets two copies of its database. On one it applies the new program's migrations as the server does at an actor's start, on the other nothing. In both the call goes on from its saved row, in its old program and in the real computer, until it ends. Both runs have the same clock and the same random numbers, and a wait is jumped over. Then the answers, errors and written rows are compared. The migrations also run a second time, because the server runs all of them at every start.

- **Nothing leaves.** Events, planned calls and questions to other actors are written down and compared. The program has no function for the network in it, and the system forbids it to connect, to start a program and to write outside its folder. `tests/everypoint/rehearse.py quiet` plants code that tries.
- **Your files are only read.** Copies are in a folder that only you can read, and go at the end, also after Ctrl-C. After `kill -9` or a power cut they stay until the next run: it removes them.
- **Limits:** 1000 waits for each call, the computing time that your server allows, 60 s for each run (`--waits`, `FROZEN_CPU_MS`, `--seconds`). A call that reaches the first two in both runs counts as the same up to there, and its line says so. One that takes too long counts as not tried.

## What a green result means

These calls, on these copies, end as they would without the new version. No more than that. It does not see:

- **A column that means something else while its values stay.** If the new code writes cents where the old one wrote euros, and no migration converts the rows, nothing in the database shows it, and the result is "Nothing changed". The test `silent` pins this down. If a migration converts the rows, the result is "different", and you have to judge it.
- **Rows that the new version writes before the call wakes.** Each call goes on at once, on the tables as they are after the migrations.
- **Other calls of the same actor.** Each runs alone on its own copy. That one call's writes disturb another, or that their order matters, is not seen.
- **An old table that is still there but that nobody reads any more.** The call writes to it as before, and that looks the same.
- **What comes after a question to another actor.** Nobody is asked. If nothing changed up to there, the call counts as not tried, and the exit code is 3.
- **A call that starts after the copy was made.** It may be in a method that no call here is in.
- **New calls in the new program.** Only planned calls are tried in it, because they start in the server's own program: the new one is compared with the one that planned them.
- **Going back,** and a deploy where an actor moves from a new server to an old one: the old program's migrations then run on the new tables.
- **Rivet itself.** This is SQLite 3.51 of macOS, Rivet has 3.46. Rivet's limit of 128 MiB for one commit is not there. An actor's ID and key are not in a copy: a program that asks for them hears others, and a note says so.

If a call's old program is missing, it says so and tries nothing: another build could read the memory wrongly. The same goes for a sealed row without its key.

It has only run on small databases made by the stand-in for Rivet, never on a copy from a real engine, and not on Linux. Every run holds the database twice in memory. Calls saved as frames (`FROZEN_FRAMES`) were not tried, because no released compiler makes such programs. A call that needs almost all of its computing time can end differently in two runs.

## Why a second stand-in

`tests/everypoint/rivet.c` also runs the server without Rivet, but it is made to break things. It adds tables and triggers of its own to the database, takes the clock from the computer, runs all calls of an actor at once and writes files. `standin.c` changes nothing in the database that the server would not, and has one call, one clock and one source of random numbers. The server's own files are the same in both, unchanged.

## Tests

`tools/blood.sh tests/everypoint/till.sh` builds a test actor in one old and ten new versions, then `python3 tests/everypoint/rehearse.py`. `rehearse.py planted` puts 29 mistakes into copies of the tool; each has to be noticed.
