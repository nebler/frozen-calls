# The table of calls

A caller gives a call a number and may send it as often as it likes. The work is done once, and everybody who asks with that number gets the one recorded outcome, also after a restart.

| File | What it is |
|---|---|
| `decide.c`, `decide.h` | The decisions, without input or output. The C counterpart of `sim/decisions.py` |
| `watch.c`, `watch.h` | The rules of the watcher and of an actor that it watches, without input or output. The C counterpart of `sim/watcher.py` |
| `watching.c`, `watching.h` | The watcher itself, as an actor inside the server |
| `other.c`, `other.h` | A request to another actor as bytes: how it is saved, numbered, sent and answered |
| `post.c`, `post.h` | The way to other actors: HTTP to the engine's gateway, with libcurl, which is loaded only when a setting needs it |
| `letter.c`, `letter.h` | Sealed messages between servers and their replies, as [docs/seal.md](../docs/seal.md) describes them. The seal itself is `runner/seal.c` |
| `cbor.c`, `cbor.h` | The little of CBOR that is needed |
| `calls.c`, `calls.h` | The shell: carries the decisions out with Rivet's C interface and the parts of `runner/`: `store.c` sends the statements, `owner.c` says whose it is |
| `place.c`, `place.h` | The saved form of a call: how it is written, checked, continued and run one turn ahead. Today the changed memory of its computer (`runner/row.c`). Nothing else in this folder looks into a place, so another form needs its branch here only |
| `client.mjs` | The caller's side |
| `pipe.c` | `decide.c` as a program that the simulator can ask |
| `linux/` | what `runner/wall.c` takes from macOS, for `build.sh` on Linux |

`runner/dispatch.c` hands a request with a number to `calls_action`. After that the call runs like any other, except that its statements, its long waits and its end go to the table (`calls.h`).

## What a caller and an author see

**A caller** sends the number as a second argument of the action: `[input, {"frozen_call": "a number"}]`, a text of 1 to 200 bytes. Two reserved actions fetch: `_attach [number]` waits for the outcome, `_peek [number]` looks once. Neither starts anything. A third one ends a call: `_cancel [number]`, see "Cancelling". `client.mjs` does the retries.

**How the outcome comes back.** With `"frozen_reply": "value"` in the same map (for the two reserved actions: in a second argument), the table tells every outcome as an ordinary value: `{"frozen_call": "answered", "value": ...}`, or for a failure `{"frozen_call": word, "group": ..., "code": ..., "message": ...}`. `client.mjs` always asks for this. The reason is Rivet's real route: of an error only the group and the code arrive; the message is replaced and the metadata is gone. An author may use any group and code, so nobody could tell a recorded failure from trouble on the way. So for a caller that asks for values there is one rule: **an error is never an outcome; ask again with the same number.** A value without the word comes from a server that knows no numbers. The client then stops, because each attempt would run the action again.

**An author** sees nothing new. The program never sees the number, and an error it fails with is recorded as the outcome.

Without `frozen_reply`, the answer comes as the action returned it, and an error of the table carries `{"frozen_call": word}` as metadata where the route keeps it. An error **without** this mark is trouble on the way.

| Word | Error | Meaning |
|---|---|---|
| `failed` | the author's own, `call.damaged` or `call.cancelled` | the call ran and failed, or somebody ended it; final |
| `conflict` | `call.conflict` | the number was used with another input; nothing was run |
| `gone` | `call.gone` | the call has ended and its answer is no longer kept |
| `refused` | `call.refused` | this actor is a copy and inherited the number |
| `not_found` | `call.not_found` | only when fetching: no such call here |
| `too_large` | `call.too_large` | input over 65,472 bytes, counted with its names; nothing was run. Rivet's own limit for a message stands at four times that (`runner/server.c`), so up to there the table answers. Beyond it Rivet refuses the message (`message.incoming_too_long`) before any actor sees it, and `client.mjs` tells its caller the same word |
| `bad_number` | `call.bad_number` | not a text of 1 to 200 bytes, or it begins with `ask:` (requests between actors) or `due:` (planned calls) |
| `running`, `unknown` | `call.running`, `call.unknown` | not known now; ask again |

A call without a number works as before and has none of these promises.

