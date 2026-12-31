# A call is stuck. Where is it?

`inside.py` reads a saved call and shows the functions it is in, with file and line, and the values it is sure of. It needs no running server and changes nothing.

It works only for a program that was built with `GUEST_SYMBOLS=1 ./build.sh` **before the call began**. If it was not, you hear so in one sentence.

## At night: three commands

You need the actor's saved calls in a SQLite file. If you can copy the actor's database, take the copy. If you can only ask it with SQL, ask for `SELECT id, due, hex(computer) FROM _frozen` and make a file of the answer:

```
sqlite3 copy.db "CREATE TABLE _frozen (id INTEGER PRIMARY KEY, due INTEGER, computer BLOB); INSERT INTO _frozen VALUES (ID, DUE, x'HEX')"
```

1. Which calls are there, and where does each one wait?

```
python3 tools/inside/inside.py copy.db
```

2. One of them, whole:

```
python3 tools/inside/inside.py copy.db 2725519000273313985
```

3. The same to send to somebody else, without the texts of your customers:

```
python3 tools/inside/inside.py copy.db 2725519000273313985 --hide-text
```

If the server has a key, the calls are sealed: put `FROZEN_KEY` into the environment first. Numbers are shown with `--hide-text` too, and so are the number of the call and the names in your program.

## What you see

```
$ python3 tools/inside/inside.py copy.db
_frozen  6215880155596892039  stuck.say  wall/stuck/stuck.blood:35

$ python3 tools/inside/inside.py copy.db 6215880155596892039
call 6215880155596892039 of _frozen (no seal, only a sum)
  What it waited for is there, and it goes on with that next.
  Program 724b7e330d562316, 0.2 ms of computing so far, 12024 bytes saved.
  wall_ready  runner/boot.S:105
  wall_door  runner/kernel.c:395
  inside.ask  wall/inside/door.blood:16
  inside.SqlRaw.run  wall/inside/raw.blood:153
  rivet.Query.exec  rivet/sql.blood:41
  stuck.say  wall/stuck/stuck.blood:35
      call: str = "two boxes of the very best green tea"
      place: str = "rounds 0"
      name: str = "total"
      value: str = "203"
  stuck.StuckLive.rounds  wall/stuck/stuck.blood:120
      input: Question = { text: "two boxes of the very best green tea", wait_ms: 150 }
      total: u64 = 203
      seen: Vec_u64 = [203]
      story: str = "so far, 203"
      i: u64 = 0
      step: u64 = 203
      place: str = "rounds 0"
  stuck_stuck.Stuck.dispatch  (made by the compiler)
  ...
```

This is the test actor `tests/everypoint/actor/stuck`, built with `--opt 0`: the method `rounds` is in its first round and waits for the database in `say`, at line 120.

The function that waits is at the top, and who called it is below. The first lines are the way out of the computer and Rivet's kit; look for the first file of your own. `(made by the compiler)` is code between your functions.

Files are named from the folder they were built in. Lines are those of the source at that build, so look at that commit.

## What "unknown" means

The reader shows a value only if it can say why it is right. Everything else is `unknown`, with the reason:

| It says | What that means |
|---|---|
| not kept while it waits | the program does not need the value any more, or can work it out again, so nobody wrote it down |
| the program does not need it any more, so its memory may hold something else | a text or a list after its last use. Its memory is given back then and can hold another text. The same is said of a list while a block works on it, as in `names.retain { ... }`: it is half changed then |
| it is empty, or what it held was moved away | both look the same |
| a view that is over: what it showed may have changed | a name for a part of another value, after its last use |
| optimised code, ... | the compiler's notes can name an older value here: the variable changes, or it is in memory that is not always up to date |
| the debug files do not say how this kind is stored | your own enums, optional structs, arrays, tuples: Blood's debug files give only their size |
| a kind that this reader does not take apart | maps, bytes, parts of other values |

**Build with `GUEST_OPT=0` if you can.** In the test actor, over all its saves, the reader is sure of 29,706 of 36,254 values with `--opt 0` and of 2,947 of 25,568 with `--opt 3`; none that it showed was wrong. In optimised code you get the functions and lines, whole numbers that never change, and what a function was given by its caller. A saved call of the test actor has about 12 KB in place of 8.

Some variables are not in the list at all: Blood's debug files do not name them. And a value is what the variable held at the save. A variable that the function does not use any more keeps its last value.

What the reader knows about texts, lists and optionals holds for Blood 0.0.23. For another version they are all unknown, until somebody adds it to `KNOWN` in `stack.py` and `tests/everypoint/inside.py` passes with it. If a program has an enum of its own that is called `Option_u64` or like another optional number, it is read as that.

## A call that crashed

With a table `_frozen_crashed` the list has those calls too. You see their **last save before the crash**, not the place of the crash: the call went on from there and failed somewhere later.

## When it refuses

One sentence and exit code 1. In this order: the seal or the sum, the image number, the SHA-256 of the debug files, and only then the content.

- **The seal cannot be checked.** `--unverified` reads the call all the same, and every line of the answer begins with `UNVERIFIED`. Do not believe such a value just because it looks right. A seal that is wrong under a key that you have is always refused.
- **There are no debug files of its program.** Look for the folder of the build in which the call began, and name it with `--debug FOLDER`. A new build with the same source does not help if anything else was different.
- **The database is cut off or damaged.** Copy it again, together with the files that end in `-wal` and `-journal`.

A call without a seal has only a sum, which anybody can make who can write to the database. The first line says which of the two it is.

## Other options

`--all` shows the values of library functions too. `--json` is for programs; whole numbers from 2^53 on are texts there. `python3 tools/inside/inside.py --help` has the list.

A call that was saved as named values (`FROZEN_FRAMES`, [docs/frames.md](../../docs/frames.md)) is listed with its size only. No released Blood says which value is which.

## How it is made

| File | What it does |
|---|---|
| `keep.py`, `start.c` | fill the folder of a build: the program, its memory at the start, and from the source which variables a function changes, lends or gives to a block |
| `saved.py` | judges the row, and takes it apart |
| `program.py` | judges the debug files, and reads them with the llvm tools |
| `stack.py` | puts the memory together, walks the stack, finds and reads the values |
| `uses.py` | proves that a text or a list still belongs to its variable |
| `inside.py` | the command |

`tests/everypoint/inside.py` compares it with what a program itself says about its values, at every save of nine methods.
