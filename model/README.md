# Models: every order of events, before code

Use `verify` from Blood 0.0.23. Run `tools/blood.sh install` and `tools/blood.sh model/run.sh` from the repository root.

```sh
BLOOD_VERIFY=/path/to/pkg/verify model/run.sh                 # everything, three to six minutes
model/run.sh table:planted "handover:short notice"            # some parts
```

A proof here means: all reachable states of a **small** setting were visited. It says nothing about larger settings or about the code. Each planted mistake must be found, and by the named rule. Rule names are those of [docs/contract.md](../docs/contract.md).

| Model | Setting | Rules for the code that came out of it |
|---|---|---|
| `first` | One call, two servers, stops, takeovers, a lost commit reply | Fence, save the write and the place together, record before replying, and say "failed" only for a recorded failure |
| `table` | Two calls, up to three callers, repeats, other input, late requests, cancel, two ways to forget | See below |
| `handover` | Two machines, one computing call and one waiting call, late commits, loss, drains, stops during a drain, alarms outside the actor's storage; a machine that hangs, schedules of the application, refusals told only as an error | See below |
| `between` | A call that asks another actor, which may call back; lost, late and repeated messages; stops on both sides; a damaged row, a deadline, a receiver that never comes back | See below |
| `sleep` | One actor whose two calls wait; it gives its server back until the first is due. Alarm messages that come late, asks, stops | See below |
| `deploy` | Two builds with two formats of saved calls, a rollback, images kept outside the actors, a copy of the actor made at any moment | See below |
| `images` | Two machines, two actors, two images. New default, rollback, retiring and deleting the old image, a machine that was lost and comes back, a server program that only starts on its newest version | See "Many images" |
| `tables` | One actor whose tables change with a deploy while a call of the old image is open; cancel, and "start again on new code" | See "Tables" |
| `wake` | Rivet confirms a wake-up before its engine has it: one actor with up to two calls, its messages to the engine, a watcher that may be lost, replaced or late, repeated and late messages between the two | See "The wake-up is confirmed too early" |
| `store` | Two machines, one actor, three releases of which two have equal content. Images in a store beside the actors, or in the actor's own database; uploads that break off, a store that is away, a machine that never reaches it, damaged copies | See "Images across machines" |
| `frames` | A call saved as a frame, a new program with or without a declaration for its place, a rollback, a late commit, one open request | See "Frames" below |
| `seal` | One request between two actors, the watcher's row, and a stranger who makes up, changes and repeats system messages; the key changes in three steps while calls are open | See "Messages that only the system may send" below |
| `effects` | One call that asks for two effects outside its actor; stops, losses, late and repeated messages; a receiver that keeps numbers and one that does not | See "Outward requests" below |
| `notice` | Two servers and their successors, one call with one request to the outside; somebody tells the engine that a server is gone: rightly, of a living one, twice, late, under a name in use again, or never | See "Telling the engine that a server is gone" below |
| `due` | One actor, one call that schedules another; Rivet's jobs that are deleted before they run, are doubled by a second attempt, or are never told to the engine | See "Calls for later" below |
| `later` | Up to two rows for later, one repeating job that is fast or slow; the times of jobs and alarms; a program from before all this comes back | See "The repeating job for calls for later" below |
| `ending` | One call before its last write, two servers; a move, a stop or a lost reply at any moment; another call that changes the data; with a number and without, with a short wait before the answer | The end may go into the commit of the last write. After doubt, "no row" means "done" only for a call that had a row, and only for a server that is still the owner. The verdict on every assertion: [docs/ending-judged.md](../docs/ending-judged.md) |
| `savings` | One call that reads, writes, waits, reads, sends an event, writes and ends, two servers; another call that changes the data; moves, stops, lost replies, and an old owner that may still read | The place at a wait may go into the commit of the write before it, and a plain read needs no commit, together with the shorter ending. Not if events leave unsaved, and not for a call without a row. The verdict: [docs/savings-judged.md](../docs/savings-judged.md) |
| `group` | One call with a group of statements (read, three writes) that is committed or undone, then an event and the end, two servers; another call that writes; a statement that fails, computing time that is used up, a commit that the database refuses, moves, stops, an order to leave, lost commits, and an old owner that still reads; and the queue for the database behind an open group | A group may be one commit with the place of the call, if nothing else is saved or sent while it is open, a failed statement ends it, an undone group is saved too, whoever ends the call rolls back first, and fewer calls wait at Rivet than it has room for. The verdict: [docs/transactions-judged.md](../docs/transactions-judged.md) |
| `limit` | One call without an answer: a request that is carried out late or whose answer is late or lost, and what the server does when it gives up waiting; the repeating job with a late change; the clock that decides when to give up | Stopping the actor is safe for every request, in any order. Asking again or reading the row first is safe only with a guard in the request (calls with a number) or if Rivet keeps the order, which it does not promise. The clock starts again at each answer to an earlier request. See [docs/answer-limit-judged.md](../docs/answer-limit-judged.md) |