**A number is a secret.** Whoever knows it may fetch the answer or cancel the call, and whoever uses it first owns it: if a stranger sends `_cancel ["order-17"]` before order 17 comes, that order is told that it was cancelled and never runs; if they send another input under it, the order hears `call.conflict`. So take a number that nobody can guess, for example 16 random bytes as hex, and save it with the order before the first request. If the numbers can be guessed, something in front of the actor has to decide who gets through. The server does not know one caller from another.

So the server's log never shows a number. It names a call by the first 12 hex digits of the number's SHA-256. To find the lines of a call whose number you have: `printf %s "$NUMBER" | sha256sum | cut -c1-12` (on a Mac `shasum -a 256`). Nobody can go the other way, except by trying numbers that can be guessed.

## Who waits

Waiting costs a caller one small request, but it takes one of the actor's places (`FROZEN_ACTOR_CALLS`). So that one caller cannot shut out the others:

- **Nobody waits here for longer than an action of the actor may take** (`action_timeout_ms`). By then Rivet has told the caller that its time is over. The server lets go of it, with `call.unknown`; the call itself goes on, and `_attach` or `_peek` fetches the answer. A request whose call is not accepted yet stays until it is.
- **At most 100 wait for the same call.** The next ones hear `wall.too_many_calls` and may ask again; `_peek` always works while the actor has room.
- **A full actor still takes a cancel**, up to 16 at a time, because a cancel makes room.
- **At most 32 ask the database at the same time for the answer of a call that is over.** The others stand in a line.

- **Inputs count.** What the requests and open calls of an actor hold in memory, with their inputs, counts against `FROZEN_ACTOR_BYTES`. While it is more than that, a new call hears `wall.too_much_memory`; nothing was run, and the same number may ask again. The limit is looked at before the request, so the last one taken can go over it. A caller who sends the number of a call that is open here adds no input, and is never refused for this. Fetching and cancelling are not refused for it either.

Somebody who starts many different calls can still fill an actor.

## The table

`_life(one, life, who)` has one row. `life` rises with every start of the actor. `who` is a random name of that start, by which a server recognises its own start when the reply to it was lost.

`_calls`, one row per number:

| Column | Meaning |
|---|---|
| `number` | primary key |
| `input` | SHA-256 over the action's name and the bytes of its first argument. The same bytes are the same input |
| `owner` | namespace and actor, as in `runner/owner.c`. A copy has another one |
| `state` | 0 open, 1 answered, 2 failed, 3 forgotten, 4 planned for later |
| `step` | how many saves the call has behind it |
| `due` | when a wait ends, or when a planned call starts, or 0 |
| `place` | the frozen computer and what it gets when it goes on, in the form of `runner/row.c`. Before the first save: the input. Empty once the call has ended |
| `answer`, `fault_group`, `fault_code`, `fault_message` | the outcome |
| `life`, `build` | who wrote the row; the program image that continues it |
| `accepted`, `saved`, `ended` | times of day |
| `seal` | with `FROZEN_KEY` the keyed seal of [docs/seal.md](../docs/seal.md) over all other columns, 40 bytes. Without a key SHA-256, which notices damage only: an actor that writes to its own table can forge it, so the place is checked as well |

`_askers(number, whom, call, again, pause)`: for each request from another actor, the asker's ID and its call, and when to ask it next. The row comes in the transaction of the accept and goes with the answer.

`_known(call, child, whom)`: for an open call that asks an actor by its name, the number of that request and the ID of the actor that has it, see "Who the receiver is". Old rows go at a start and about once a minute.

**A row that this server cannot judge stays as it is:** one that is sealed with a key it does not have, or one without a seal while `FROZEN_UNSEALED` is 0. It is named in the log (`other_key`, `no_seal`), it keeps the job, and everybody who asks for its number hears "unknown". It goes on when a server has the key. A row of another namespace is told apart before its seal is looked at, because each namespace has its own key: a copy says "refused" as always.

**Limits of the seal.** `_known` and `_askers` are not sealed: whoever can write there can send a request that is asked again to another actor of the namespace, or keep an answer from being thanked for. An answer under a key that is gone is not forgotten until that key is back. **Going back to an older version:** one with the rule of "Rows of a kind that this server does not know" leaves sealed rows as they are. One from before that rule takes a sealed row for a damaged one and ends the call, and nobody can undo that. So give the servers a key only when no version from before the rule can come back.

## Transitions

T: an action of `model/table`. H: an action of `model/handover`.

