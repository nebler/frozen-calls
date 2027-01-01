# The runner

`server.files` lists what the server is made of. No file here depends on Rivet's library except through `rivetkit.h`.

| File | What it does |
|---|---|
| `server.c` | reads the image and the settings, connects to Rivet, and turns the wheel. No decisions |
| `processes.c` | one server process per core: starts them, starts one again that died, stops them together |
| `dispatch.c` | Rivet's events, the computers' requests, and carrying out what `step.c` decides |
| `step.c` | what a call does next after each answer or failure of the storage. No clock, input or output |
| `store.c` | the SQL: saving a call, reading it back, recording how it ended |
| `admin.c` | the list of an actor's saved calls, and ending one of them (`docs/saved-calls.md`), and which programs they need |
| `effect.c` | the number of a request that leaves the actor, and sending it (`docs/effects.md`) |
| `http.c` | outbound HTTP requests from inside a call (`FROZEN_HTTP=1`), with deterministic `Idempotency-Key` headers |
| `plan.c` | a call that is planned for later, and when the repeating job has to fire for it |
| `row.c` | a saved call as bytes, its sum or its seal (`seal.c`), and the checks when it is read |
| `owner.c` | which actor in which namespace this is, as Rivet says |
| `life.c` | actors and calls in memory, from first to last |
| `queue.c` | who runs next, and who may ask the database next. Knows no clock |
| `example.c` | a call that waits, held as what makes it different from an example of its actor (`FROZEN_EXAMPLES`) |
| `query.c` | finds what a saved call may not ask of the database connection ("The connection", below) |
| `answer.c`, `codec.c` | what goes back into a computer; reading and writing it |
| `clock.c`, `settings.c` | the two clocks; the limits |
| `../calls/` | calls with a number of their caller: one recorded answer for as many requests as you like |
| `wall.c`, `kernel.c`, `boot.S`, `link.ld` | the computers |
| `memory.h` | memory that a call gives back is used again, for `GIVE_BACK=1` (`docs/memory.md`) |

## Settings

A value that is not a number in the allowed range stops the server at its start.