**Table of calls**
1. Look up and insert a number in one transaction.
2. After a doubtful commit of an accept, tell the waiting caller "unknown". The row may not exist, and the next request may bring another input: a caller left waiting then gets a stranger's answer.
3. Cancelling an unknown number leaves a record. Otherwise its delayed request runs later.
4. An answer may be forgotten if a marker with the number stays, or if every request carries a deadline that the server checks and the row is kept until then. The model has one clock for this deadline; two servers whose clocks differ are not covered.
5. A recorded failure is an outcome. A repeat hears it and starts nothing.
6. An accept may find that the row is already there, although this server did not know it. Then nothing is written, and the call goes on from that row, or its recorded outcome is the answer (planted `FoundRowRunsAgain`). The reply that says so can be lost like any other.
7. The last write and the outcome may be saved in one commit. Then both are there or neither is (planted `EndForgetsLastWrite`).

**What a server may tell its caller (P7, A7).** A server that was paused comes back, its commit is refused, and the call goes on elsewhere. If it tells its caller "failed", that is untrue: the call may still end well. It must say "unknown, ask again with this number". Planted: `RefusalIsFailure` in `first`, `planted/paused_server_tells_failure.json` in the simulator. Both are found.

**Handover**
1. Every save checks two things in its transaction: the life number, and that the saved place is the one the call started from. The second is needed even with one server: a commit whose reply was given up on can still arrive after the call was read again.
2. The storage's fence and our life number are each enough alone.
3. Register the alarm before the accept is committed. Keep it when it fires. Remove it only under the current life, with nothing open.
4. After a doubtful commit, start a new life and read the rows again before removing the alarm. Otherwise a late accept lands after it, and nothing wakes that call.

5. When an actor is placed on a server again, the server starts a new life, whatever it still remembers of an older one. Every start carries the placement's number, and the storage refuses a start older than the last. The simulator found both; the first is in the model.

6. A machine whose working thread hangs still reports to the cluster, keeps the actor and may even get it back. So its reporting thread must end the process.
7. The wake-up needs a place of its own. If the application's schedule can replace it, one stop after that schedule leaves the call asleep.
8. An error that does not say whether the commit happened is treated as a doubtful commit, also when it was a refusal. Until the machine has opened the actor again under a new life, it takes no request and runs nothing.

9. A start can happen twice: its reply is slow, the machine repeats it, and the first reply makes it act under a life that its own second start has ended. It is shut out like any other old owner and starts again. Found by replaying simulated histories; now in the model.

**Moving on purpose (drain).** The machine takes no new call and loads none. A waiting call is already in its row, so it can go at once. A computing call goes at its next save, or is cut back to its last one. The machine says "empty" when it holds no call and has given up on or heard about every commit. Only then may another machine start the actor.
- *How long?* For each running call at most one save or one cut, then the report. In time: the limit before a cut, plus the limit for a commit reply, plus the report. Without a cut there is no limit.
- *What does the caller see?* "Moving, ask again with this number", never "failed".
- *The machine stops during the drain.* The same as a loss: the rows are enough. A drain only makes it cheaper.
- *A commit still on its way at the end.* It lands before the new life starts, or is refused.

**Seen on the real engine** (the lab, not our proof): it refuses an old owner's commit by itself, and an old owner's attempt to remove the newer owner's wake-up job. A server that left without waiting until its actors were gone stranded 4 of 40 calls, one that waited none of 39. That is the reason for "empty" above, and for the alarm: an early exit is a stop like any other. Actors whose calls all wait must be let go at once; otherwise a move took 21 to 23 s.