| What happens | One transaction | Model |
|---|---|---|
| The actor starts | life + 1; then the open rows are read | T: Start, Load; H: Open, Load |
| First request with a number | first the job is confirmed; then one statement looks and inserts | T: Arrive; H: Register, Save |
| The same number again | nothing, or the same statement, which returns the row that is there | T: Arrive, Fetch |
| A write | the write, the new place, step + 1 | T: Step |
| The last write | the write **and the outcome**, step + 2 | T: Step, twice in one commit |
| The database refuses the commit of a write, or its transaction takes longer than Rivet's 60 s, at the save or at the commit | the error `wall.not_committed` as the step's answer, step + 1 ([docs/refused-commit.md](../docs/refused-commit.md)) | T: Step |
| A write right before a wait of more than 100 ms, only with `FROZEN_JOIN_WAIT=1` | the write and the place at that wait, step + 2 ([docs/join-wait-numbered.md](../docs/join-wait-numbered.md)) | T: Step, twice in one commit |
| The end without a write before it | the outcome, step + 1 | T: Step, or Trap for a failure |
| A wait | the place and `due`, step + 1 | T: Step |
| A question to another actor | the request, the place and the deadline, step + 1; only then it is sent | between |
| Its answer, or the deadline | the place with the answer, step + 1; then thanks are sent | between |
| An asked actor says its ID | one row in `_known` | none |
| An event | the event and the place, step + 1; only then it is sent | none |
| Thanks arrive | state 3, the answer goes, the number stays; the row in `_askers` goes | between; T: Forget |
| An answer for another actor is old | none for the answer; `_askers` notes when to ask again. The asker says thanks again if its call is over | between |
| The reply | none; only after the commit was confirmed | T: Reply |
| A commit whose result is unknown | everything of the actor leaves memory; a new life; the rows are read again | T: Step with fate Lost or Refused; H: Doubt, Raise |
| Somebody cancels it | the outcome `call.cancelled`, step + 1. A number that nobody has used gets a row that has ended | T: Cancel |
| An answer was kept for 7 days | state 3, the answer goes, the number stays | T: Forget |
| Nothing is open | the job is removed | H: Retire |

Every save has three conditions in its `WHERE`: the newest life is this one, the row is at the step this server started from, and the call is open. If no row matches, what this server has in memory is not what the database has: it stops working for the actor and tells its callers "unknown".

**This is no guard against two servers.** Rivet opens the database with exclusive locking and keeps its pages in the server's memory (read by the Runner team), so an old owner would probably compare the life with its own old copy and find it right. The conditions help within one server: after a commit in doubt, a table that is read again, or a write of the actor to this table. That only one of two servers can commit rests on Rivet's engine alone, which refuses the commits of an old owner (run by the Real engine team: every old commit was refused). `run.py fenced` changes the rows through a second connection to an ordinary SQLite file, which Rivet does not allow, so it tests the conditions and says nothing about two servers.

To know whether a write is the last one, a copy of the frozen computer runs on inside the open transaction. If it ends without asking for anything, write and outcome are committed together. Otherwise the copy is dropped and the call continues after the commit. So the code between two saves can compute twice; it can do nothing else.

## Waking up

Rivet does not start the actors of a lost server by itself. The runner's repeating job `_frozen` (`FROZEN_WAKE_MS`) serves both kinds of saved calls. For the table it is set and confirmed **before** the first accept. It is removed only when it fires and finds nothing open, nothing in memory and no commit in doubt. While the removal is on its way, whoever needs the job waits until it is set again.

If seven commits or starts in a row stay without a clear answer, the actor stops, because Rivet closes a database for good after some errors. Its open calls keep the job, so it starts again.

**A confirmed job does not promise that the actor is woken.** Rivet confirms the job before its engine has the alarm. If the server dies in between, a saved call waits until somebody visits the actor (`tests/real/RESULTS.md`). The watcher closes this gap. While it is off, a caller that needs the call to go on has to ask again with its number.

**Sleep.** The job stays when Rivet puts the actor to sleep. With `FROZEN_SLEEP_REMOVES_JOB=1` it goes then if nothing is saved; it still stays as long as a call is open, a commit is in doubt or the rows are not read yet.

## The watcher

`FROZEN_WATCHER=1` with a `FROZEN_KEY` switches it on. **It is off by default.** An earlier version closed the gap on Rivet's real engine, but its proof of the alarm below was wrong. The proof of this version ran there with `main` 80f49eb: 31 runs, never ready without an alarm ([tests/real/RESULTS.md](../tests/real/RESULTS.md), section 10).