| Name | Usual | What a call over it gets |
|---|---|---|
| `FROZEN_PROFILE` | none (`default`) | `durable`: enables the recommended durability settings together (`DURABLE=1`, `FROZEN_EFFECTS=1`, `FROZEN_PLANS=1`, `FROZEN_JOIN_END=1`, `FROZEN_JOIN_WAIT=1`, `FROZEN_SKIP_READS=1`, `FROZEN_FRAMES=1`, `FROZEN_EXAMPLES=16`) and logs the active values at startup. Individual env flags still override the preset. In `build.sh`, `FROZEN_PROFILE=durable` also defaults `GIVE_BACK=1` |
| `DURABLE` | 0 | 1: every call is saved with each of its writes and before each wait, and goes on after its server has died. 0: only calls with a number of their caller are |
| `FROZEN_CPU_MS` | 1000 | `user.actor_crashed`. Counts over all servers the call runs on |
| `FROZEN_TURN_US` | 5000 | others get their turn first |
| `FROZEN_MAX_WAIT_MS` | 3600000 | `wall.wait_too_long`: the call ends |
| `FROZEN_ACTOR_CALLS` | 10000 | `wall.too_many_calls`. Whoever waits for a numbered call counts too ([calls/README.md](../calls/README.md), "Who waits") |
| `FROZEN_ACTOR_BYTES` | 268435456 | `wall.too_much_memory`: a new call is refused while the actor's calls hold more. Those with a number of their caller count with their input and their row too, about 9 KB for a small one whose caller waits, with `FROZEN_EXAMPLES` about 3 KB ([calls/README.md](../calls/README.md), "Who waits") |
| `FROZEN_ALARM_STORED` | 0 | 1: no new call starts before the engine has said that it has the alarm of the repeating job. Without it a server that dies right after an actor's first save can leave the call stranded (`lab/wake-up.md`, "The gap that is left"). Needs Rivet's library with `lab/patches/rivet-alarm-stored.patch` |
| `FROZEN_WAKE_MS` | 15000 | how often Rivet wakes an actor with saved calls, if its server died and nobody visits it. At least 5000 |
| `FROZEN_SLEEP_REMOVES_JOB` | 0 | 1: an actor that goes to sleep with nothing saved removes its wake-up job, so it is not started once more for nothing. Off, because Rivet confirms a new job before its engine has the alarm: a server that dies in between strands the call, and each removal opens that gap once more (`lab/wake-up.md`) |
| `FROZEN_WATCHER` | 0 | 1: an actor accepts a call with a number only when the watcher of its pool knows it, so that no saved call is left lying ([calls/README.md](../calls/README.md)). Needs `FROZEN_KEY` and libcurl; otherwise it stays off and the server says why |
| `FROZEN_ASKS` | 0 | 1: a call with a number can ask other actors. Needs the same |
| `FROZEN_ASK_MS` | 3600000 | how long a call waits for another actor when its program names no deadline. Then it gets `call.deadline` |
| `FROZEN_HTTP` | 0 | 1: a call can make outbound HTTP requests through `inside.Http` (door 29). Needs libcurl; otherwise it stays off and the server says why. Every request automatically gets a deterministic `Idempotency-Key` header saved in `_frozen` before the request is sent, and the call stays frozen while waiting for the response. Without it, requests fail cleanly with `wall.not_offered` |
| `FROZEN_HTTP_ALLOW` | none | optional comma-separated list of allowed hosts for `FROZEN_HTTP=1` (e.g. `127.0.0.1,localhost,*.example.com` or `*`). Disallowed hosts fail with `wall.http_denied`. Unset allows any `http://` or `https://` host |
| `FROZEN_HTTP_TIMEOUT_MS` | 30000 | default and maximum timeout (100 to 300000 ms) for an outbound HTTP request |
| `FROZEN_CALL_MEMORY_KB` | 0 | minimum per-call private working memory in KiB (0: use the image's built-in ceiling; up to 16384 KiB). When larger than the image's built-in memory, extends the heap ceiling at boot without rebuilding |
| `FROZEN_FINISH_MS` | 6000 | when an actor has to leave this server, calls that are busy, or whose wait ends in that time, may go on for so long. A longer time gives more callers their answer, a shorter one empties the server sooner. Then each is handed on after its next save, and its caller hears `wall.unknown` |
| `FROZEN_LEAVE_MS` | 60000 | when Rivet does not end a server that was told to stop, it ends itself after this time |
| `FROZEN_PROCESSES` | 1 | server processes side by side. They share nothing; Rivet gives every actor to one of them. All limits here count per process or per actor |
| `FROZEN_IMAGES` | none | the folder with the program images of all builds. Every server that can get an actor has to see the same one. Without it a saved call waits for a server of its own build |
| `FROZEN_EFFECTS` | 0 | 1: an event that a call sends has a number of its own and is saved before it is sent, so an attempt that is repeated after a crash can be recognised (`docs/effects.md`). One more commit for each event, and one more argument at its end. Rows with such a request are continued with either value. For calls with a number of their caller see [calls/README.md](../calls/README.md) |
| `FROZEN_JOIN_END` | 0 | 1: a saved call that only answers after its last write, or waits for up to 100 ms first, ends in the commit of that write: one commit less (`docs/ending.md`). 0: with a commit of its own |
| `FROZEN_JOIN_WAIT` | 0 | 1: a saved call that waits for more than 100 ms right after a write is saved at that wait in the commit of the write: one commit less (`docs/join-wait.md`). After a restart, a move or a lost reply such a wait can end earlier than its time counted from the write's confirmation, by about the time of that commit. Also for calls with a number of their caller (`docs/join-wait-numbered.md`) |
| `FROZEN_SKIP_READS` | 0 | 1: a saved call is not saved again after a plain `SELECT`: one commit less for each. After a stop it reads again. At most 64 reads or a second go by without a save ([docs/skip-reads.md](../docs/skip-reads.md)). Needs `FROZEN_EFFECTS=1`; without it the server does not start |
| `FROZEN_PLANS` | 0 | 1: a call can plan another one for later (`docs/effects.md`). |
| `FROZEN_SLOW_WAKE_MS` | 600000 | the longest period of the repeating job while no call is open and planned calls wait for their time |
| `FROZEN_FRAMES` | 0 | 1: where a program offers a frame of a few bytes, the call is saved as that and not as changed memory (`docs/frames.md`). Saved calls of both kinds are continued with either value. This holds for calls with a number of their caller too |
| `FROZEN_KEY` | none | the secret of this namespace, 64 hex digits, or up to four of them with commas between: every saved call gets a seal that only somebody with the secret can make (`docs/seal.md`). The first one seals, all are accepted. Without it a row has only a sum against accidents, and the server says so when it starts. It is also the secret for messages between servers, so every server needs the same one |
| `FROZEN_UNSEALED` | 0 | 1, together with a key: saved calls without a seal are still continued. Only while a key is introduced |
| `FROZEN_EXAMPLES` | 0 | so many waiting calls of an actor, 64 at most, are kept as examples: another call that waits for more than 100 ms is held in memory only as what makes it different from one of them, usually much less when it waits at the same place of the program. The server's own record of such a call becomes small too, unless the call has a number of its caller. Nothing changes in what is saved. Examples and differences count for `FROZEN_ACTOR_BYTES`. 0: every call keeps its whole memory and record |
| `FROZEN_LOCK_PAGES` | 0 | 1: the processor lets a call only read a page of its memory until it first writes there, and the server does not look at pages without a write. A call gets cheaper ([docs/computer.md](../docs/computer.md)). Off, because a Mac that ran our tests with it reset itself once and the cause is not known |
| `FROZEN_PAGE` | 500 | saved calls that are read at once when an actor starts |
| `FROZEN_ADMIN` | 0 | 1: whoever has `FROZEN_KEY` can list an actor's saved calls and end one of them, with `tools/saved.py` ([docs/saved-calls.md](../docs/saved-calls.md)). Needs the key; without it the list stays off and the server says so. Saved calls then also say when they came and when they were saved, in one more column. No more commits. With `FROZEN_IMAGES` the server also says in that folder every minute that its program runs, so that `tools/programs.py` can tell which old programs nobody needs. Set it on all servers |
| `FROZEN_CRASHED` | 0 | so many calls that crashed, 100 at most, keep their last saved row in each actor, in `_frozen_crashed`, and the record of a crash says what Blood says of it. **That row is a copy of the program's memory and can hold secrets**: who can read it and how long it stays is in [docs/saved-calls.md](../docs/saved-calls.md). Not for calls with a number |
| `FROZEN_CRASHED_KEEP_MS` | 7 days with `FROZEN_CRASHED`, else 0 | they go after this time, when the actor is awake anyway. 0: no limit |
| `FROZEN_FAILED_KEEP_MS` | 0 | the same for the lines of `_frozen_failed`. 0: they stay for ever |
| `FROZEN_FAILED_MOST` | 0 | so many of these lines stay in each actor, the newest. 0: all |
| `FROZEN_SAVE_BYTES` | 0 | the most bytes that a saved call may have, with or without a number. One that would need more ends with `wall.save_too_large`, and the write of that step is undone. One that was larger already when this server read it goes on ([docs/saved-calls.md](../docs/saved-calls.md)). 0: no limit |
| `FROZEN_SAVE_WARN_BYTES` | 0 | from so many bytes on the log says how large a saved call is, at most once a second. 0: never |

The memory of one computer is part of the image (`HEAP` / `STACK` in `build.sh` and `link.ld`) and can also be raised at runtime with `FROZEN_CALL_MEMORY_KB`: `wall.out_of_memory`.

## Smaller and larger computers

Two build choices of `build.sh` shrink computers, and `GUEST_HEAP` / `GUEST_STACK` / `HEAPS` / `FROZEN_CALL_MEMORY_KB` grow them beyond the default 128 KiB heap (up to 16 MiB per call). All are off unless you set them.

**`GUEST_OPT=z ./build.sh`** builds the programs for size. Memory that all calls of a program share, on Blood 0.0.23:

| Program | as before | `GUEST_OPT=z` |
|---|---|---|
| `counter` | 384 KiB | 256 KiB |
| `waiter` | 432 KiB | 288 KiB |
| the program of `tests/calls` | 480 KiB | 320 KiB |

The program then computes a little slower. What a call holds while it waits stays about the same.

**`HEAPS="waiter=0x8000" ./build.sh`** gives a program another heap, in bytes, here 32 KiB in place of 128. The computer's own memory goes from 272 to 176 KiB. The server looks through all of it when a call is written down or ends, so that gets a little faster too. It is a choice for **bounded calls** only:

- **Large pieces are never given back.** Blood uses pieces of up to about 4 KB again by itself. For larger ones `free` does nothing inside, and a buffer that grows is copied and leaves its old place behind, unless the program is built with `GIVE_BACK=1` (next section). So what has to fit is everything that a call allocates from its start to its end, over all its waits, not what it holds at one time.
- A call is bounded when its input, the answers of the database, and the number of rounds of its loops all have a limit that you know. A loop over rows or messages without a limit is not bounded.
- As a measure: `order` of `packages/waiter`, two writes and a wait, takes 7 KB with a short text, 9 KB with 100 letters, 23 KB with 1,000 and 37 KB with 2,000, most of it copies of the text. One request may have 64 KB, which a heap of 32 KiB can never take.

A call that needs more ends as it does today: its caller hears `wall.out_of_memory`, what it has written before stays, and other calls go on.

Either choice makes another program of it, as any new build does. Calls that are saved go on in the image that they began in, so keep the old one (`FROZEN_IMAGES`).

## Long loops

A call that waits, works a little and waits again keeps the same 128 KB until it ends. Measured with an actor that sends and reads a text in each round and keeps 200 bytes ([docs/memory.md](../docs/memory.md)):

| Text in a round | As it is | Row at a wait after 100 rounds | `GIVE_BACK=1` | Row at a wait after 100 rounds |
|---|---|---|---|---|
| 100 bytes | 10,000 rounds and no end | 10.5 KB | 10,000 rounds and no end | 5.9 KB |
| 1,000 | the same | 23.2 KB | the same | 5.9 KB |
| 3,000 | the same | 52.3 KB | the same | 5.9 KB |
| 4,000 | `wall.out_of_memory` after 6 rounds | | the same | 5.9 KB |
| 10,000 | after 1 round | | the same | 5.9 KB |

**`GIVE_BACK=1 ./build.sh`** builds programs that use memory again which the call has given back, and fill it with zeros: it costs nothing in the row then, and old text does not lie in the actor's database. It is off unless you set it. It costs about 2 µs of computing in a short call, whose row does not get smaller.

**As an author:** Blood gives a value back at its last use. Without the switch keep each text in a long loop below 4,000 bytes. With it, what is in use at one time has to fit: a round can send and read back about 16,000 bytes. Either way everything that is still needed after a wait is saved each time, so keep a summary and not the conversation, and build a long text in one buffer (`std.bytes.Bytes`), not with `"$text $word"`.

**When you deploy it:** it is another program, as any new build. Saved calls go on in their old image and in the old way, so set `FROZEN_IMAGES` first. The server and the form of a row do not change.

## Looking into a call that waits

**`GUEST_SYMBOLS=1 ./build.sh`**, off unless you set it, keeps what [tools/inside](../tools/inside/README.md) needs to show where a saved call waits and with which values: for each program a folder `build/debug/<image number>/` with the whole program, its memory at the start and a list with the SHA-256 of each file. The program that the servers get is the same one without the names. `build.sh` works out both numbers and stops if they differ.

- **A program that is built with this has another image number than one that is built without.** Blood writes slightly different code then. For calls that sleep already this is a deploy like any other: they go on in the image that they began in, so keep the old one (`FROZEN_IMAGES`). There are no debug files for those calls. Building again with this switch does not make them, because that gives another number.
- So decide it before calls begin, and keep the folder of each build for as long as a call of it can wait. It holds your program and its names: keep it where your source is, not where the images are.
- With `GUEST_OPT=0` as well the reader can show many more values, and the program is slower and its saved calls are larger.

## What a caller can hear from the runner

| Error | Meaning |
|---|---|
| `wall.bad_error` | the call failed, and Rivet does not accept the text of its error. What it wrote before stays |
| `wall.not_saved` | the storage or the call's computer failed, and nothing of this call was written |
| `wall.unknown` | the storage or the computers keep failing, or this server is stopping. The call may still finish, here or elsewhere |
| `wall.lost` | what was saved about the call is gone or damaged |
| `wall.too_large` | input, answer or database answer over 65,472 bytes |
| `wall.save_too_large` | saving the call would take more than `FROZEN_SAVE_BYTES`. The write of this step was undone, its earlier writes stay |
| `wall.use_returning`, `wall.no_transactions`, `wall.no_such_setting` | the program did not handle this error of its own statement: a saved call cannot use it ("The connection", below) |

**Who hears the text of an error.** The program hears the code and the whole text, with what to do instead. If the program does not handle the error, the call ends with it. The caller of a call without a number then gets the code, but Rivet replaces the text by "An internal error occurred". With a number the caller gets both, also when it asks again (run on the engine, [RESULTS](../tests/real/RESULTS.md), section 31). So look for the advice in the program, not at the caller.

## The connection

All statements of an actor share one database connection, and so do the server's own: after every statement of a saved call it writes the call's place, in one transaction with the statement. After a stop or a move the connection is new. So a saved call cannot rely on what SQLite keeps for the connection and not in the database. Without saving no statement is refused, only the kit's `rivet.transaction`.

| What | In a saved call | A wrong use |
|---|---|---|
| `last_insert_rowid()` | it would be the server's row after a call's first save, or after another call is accepted | **loud**: `wall.use_returning` |
| `changes()` | it would always be 1 | **loud**, the same |
| `total_changes()` | it would count the server's writes too | **loud**, the same |
| These three inside a view or a column's default | not found in the text of the statement that reads it | **silent**, see Known problems in the [README](../README.md) |
| These three inside a trigger | they speak of the trigger's own statements | works |
| `BEGIN`, `COMMIT`, `END`, `ROLLBACK`, `SAVEPOINT`, `RELEASE` | they would end the server's transaction. A `ROLLBACK` would undo nothing, because the writes before it are saved. **Also refused without saving:** the actor's other calls write on the same connection, so their writes, and the end of a call with a number, would be undone with it | **loud**: `wall.no_transactions` |
| `rivet.transaction() { ... }`, the kit's own way | not offered in any call, **also without saving**: the server carries out each statement by itself. Nothing in the braces runs. Put what belongs together into one statement, with `RETURNING` for its result, or write statements that each leave the data right, because the call can end between two of them | **loud**: `wall.no_transactions` |
| `PRAGMA foreign_keys = ...` | SQLite ignores it inside a transaction. Foreign keys **are enforced**, for saved, numbered and unsaved calls (confirmed on Rivet's engine; the library is built with `SQLITE_DEFAULT_FOREIGN_KEYS=1`). The program hears only `core.internal_error`, not which rule it broke. A saved call cannot change that, it can only read it | **loud**: `wall.no_such_setting` |
| `PRAGMA defer_foreign_keys = ...` | it would end with that one statement. `DEFERRABLE` in the table does not help either: every statement is checked at its own commit. The program then hears `wall.not_committed` (`docs/refused-commit.md`) | **loud**, the same |
| `PRAGMA query_only = ...` | the server could save nothing, and the whole actor would stop | **loud**, the same |
| Every other `PRAGMA` with a value, also an unknown one | it belongs to the connection, so a stop would lose it. SQLite itself says nothing about a name that it does not know | **loud**, the same |
| `PRAGMA user_version`, `application_id` with a value | kept in the database | works |
| `PRAGMA analysis_limit`, `busy_timeout`, `cache_size`, `mmap_size`, `threads` with a value | works. A stop brings back the usual one, which changes only the speed | works |
| A `PRAGMA` without a value, or one that asks about a table (`table_info(t)`) | | works |
| `sqlite_sequence`, numbers of `AUTOINCREMENT` | in the database, and no table of the server uses it | works |
| Temporary tables | not disturbed while the server lives, gone after a stop (inferred) | **loud** when a statement names a table that is gone; **silent** with `CREATE TEMP TABLE IF NOT EXISTS`, see Known problems |
| Temporary triggers | the same | **silent** after a stop, see Known problems |
| `VACUUM` | SQLite refuses it inside a transaction (ran in plain SQLite) | **loud**: SQLite's own error |
| `ATTACH` | Rivet's guarded connections refuse files (read). An attached memory database is gone after a stop | **loud** when a statement names it |
| A statement left unfinished | cannot happen: Rivet runs each to its end and closes it (read, `execute_single_statement`) | |

`query.c` finds these in the text, because Rivet's C interface does not offer SQLite's own knowledge of a statement. It reads the text as SQLite's tokenizer does. A function is the name with empty brackets behind it, which no text, column or table is, so there are no false hits. `querytest.c` compares it with SQLite's authorizer, which names what a statement calls, sets and ends: 372 statements for the functions, and 1,261 for transactions and every `PRAGMA` of that SQLite but one (`hard_heap_limit`), each in 17 ways of writing it, without a difference. That is the SQLite of macOS; with 3.46.1 on Linux, which knows fewer names, it was 372 and 1,125, also without one.

## What a program can reach

Every part of Rivet's kit that an actor can call, and what it does in here. A refusal is an error that the program hears, with what to do instead. Read in the kit at the commit of `setup.sh`; what is refused or has no effect is tested with an actor in Blood (`tests/everypoint/nosy.sh`, `faults.py "of the kit"`).

| In the kit | In here |
|---|---|
| `rivet.sql"..."` with `exec`, `all`, `one` | works, within the limits of "The connection" |
| `rivet.transaction() { ... }` | refused: `wall.no_transactions` |
| `Events.broadcast` | works. With `FROZEN_EFFECTS=1` an event has a number, so that a client can drop a second one |
| `Clock.sleep`, `Clock.now`, `Clock.wall` | work. A wait is saved |
| `Config.one_at_a_time` | works: the actor's calls take turns, each from its first step to its end, waits and changes of server included ([docs/turns.md](../docs/turns.md)). Servers before 31 December 2026 ignored it silently |
| a `u64` above 9,223,372,036,854,775,807 in a statement | refused as in the kit: `sql.integer_too_large`, because SQLite has no room for it. Servers before 31 December 2026 saved `NULL` instead, silently |
| `at(key).action(...)`, asking another actor | works behind a setting: `FROZEN_ASKS=1` and a key, and only from a call with a number. Otherwise refused: `wall.not_offered`. So are `with_params` and `with_input` |
| `after`, `at_time`: a call for later | works behind a setting: `FROZEN_PLANS=1`, from a saved call or one with a number. Otherwise refused: `wall.no_plans` |
| `background`: a call that starts now, beside this one | the same as `after(0)`. Unlike in the kit it is saved |
| `every`, `cron`: a repeating call | refused: `wall.not_offered`. Without `FROZEN_PLANS=1`: `wall.no_plans` |
| `Schedule.list`, `cancel`, `repeating`, `stop` | refused: `wall.not_offered` |
| `Connections`, `Conn`: the actor's own clients | refused: `wall.not_offered` |
| `Context.info`: the actor's id, name and key | works, also without saving. **The datacenter is always empty.** Rivet knows only the region that the machine of this server names itself (`RIVET_REGION`). A call can go on at another server, so the answer could change under it, and a program that decided by it would be wrong after a move |
| `Context.sleep`, `keep_awake`, `destroy` | refused: `wall.not_offered` |
| `Context.allow_sleep` | **has no effect.** In the kit it cannot fail, and it only gives back what `keep_awake` gave, which is refused |
| `Context.cancelled` | **always false**, also in a call with a number that somebody has cancelled with `_cancel`. Such a call is ended by the server, whatever the program asks |
| `Response.stream` | refused: `wall.not_offered` |
| `ActorRef.create_new`, `resolve`, `gateway_url`, `websocket_url`, `connect`, `events`, `fetch`, `fetch_stream`, `ClientSocket.open` | refused: `wall.not_offered` |
| `connection_state`, `connection_error`, `disconnect` of another actor | have no effect: there is never a connection |
| `Sockets`, the actor's WebSockets | not there: a program that needs it does not compile for in here |

**What to do when you deploy this.** A newer server alone gives the errors for the actor's own doors. It also answers `Context.info`, for programs that are already built. A server before that refuses it, so let all servers be new before a program relies on it. The ones about other actors and `Response.stream` are part of the program (`packages/inside`), so rebuild the programs: until then `create_new`, `connect` and `events` still do nothing, in silence. A rebuilt program is a new build. With `FROZEN_IMAGES`, a folder that all servers see, it continues the calls of older ones on their own images. Without it, or when the image is missing, the call stays saved, as the next section says.

## Programs of older builds

A saved call names the image of its program, by the number that `wall.c` computes from its memory. With `FROZEN_IMAGES` a server leaves its own image in that folder before it takes any call, and does not start if it cannot. When it reads a saved call of another build it loads that image beside its own and continues the call on it (`images.c`). One process has one machine, and shows it the memory of one image at a time.

A file in the store is `<number>.image`: the letters, where the program lies, the ELF file, and a SHA-256 of all before. It is checked before anything in it runs, and its number is computed anew after loading. A file that is missing or damaged leaves the call where it is, with a line in the log. The repeating job looks again, so the call goes on once the right file is there. Whoever can write to the folder decides which programs run, inside the wall.

`tools/programs.py` counts which programs are still needed, and moves one out of the folder that nobody needs ([docs/saved-calls.md](../docs/saved-calls.md)). No server does that by itself. For it, a server with `FROZEN_ADMIN=1` also writes `<number>.<namespace>.names` into the folder, with the names of its actors, touches it every minute, and puts its own image back if that is gone.

Not there yet: a server keeps every image that it has loaded in memory until it ends, 0.8 to 1.4 MB each. A new call always starts on the server's own image. The server does not check that the tables still fit an old program either: try that before a deploy, on copies ([docs/deploy.md](../docs/deploy.md)).

**Before the first server seals rows or plans calls** (`FROZEN_KEY`, `FROZEN_PLANS`), every server has to run at least the build with the rule that a row it cannot judge stays as it is. After that, do not go back below that build: an older server ends the sealed calls and the planned calls that it meets as damaged, and that is for good. Going back to a build that has the rule is safe: such calls wait there until a newer server has the actor again.

## In the actor's database

`_frozen` holds the saved calls. Each names its namespace, actor, number and time, so that a copy of the database, or a row in another's place, is not continued. A refused row gets one line in the log. One that somebody else can continue (`other_namespace`, `other_actor`, `other_build`, `other_layout`, `other_key`, `no_seal`), or whose form this build does not know (`format`, `other_stage`, `other_request`), stays as it is: it is not run, not changed and not ended, and it keeps the actor's job. A damaged one, of a form that is known here but whose check fails, ends as the recorded failure `wall.damaged`, with what is wrong as the message; its earlier writes stay. The last 8 bytes are a sum over the rest, against mistakes and failing disks. With `FROZEN_KEY` there are 40 bytes of a seal instead, also against somebody who can write to the database. Everything else is checked too. `_frozen_failed` (`id`, `at`, `code`, `message`) holds the calls that failed after they had written or saved something. Nothing deletes from it unless `FROZEN_FAILED_KEEP_MS` or `FROZEN_FAILED_MOST` says so. `_frozen_crashed` (`id`, `at`, `computer`) is there only with `FROZEN_CRASHED`: the last rows of crashed calls, for whoever wants to know why. No server reads it as calls. With `FROZEN_ADMIN=1` `_frozen` has one more column, `noted`; older servers leave it alone. With `FROZEN_SAVE_BYTES` a call that would be saved with more bytes ends, and the write of that step is undone.

Rivet starts the actors of a dead server only when something wakes them. So there is a repeating job `_frozen`, made before an actor reads its saved calls, or before the first call with a number is accepted. When the job fires and nothing is saved, it is removed, and the next call puts it back before it starts. The action name `_frozen` belongs to the runner, and only the job can call it: a request from outside with that name goes to the program, which does not have it. A row of another build, format, frame layout or key keeps the job; a row of another actor does not. So an actor that was used is started once more, to remove its job, unless `FROZEN_SLEEP_REMOVES_JOB` is 1. A job that cannot be removed, for example because the actor is already closing, fires once more and is removed then.

## Stopping a server

SIGTERM asks, a second one ends it at once. Rivet then tells every actor to leave, and starts it elsewhere by itself. An actor leaves as soon as all its calls are saved and wait for longer than `FROZEN_FINISH_MS`; `settled` in `dispatch.c` decides that. Calls that are not saved yet hold it until they end or save something, at most until Rivet cuts them off. Nothing is handed on while the storage still owes it an answer, so an actor that has left writes nothing more. The server ends at `RK_REGISTRY_SERVE_ENDED`. `RK_REGISTRY_SHUTDOWN_DONE` comes at once and only says that the actors were told.

## Tests

`tests/everypoint/build.sh`, then `run.py` (a stop at every moment), `faults.py` (one fault at a time), `admin.py` (what an operator can do, crashed calls, the limits; some of it next to an older server, which `older.sh` builds), `programs.py` (which old programs are needed, and removing one), `large.py` (the size limit), `turns.py` (actors whose calls take turns, and numbers that are too large) and `mutants.py` (puts every mistake back; each must be noticed). `looper.sh` and then `memory.py`: long loops and the memory in them. On a real engine: `turns_engine.py` (calls that take turns), `operators.py` (what an operator can do, a count against the truth, and a deploy that switches it on and back), `unvisited.py` (the server is killed), `leaving.py` (it is told to stop) `resting.py` (nothing starts an actor whose calls have ended) and `deploy.py` (two deploys while calls wait).

`stuck.sh`, then `inside.py`: the reader of saved calls ([tools/inside](../tools/inside/README.md)) against what the program itself says, and `inside.py planted` with a mistake in the reader.

`till.sh`, then `rehearse.py`: the rehearsal of a deploy ([tools/rehearse](../tools/rehearse/README.md)) against ten new versions of an actor, and `rehearse.py planted` with a mistake in the tool.
