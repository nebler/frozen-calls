# Frozen calls: a tiny computer for every call

An experiment: every call of a [Rivet](https://github.com/rivet-dev/rivet) actor written in [Blood](https://github.com/anomalyco/blood) runs in a tiny computer of its own. It has its own memory and registers and no operating system, and the processor keeps it apart from every other call. The actor code is ordinary Blood code for Rivet's kit.

On an Apple Silicon Mac a server process makes one virtual machine when it starts and gives it to one call after the other. Every call begins with the same fresh memory, and between two calls the machine is put back. What that costs, measured on 2026-12-28 on an M4 Pro in low power mode that was not idle, in five rounds, without Rivet's engine and with a program that answers in place of the database:

| | |
|---|---|
| One call of Rivet's counter, in a computer of its own | 11.4 µs, of which 4.0 µs are the program's own work. 15.8 µs when the call is written down at its statement, as saving needs it |
| Making the virtual machine | 0.95 ms, once for each server process, not for each call |
| A call that divides by zero | costs that one call (7.9 µs). Of 20,000 calls in one virtual machine 2,000 crashed this way, and the other 18,000 answers were right |
| Memory of a computer | 272 KiB of its own, and 432 KiB of code that all calls share |
| A call that waits | has no computer. The server keeps what the call changed: 6,824 bytes for a short one, or 334 bytes with `FROZEN_EXAMPLES=8` when many calls wait at the same place |
| Calls a second with one server process | 37,100 (36,500 to 37,400 in the five rounds), or 20,300 with every call saved; the database was a stand-in in memory |
| The same with four server processes | 138,000 (137,000 to 144,000), or 76,700 with every call saved |

Beside WebAssembly, on the same Mac: the same counter written in C took 9.4 µs in a computer of its own and 10.0 µs in a fresh instance of Wasmtime 52.0.1 from a pool; the counter in Blood took 11.4 µs. So the two walls cost about the same here. Most of Wasmtime's time went into making and dropping the instance, which on macOS means calls to the system. Linux was not measured, a call that computes for longer pays these costs only once, and Wasmtime runs on systems and for programs that this experiment does not.

One setting makes a call cheaper and is off: with `FROZEN_LOCK_PAGES=1` the processor lets a call only read a page of its memory until it first writes there, and the server does not look at the other pages. On 2026-12-27, with an earlier version and under more load, the counter then took 7.3 µs against 11.0 µs without the setting. A Mac that ran our tests with it reset itself once. The cause is not known, so the setting is off and that number comes with this warning.

These numbers include what a hostile program made necessary: before every computer the processor forgets the address translations and keys of the call before ([Known problems](#known-problems)). That costs about 0.85 µs for each start of a computer.

[docs/computer.md](docs/computer.md) has the method, every round, the comparison and what the numbers leave out. These are the costs of the computer alone: through Rivet's engine a call takes milliseconds ([Results](#results)), and there the engine and the database decide the speed. `build/bin/hello` shows one such computer at work right after the build ([Run it](#run-it)), and [demo/every-point/](demo/every-point/) shows a million of them ([Demo](#demo)).

**What so small a computer makes possible.** When a call waits, it is frozen: only the memory it changed is kept, and no thread is held. That frozen call can be saved in the actor's own database as a row of about 5 to 7 KB, so it survives the server being killed and continues right after its last saved write or wait. The code isn't split into steps, and it doesn't know that it was frozen, with one exception: a few statements that depend on the database connection are refused ([Limits](#limits)).

This isn't an official Rivet or Blood project. It is a prototype for Apple Silicon Macs and has not been security-tested. Run only your own code in it, and read [Known problems](#known-problems) first.

## What happens to one call

1. The call gets a computer of its own: memory that no other call can see, isolated by the processor (Apple's Hypervisor framework). There is one virtual machine per server process. It is reset between calls and given the memory of the call that goes on, so no virtual machine is created per call. A call whose answer comes before anyone else runs finds everything still in place.
2. It can reach the outside only by asking for something: a database request, an event, the time, or to wait.
3. While it waits, only the memory that changed since the computer started is kept. No thread is held.
4. With `DURABLE=1`, each database write and the frozen call are saved in one transaction. After a crash the call continues right after its last write.

## Results

Measured on 2026-12-23 on an M4 Pro with Blood 0.0.19 and a local Rivet engine 3.1.4. "Rivet's kit" is the draft in [rivet#6112](https://github.com/rivet-dev/rivet/pull/6112) at commit `cfa0e60`, with a small change so it links on macOS.

| Test | Rivet's kit | Here |
|---|---|---|
| 2,000 orders (write, wait up to 6 s, write) while the server is killed 6 times | 439 of 1,301 started orders stopped halfway | 0 of 1,459, none written twice |
| 3,000 calls that each wait 10 s | 432 answered, the rest refused | 3,000 answered, on one thread |
| One actor divides by zero | the whole process exits; the neighbour's next answer took 18 to 20 s | only that call fails; the neighbour answered in 14 ms |
| One actor loops forever | keeps using a full core | stopped after 1 s of computing |
| Median time of a normal call through the engine | 5.02 ms | 5.02 ms with saving on |

Rivet's kit doesn't promise to continue calls after a crash, and it limits running calls on purpose. The table shows what freezing adds, not faults in the kit. The 18 to 20 s may depend on local engine settings.

Read the first row with two cautions. No order stopped halfway, but 1,082 of the 2,000 callers still got an error, because a caller loses its connection when the server is killed (1,138 with Rivet's kit). And the crash row and the kill row were measured on two different servers: `all-walled` does not save calls, `server` does.

The last row was measured before a saved call's end was committed ahead of the answer. That adds one database round trip to every saved call, so 5.02 ms no longer holds with saving on. It has not been measured again.

The kit has changed since commit `cfa0e60`, and Blood and the engine have newer versions. These numbers have not been measured again.

Without Rivet, with a stand-in database: 1,000,000 calls frozen at the same time all finished correctly. That test adds up the memory it keeps (3.8 GB) and does not measure the process. Measured later at 100,000 and 500,000 calls, the process used 4,356 bytes per frozen call, which would be about 4.4 GB for a million. 100,000 frozen calls also continued in a different process.

## Demo

[demo/every-point/](demo/every-point/) is the computer itself: a picture of 1,000,000 points in which every point is one call of a Blood actor in a tiny computer of its own. The words in the picture are made of calls that go wrong on purpose: 21,200 divide by zero, 8,330 ask for memory until there is none, and 1,450 compute for ever and are stopped after 5 ms. Each costs its own point and nothing else.

![A recorded run: the points appear as the calls are answered, and three words form from the calls that fail](demo/every-point/film.gif)

In five runs on one Mac the million points took a median of 5.0 s (5.0 to 8.1 s), which is 199,000 calls a second with four server processes (M4 Pro, on battery, low power mode off, load 7.2 to 8.3; the costs at the top of this page were measured in low power mode and with another program, so the two are not to be compared). In every run the program checked it at the end: 969,020 points equal to a control that an ordinary program computed, none wrong, and exactly the marked points failed, each with its own reason; 1,000,000 fresh computers came from 4 virtual machines; and the computer's memory, compared with a fresh one's after every failed point and every 64th other (46,098 times), was never different. Rivet's engine and a network are not in it, the database is a stand-in in memory, and the faults are bugs in our own code, not an attack. The film is a recording of one real run at its own speed (6.45 s, in low power mode), drawn by a script from that run's records ([demo/every-point/](demo/every-point/README.md)).

The three demos below are about what such a computer makes possible: a call that is frozen, saved and continued.

[demo/still-here/](demo/still-here/) turns a picture into 3,072 dots. Each dot is one Blood call that waits in the middle of its function, with its brightness and its place only in local variables; the calls run as 48 actors on Rivet's engine. The actor server is killed with SIGKILL and a fresh one started. In three runs all 3,072 saved calls came back each time and 3,071 dots matched the picture; the one dot that was clicked had been marked to divide by zero, and only that call crashed. With the saved calls deleted before the kill, none came back and the picture stayed noise. Every original caller got an error after the kill. Measured on 2026-12-25 with a generated test picture on one Mac (Rivet 3.1.4, Blood 0.0.19); the page was not yet checked in a browser.

[demo/one-line/](demo/one-line/) is one Blood function that draws one unbroken line of 3,072 points through a picture, with its position only in local variables. It starts on one server process; that process is killed somewhere in the line, and a second server continues the same call from the same point in another colour. In 20 runs, ten in each direction, with the kill between point 67 and point 2,587, the finished line matched an uninterrupted control point for point, and the saved call was loaded once each time. With the saved call deleted at point 947 the line stayed at 947 points. Both servers ran on one Mac against one engine (Rivet 3.1.4, Blood 0.0.19). It also ran on two machines: with one server on a Mac behind Apple's Hypervisor and the other, with the engine, on a Linux server, the line was finished point for point in 20 of 20 runs, ten in each direction, with a gap of 14 to 20 s at the kill (shared machines, without the keeper). The Linux side ran behind the process wall, which is a test wall and not a security boundary.

With the keeper, which tells the engine that the killed process has ended after confirming that it has, the pause from the kill to the first confirmed point was a median of 4.4 s against 16.6 s without it, in ten pairs on one busy Mac ([demo/TIMINGS.md](demo/TIMINGS.md)). Across the two machines, with one server on the Mac and the other with the engine on Linux, 20 of 20 kills with the keeper's notice ended with the whole line, ten in each direction: the pause was a median of 3.6 s from the Mac to Linux and 5.3 s the other way, against 15.0 and 17.4 s without the notice. In two of the 20 the notice did not help (14.8 and 15.5 s); the cause is not confirmed yet ([demo/TIMINGS.md](demo/TIMINGS.md)). Both ends were kills of a process on machines that stayed up. The ten timing pairs used the default hatch of 6,144 points. The earlier 20 runs on one Mac and 20 across machines used the 3,072-point pen.

[demo/lights-out/](demo/lights-out/) has five server processes on one Mac drawing 2,000 short lines, each line one Blood call that writes two points, waits and writes two more. Each segment takes the colour of the process that saved its end. Four of the five processes are killed one after the other in a seeded order. The surviving processes finish the lines in groups, and the last process finishes the final 500; old marks keep their colours, so a line that changes colour is a call that changed its server in the middle. In 20 distinct orders of stopping, all 2,000 lines and 8,000 points matched an uninterrupted control, every stopped process handed work to another, and all four came back as fresh processes and drew new lines. One more try did not count: under load, eight lines had ended before the first kill. Engine and database stayed up on the same Mac, so this shows the death of processes and not of a machine (Rivet 3.1.4, Blood 0.0.19).

[demo/SCRIPT.md](demo/SCRIPT.md) has the notes for filming the three demos in one take each.

## A smaller saved call (experimental, off by default)

With `FROZEN_FRAMES=1` a call can be saved as the function's own live values in place of the memory it changed: a few hundred bytes against 5 to 7 KB, and such a row can continue on a machine with another kind of wall. It needs a Blood compiler that splits a function at a wait, which no released Blood does; the split programs used in the tests were made with a compiler changed by the small patches in [patches/blood/](patches/blood/) (experiments, not sent to Blood's developers), through an adapter written for each method. The built programs themselves are not in this repository. So today this is a part of the server and its tests, not something you can use for your own actor. [docs/frames.md](docs/frames.md) describes it.

What ran: on Rivet's engine, kills at 43 points with a second server taking over, 170 calls accepted and 170 ended once; four builds in a row with frames open, 16 of 16. On Linux behind the process wall, 15,750 stop stories in each save kind and 22,360 with a key, 0 wrong. The server gives a frame's stored answer only to the request that the frame names; anything else ends the call as `wall.damaged`.

Two things to know before switching it on. A change to how frames are checked or laid out ends every open frame call of an older image (the caller gets a failure, never a wrong result), so let such calls finish on the old server first; calls saved as memory are not affected. And with `FROZEN_KEY`, saved places of numbered calls are sealed too: one saved before the key was set waits until `FROZEN_UNSEALED=1` allows it.

Two more settings came with it, both off by default: `FROZEN_ALARM_STORED=1` waits until the engine has an actor's alarm before the first save (it needs a patch to Rivet's library, `lab/patches/rivet-alarm-stored.patch`; with it no kill at 43 points left a saved call without an alarm), and `FROZEN_EFFECTS=1` gives every broadcast a number that a repeat carries again.

## A shorter end of a saved call (off by default)

A saved call ends by deleting its row, and that takes a commit of its own. With `FROZEN_JOIN_END=1` the deletion goes into the commit of the call's last write. Before that commit a copy of the call runs ahead. If the copy gets to its answer and asks for nothing on the way but waits of at most 100 ms together, the write and the end are saved together. In every other case the call is saved as before. The caller still hears the answer only after the commit and after the waits.

**What it saves:** one commit for each call it applies to. Measured on 2026-12-25 (commit 4f596f3, one build with the setting off and on) with a call of three rounds of "write, wait 1 ms". The caller was a Node program; it, the server and Rivet's engine 3.1.5 shared one processor of a Linux ARM server that also had other work. The calls ran behind the process wall, which is a test wall. Mean times:

| | Off | On | |
|---|---:|---:|---:|
| commits for a call | 4 | 3 | |
| one call at a time | 23.00 ms | 19.87 ms | 13.6% less |
| 64 calls at a time, each to its own actor | 996.70 ms | 854.46 ms | 14.3% less |

What the setting does not touch (the same call without saving, and with Rivet's own kit) moved by at most 5.6% in the same runs.

**What it rests on:** when the storage does not say whether a commit happened, the server looks for the row; if it is gone, the call has ended. That is right only because a server that has lost an actor to another one cannot read the actor's data any more. We tested this on engines 3.1.4 and 3.1.5, where every such read failed (`tests/real/RESULTS.md` section 27). **Repeat the test for every other version of the engine before you switch the setting on:** `python3 tests/real/run.py 'owner-*' refused` ([docs/rivet-assumptions.md](docs/rivet-assumptions.md), number 2).

**What ran:** on engine 3.1.4, with the server killed around every commit of the call and another one taking over, 78 of 78 runs ended as they should, 41 of them with the setting on (Linux, process wall); 42 of 42 behind Apple's hypervisor on a Mac. A call that plans another one in its last write ran too, on Linux: with the reply to that commit lost, 24 of 24 planned calls started on time, half of them with the setting on; with the server killed before or after the commit, 12 of 12 ran once, at most 11.6 s late (`tests/real/RESULTS.md` section 22).

**What is not covered:**

- A call with exactly one write and no number keeps its second commit. Without it nobody could tell, after a doubtful commit, whether the write happened.
- A call with a number already ends in the commit of its last write if it answers right after it. If it waits in between, it keeps its extra commit.

[docs/ending.md](docs/ending.md) has the reasons, and [docs/ending-judged.md](docs/ending-judged.md) checks it against what we promise.

## A wait saved with the write before it (off by default)

A saved call that writes and then waits for more than 100 ms makes two commits. With `FROZEN_JOIN_WAIT=1` it makes one: the write's commit also holds the place at the wait. Only waits of at most 100 ms together may stand between the two. If the call does anything else there, such as reading the clock, it is saved as before. Calls with a number do the same ([docs/join-wait-numbered.md](docs/join-wait-numbered.md)); the measurement below is of a call without one.

**What it saves:** one commit for each such wait. Measured on 2026-12-26 (commit e203ad6, the shorter end on, one processor for caller, server and engine 3.1.5 on a Linux ARM server that also had other work, process wall) with a call of three rounds of "write, wait 150 ms", in one series:

| 64 calls at a time, each to its own actor | Off | On |
|---|---:|---:|
| commits for a call | 7 | 4 |
| calls per second | 42.87 | 64.73 |

One call at a time hardly gets faster: 475.04 ms without it, 471.82 ms with it.

**What changes for waits:** while the server lives, no wait is shorter than asked, counted from the confirmation of the write; after a kill, a move or a lost reply it can end earlier than that, by at most what saving the place and the commit took (6 to 432 ms in our runs on engine 3.1.4, up to 804 ms on a slow connection, `tests/real/RESULTS.md` section 32). **Leave the setting off if a full interval after a confirmed write matters**, for example for a rate limit. [docs/join-wait.md](docs/join-wait.md) has the rule and the reasons.

## A read without a commit (off by default)

A saved call is saved after every statement, also after one that only reads. With `FROZEN_SKIP_READS=1` a plain `SELECT` costs no commit: what was read is saved with the next write, wait, event or end. If the server stops before that, the call reads again, and may read something newer. Nobody has heard of the first answer by then. It needs `FROZEN_EFFECTS=1`, so that no event leaves on a read that was not saved.

The first statement of a call without a number is still saved, and so is one read after every 64, or after a second, so that a call that only reads gets on. On Rivet's engine, 64 calls at a time that read, write and wait three times took 1093 ms instead of 1342 and 5.4 commits instead of 7.5 each (with `FROZEN_JOIN_WAIT=1`; Linux, process wall, one CPU, shared machine); one call alone gained 7 ms of 484. [docs/skip-reads.md](docs/skip-reads.md) has the rule and the reasons.

## Calls for later, and a key (new, off by default)

**Planning a call.** With `FROZEN_PLANS=1` (and `DURABLE=1` for calls without a number) a call can plan another call of its own actor. The code is Rivet's own; the function needs `rivet.Schedule`:

```
let _ = Reminders.after(60_000).send(Reminder { text: "Stand up" })?
```

`at_time` plans for a time of day. The planned call is ordinary Blood code too: it can write, wait, be frozen, and plan the next one.

What is promised:

- **It is planned exactly if the step that plans it is saved.** The planned call is a row in the actor's database. That row and the planning call's new place in its code are one transaction. The writes before it have their own transactions and stay, as always.
- **It runs once, and never before its time** on the server's clock. If the server dies before the call's first save, the call starts again from the beginning, and nothing of the first try is left in the database. After that it continues like every saved call.
- **There is no upper limit on how late it starts.** An actor that is awake has a timer. A sleeping one, or one whose server died, is woken by a repeating job, and after a kill Rivet first has to give up on the server.

Planned calls that ran exactly once on Rivet's engine, and the latest start after the time:

| | Mac, Apple's hypervisor | Linux, process wall (a test wall) |
|---|---|---|
| planned 30 s ahead | 24 of 24, 0.08 s | 24 of 24, 0.04 s |
| 20 minutes ahead, the actor asleep in between; in one of two runs its server was killed half-way | not run with this version | 16 of 16, 0.26 s |
| 75 s ahead, the actor asleep, its server killed before the time | 12 of 12, 0.19 s | 12 of 12, 0.17 s |
| 12 calls for each of 4 actors, almost together | 96 of 96, 0.02 s | 96 of 96, 0.18 s |
| server killed at 25 points around the saves of both calls, three times each | 75 of 75, 16.3 s | 75 of 75, 18.5 s |
| server killed as the time comes, from 0.1 s before it to 1 s after it | 80 of 80, 20.0 s | 80 of 80, 15.7 s |

These runs are in [tests/real/RESULTS.md](tests/real/RESULTS.md), section 23: `main` bb43c74, engine 3.1.4. All scenarios gave the expected result, 114 of 114 on the Mac and 115 of 115 on Linux; so did the 39 that were run with `FROZEN_FRAMES=1`, on Linux only (the planned call there offers no frame, so it was saved as memory). Both machines had other work, so the times show the size and are no benchmark. The engine was set to give up on a server after 7 s; with its usual, longer time a start after a kill comes later (not run).

What is not there: repeating plans (`every`, `cron`; refused as `wall.not_offered`), listing or cancelling plans from a program, plans for another actor, and asking from outside what became of a planned call.

**The key.** Without one, a saved call carries a sum that finds accidents, and whoever can write to the database can change a saved call unnoticed. With `FROZEN_KEY` every saved call and every line in the table of calls gets a seal that only a server with the key can make. A changed one ends as damaged and is not continued. A server that does not have the right key leaves the row as it is.

Make a key with `openssl rand -hex 32` and give the same one to every server, from outside; it is never stored in a database. A new installation can start with it. If calls are already saved, go in this order, and let each step reach every server before the next:

1. Run this version or a newer one everywhere, still without a key.
2. Set `FROZEN_KEY` and `FROZEN_UNSEALED=1`. New rows are sealed, old ones still go on.
3. Take `FROZEN_UNSEALED` away when no row without a seal is needed any more: the old open calls have ended, and the answers kept for calls with a number (7 days) have expired, which an actor notices only when it runs again. Whoever asks for such an answer after this step hears "unknown". Until this step the seal protects nothing.

This order ran on Rivet's engine as it is written, with servers killed and with servers told to leave, and every call ran once (2 of 2 runs). So did one step back while sealed calls were open (they wait during that step) and replacing a key (none waited), 2 of 2 runs each. All on Linux behind the process wall, bb43c74, `tests/real/RESULTS.md` section 24.

[docs/seal.md](docs/seal.md) has the details, how to replace a key, and what a seal does not stop: somebody can still put back an older sealed row of the same call, delete a row, or change the actor's own tables. `FROZEN_KEY` is also needed for two other settings, `FROZEN_WATCHER` and `FROZEN_ASKS` ([calls/README.md](calls/README.md)); without it they stay off and the log says why.

**Read the rule about [going back to an older version](#known-problems) before you set either one.**

## Limits

- After a crash, or when its server is told to stop, the caller gets an error, even though the call finishes later. Only a call that was sent with a number can be asked for its answer later ([calls/README.md](calls/README.md)).
- "Exactly once" holds only for the actor's own database. Events and requests to other services can repeat.
- A frozen call only continues on the same build of the program. A new build leaves it saved and prints a message.
- A frozen call keeps its actor awake. After a crash, a repeating job wakes the actor. The action name `_frozen` is taken for that.
- The server offers database requests, events, the time and waiting. With a setting for each, a call can also plan single calls for later (`FROZEN_PLANS`), and a call with a number can ask another actor (`FROZEN_ASKS`). Repeating schedules, transactions written by the user, connections, HTTP and WebSockets are missing. `BEGIN`, `COMMIT`, `ROLLBACK` and the savepoints are refused with `wall.no_transactions` in every call, also without saving: there, what the actor's other calls write would land in the open transaction. The error says why, and to put what belongs together into one statement. The kit's own `rivet.transaction() { ... }` is refused with the same code in every call, also without saving, before anything in it runs.
- **Not everything of Rivet's kit is there.** What is missing fails with an error that says so, except for two things that cannot fail in the kit: `Context.cancelled()` is always false, also in a call that somebody has cancelled, and `Context.allow_sleep()` has no effect. [runner/README.md](runner/README.md#what-a-program-can-reach) lists every part of the kit. Some of these errors are part of the program: rebuild it to get them, and keep the image of the old build for its saved calls (`FROZEN_IMAGES`).
- **An actor can do its calls one at a time** (`one_at_a_time` in its config). Then a call that waits an hour keeps all others out for an hour ([docs/turns.md](docs/turns.md)). Servers before 31 December 2026 ignored this setting.
- A saved call cannot use `last_insert_rowid()`, `changes()` or `total_changes()`: the statement fails with `wall.use_returning`. All three speak of the statement before on the same database connection, and saving a call writes there in between. `changes()` was therefore always 1, also when nothing had changed. Use `RETURNING`, which works for inserts, updates and deletes. Without saving (`DURABLE` unset) the three work, so a program that uses them behaves differently once saving is switched on. The server finds the names in the text of the statement; it does not see them inside a view or a column's default, where they are still wrong.
- A saved call cannot set most `PRAGMA`s, and no call can begin or end transactions. Both fail with an error (`wall.no_such_setting`, `wall.no_transactions`), because they would do nothing, be lost at a stop, or stop the actor. **Foreign keys** are enforced, confirmed on Rivet's engine. A saved call can neither switch them off nor defer them. A program that breaks one hears only `core.internal_error`, not which rule it broke. [runner/README.md](runner/README.md#the-connection) has the list.
- Blood's own timed waits, such as `std.tasks.sleep`, cannot be used in an actor: the program does not link, because there are no threads and no system inside. Wait with the actor's clock (`std.sys.Clock.sleep`). The server then does the waiting, and the call uses no computing time meanwhile.
- A call has 128 KB of working memory, unless its program was built with less ([runner/README.md](runner/README.md), "Smaller computers"), and 64 KB per request. Pieces of more than about 4 KB are not given back before the call ends, so a loop with larger texts runs out after a few rounds; `GIVE_BACK=1` changes that and is off ([docs/memory.md](docs/memory.md)). One computer runs at a time per process.

[docs/plan.md](docs/plan.md) says how these could be fixed, and in which order.

## Known problems

Still open:

- **Not safe for code you don't trust.** The isolation has had no security review by anybody outside. [tests/hostile/](tests/hostile/README.md) plays a program that attacks on purpose: it leaves in every way a call can, fills its memory and registers, lies about sizes and its stack, loads page tables of its own, and writes where it may not. It found three things that only such a program can do, all fixed since:
  - *Translations survived on a real processor.* After a program with page tables of its own, the next call could find other memory, and other code, at its addresses: on an M4 Pro, 94 to 99.6 % of the calls right after such a one. Now the processor forgets all translations before every computer. The imitation of the hypervisor on Linux could not show this; only the run on a Mac did.
  - *A program could choose the reason of its own crash,* and with saved calls one choice left the call's row behind for good.
  - *A program could let its timer ring,* which the server took for a machine that failed.

  A review at the desk went through what else a processor keeps between two calls ([docs/leftovers.md](docs/leftovers.md)). Closed since: the debug registers (a program that touches one has crashed), the keys for signed pointers and three registers of newer systems (emptied or put back before every computer), and memory written around the cache (tried on a Mac, the server saw every word). Still open: the processor's matrix unit, whose contents probably stay for the next call and whose mode could make an honest next call crash. Two parts of the hostile test have not run on a Mac, the matrix unit and a sweep over every system register, and caches and timing are not tried anywhere. An actor can also write to its own database, so also to its saved calls. A forged one is checked and cannot name memory outside the call's computer, but nobody has attacked this yet.
- **A repeated request runs again unless the caller gives the call a number.** With a number chosen by the caller (`calls/`, `tests/calls/`), the same number sent again gets the first answer, and the answer can be fetched after a restart; on Rivet's engine, callers whose server was killed each got their one outcome in 42 of 42 scenarios (`tools/pool/`). A call without a number still runs again: 84 of 111 cases in `run.py retry`. A request from one actor to another is saved with a number before it is sent (`calls/`, off unless `FROZEN_KEY` and the engine's address are set; on Rivet's engine every order was done once at both ends in 72 of 72 runs with a kill at a save, `tests/real/RESULTS.md` section 11, main 80f49eb). A broadcast is an attempt, not a delivery: a client can see an event twice or not at all. On the engine, a kill between sending and recording sent an event twice in 4 of 4 runs; `FROZEN_EFFECTS=1` gives both the same number, so that a client can drop the second: where the client got both, `onceEach` in `calls/client.mjs` passed one on (7 of 7 runs, Linux, process wall, section 25). It does not bring back an event that was missed. Planned calls do not have this problem, because planning one sends nothing. Requests to outside services are not covered.
- **Old calls need their old program.** With `FROZEN_IMAGES`, a folder that all servers see, a new build continues the calls of older ones on their own images. Calls with a number do the same (on Rivet's engine, builds A to B to C: 12 of 12 ended as in their own build with old servers told to leave, 12 of 12 with them killed). Without it, or when the image is missing, the call stays saved and its actor is woken again and again. With `FROZEN_ADMIN=1` and a key, `tools/saved.py` lists such calls of an actor and ends one of them ([docs/saved-calls.md](docs/saved-calls.md)); you have to know which actor. `tools/programs.py` asks every actor which old programs are still needed, and moves one aside that nobody needs; no server does that by itself. The server does not check that changed tables still fit an old program. `tools/rehearse` tries it before a deploy, on copies of the databases; it cannot see a column that only means something else ([docs/deploy.md](docs/deploy.md)).
- **Rolling back can end saved calls.** From commit b83f0d9 on, a saved row that a build cannot judge (a form, a stage or a kind of seal it does not know) stays as it is: it is not ended, not changed and not run, and the log names it. Builds from before that end such rows as damaged, for good: on Rivet's engine a build from before sealed rows ended every planned call it met when a key was set (8 of 8), and every open call with a number (4 of 4), and the newer build could not bring them back. **So before any server gets `FROZEN_KEY` or `FROZEN_PLANS=1`, every server must run b83f0d9 or newer, and after that none may go back below it.** Going back to a version that has this rule is safe: nothing is lost, but some calls stand still until a newer server has the actor again. Going back from bb43c74 to b83f0d9, these waited:
  - without a key: planned calls, and calls with a number that are saved as frames;
  - with the same key on both: planned calls, and every call with a number;
  - with a key on the newer version only: every open call.

  The older version named each in its log, and the actor's other calls went on. Every call ran once when the newer version was back: 12 of 12 runs, 78 calls in each, on Rivet's engine, Linux, process wall (`tests/real/RESULTS.md` section 24).

  To stop planning, set `FROZEN_PLANS=0` on the same version; what is planned still runs (4 of 4). Without a key an older build left planned calls alone, and they ran once, about a minute late, when the newer one came back (4 of 4). The numbers of this paragraph and the losses above are from section 20, commit 7ec1d01 against 8354942; bb43c74 against 8354942 gave the same (section 23). Against the stand-in the rule was tested in both directions too: 380 stories with it, 0 wrong; 208 wrong without.
- **A server that dies soon after an actor's first save can leave calls standing still.** Rivet confirms the job that wakes the actor before its engine has the alarm for it. If the server is lost in between, nothing continues that actor's saved calls until somebody asks for the actor; no saved write is lost. On a heavily loaded test machine, kills at an actor's first save or first wait stranded 13 of 41 saved calls with the default settings, up to 3.2 s after the job was confirmed; with less load 0 of 45 (Rivet's engine 3.1.4, Linux, process wall, `tests/real/RESULTS.md` section 32). `FROZEN_ALARM_STORED=1` waits for the alarm before the first save: 0 of 128 under the same kind of load. It needs a patch to Rivet's library (`lab/patches/rivet-alarm-stored.patch`), so it is off by default. That the missing alarm is the cause is inferred from this comparison; the message itself was not watched.
- **A planned call can be late, and in one case very late.** If a server dies just after the repeating job has fired and before it has set it again, the call waits for the job's next period: 15 s while another call is open, otherwise up to 10 minutes (`FROZEN_SLOW_WAKE_MS`). This follows from the code and is allowed for in the tests; how often it happens on the engine is not measured. A server that dies before Rivet's engine has the actor's alarm leaves a planned call waiting until somebody visits the actor, like any saved call; the watcher does not help, because it does not know calls that only wait for their time. All calls of an actor that are due at the same moment are read at once, each with its input; how many that can be is not measured.
- **Some things have not run on Rivet's engine:** loss of power, a real fork of an actor, and how late a planned call starts with Rivet's usual time for giving up a server. A call that uses too much memory has been tested against the stand-in only. Four promises that only the stand-in had shown have run there since (`tests/real/RESULTS.md` section 26, main 14eecd7, Linux behind the process wall, which is a test wall): a call that computes too much ends with a recorded failure (6 of 6 runs), damaged saved calls do not run on and harm nobody else (6 of 6 runs, 42 damaged calls), a call's own clock never goes back (12 of 12), and answers are kept for 7 days and then refused as gone (6 of 6, with the clock set ahead; no days passed).
- **Two kinds of damage to a call with a number are not reported.** Only something that writes to the actor's own table, or damaged storage, can cause them. [calls/README.md](calls/README.md), "A damaged value must not hide a row", has the full list.
  - If the number itself is damaged, the call ends as damaged under the wrong number, and whoever sends the old number again starts a new call.
  - If an open call's state is changed to an ended one, it stays unnoticed until somebody asks for that number, and they hear "unknown".
- **Continuing can take a while.** After a server dies, Rivet first has to give up on it: 45 s by default until a caller had stored state again, 6.4 s with the lowest settings (medians of 12 kills, shared machine, `tests/real/RESULTS.md` section 3). When the process that started the server tells the engine that it has ended ([tools/keeper/](tools/keeper/)), stored state was back after 0.52 s with other servers running and 1.6 s when the keeper's own next server had to start (medians of 30 kills, each call ended once). That uses an internal message of engine 3.1.4, does not help when the whole machine is lost, and a server reported wrongly lives on. What else rests on Rivet's engine is listed in [docs/rivet-assumptions.md](docs/rivet-assumptions.md). An actor that nobody visits is woken within `FROZEN_WAKE_MS`, 15 s unless set.
- **Telling a refused commit from a failing storage rests on the words of two error messages of Rivet's library.** They are for a broken deferred foreign key and for a write that changes more than one commit can hold (128 MiB). The program then hears `wall.not_committed` ([docs/refused-commit.md](docs/refused-commit.md)). If a new version of the library says it in other words, such a call stops its actor, and does the same at each start, as it did before.
- **Callers of one actor can get in each other's way**, and the server does not ask who may call: put a check in front of it. Everything here ran in the stand-in for Rivet, not on Rivet's engine ([docs/callers-judged.md](docs/callers-judged.md)).
  - *Many different calls fill an actor.* Each open call takes one of its places (`FROZEN_ACTOR_CALLS`, 10,000), and when all are taken every new call is refused with `wall.too_many_calls`. Whoever only waits for an answer is let go when the action's time is over, at most 100 wait for the same call, and a full actor still takes a cancel ([calls/README.md](calls/README.md), "Who waits").
  - *Many new numbers at once are expensive.* 1,200 took 13 times the processor time of 300 (one run, shared machine). All actors of a server share one thread.
  - *A long numbered call holds up the actor's other numbered calls* until it ends or waits for longer than 100 ms: a neighbour waited to the very end. Calls without a number were not held up. Keep numbered calls short, or give long ones an actor of their own.
  - *A number is a secret.* Whoever knows or guesses it can read the answer or cancel the call. Whoever uses it first, even only to cancel, keeps the rightful call from ever running. Take 16 random bytes, not `order-17`.
  - *Used numbers stay for ever.* Each leaves a small row in the actor's database, also if somebody only cancelled it (50 of 50 were still there after the time for which answers are kept).
- **If an answer of Rivet's library is lost, a call waits for ever.** The server has no limit on how long an answer may take. In the stand-in, one lost answer stopped one call, and 64 of them every call without a number of that actor. On Rivet's engine 3.1.4 it has not been seen: with the connection held for 100 s, every request was answered within 58 s (one run for each case). If it happens, restart the server; saved calls go on ([docs/answer-limit-judged.md](docs/answer-limit-judged.md)).
- **A call that runs for more than 15 s after its actor was told to stop leaves something behind.** Rivet then starts the actor again beside the old one and never says that the old one has ended (engine 3.1.4, one run, Rivet's library without our server). In the stand-in our server kept the old one, whose next write was refused, so nothing was written twice; its caller got no answer. This concerns calls that are not saved, and saved ones if `FROZEN_FINISH_MS` is set above 15,000. Restarting the server clears it (the same page).
- **A write that takes longer than Rivet's 60 s for a transaction is refused.** Nothing of it is kept, and the program hears `wall.not_committed`, or Rivet's own `sqlite.transaction_expired` in a call with a number whose statement itself was cut off. Ran in the stand-in only. Keep single statements far below a minute ([docs/rivet-errors.md](docs/rivet-errors.md), story 8).
- **Many calls of one actor at once wait for each other.** An actor's steps are committed one after the other, so a caller among hundreds can give up before its turn when the engine is far away. More than 128 at once used to stop the actor; the server now lets at most 64 of them ask the database at a time (stand-in: `many calls at once`; on Rivet's engine, 100 to 1,000 saved calls at once, near the engine and 25 ms away, with and without a number: no stop and no call run twice in 19 cases of one run each, the last of 1,000 callers answered after about four minutes when the engine is 25 ms away; in two of the 19 the engine itself turned some callers away with HTTP 503, and run again alone all were answered (`tests/real/RESULTS.md` section 37); [docs/many-calls.md](docs/many-calls.md)).
- **A few things about the database connection still fail in silence.** `last_insert_rowid()`, `changes()` and `total_changes()` inside a view or a column's default are not found, and are wrong in a saved call. After a stop a call goes on with a new connection: its temporary tables and triggers are gone. A statement that names such a table gets an error, but a temporary trigger simply no longer runs, and `CREATE TEMP TABLE IF NOT EXISTS` makes an empty table.
- **Failures are kept for ever unless you set a limit.** A call that fails after writing leaves a line in the table `_frozen_failed`. `FROZEN_FAILED_KEEP_MS` and `FROZEN_FAILED_MOST` limit it by age and number. Nothing shows it but SQL. A call that fails before its first write leaves none.
- **A saved call has no limit for its size unless you set one.** A program with 10,000 bytes of text in its memory can be 77 KB with each save. `FROZEN_SAVE_BYTES` ends a call that would be larger, and undoes the write of that step. The program cannot ask beforehand ([docs/saved-calls.md](docs/saved-calls.md)).
- **A crashed call that is kept can hold secrets.** `FROZEN_CRASHED=n` keeps the last saved row of an actor's latest n crashed calls, to find out why. That is a copy of the program's memory, not encrypted, and whoever can read the actor's database can read it, the actor's program too. It stays for 7 days, and longer in an actor that nobody uses. Off by default ([docs/saved-calls.md](docs/saved-calls.md)).
- **The list of saved calls, ending one, keeping crashed ones, the size limit, and finding and removing old programs have run on Rivet's engine 3.1.4 on one Mac only** (`tests/everypoint/operators.py`). Not tried there: these for calls with a number, the limits for old records, and an engine with several machines. The reader of saved calls and the rehearsal of a deploy have not been used on data from a real engine.
- **A wait longer than `FROZEN_MAX_WAIT_MS` (one hour) ends the call** with `wall.wait_too_long`, because `sleep` has no way to tell the actor.
- **One busy actor's effect on the response time of others is not measured.**
- **The Linux process wall in `runner/walls/process.c` is locked down and tested against 18 escape attempts, on one Linux server. It has had no outside security review.** Don't use it for code you do not trust: that needs a hypervisor, and a wall for Linux with KVM is not built yet. With an ordinary user as host it rests on one thing, the filter that forbids every system call; what stands behind that filter does not stop everything ([docs/process-wall.md](docs/process-wall.md)).

Fixed on 2026-12-24. The tests are in `tests/everypoint/faults.py` unless named otherwise, and `mutants.py` checks that each notices when its fix is taken out:

| Before | Now | Test |
|---|---|---|
| A damaged saved call could stop the server or write outside the call's memory | Checked by a sum and by its content. A damaged call ends as the recorded failure `wall.damaged` | `every damaged byte of a row`, `a damaged row harms nobody else` |
| Anything over 64 KB counted as empty | Refused with `wall.too_large`, in both directions | the four tests `... at the limit` |
| A commit whose reply was lost was reported as a failed write | The saved call is read again and goes on from what is there | `each request ...` |
| A write could go through without a transaction | It is tried again; after about 3 s the caller hears `wall.unknown` or `wall.not_saved` | `no transaction no write` |
| A call that failed after a write vanished | The reason is recorded in the same transaction that removes the call | `a call that fails after a write is recorded` |
| The caller could hear an answer before the end of its call was committed | The end is committed first | `nobody hears of an end that is not committed` |
| A wait over one hour returned after one hour | It ends the call with an error | `a wait of an hour is whole ...` |
| A copy of a database continued the original's calls | A saved call names its namespace and actor | `saved calls belong to one actor` |
| Nothing woke an actor after its server died | A repeating job does, on the real engine too. One gap is known: if the server dies just after it set that job, before Rivet's engine has the alarm, the call waits until its actor is visited (`tests/real/RESULTS.md`) | `a saved call has a wake up`, `tests/everypoint/unvisited.py` |
| A server that was told to stop ended at once and left calls stranded | It ends when Rivet says that its actors have left. An actor whose calls are all saved and wait for longer than `FROZEN_FINISH_MS` leaves at once; the others have that time to finish | `a server that leaves at once strands nothing`, `a server that leaves lets short calls finish`, `a call that waits does not hold its actor`, `tests/everypoint/leaving.py` on the real engine |
| The server could sleep with work to do, until the next request came: endless calls were not stopped, and a call that had computed for 5 ms could be left lying | It looks again after 1 ms at most | `many requests do not hold up others`, `a crowd whose time has come` |
| `run.py` ended with success when cases had failed | It exits with 1 | `tests/everypoint/test_run.py` |

**Moves between machines so far**, between a Mac (Apple's hypervisor) and a Linux ARM server (an ordinary process), in both directions:

- Saved calls as files: 2,000 each way, all continued with the right result (`tools/move/`).
- The server's database, stopped at every moment: 166 saved calls each way, none wrong (`tools/server/`).
- Through Rivet's engine, with one server on each machine (`tools/pool/`): four scenarios (a server stopped while calls wait, stopped right after a commit, there and back, paused and resumed), each in both directions. With Rivet set to give up on a lost server after 7 s: 20 rounds, 279 of 280 runs passed and one did not count. With Rivet's default of 40 s: 10 rounds so far, 139 of 140 passed and one did not count. No call was lost or stranded. Busy machines; the times are not benchmarks.

## Run it

You need an Apple Silicon Mac, [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23), Rust, Zig 0.16 or 0.17 (`build.sh` refuses others), LLVM and LLD (`brew install llvm lld`), Python 3 and about 10 GB of free disk space.

```sh
tools/blood.sh install    # installs the compiler and verify in build/blood-0.0.23
./setup.sh                # downloads Rivet's kit and builds its Rust library
tools/blood.sh ./build.sh
build/bin/hello           # needs no engine and no database
```

The last command shows one call that stops in the middle of its function and goes on, and one that crashes among a thousand others. The time in the first line differs from run to run:

```
One virtual machine, made in 2.8 ms. Every call below gets a computer of its own in it.

A call begins: order("coffee")
  it writes: INSERT INTO started (name) VALUES (?) RETURNING ...
  it waits for 2 s, in the middle of its function. Its computer is gone; 5944 bytes of it are kept.

Meanwhile 1001 other calls run in the same machine. One divides by zero.
  1 crashed (trap 1), and 1000 of the other 1000 got the right answer.

The 2 s are over. The first call gets its memory back, in another computer:
  it writes: INSERT INTO finished (name, first) VALUES (?, ?)...
  it answers: "order coffee was number 1"
```

It exits with 1 if anything else happens. [docs/computer.md](docs/computer.md) says what such a computer costs, and how that was measured. Then, still without an engine:

```sh
tools/blood.sh ./check.sh          # everything that can be checked without Rivet, about five minutes
build/bin/standalone calls 1e5     # a counter: look for "wrong 0" and "crashed: 0"
build/bin/standalone frozen 1e6    # a million calls that wait at the same time; needs about 4 GB of memory
```

Start in a fresh checkout when changing compilers. Keep the previous checkout and its saved images for calls still in progress. Run Blood commands through `tools/blood.sh` so they use the local compiler and model checker. The installer checks the release archive's SHA-256 and leaves your usual Blood installation alone. It also supports Linux ARM64 for the [stand-in tests](tools/server/README.md).

The following engine tests need a Rivet engine. Running any example of Rivet's kit once with `RIVETKIT_ENGINE_AUTO_DOWNLOAD=1` downloads it.

```sh
./start-engine.sh                                      # terminal 1
DURABLE=1 python3 tests/chaos.py server 600 20 3       # terminal 2: 600 orders, 20 actors, 3 kills
python3 tests/chaos.py waiter-plain 600 20 3           # the same with Rivet's kit
```

At the end `chaos.py` asks every actor for its orders. If one gives no answer, the count is not complete: the last line says so, and it exits with 1.

For the crash test, run `./servers.sh all-walled` and then `RIVET_ENDPOINT=http://127.0.0.1:6420 RIVET_TOKEN=default RIVET_POOL=all-walled build/bin/risky-client`. Use `all-plain` to see Rivet's kit. `python3 tests/everypoint/run.py` stops the server at each moment and again after each restart, and needs no engine (about 4 minutes; `STEP=9` is shorter). `tests/load.py` and `tests/latency.py` describe their use in the first line.

## Where things are

| Path | What it is |
|---|---|
| `runner/wall.c` | starts, freezes and continues computers |
| `runner/kernel.c`, `boot.S`, `link.ld` | the little that runs inside a computer besides the actor |
| `runner/server.files` | the files of the Rivet server with one thread and saved calls; [runner/README.md](runner/README.md) says what each does, and lists the settings and errors |
| `runner/hello.c`, `standalone.c` | the first thing to run, and the test without Rivet |
| `tests/computer` | measures what a computer costs, for [docs/computer.md](docs/computer.md) |
| `tools/inside` | shows where a saved call waits, with file and line, and the values that are sure; needs a build with `GUEST_SYMBOLS=1` |
| `tools/rehearse` | before a deploy: does every sleeping call still end as it would today? On copies of the databases, on a Mac |
| `packages/inside` | Rivet's services inside a computer, as requests to the outside |
| `packages/outside` | runs calls in computers under Rivet's own server |
| other `packages/` | test actors and the programs that host them |

## Related work

- **Trigora** (since September 2026) is the closest. A compiler turns subsets of TypeScript, Python and Rust into programs whose position can be saved, about 4 KB each. Outside work is wrapped in named effects. Its pages don't say that a save shares a transaction with the application's own data.
- **Cloudflare's Agents SDK** has fibers: the developer saves checkpoints and writes the code that continues from them. Its documentation says "The original closure cannot be replayed automatically".
- **DBOS** writes the result of a step and its checkpoint in one transaction, with the code split into steps.
- **Trigger.dev** saves whole processes and virtual machines. **Golem** recovers WebAssembly programs by replaying a log. **Temporal, Restate and Rivet's workflows** replay recorded steps.

What we haven't found elsewhere is the combination: unchanged code, a processor-isolated computer for each call, and a save in the same transaction as the actor's own write.

## Licence

[Apache License 2.0](LICENSE). `packages/inside/raw.blood` contains conversion code copied and changed from Rivet's kit, which is under the same licence ([Rivet's copy](licenses/rivet-Apache-2.0.txt)). `patches/` holds small changes to Rivet's kit that `setup.sh` applies to a fresh download.