One small actor for each pool, `_frozen_watcher`, lives inside the server. It keeps the name of every actor with open calls. The rules are those of `sim/watcher.py`, proved in `model/wake`; `watch.c` holds them for both sides.

| | |
|---|---|
| **Before the first accept** | The actor sends `_store [its ID, 30000]`. It accepts nothing until its job is confirmed **and** the watcher has answered with a number. No answer: again after 2 s |
| **When nothing is open** | `_remove [its ID, the number]`. If that is lost, the next visit repeats it |
| **A visit** | The watcher sends `_visit [number]` to an actor it has not heard of for 30 s, then every 10 s. That it starts is most of it: a starting actor goes on with its saved calls. The visited actor alone says whether something is open |
| **A new watcher** | Takes no actor (it answers 0) until the engine is known to have the alarm of its own job, see below. Whoever asked asks again after 1 to 2 s. The job is never removed |
| **An actor that does not exist** | The engine answers 404. The row stays, because only its actor may say that nothing is open. It is visited after 20 s, then twice as long each time, at most an hour |

- **It costs** about two extra commits, both of the watcher, for each call to an idle actor. An actor whose calls stay open for longer than 30 s is visited every 10 s.
- **When the watcher is away**, actors that need it accept nothing: callers wait or hear "unknown", and nothing is lost.
- **How it knows that the engine has its alarm.** A confirmed job does not prove it, and neither does a job that runs: an overdue one runs at every start, also at one that a request caused (seen by the Real engine team, 7 of 7 stranded). So a watcher that is not ready sets its job, waits for the confirmation, and asks to sleep. Rivet puts it to sleep only after the engine has read that wish, and the engine reads what one actor says in the order in which it was said. So at that moment it has read the alarm. Only then "ready" is saved. Every life that is not ready does all of it again.
- **What this rests on** was read in Rivet's source, not run: `cron_every` returns after the alarm was put in line, the wish to sleep takes the same line, and only the engine's answer leads to `ON_SLEEP`. **One gap is left:** the engine can send an actor away by itself. If that happens in the milliseconds after the wish, and the server then dies before either message has left it, the watcher takes a wrong proof. That needs both, once in the life of a pool. `tests/calls/watcher.py gap` tells this story and fails.
- A stranger's request to the watcher is refused, but it still starts the watcher, as any request starts an actor. It cannot hold up the proof.
- Calls without a number do not use the watcher.

## Calls that ask other actors

`FROZEN_ASKS=1` with a `FROZEN_KEY` switches it on. **Off by default.** Run on Rivet's real engine with `main` 80f49eb ([tests/real/RESULTS.md](../tests/real/RESULTS.md), section 11), not with the version of today. Inside a call that has a number of its caller, a program uses Rivet's own client: `waiter.Waiter.at("w1").order(...)`. The computer is frozen until the other actor's outcome is saved here. The rules were proved in `model/between`.