**Calls between actors**
1. Save the request, with its number and input, before sending it. Then send exactly the saved bytes, again and again, until the reply is saved. A call that runs again may compute another input.
2. The number comes from the parent's number and the position in the parent. It never contains an attempt.
3. The receiver replies only from its recorded outcome, and again for every repeat.
4. Silence is not a failure. The sender waits, or records its own time limit as its own outcome, not as the receiver's.
5. The receiver may drop the answer after the sender confirmed that it is saved, but keeps the number. An old copy of the request can still arrive.
6. A damaged row ends as a recorded failure, `damaged`, and the asker hears it like any other outcome.
7. A deadline is the asker's own outcome. It is recorded once, and a reply that comes later changes nothing. It says nothing about the receiver: that call goes on, and its number must stay known, or a late copy of the request runs again.
8. A waiting call gives the turn away. Otherwise a callback into the waiting actor never ends. (Two calls that wait for each other's *answers* still never end; only a deadline helps.)
9. The thanks is said once. It can be lost, and after a deadline it comes before the answer exists. So the receiver asks from time to time whether an old answer is still needed. The asker says thanks again **only if its own call is over**. "I do not wait for this" is not enough: a server that has lost the actor without knowing it remembers an earlier place, and its thanks would delete an answer that the newer server still needs. With this every answer goes in the end (proved, up to 49,141 states; planted: `ThanksOnlyOnce`, `ThanksWhileOpen`). Without it, 473 of 2,159 answers stayed for ever in 30 simulated stories (`between`, seeds 1 to 30, simulator version 6); with it none of 2,149 (version 7).

**Deploys and forks**
1. A call goes on in the image its row names. Without that image it stays, is listed, and a person brings the image back or ends the call.
2. Ask "does any call need this image?" in a transaction that also leaves a mark, which every accept reads. Otherwise an older machine accepts one more call after the question, and its image is gone. (Until round 3 the rule asked for a new life on a machine of the new build. The mark does the same and also works when machines are not tied to builds.)
3. A row names the namespace **and** the actor ID. Checking the ID alone lets a copied namespace go on with the original's calls.
4. A copy stands still for inherited calls and works normally for its own. If the author allows it, one commit makes an inherited row the copy's own first.

5. A row names the format of its payload. A machine that does not know the format treats the call like one without its image. This matters after a rollback: calls saved by the new build wait until it comes back, or a person ends them.

Nothing else depends on whether a saved call is a memory image or a frame made by the compiler. In all other models the payload does not occur.

**Many images** (`images`, up to 640,264 states)
1. The server program and the image are two things. **Rivet starts an actor only on the newest version of the server program that is there** (read in its source). So a version of the server cannot stand for an image, old servers left running do not help, and the newest server must be able to run every image that is kept (planted `NewestCannotRunOld`: the call never ends).
2. A new call gets the default its server knows, written into its row in the accept transaction. A repeat of the request changes nothing (planted `RetryMovesCall`).
3. Servers learn a new default late. A server that comes back after a loss gets no actor before it knows the present one (planted `ReturnsWithOldDefault`).
4. An old image goes in four steps: *retire*, wait until all servers that get actors know a newer default, *list* all actors, *close* it in each. Listing before all know misses an actor that is made afterwards (planted `ListsBeforeAllKnow`).
5. Sleeping actors must be asked too: their calls are the ones that wait for a week (planted `AsksOnlyAwakeActors`).
6. A rollback is only a new default. Calls of the newer image sleep on and end on the newer image. An image that is being retired cannot be the default again; release it under a new name (planted `RollbackToRetired`).

**Tables** (`tables`, up to 16,673 states)
1. Whether an old image can live with new tables is an **input** here. Somebody must show it, by running the old image's statements on the new tables. Without that, treat a change as breaking.
2. The question "can every open call live with this change?" and the change are one transaction (planted `LooksThenChanges`).
3. A refused change is not an error of the actor. It goes on with its old tables, and new calls get the image that belongs to them, until the last old call has ended (planted `RefusalStopsActor`: the old call can then never end, and nothing ever moves).
4. A new call's image is chosen by the actor's tables, not only by the default. This also covers a rollback after a breaking change (planted `IgnoresTables`).
5. "Start again on new code" ends the old call as `cancelled` and makes its successor in **one** commit, with a number that follows from the old one. A repeat of the wish, or a wish for a call that has ended, starts nothing.
6. A cancelled call may still be computing. Its next commit is refused by its saved place (planted `LateWakeCommits`).

*Not in these models.* The two are apart; only the simulator's `releases` has both at once: there an image also stays while it is the newest one written for some actor's tables. That rule was wrong at first: the image that *made* the tables was noted, and an actor that was new after the first deletions could give a call to an image that was already going. 6 of 1,250 stories showed it. An endless stream of old calls can hold a breaking change back for ever: no new call of the old image would have to be accepted, which means `busy` for some time. Nobody has decided that. Restoring a backup is not covered.

**Sleeping**
1. The one rule: the alarm outside the actor is never later than the earliest due time of a saved call.
2. To sleep: set the alarm to that time, wait until it is confirmed, then give the actor back. Until then accept nothing. If somebody asks meanwhile, first set the alarm back to "always".
3. Alarm messages carry life and number. The newest counts, not the last to arrive.
4. The engine must keep an alarm that has rung until the started server has set a new one (planted `GoneAfterRinging`). Whether Rivet does is not known.

**The wake-up is confirmed too early** (`wake`, up to 35,983 states)

A confirmed job is only in the actor's database. The engine hears of it by a message that dies with the server. The model strands a saved call after four steps: ask, set the job, save, stop. In all other models the alarm is confirmed when the *engine* has it.

| Way | Does every accepted call end (A1)? |
|---|---|
| Today: save when the job is confirmed | No |
| (a) The job is never removed, only moved to a long interval | No: nothing protects an actor's first job. For later calls yes, but up to one long interval late |
| (b) Save only when the engine has acknowledged the alarm | **Yes** |
| (c) Save only when a watcher has stored the actor's name | **Yes** |
| (a) and (c): the watcher is told only of actors that no alarm of their own has started yet | **Yes**, up to one long interval late |

Rules for (b): the acknowledgement must be that of the newest message; an older one says nothing (planted `OldAckCounts`).

Rules for the watcher, each with a planted mistake:
1. It says "stored" only after its own commit. A watcher that was replaced and still runs cannot commit, so it says nothing.
2. It takes no actor until its own alarm has **started it once**. That is the only sign, without (b), that the engine has its alarm. From then on its job is never removed.
3. **Every request to be stored gets a new number, also when the row is already there.** The first draft kept the number. Then a late "nothing is open" from before removed the new row. The model found it, after 22 steps.
4. A reply counts only in the life of the actor that asked, and not after its number was given back.
5. A visit removes nothing. Only the visited actor may say that nothing is open.
6. With (a) and (c), an actor is no longer new when its own alarm has *started* it, not when its job is confirmed. And the watcher must visit it later than that alarm is due: a visit moves the job on, and the actor would stay new for ever (found in the simulator).

*What this takes from the engine, and what it does not.* Alarms of one actor keep their order, and an alarm that nobody answers is repeated. The Real engine team ran both (42 of 42 and 6 of 6, `lab/wake-up.md`). **A save and an alarm have no order**: a confirmed save says nothing about an alarm that was sent before it, and one call was stranded that way. This page said "an actor's messages in order" and was too broad. The model never let a save vouch for an alarm (`ConfirmedIsEnough` is that very case). But it made each save at once, so it could not show the other direction. Now a save lands at any time, also after later alarms and after the stop, until the next life starts. **All three proofs still hold**, with one more rule: say "nothing is open" only when no save is on its way (planted `SaveIsForgotten`: the alarm is cleared, then the save lands).

**Images across machines** (`store`, up to 57,534 states)

A saved call names its image. Its actor can start on a machine that has never seen that image.

*Rules wherever images live*
1. **Not here is not gone.** While the image is missing, the call stays as it is, is listed and keeps its wake-up. Other calls of the actor go on. Only a person ends it (planted `MissingImageEndsTheCall`).
2. **Compare each copy with the image's hash before the first use**, also one from the machine's own disk after a restart. A copy that does not match is thrown away and fetched again (planted `RunsUnchecked`).
3. **A machine that cannot get the image gives the actor back** after some tries (planted `KeepsTheActor`). Copies on machines are only a cache: they may be deleted at any time, and one that is too many does no harm.
4. A server accepts a call only for an image that it holds. Otherwise it fetches first and the caller waits. This is not needed for safety; it keeps a missing image a problem of the caller who can still ask again.

*More rules for a store beside the actors* (a shared object store, or an actor of its own for each image)

5. **Upload, read back, compare, and only then make the image the default.** The machine that built it has it already, so everything seems to work until that machine is gone (planted `DefaultBeforeTheUploadEnds`).
6. **The key is the release and the hash, not the hash alone.** If an old release comes back with equal content while its first image is being deleted, both would be one object, and the deletion takes the new default away (planted `OneKeyForEqualContent`).
7. Delete only by the four steps of "Many images", and after the last backup that names the image.
8. **Giving back helps only if the actor then starts on another machine** (planted `SameMachineAgain`). A server cannot tell Rivet where not to start an actor, and an engine that picks the least busy server may well pick this one again. So a store is needed that every server reaches which can hold an actor.

*More rules for the actor's own database*

9. **The image is written in the same transaction as the first call that names it** (planted `ImageAfterTheCall`). It goes when the last call that names it has ended, in that commit.

| | Shared object store | An actor for each image, in Rivet's storage | The actor's own database |
|---|---|---|---|
| Size, with images of about 0.7 MB | Once for each image that is kept | Once for each image | Once for each actor and image with open calls: a million waiting actors are 700 GB |
| A machine reaches the actor but not the image (rule 8) | Possible | Only while the image's actor has no server | Not possible |
| Deleting (rule 7) | All actors must be asked | All actors must be asked | Nobody must be asked |
| Copies and backups of an actor | The image must outlive them | The same | They carry the image |

**Proposal: an actor for each image in Rivet's storage, and a cache on each machine's disk.** It needs no second system, and whoever can hold an actor can reach it. An image in the actor's own database is the simplest to get right and fits a few long waits; it could be added for calls that wait longer than images are kept. *Not known:* how large one value and one transaction may be in Rivet, and how long a cold start takes with 0.7 MB in pieces. The sizes are calculated, not measured.

*Not modelled:* machines with different processors. A memory image runs only where its processor and the runner's interface fit. A frame can cross, but its program must exist for each kind of machine: upload all of them before the program becomes the default (rule 5).

**Frames: calls saved by the compiler** (`frames`, up to 2,202 states)

A frame is a position and the values that are live there. It is small and holds no addresses. It is tied to its program all the same.

*Who may continue a frame*
1. **Equal layout is necessary, not enough.** If a wait is put in front of another, position 1 of the new program can have the same fields and be another place. No comparison of numbers, types or offsets sees that (planted `LayoutIsEnough`; without any check: `NoCheck`). So: the **same program** goes on with it. Another program only by a declaration that its author wrote.
2. **Identity in the row: the program's revision and the hash of its layout description. Both must match; neither is enough alone.** The hash alone: rule 1. The revision alone: two builds of one program, for two kinds of machines, may lay a frame out differently (planted `ProgramIsEnough`). Then the actor goes to a machine that can continue it. The description is the one that the Scouts' compiler and script write: root, byte order, and for each function its places, whom it resumes, and each field's type, ownership, offset, size and alignment, as sorted compact JSON with its last newline, SHA-256. Their six pairs of builds for two systems had equal hashes. So: publish a program with the list of its builds and one description, and make it the default only when every kind of machine has its build.
   Before the first use also check what a hash of the description cannot show: exact length, legal places along the whole chain, zero in unused bytes, a checksum of the frame's bytes (a changed value went on and gave a wrong result), and that the open request belongs to it. A frame with a pointer or an unknown type is not saved as a frame.
3. **A frame that does not fit ends nothing.** The call stays, is listed and keeps its program (planted `MismatchEndsCall`).

*A new program takes a frame over.* The call keeps its number.

4. The function that makes the new frame only reads the old one. It writes nothing, asks nobody, and may refuse. A refusal changes nothing.
5. **Taking over is one more step of the same call.** One commit puts the new frame and the new program's name into the row, under the newest life and only if the place is still the one that was read (planted `NameThenFrame`, `LateCommit`, `OldPlace`). With a new number, whoever asked under the old one hears "cancelled" for a call that goes on (planted `NewNumber`).
6. **The open request or wait goes along, with its number and its time.** Otherwise its reply finds nobody (planted `LosesRequest`), or the other actor works twice (planted `AsksAgain`).
7. What was written stays written: the call goes on at the declared place, not at the start (planted `FromTheStart`).
8. There is no way back: after a rollback the new frame still needs the new program (planted `RunsOldAfterwards`).
9. **The old program goes only when no open call names it.** A declaration is no reason, because its function can refuse a frame (planted `DeletesOnDeclaration`).

*From the simulator* (scenario `takeovers`), beside the model:

- **The new image must not be on its way out.** A slow machine can still convert to an image that has been closed in this actor since. So the commit reads the same mark as an accept (planted `takeover_into_a_closed_image`).
- **The new image must be able to live with the actor's tables**, or this call must be the last one that holds their change back; then the change is part of the same commit (planted `takeover_ignores_the_tables`). If two open calls hold it back, neither can go first, and both stay on their old image. An author who wants both releases first an image that can live with old and new tables. *(Inferred from the rule, not measured. One commit for several calls would remove the limit; it is not built.)*
- A refused commit is not a lost life. The call goes on as before (planted `refused_takeover_stops_the_call`).
- Whatever comes for the call while the commit is on its way is dropped. A reply comes again by itself. The end of a wait does not: ask for it again (planted `time_lost_during_a_takeover`). Then it can come twice (planted `time_told_twice_runs_twice`).
- A call that was waiting for a missing image can be taken over without that image: only the new one is needed.

*An input here, not a result:* that the function computes the right values. Only tests with real frames show that.

*Machines without a hypervisor* (simulator only, scenario `kinds`; no model)

10. Such a machine continues frames, but no memory images. Rivet places actors, not calls. So an actor with one open memory call needs a machine with a hypervisor, and its frame calls wait with it.
11. **The placement must know this before the call is accepted**, as with the wake-up. Otherwise a stop right after the accept brings the actor to a machine where the call stands still (planted `kind_told_after_the_accept`).
12. "Any machine will do again" is said only when nothing is open, and carries a number: a late one must not hide a newer call (planted `late_all_clear_counts`).

**Messages that only the system may send** (`seal`, up to 10,215 states)

Requests between actors, their answers and thanks, and a watcher's visits and removals carry a seal: a keyed hash, with one key for each namespace. The servers hold the key; no database does. The stranger in the model knows all names and numbers and has seen genuine messages. It makes messages up, changes them, and repeats them.

1. **A message without a right seal is dropped, as if it had been lost.** It is never recorded as an outcome or told as a failure (planted `NoSeal`, `RefusalIsAnswer`).
2. **The seal covers everything that gives the message its meaning:** the kind, the namespace, the receiver, the call's or row's number, and the content. With the content alone, a genuine message works as another one (planted `SealsContentOnly`).
3. **Every kind needs it**, also the harmless-looking removal: without it a stranger takes the wake-up of an open call away (planted `OpenRemoval`). Answers and thanks belong to the list too. A forged answer is recorded for good.
4. **A seal does not stop a repeat.** The numbers do: a request runs once also after its answer was dropped (planted `RepeatRunsAgain`), a removal names the number of its row.
5. **The numbers of requests are closed to ordinary callers.** Otherwise a stranger needs no seal: a normal call under the number that a request will have makes the true request a "conflict" (planted `OpenNumbers`).
6. **Seal when sending; never save a seal.** A request that is saved with its seal is refused for ever after the key has changed (planted `StoresSeal`).

*Changing the key while calls are open.* Every server has a list of keys: the first one seals, all of them are accepted. Rows are sealed too. The steps: old; old and new; new and old; new.

7. **The last step needs a question, not a time.** The old key goes when every server seals with the new one **and no row is left that the old one has sealed** (planted `DropsKeyEarly`; in the simulator `old_key_dropped_early`). Every start of an actor seals its rows anew, in the transaction that raises the life, so no late commit of an older life can bring the old key back. A sleeping actor must be started for this, as for the deletion of an image. A set time ("the longest wait and the days that answers are kept") has to be right for every call; the question needs no such number.
8. **The first two steps may overtake each other.** Messages are dropped and sent again, rows wait. Nothing is lost. It only takes longer.
9. **A row whose key is not on the list is neither damaged nor over nor unknown** (planted `OtherKeyIsDamage`). The server cannot judge it, so it writes nothing about it, tells callers "unknown", keeps the wake-up, and gives the actor back after a moment: another server may have the key.
10. **After the last step the old key opens nothing.** Whoever gets hold of it later must not be able to forge (planted `KeepsOldKey`). If it was stolen *before*, take it away at once; then rule 7 does not hold, and the rows that it sealed wait for a person.

Simulator, scenario `forged`: about 30 forged, changed or repeated messages a second during all of this, and ordinary calls under the numbers of requests. The watcher's messages are only in the model.

*Inputs here, not results:* that nobody can guess a seal or learn the key. *Not modelled:* a stranger who can stop messages, one who writes to the database, and a copied namespace. Its servers need a key of their own, because the copy holds the same call numbers.

**Outward requests** (`effects`, 9,612 states)

A broadcast, a schedule, a request to another actor: whatever a call asks for outside its own database. The model has one call with two of them, up to three stops, two lost messages or confirmations, and messages of a dead server that arrive late.

1. **The number is the call's identity and a counter of the call, and the counter is saved with the call.** A number that contains the life or the server is a new one after each stop, and the receiver does the effect again (planted `NumberPerLife`). A counter in memory begins again after a stop: the second effect gets the first one's number, the receiver thinks that it knows it, and it is never done (planted `CounterInMemory`).
2. **Save number, receiver and content before the first sending**, and send what is saved. The code before the effect can run again and find another time or another answer. Then one number has two contents (planted `SendsBeforeSaving`).
3. **Go on only when the receiver has confirmed.** Otherwise the effect can be lost with the message (planted `RecordsUnconfirmed`). A broadcast has nobody who confirms: it is tried at least once and may reach no client (seen on the engine in 4 of 9 runs). The proof is not about broadcasts in this point.
4. With that, a receiver that keeps numbers does each effect once in every order.
5. **The receiver may drop its answer, but not the number.** A message of a dead server can arrive after everything is recorded (planted `ReceiverForgets`: nine steps, no stop needed). If numbers must go some day, messages need a time after which nobody accepts them.
6. **With a receiver that keeps nothing, nobody can prevent two.** The shortest story: accept, compute, save, send, send again, both arrive. No crash is needed, only a sender that does not hear in time. If it never repeats before a stop: accept, compute, save, send, arrives, stop, start, send, arrives. *Which means:* a broadcast to connected clients carries its number, and the client's library drops the second one.

*Not modelled:* a copy of an actor (its identity must differ from the original's, or its new effects are taken for known ones), and a call that is started again on new code: its successor is another call and has numbers of its own. A takeover keeps the call and its counter.

**Telling the engine that a server is gone** (`notice`, up to 380,552 states)

Whoever started a server sees its process end and tells the engine, so that nobody waits for the threshold (46 s by default). Ten proofs with 13 planted cases. In all of them each accepted call ends (A1), has one outcome, and the caller hears that one. Up to one kill and one wrong notice, two of either, each true notice once, twice, late or never.

**A living server that was told gone stays a working server** (ran by the Real engine team, `tools/keeper/`): nobody tells it, it connects again under its name after about 0.5 s and gets actors as before. Only in between can its actors be given away; if nobody asks, it keeps them. The first draft let it end and be replaced; that was wrong, and A1 does not need it.

*One outcome* rests on one of two things, each enough alone: the engine takes commits only from the server that got the actor last; or our own save compares life and place. Without both, two servers save over each other (planted `NoCheckAtAll`).

*Every call ends* rests on this:

| From the engine | Without it | Known from |
|---|---|---|
| A silent server is given up some time, also without a notice | `NoThreshold` | ran, `tests/real/RESULTS.md`, 3 |
| Its alarm starts a lost actor without a visitor | `NoAlarm` | ran, the same, 1 |
| The threshold also applies after a notice, because the engine looks only once at the alarm of a lost actor | `NoticeInsteadOfThreshold`: the server is killed, the alarm comes due, the notice arrives, and nobody asks. Nothing looks again before the threshold | read in the engine's source; ran by the machines team: 7 of 7 such stops waited for the threshold ([sim/README.md](../sim/README.md)) |
| Whoever connects again counts as alive | `GoneForGood`: every server was told gone, all are there, none gets anything | ran, `tools/keeper/` |
| A server that lost an actor and still has it in memory can get it again, and begins from the row | `OldMemoryIsInTheWay`: the other server is killed, and only the old one is left | ran by the Real engine team: 13 of 13 began afresh from the database; a late commit of the old copy fails, because its database is closed |
| An alarm message of the server that lost the actor changes nothing | `OldAlarmCounts`: its late "no alarm any more" takes away the alarm that the new server has set, then the new server is killed: stranded | ran by the Real engine team: the new owner's alarm survived 6 of 6 |

It does **not** rest on the old server getting to know that it lost the actor, nor on another process starting (each switched off in proofs). The feared story, the next request moves the actor while the old server keeps the call and its alarm in memory, strands nothing, because the last two rows hold.

1. **The notice only makes things faster, and not always.** It must never replace a check, and the threshold stays. If the alarm came due just before the notice, only a request or the threshold moves the actor. With a caller who keeps asking until answered, every told end is enough even without a threshold (proof `told and asked`). How often and how long: `sim/told_gap.py`, in [sim/README.md](../sim/README.md).
2. **Each process gets a name that was never used.** Then twice and late are harmless. With a name used again, a late notice is a wrong one.
3. **What a living server that was told gone can still do to the outside:** send again the one request that it had saved, until a commit of its own is refused; also after the call has ended elsewhere (13 steps, `OldServerSendsAfterTheEnd`). It can send nothing that is not saved, and no second new request, because that needs a save. A receiver that keeps numbers does it once; any other may do it twice (11 steps, `ReceiverKeepsNothing`; seen on the engine: an event twice in 6 of 8 runs, two jobs in 3). This holds only if everything is saved before it is sent (`SendsBeforeSaving`) and a refused commit ends the work for that actor (`GoesOnAfterRefusal`). Broadcasts and schedules of today's code are not saved first.

**Calls for later** (`due`, up to 7,883 states)

The first plan, with two one-time jobs for each row. It was dropped because of what this model found; what is built is in the next section.

A scheduled call is a row with a due time, in the same transaction as the step that asks for it. Rivet's jobs only wake the actor. Lost and doubled jobs do no harm to the *number* of runs: one row, one run. But **with two one-time jobs for each row, and rows that are not due left out of "open", a due row can be stranded when no watcher visits:**

| Way | One stop is enough? | Shortest story |
|---|---|---|
| Two jobs, confirmed (planted `TwoJobs`) | **Stranded** | The known gap: the server dies before the engine hears of any job. Both jobs share that one message |
| Two jobs, and nothing is saved before the engine has the alarm of the repeating job (`TwoJobsAndTheEngineAnswers`) | **Stranded** | The row waits; the repeating job goes, because nothing is open. Both jobs are due before the rows are read. Rivet deletes both and tells the engine "no alarm". The server dies |
| One job, the same (`OneJobAndTheEngineAnswers`) | **Stranded** | As above, already with the first job |
| The repeating job stays while a row waits, but only confirmed (`KeptButOnlyConfirmed`) | **Stranded** | The gap of the actor's first job |
| **The repeating job stays while any row waits, and the engine has its alarm before anything is saved** | **Proved**, up to three stops, with two jobs for each row or none | |

The second story needs both jobs to be due at once. That happens when the actor starts later than `FROZEN_WAKE_MS` after the first: 15 s, while a dead server is noticed after 46 s by default. If they are taken one after the other, it takes two stops (inferred).

1. **A row that waits counts for the repeating job, also before it is due.** It need not count for the limit of open calls.
2. **Then the one-time jobs are not needed.** One repeating job under one name, its interval set to the time until the earliest row, and back to `FROZEN_WAKE_MS` when that is due. Rivet does not delete a repeating job when it hands it over (ran, `fires-*`: 8 of 8). The model has this as "no other job"; setting the interval is not modelled and not tried on Rivet.
3. **Wait for the engine's alarm** before the first save (`FROZEN_ALARM_STORED`, needs the patch), or use a watcher.
4. Rows are read at every start and every beat, whatever job woke the actor (planted `JobCarriesTheCall`).
5. The row and the step are one commit. Before it: an attempt that is repeated adds a second row (`RowBesideTheStep`). After it: the schedule can be lost (`RowAfterTheStep`).

**The repeating job for calls for later** (`later`, up to 109,476 states)

As the Calls team builds it: no one-time job. One repeating job, always replaced and never copied. It is fast (`FROZEN_WAKE_MS`) while a call is open or a row is due. Otherwise its period is the time to the earliest waiting row, at most `FROZEN_SLOW_WAKE_MS` (10 minutes), at least 5 s. It is deleted only if no row waits and no call is open. No watcher. **The model does not speak against dropping the one-time job.**

| Asked | Answer |
|---|---|
| Does any story strand a row? | **No.** Two rows with one stop, one row with three, with time passing at any moment |
| How late without a stop? | **Less than one `FROZEN_WAKE_MS`, not zero.** The job is still fast from the call before, or from the start of the actor, and its next beat comes after the row is due. With rule 1: on time |
| How late with stops? | **One slow period for each stop at most** (proved for one and two stops, a slow period of twice the fast one, rows due after 1 to 10 steps). The time until the engine gives the actor to another server comes on top |
| Is there a moment without the job? | **No**, as long as the change is one statement. That was read in Rivet's source, not run |

1. **After the rows are read or a row is written, move the next beat to the earliest row if it would come later.** This gives back what the one-time job was for. Within Rivet's least period: a row due in 2 s runs after 5 s, unless the server that is awake keeps a timer of its own (not modelled).
2. **Ask the table one question: which rows are not over?** Two questions are safe only in this order: first "which row waits for later?", then "is anything open or due?" (proved). In the other order a row that becomes due in between is in neither answer, and the job is deleted: no stop needed (planted `AsksForOpenOnesFirst`). The proof takes the clock of one server; a clock that jumps back is not modelled, and one question does not depend on it.
3. **What the table said counts only if no row was written since.** Otherwise a call that is accepted and ends in between leaves its row without the job (planted `OldAnswerCounts`).
4. Two statements, delete and set, leave a gap (`ChangesInTwoSteps`). Counting only rows that are due strands one without any stop (`OnlyDueRowsCount`), not waiting for the engine's alarm with one (`OnlyConfirmed`).
5. The slow period needs its upper limit: a period equal to the time that is left makes one stop cost as much again (`SlowWithoutLimit`).
6. **Rollback to a program from before all this strands rows, and no server has to die** (`OldProgramDeletesTheJob`): a row is written; the old program starts the actor; its beat finds no open call and deletes the job; the new program comes back, and nothing wakes the actor. Without one-time jobs this also happens if the new program is back before the row is due. *So the rule:* before such a rollback no row may wait, or a watcher must know the actors; afterwards every actor with rows must be visited once. (Inferred: a repeating job under a name of its own would survive an old program, which deletes only the name it knows.)
7. With a one-time job as well, a call without a stop is on time, and the limits with stops are the same (proved, compared). If only that job's action read the rows, a lost one would never run while the beats go on (`OnceCarriesTheCall`).

**Calls with a number on an older image** (from `images`, `tables`, `store`, `table` and the scenarios `deploys`, `releases`, `takeovers`; no model of its own)

What must hold so that a newer server can continue a numbered call on the image it began on.

*What belongs to whom*

| In the row | Belongs to | So |
|---|---|---|
| the image's name (`build`) | the call. Written by the accept, changed only by a takeover | Every start of a computer uses it, **also the very first one** |
| the saved place | that image | Only that image reads it. The name inside the place and the one in the column must agree; both change in one statement |
| number, hash of the input, owner, state, step, times, life, the outcome, the seal | the table, that is, the server program | Every server reads and writes them **without the image**. So their form may only grow: a server that comes back after a rollback must still read them |
| the input before the first save | the call. Its form is that of the calling interface | The old image must be able to read it |
| the actor's own tables | every open call at once | "Tables" below: the change waits until no open call needs the old form |

*Rules*

1. **Runnable means: this image can be had here**, not "this image is mine". The server runs the image that the row names, if it is in memory or in the store and its hash is right.
2. **A call that was accepted and has saved nothing yet also stays with its image.** The easy mistake is to begin it on the server's own (planted `first_step_on_the_newest_image`).
3. **Every later save names the image again that ran**, not the one of the server that saves (planted `wrong_build`).
4. A new number gets the server's default image. If the accept finds the row there, the row's image counts, not the default.
5. The copy that looks ahead inside the open transaction (last write and outcome in one commit) runs on the same image.
6. Without the image the call stays, is named in the log and keeps the wake-up (planted `parked_without_alarm`). The other calls of the actor go on. When the image is there, it goes on by itself.
7. **An image can be deleted only when both tables say so:** no open row of `_calls` and no row of `_frozen` names it, in any actor, and the mark is left that later accepts read ("Many images"). Calls that are over do not need it.

*What a caller may hear meanwhile*

| Asked | The image is here | The image is missing |
|---|---|---|
| the same number, call open | waits, then the outcome | waits, or "unknown, ask again". **Never a failure** (planted `missing_image_told_as_failure`) |
| the same number, call over | the kept outcome | the kept outcome: it needs no image |
| the same number, other input | `conflict` | `conflict` |
| an outcome that was dropped | `gone` | `gone` |
| cancel | `cancelled`, recorded | `cancelled`, recorded: this is how a person ends a call whose image is gone for good |

Nobody hears which image a call runs on, or that a deploy happened.

*Read in `calls/calls.c` of the branch for numbered deploys (20e19d6), not run:* it follows rules 1 to 3. `known` asks whether the image the row names can be had and compares it with the one in the place; `computer` sets the image of the row also at step 0; `place_write` names the image that ran. `update` does not write `build`, which is right until there are takeovers.

## Replaying recorded histories (C12)

`model/replay/replay.py FOLDER...` asks of each recorded call: is this a path that the handover model allows? The program puts a search behind the **unchanged source** of `model/handover`. The journal and each server keep their own order of lines; nothing is assumed between them. With `--planted` it also swaps every pair of neighbouring events in up to 300 allowed calls, and each result must be refused.

Ran on 24 December 2026 with Blood 0.0.19:

| Histories | Calls | Allowed | Swaps refused |
|---|---|---|---|
| Real `runner/server.c`, stopped at many moments (`history/real`), 214 stories | 462 | 264; **all 462** with `--deviation answers-first` | 5,814 of 5,814 |
| Rivet's real engine between two machines (ten runs of the "Other machines" team) | 68 | 40; 62 with `answers-first`; **all 68** with `failures-told` too | 1,247 of 1,247 |
| Rivet's real engine in the lab, 240 histories of 12 runs, up to 63 scenarios | 1,940 | 720; **1,927** with both options | 4,979 of 4,979 |
| Simulator 4, 12 scenarios with 3 seeds each | 1,799 | 1,799 | 6,971 of 6,971 |

- **Two differences between today's server and the model.** It answers the caller before the end of the call is committed (A5); `--deviation answers-first` permits exactly this. After a pause it tells "failed" for a call that goes on elsewhere (A7); `--deviation failures-told` leaves these replies out. When outcomes are recorded first and doubt is told as "unknown", neither option may be needed.
- In the runs between two machines the server does not announce the saves of waits and ends. The replay takes these (156) from the journal, and 10 more that are known only because they failed. It prints both numbers.
- Left out, and counted by the program: calls that were cancelled, whose row was damaged, or for which three servers acted at once. The model has no words for them.
- **The 13 refused calls of the lab**, each looked at:
  - 6 (`leave-whole`, one run): the server said "empty" 70 ms before the answer to its last commit. That is what A15 forbids. The lab has changed its meaning of "empty" since, and later runs are allowed.
  - 5 (`guard-*`, `random3`, one run of an unfinished lab version): the call ended, was still in the table after a restart, and ended again (A2). None of the 1,130 calls that ended in the later runs did.
  - 1 (`owner-stuck`): the old life hangs while the same process starts two newer lives, then it speaks again. In the model a server has one life of an actor at a time. The storage shut the old one out.
  - 1 (`guard-random0`): the server's `loaded` line stands before its `woke` line. Read as disorder in the notes, not proved.
  - Not replayed: 8 files without calls or in a note format from before the journal.
- The replay found rule 9 of the handover, and a mistake in the simulator's own way of damaging a row.