- **Saved before it is sent.** The request and the call's place are one row in one commit. Every attempt sends the body in that row, under a new seal. A program that would compute another request the second time cannot.
- **The number** is `ask:` and a hash of the namespace, the actor, the call's number and its step, see below. It says nothing about an attempt. The receiver runs it like any numbered call: once.
- **Silence is no failure,** and neither is a reply without a good seal. The same body goes again after 0.1 s, then twice as long each time up to about 13 s. One attempt waits up to 60 s for the outcome, so a call that takes hours is asked for again and again and still runs once.
- **A deadline** is a header: `.with_header("frozen-deadline-ms", "5000")`. When it passes, the program gets `call.deadline`. That is the asker's own outcome and says nothing about the other side, which may still do the work. Without the header the time is `FROZEN_ASK_MS`, one hour unless it is set, so no call waits for ever, not even for an actor or an action that never comes. The time is saved with the request: a restart or another setting does not change it. A program that asks for work of many hours has to name a longer time.
- **The answer is kept** at the receiver until the asker says that it is saved (`_thanks`), not for 7 days. Thanks can be lost, or come before the answer when a deadline has passed. So after ten minutes the receiver asks whether the answer is still needed (`_needed`), then after twice as long each time, at most a day. The asker says thanks again only if its call is over. The receiver does this at its next start, or when a new numbered call comes, and no job wakes it for that. So an answer whose actor never starts again, and gets no call, stays: it costs storage and nothing else, and this is accepted.
- **While a call asks it does not have the turn**, so the actor can be asked back. Two calls that wait for each other's answers end when the first deadline passes.
- **What the program hears** besides the other side's own errors: `call.deadline`; `call.too_large`; `call.gone`, `call.refused`; `wall.not_offered` when requests are off, the call has no number, or the client was given parameters, a create input or another header.
- A server without this version, or without the key, gives no reply that counts: the asker asks until the deadline.
- `FROZEN_ASKS` belongs on every server of the pool: one without it runs requests, but cannot ask about old answers.
- **The bytes of the number,** for every request that leaves an actor: `ask:` and 64 lower-case hexadecimal digits, the SHA-256 over the namespace (16 bytes) and the actor (16, both as in `runner/owner.c`), the length of the call's number (8 bytes, the lowest first) and the number, and a counter (8 bytes). For a call without a number of its caller the number is empty, and the server's own number of the call (8 bytes) follows it. The counter only rises and is saved before the request is sent. Here it is the step, so it has gaps. For the namespace 00 to 0f, the actor 10 to 1f and the counter 3, the call `n-1` gives `ask:45939e684fb495d328aa1f5d4ba0dd7547b189eea7cd19b2dab73c9fe5678a0c`, and the server's own call 7 gives `ask:5d86a6a0f55730f15301997ec87438d95032b545f30bd95a73492e6cfcbf25e6`.
- An asking actor stays awake. It does not sleep until the answer comes.

While a call asks, its place begins with a format number that older servers do not know. They leave the row alone.

## Cancelling

`_cancel [number]` ends a call; `cancel` in `client.mjs` does the retries. Whoever may send actions to the actor may do that, as with `_attach`.

- **One outcome.** It waits until no commit is on its way, because that commit may be the end of the call. Then the call ends as `call.cancelled`, or the one who cancels hears the outcome that was there first. Everybody who asks later hears the same.
- **What the call has written stays.** Nothing is undone. A computation that runs is thrown away, and a wait or a request to another actor ends. That actor is not told and finishes its work; its answer goes once it asks whether it is still needed.
- **A call that has not come yet** can be cancelled too. The number gets a row that has ended, or a request that is still on its way would run later. Such a row is kept like any other.
- It also ends a call whose program image is missing.
- The calls of other actors (`ask:`) cannot be cancelled here, only at the actor that asked.

## Events

`FROZEN_EFFECTS=1` gives every event of a numbered call (`rivet.Events.broadcast`) a number. **Off by default.** On Rivet's real engine (bb43c74, Linux, process wall, [tests/real/RESULTS.md](../tests/real/RESULTS.md), section 25) the server was killed around the sending in 9 of 10 runs: the three calls of each run ended once, and an event that was sent twice had the same number. Where the client got both, `onceEach` passed one on, 3 of 3. Without the setting an event is sent at once, and a call that goes on after a restart can send it a second time with nothing that shows it.

- **Saved before it is sent.** The event and the call's place are one row in one commit, one more than without the setting. Whenever the call is taken up from that row the event is sent, each time with the bytes of the row. Every attempt has the same number and the same content.
- **The number** is one more argument at the end, the map `{"frozen_ask": "ask:..."}`, made as described above from the step. Old clients ignore it.
- **Hearing an event once.** `onceEach(handler)` in [`client.mjs`](client.mjs) drops an event whose number the handler has already had, and takes the number away from the arguments. Each handler remembers the last 10,000 numbers (`most`), which took 1.6 MB in Node 24.22. A repeat that comes after 10,000 newer events is delivered again, and so is a repeat after the page or process has started again. Whoever must never act twice saves the numbers. A repeat comes when a server takes the call up again, so it is usually only the outage behind the first one.
- **What the program hears** is what Rivet says to the last sending. Arguments that are no CBOR array of a known length are refused as `wall.bad_event`, and nothing is sent.
- **A broadcast is an attempt, not a delivery.** An event can be missed as well as repeated. On Rivet's real engine a server was killed between sending and recording 9 times: each time the event was sent twice under one number, and the connected client got it not at all in 4 runs, once in 2 and twice in 3 (the Real engine team's runs, with another version of the server). Nothing tells a client that it has missed one. **A client that needs the state asks for it after every reconnect**: `stateAtOpen(conn, load, show)` in `client.mjs` does that at each opening of the connection.
- **Limits.** The number only makes a repeat visible, it does not prevent it. A server without the setting still sends an event that is already saved, with its number.
- While an event is saved, the row begins with a format number of its own (1001), which older servers do not know. They leave the row alone.

## Planned calls

With `FROZEN_PLANS=1` a program can plan a call of its own actor for later (Rivet's `schedule`), from calls with a number and without. The table's part is in [`planned.h`](planned.h). The runner's part, the request of the program and the repeating job, is in `runner/plan.c` and [docs/effects.md](../docs/effects.md). **Off by default.** Run on Rivet's real engine with bb43c74, on a Mac behind Apple's hypervisor and on Linux behind the process wall ([tests/real/RESULTS.md](../tests/real/RESULTS.md), section 23).

- **The row is the truth.** A planned call is a row of `_calls` with state 4, saved in the transaction of the step that plans it. So it is there exactly if that step is. Its number is `due:` and the digits of an outward request: for a call with a number they follow from that number and the step, for one without from its ID and a counter in its row. So a step that is repeated names the same row, and the row stays as it was first saved. No caller can use such a number, for any of the actions.
- **When it is due** the table reads the row and runs it like any other call. A server that is awake has a timer for the earliest row. Otherwise the next start or the next firing of the repeating job does it. While it is due and has saved nothing, the job has its shortest period, 5 s, and further plans do not move the next firing. Nothing is saved to begin with: if the server stops before the first save, the next one reads the same row again. From the first save on it is an open call.
- **Nothing falls between.** Whoever wants to remove the repeating job asks first whether a row waits for later, and then `calls_open` (is one open or due?). `calls_open` must be asked again when the answer is there, also if it said no before: a row that becomes due between the two questions would otherwise be in neither. A row that waits is in the first, and from its due time on in the second too. So the job may become slower while a row waits, but it never goes. Rivet keeps no order between two requests, so a row may have begun and saved before the page was read. Then the page is empty or shows a later row, and the job keeps its period.
- **Which program.** It starts on the image of the server that takes it up, because it has only its input so far. After that it stays on this image like every call.
- **Cancelling** (`planned_cancel`) works until the table reads the row to start it. The number stays and never runs. After that it answers that there is no such row.
- **Limits.** A planned call is late when the actor sleeps and its job fires late. If a server dies just after the job has fired and before it has set it again, the call waits for the job's next period: 15 s while a call is open, else up to `FROZEN_SLOW_WAKE_MS` (10 min). Listing and cancelling from a program are not offered yet. The watcher is no help here, because it does not know rows that only wait. All rows that are due at one time are read at once, each with its input. Nobody can ask for the outcome from outside. An older version with the rule of "Rows of a kind that this server does not know" leaves a waiting row alone and names it in its log; it starts when a newer server has the actor again. A version from before that rule does the same only while the row has a plain sum; a sealed one it ends as damaged (both run: `tests/calls/run.py back`, and on Rivet's engine, [tests/real/RESULTS.md](../tests/real/RESULTS.md), sections 23 and 24).

## Messages that only a server may send

Whoever may send actions can send any action. So `_store`, `_remove`, `_visit`, `_thanks`, `_needed` and every request between actors are sealed as [docs/seal.md](../docs/seal.md) describes under "In a message", and so are the replies. A message without a good seal is refused as `wall.not_allowed`, and nothing is written. A reply without one counts as none. A caller cannot use a number that begins with `ask:`.

**Who the receiver is.** The seal names the receiver, and `docs/seal.md` takes the hash of its ID for that. A request from a program, and one to the watcher, goes to a name and a key, and the sender does not know the ID. For these the receiver is the first 16 bytes of SHA-256 over: the length of the name (8 bytes, the lowest first) and the name, the number of parts of the key (8 bytes), and each part with its length before it. A receiver accepts both.

**A name and a key outlive an actor, an ID does not.** If an actor is destroyed and created again under the same name and key, a request to the name still has a good seal, and the new actor's empty table would run it a second time. So the asker uses the ID as soon as it knows it. A receiver that has to answer "unknown", because its server is going or its storage is in doubt, says its ID under the seal (`frozen_id`). The asker saves it in `_known` and sends every later attempt and the thanks to that ID, also after a start. If that actor is gone, nobody answers, and the asker waits until its deadline.

**The limit:** until the first such reply the asker knows only the name. If the receiver takes the request, its server dies without a word, and it is destroyed and created again before the next attempt, the new actor runs the request again. The same holds if the reply that names the ID was not saved before the asker's server died. Do not destroy an actor that others may still be asking. `tests/calls/between.py recreated` shows both, what is prevented and the limit.

`FROZEN_KEY` is read as `docs/seal.md` says: 64 hexadecimal digits, up to four keys with commas between, the first one seals. That page also says how to replace a key. Without a key the watcher and requests stay off, and the server says so when it starts.

The key, the engine's address and its token stay in the server: `tests/calls/between.py secret` looks for them in every database, letter, history, log and message. A message can be sent again by somebody who has seen it: a repeated request finds its number, repeated thanks find nothing, a repeated `_remove` or `_visit` carries an old number, a repeated `_needed` costs a look.

## When the machine under a computer fails

This is no failure of the call: its row is right, so nothing is recorded. A new computer goes on from the row after a pause (25 ms, then twice as long each time). After seven failures in a row without a save in between, the actor stops; row and job stay, and callers hear "unknown".

## After a deploy

A call belongs to the build that accepted it: its row names it, and only that program runs it, from its start to its end. With `FROZEN_IMAGES` ([runner/images.h](../runner/images.h)) a server of another build takes the image from the store and goes on with the call, also with one that asks another actor. A call that is new starts on the server's own image. Without the setting, open calls wait for a server of their own build. Which old programs are still needed: [docs/saved-calls.md](../docs/saved-calls.md).

- **The row and its place name the same program.** If they do not, the row was written by hand. The call ends as `call.damaged`, whichever images are loaded.
- **An image that is missing** is looked for at each start of the actor and each time its job fires. So after the image has arrived a call waits for at most one interval (`FROZEN_WAKE_MS`, 15 s).
- Nothing checks whether an old program can live with tables that a newer one has changed.

## Stopping a server

When Rivet wants the actor to leave (`settled` in `runner/dispatch.c`), the table takes nothing new. What waits is in its row already. What computes goes on until its next save, at most for `FROZEN_FINISH_MS`; then it is thrown away and goes on elsewhere from its row. Callers hear "unknown" as soon as the storage owes the actor no answer. Until then their open requests keep the actor here.

## Rows of a kind that this server does not know

A newer server may leave rows that an older one cannot judge. Such a row **stays byte for byte as it is**: it is not ended, not run, not forgotten. The log names it with a running count, whoever asks for its number hears "unknown", it keeps the job, and the actor's other calls go on. `call.damaged` is only for a row of a known kind whose check fails, because nobody can take that end back.

| Not known | Known are | |
|---|---|---|
| the column `state` | 0 to 4 | looked at before the sum. 4, a call for later, is the mark by which older servers leave it alone |
| the length of the column `seal` | 32 bytes, the plain sum, and 40, the keyed seal | looked at before the sum. A longer one is not known and stays. Any other length below 40, also none at all, is damage: [docs/seal.md](../docs/seal.md) keeps those free for ever. A seal under a key that is not here stays too |
| the format of the place | those of `runner/row.c` | looked at after the sum |

**So a change must show.** Whoever gives a column another meaning, or lets the sum cover something else, takes a new state or a longer seal, never the old one.

**Servers from before this rule** (run against such rows, commit ebea085):

| Row | Such a server |
|---|---|
| a new state with a right plain sum | leaves it alone and runs the other calls. Who asks waits, or hears "conflict" for another input |
| a new form of the place with a right plain sum | the same |
| any row that has not ended, with a seal of another length | **ends it as `call.damaged`. This cannot be undone** |
| an ended row with a seal of another length | says "unknown", but forgets the answer after `CALL_KEEP_MS`, or when another actor says thanks |

So a server that writes another kind of seal may only run where going back stops at a version with this rule.

## A damaged value must not hide a row

A damaged row can only end if a query still finds it and the write that ends it still matches it. So we asked each query: can one damaged value make a row invisible? The test is `run.py hidden`.

| Query | Can it hide a row? | What the server does |
|---|---|---|
| start: rows that are open | No. Every row with another state than 1 to 4 is read, and judged by its seal | |
| planned rows that are due, by `owner` and `due` | It did, by `owner` | It leaves out only the owners that a right row of another actor has shown, and reads the rest |
| the next planned time, for the timer and the job | It did, by `owner`, and a `due` of 0 counted as "none": then no planned call of the actor started | The same, and 0 counts as due now |
| a planned row whose `due` is far too late | It waits for that time | Each start also reads the row that is due last |
| the write that saves or ends a call, by `number` and `step` | It did, if the number was empty or a blob, or the step no number. The write matched nothing, and **the whole actor stood still** | It asks for exactly what it read |
| in memory, by `number` | It could, if a damaged number looks like another call's | Such a row gets a name that no caller can use |
| forgetting old answers, by `state`, `ended` and `seal` | Yes: the answer is kept for ever | Nothing. Nobody waits for it, and who asks hears "unknown" |
| cancelling a planned call, by `number` and `due` | Yes: it says that there is no such call | Nothing. The call ends as damaged when it is read |
| one row by its `number` (who sends or asks) | **Yes, and that stays:** a call whose number is damaged has lost its name | It ends as damaged. Whoever sends the old number again starts a new call |
| any, by `state` | **Yes, and that stays:** an open row that says 1, 2 or 3 is read by nobody until somebody asks for it; then the seal fails and they hear "unknown" | Finding it would mean reading every kept answer |

No query looks for `build`. The columns with a fixed length (`owner`, `build`, `input`) and the number are checked before the seal: with another length the row is damaged, also under a key that is not here.

With a key, a row whose first 16 bytes of `owner` are changed looks like another namespace's. It stays, and no log line names it, because a copy of a database is full of such rows.

A copy of a copy holds planned rows of two other actors. It knows the one whose row is due last at once, the other when a row of that one is due; until then its job stays.

## Limits

- Answers are kept for 7 days (`CALL_KEEP_MS`) and at least that long: they go at the next start or request after it. The numbers stay for ever, so the table grows by one small row per call.
- One numbered call of an actor computes at a time, and the actor has one commit on its way at a time.
- A call whose program image is missing stays, is named in the log at every start and keeps the job, so its actor is woken again and again. `_cancel` ends such a call; so does `tools/saved.py`, which needs no number but the key ([docs/saved-calls.md](../docs/saved-calls.md)). It is damage inside a place that only shows when the image is there: such a call ends then.
- The removal of the job does not carry a life number. That an old server cannot remove the job of a newer one rests on Rivet's fencing. The Real engine team ran exactly that on Rivet's engine (`stale-remove` in [tests/real/RESULTS.md](../tests/real/RESULTS.md)) with its own test server, not with this one.
- An older server ignores the number and runs the call each time.

## Tests

    calls/build.sh                    the server of runner/server.files against the stand-in for Rivet
    tests/calls/image.sh              the test program (KIT=Rivet's Blood kit)
    tests/calls/run.py                every mode; they are described in its first lines
    OLDER=file tests/calls/run.py back    an older server has the actor in between; build it from its own checkout with calls/build.sh
    tests/calls/planted.py            removes each check once; a test must turn red
    OUT=build/bin/everypoint STANDIN=tests/everypoint/rivet.c calls/build.sh    the same server for tests/everypoint
    tests/calls/watch.py 10           watch.c in the simulator, against the reference; watch_planted.py takes its rules out
    tests/calls/watcher.py            the watcher as an actor of the server; watcher_planted.py takes its rules out
    tests/calls/between.py            calls that ask other actors: one real server for each actor, and the letters between them
    tests/calls/between_planted.py    takes the rules of requests and seals out
    tests/calls/other.py planted      the bytes of requests, replies, saved requests and sealed messages, also cut off at every place; with planted faults
    tests/calls/post.py planted       the way over HTTP against a small gateway, with planted faults
    node tests/calls/client.mjs       the client, with planted faults
    cc -O2 -o build/bin/decide calls/pipe.c calls/decide.c && sim/run.py --decisions build/bin/decide --sleeps --cleans
    tests/calls/decide.py 5           decide.c gives the same histories as the reference, also asleep and at the limit of open calls

The stand-in writes the history of each story, also of events with a number and of planned calls, and `history/check.py` judges it (`history/FORMAT.md`). The faults in `planted.py` whose names begin with "judged" count only if that checker names the broken rule.

The stand-in is not Rivet. On Rivet's real engine the table of calls, the watcher, requests between actors, numbered events and planned calls have run ([tests/real/RESULTS.md](../tests/real/RESULTS.md)): planned calls, events, sealed rows and rows that are not known with bb43c74 (sections 23 to 25), the others with earlier commits (sections 0, 7, 10 and 11).
