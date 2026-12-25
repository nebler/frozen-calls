# What a server decides, as an interface

The rules for one actor, apart from everything that touches disk, network, clock or processor. The reference is [decisions.py](decisions.py). The runner's own decision functions fit this interface if the simulator accepts them in its place. **Status: proposed. Tested only with the reference.**

```
actor   = new(life, me, rows)
actions = on(actor, event, fields)
```

- **Pure.** No input, output, clock, randomness or shared state. The same calls give the same actions.
- **One at a time.** `on` is never called for the same actor from two threads, nor again before the server has taken over the actions of the last call. The server carries them out **in order**.
- **The end.** `gone`, `empty`, `asleep` and `reopen` are always the last action. After one of them the object gets no more events. It may also simply stop getting events, when the process ends.
- **Numbers** are signed 64-bit integers. **Call numbers, inputs, values, connections and payloads are opaque**: compared or passed on, never read.
- **The payload** is the saved computation: a memory image of some KB, or a small frame of some ten bytes made by the compiler. The decisions get a handle and give it back. Nothing here depends on which it is.

## `new`

`life`: the number that the start transaction raised. `me`: namespace and ID of this actor. `rows`: every row of the table of calls, read in the same transaction.

| Row field | Meaning |
|---|---|
| `call` | The number |
| `step` | 0 when accepted, +1 with every commit of this call |
| `state` | `open` (can compute), `waiting` (for a time), `asking` (another actor), `sending` (a request to somebody outside), `later` (a scheduled call that is not due yet: `step` 0, no open call), `ended`, `forgotten`, `damaged` |
| `input` | Hash of the input, or null for a call that was cancelled before it came |
| `parent` | The call of another actor that asks, or null for a caller from outside |
| `of` | Namespace and ID of the actor that made the row. Differs from `me` in a copy |
| `runnable` | The image of its build is here. The server finds this out, the decisions never see a build |
| `due` | `waiting`, `later`: wall time in ns when it ends |
| `child` | `asking` (then `due` is the deadline of the request, or null): `call`, `to` and `input` of the saved request |
| `sends` | `sending`: `effect` (the number), `how` (`broadcast` or `request`), `to` and `input` of the saved request. Otherwise null |
| `reply` | `[value, fault]` right after a reply was saved, null after the next commit |
| `value`, `fault` | `ended`: the outcome. A failure has a `fault` and no `value` |
| `payload` | Null before the first save and after the end |

## Events

| Event | Fields | When |
|---|---|---|
| `opened` | | Once, first |
| `ask` | `conn`, `call`, `input`, `parent` | A request arrived. `conn` names who waits for the answer |
| `cancel` | `conn`, `call` | Somebody wants this call to end |
| `again` | `conn`, `call`, `successor` | A person starts this call again on new code, under the number `successor`. Can come more than once. Optional, like `rest`. A program that does not know it gets `cancel` |
| `alarm_set` | | The alarm of the last `set_alarm` is stored |
| `effect` | `call`, `run`, `op` | The computing of this `run` reached its next request. At most once for each `run`, never after `kill` |
| `committed` | `ticket`, `due`, `later` | The transaction happened. `due` for a wait or a request with a deadline, else null. `later` only if the change had a scheduled call: its time |
| `fenced` | `ticket` | It was refused and **certainly did not happen**: another life, or the saved place has moved |
| `unknown` | `ticket` | No answer in time, or an error that does not say whether it happened |
| `due` | `call`, `step` | The time of `wake_at` has come. The same `step` as there, because the call may have moved on. It also means nothing while a commit for this call is on its way: that is its cancel, or a takeover, and the call must not get the turn (planted `wait_ends_during_its_cancel`). After a takeover or `kept`, ask for the time again (planted `time_lost_during_a_takeover`). So it can come twice for one `step`: a call that computes or has its turn already gets no second one (planted `time_told_twice_runs_twice`) |
| `answer` | `call`, `child`, `value`, `fault` | The other actor's outcome for request `child`. Can come more than once |
| `sent` | `call`, `effect` | A broadcast was handed to the engine, or the receiver of a request has confirmed this number. Comes again until `send_done` |
| `planned` | `call`, `row` | Only from a server that works from the rows, see below: a scheduled call is due. `row` is in the form of the rows of `new`, with the state `open` and without a time, or `damaged` |
| `thanks` | `call` | The asker has saved our answer |
| `needed` | `call`, `child`, `to` | The actor `to` still keeps its answer to our request `child`. Say `thanks` only if `call` is **over**. "It does not wait for this" is not enough: another server may have the actor by now, and its row may be further than the memory here (planted `thanks_while_the_asker_is_open`) |
| `forget` | `call` | The time to keep an outcome is over |
| `image_back` | `call` | The missing image is here now, and the saved place was checked with it. Until then the call stands still: it computes nothing, asks no other actor and hears no deadline (planted `asking_call_not_taken_up`). If the place turns out to be damaged only now, start a new life, in which the row has the state `damaged`: that ends the call |
| `converted` | `call`, `step`, `payload` | The newest image has made a frame of its own from the frame saved at `step`: it can take the call over. Send it for every open call at the start, after a new default, and after a wait or a request was saved. If the call has moved on, computes, or has a commit on its way, nothing happens. Optional: only sent to a program that says so (`--takes`) |
| `kept` | `ticket` | The transaction of this takeover changed nothing, because of the image or the tables. The life is still the newest. The call goes on with its old image |
| `drain` | `limit` | Leave. Calls may compute this many ns longer |
| `cut` | | That time is over |
| `left` | `conn`, `call` | The caller on this connection has gone. The call goes on. Optional, like `rest`: only sent to a program that says it knows `rest`, `left` and `again` (`--sleeps`) |
| `rest` | `now` | Nothing has happened for this actor for a while. `now`: wall time. May be sent at any time, or never. Optional |

Every `commit` gets exactly one of `committed`, `fenced`, `unknown`, and for a takeover also `kept`. Whatever comes after it for this ticket is dropped by the server. **An error like Rivet's `internal_error` is `unknown`, never `fenced`.**

`op` has `kind` and the new `payload`, and: `saved` (`value`: hash of the write), `waiting` (`wait`: ns), `outgoing` (`child`, `to`, `input`, and `wait`: ns until its deadline, or null), `effect` (`effect`, `how`, `to`, `input`), `ended` (`value` or `fault`, no payload). `saved` can have `later`: `call` (a number that begins with `due:`), `input` and `wait` of a scheduled call.

## Actions

| Action | Fields | The server must |
|---|---|---|
| `commit` | `ticket`, `change` | Send one transaction, see below. At most one is on its way for each actor |
| `run` | `call`, `run`, `row` | Restore the payload (or start from the input), hand in `reply` if there is one, compute until the next request |
| `kill` | `call`, `run` | Throw this computing away |
| `reply` | `conn`, `call`, `value`, `fault` | Send the outcome. Faults of the table itself: `conflict` (other input), `refused` (a copy does not have this call), `gone` (forgotten), `busy` (too many open calls, nothing was saved: ask again later) |
| `unknown` | `conn`, `call` | Say "unknown, ask again with this number". Never a failure |
| `wake_at` | `call`, `due`, `step` | Send `due` at that wall time, not earlier |
| `forget_at` | `call` | Send `forget` when an outcome has been kept long enough |
| `request` | `call`, `child`, `to`, `input` | Send the saved request, **the same bytes** every time, again and again until `request_done` |
| `request_done` | `child` | Stop that |
| `send` | `call`, `effect`, `how`, `to`, `input` | Send this saved request, **the same number and bytes** every time. A `broadcast` once in each life, then `sent`. A `request` again and again, and `sent` when its receiver confirms |
| `send_done` | `effect` | Stop that |
| `thanks` | `child`, `to` | Tell the other actor, once. It can be lost, or come before the answer exists. `ask_needed` makes up for both |
| `ask_needed` | `call`, `parent` | Send `needed` to the asker's actor. That may have to be started first: some tries, until `thanks` comes. The asker's address must be in the row, so put it into `parent`, which the decisions only store. Optional: a program that never sends it keeps some answers for ever. With `--cleans` the simulator checks that none stays |
| `refuse_row` | `call` | Report a damaged row, once in each life. A `commit` that ends the call with the fault `damaged` follows |
| `set_alarm` | | Store the wake-up outside the actor, repeat until it is stored, then send `alarm_set` |
| `alarm_at` | `due` | Like `set_alarm`, but the actor is needed only from this wall time on. The newest of both messages counts, whatever arrives later |
| `asleep` | | The alarm is stored and nothing is to be done. Give the actor back. Always the last action |
| `drop_alarm` | | Delete it, if it is still the one of the last `set_alarm` |
| `cut_at` | `limit` | Send `cut` after that time |
| `reopen` | | Run the start transaction again, but only if this life is still the newest. Then a new object |
| `gone` | | Another life exists. Stop acting for this actor |
| `empty` | | Nothing of this actor is left here. Say so to the placement service |

## A server that works from the rows

The table in `calls/` keeps two things from its decisions. Both ways are right, and each has its scenario: `outward` for the one above, `planned` for this one.

- **Scheduled calls.** The commit that makes the row does not come back with `later`. The server knows when the first row is due, reads the rows that are due then, and says `planned` for each. The decisions ask for the alarm if they have none, and treat the row like one of `new`. Nothing is saved for that: no `begun`. **The row waits for later until the call's first save**, and another life reads it again. In the history the call's `accepted` belongs to that first save.
- **Requests to somebody outside.** The computing asks for a plain `saved`; that the saved place holds a request is the server's business. After that commit comes `run` as usual, and the server **first sends what the row says and waits until it is handed over or confirmed**, then lets the call compute (planted `event_does_not_hold_the_call`). The same after a start, because the row still says it (planted `saved_event_sent_only_by_its_life`). The next save of the call says that it was sent. In the history `effect` and `effect_done` stand right before that commit's own line, with its step.

What the server then has to do itself:

1. **`drop_alarm` and `alarm_at` come from decisions that do not know the waiting rows.** Ask first whether a row waits for later. If one does: do not remove the alarm but set it to that time (planted `open_or_due_before_later`), and never sleep longer than until then (planted `sleeps_past_a_planned_row`).
2. **Cancel a row that waits** with one statement of its own, which must not end a row that was already read to start it (planted `cancel_ends_a_row_that_begins`). From then on `cancel` goes to the decisions.
3. **Send a request only after the commit that saves it** (planted `saved_event_sent_before_its_save`).

`sim/pipe_check.py` runs `planned` with the C decisions from the day `calls/pipe.c` knows the event `planned`, and says until then that it is left out.

## The repeating job of an actor

On Rivet the alarm is one repeating job for each actor. [plan.py](plan.py) says when it has to fire, as a function of events like the decisions; `sim/test_plan.py` tells stories with it, and `sim/plan_check.py` compares the runner's own functions (`plan_period`, `plan_beat`, `next_step`) with it. The rules, each with a planted mistake:

1. A start asks for the rows first and sets the job then (`start_sets_the_job_before_it_reads`).
2. While a call is open the job has its usual period, or a shorter one if a row is due sooner (`usual_period_pushes_the_job_past_a_row`, `slow_job_kept_for_a_new_call`).
3. Before the job goes or gets its long period: first "does a row wait for later?", then "is any call open or due?". A row counts as waiting until its call has saved something, so it is never in neither answer (`due_row_is_in_neither_answer`; the order itself is proved in `model/later`, planted `AsksForOpenOnesFirst`).
4. An answer is thrown away if a row was written since the question. That is counted when the commit is sent and again when it is answered (`answer_from_before_a_plan_counts`).
5. One change of the job at a time. The period is computed when the change is sent (`two_changes_of_the_job_at_once`).
6. While a row is due the job has its shortest period, 5 s, **also when its call has started here** (`due_row_that_began_gets_the_usual_period`). The row stays until the call has saved something, and a server that stops before that is noticed at the next beat. So the question is always for the first row of all, due or not (`due_row_is_passed_over`: seen on the real engine, [RESULTS](../tests/real/RESULTS.md) §17), and asked again when the first one has come due (`next_row_unknown_after_the_first`). A due row hides the next one, but no beat is sooner than 5 s anyway. Setting the same period again keeps the next beat (§15).

**What no rule can take away:** when the job fires, Rivet moves it on by its *present* period. A server that dies before it has set the job again leaves the next beat one whole period later: up to the longest period (`FROZEN_SLOW_WAKE_MS`), for every row of the actor, also one that was not due yet. So the longest period is the price of one stop at a bad moment.

## The transaction behind `commit`

`change` has `kind`, `call`, `step`, and by kind:

| `kind` | More fields | Row afterwards |
|---|---|---|
| `accepted` | `input`, `parent` | New: step 0, `open`. The server adds build, `of` and start time |
| `saved` | `value`, `payload`, `later` | `open`. The call's writes are in the same transaction, and so is the row of the scheduled call: step 0, `later`, `due` computed once from its `wait` (planted `schedule_after_the_commit`, `schedule_before_the_commit`) |
| `begun` | `input` | For a row in the state `later`, otherwise `fenced` (planted `scheduled_call_begins_twice`): `open`, step 0. In the history this is the call's `accepted` |
| `effect` | `effect`, `how`, `to`, `input`, `payload` | `sending`, with `sends` |
| `effect_done` | `effect` | `open`. Only after `sent`. What came back is not kept |
| `waiting` | `wait`, `payload` | `waiting`. The server computes `due` once, saves it, and returns it with `committed` |
| `outgoing` | `child`, `to`, `input`, `wait`, `payload` | `asking`. The server computes `due` from `wait` once and saves it |
| `incoming` | `child`, `value`, `fault` | `open`, with `reply`. The payload stays. The fault `deadline` is the asker's own: the time was over. A reply that comes later changes nothing |
| `ended` | `value` or `fault`, and `successor` after `again` | `ended`, payload deleted. If there is no row yet (cancelled before it came), it is made. With `successor`: the fault is `cancelled`, and the **same transaction** makes the row of the successor, like `accepted`, with the old input and the newest image that can live with the actor's tables |
| `taken_over` | `payload` | The state, `due`, `child` and `reply` stay as they are. New: the payload, `step`, and the image's name, which the server adds. All three in this one transaction |
| `forgotten` | | `forgotten`: the number stays, everything else goes |

A takeover has two more guards in its transaction. The new image is not closed in this actor (planted `takeover_into_a_closed_image`). And it can live with the actor's tables, or this call was the last one that held their change back; then the change is made in the same transaction (planted `takeover_ignores_the_tables`). If one of them says no: nothing is written, `kept`.

In one transaction: (1) the life is still the newest, (2) for `accepted` there is no row and the build is not closed, for `begun` the row is `later`, otherwise the row's step is `step` - 1, and a damaged row can only get `ended` with a fault, (3) write data and row. If (1) or (2) fails: nothing is written, `fenced`.

## What stays with the server

The decisions are only right if the server around them does this. For points 1 to 8 a planted mistake turns the simulator or a model red.

1. **The start transaction** refuses a placement number older than the last one, raises the life, and reads the rows. If the actor is placed here again under a newer number, forget the old object and start a new life.
2. **The wake-up** lives outside the actor's database, is confirmed (`alarm_set`) only when the **engine** has it or a watcher has stored the actor (`wake.py`), not when the job is in the actor's database; it stays until a server that was started by it has set a new one, and **has a place of its own that no schedule of the application can overwrite**.
3. **A watchdog**: when the working thread hangs, the thread that reports to the cluster ends the process. Otherwise the cluster keeps the actor there, or puts it back there.
4. **Images** are apart from the server program. The server runs the image that the row names, also an old one, and only if it knows the payload's format. Otherwise `runnable` is false. Then the call is listed and the alarm stays. An image that is only *not fetched yet* is the same until it arrives, then `image_back`. Check its hash before the first use. After some failed tries give the actor back. If the transaction of a new call chose an image that is not here, `run` waits for it.
5. **The image of a new call** is chosen inside the `accepted` transaction: the default, if it can live with the tables this actor has, otherwise the **newest** image that was written for them. Note that name at each start and accept; a name noted once can belong to an image that is gone (planted `fallback_is_the_oldest_image`). The default comes with every report and with every order to start an actor.
6. **Changing the actor's tables** for a new image: one transaction asks whether every open call's image can live with the new tables, and makes the change. If one cannot, nothing changes and **the actor starts all the same**, on its old tables. Try again at the next start and at the next accept.
7. **Deleting an image**: retire it (it is never the default again), wait until every server that gets actors knows a newer default, list all actors, then close the image in each. Closing is one transaction: no open call needs it, it is not the noted image for the tables, and a mark stays that every later accept reads. A sleeping actor must be opened for this. An image name is never used twice.
8. **Time.** Every wall time (`due`, `began`, `now`) is the time of the placement service, not of this machine: ask for it with each report, take the middle between asking and hearing, and add the machine's own running time. Start no actor before the first answer. With clocks of their own that are ten minutes apart, machines cut waits short by up to a minute or make them many minutes longer. An alarm is given as "in 60 s", not as a time. Whether Rivet offers its time to a server is open.
9. **Limits.** At most 64 payloads in memory and 64 actors starting at once; the rest waits in rows. One turn of 10 ms for each actor that has a call ready, never one for each call.
10. **Elapsed time** of a call is saved with each commit and never falls.
11. **Machines of two kinds.** A machine without a hypervisor continues frames, but no memory images. Before a memory call is accepted (also as a successor), tell the placement that this actor needs a machine with a hypervisor, and wait for its answer; meanwhile the caller hears `unknown`. A machine without one then gives the actor back. Take it back only with `drop_alarm`, and number these messages by life and count.
12. **System messages are sealed** with a key that only servers have: requests, answers, `thanks`, `needed`, and the watcher's messages. The seal covers kind, namespace, receiver, number and content, and is made at each sending. Drop what does not fit before the decisions see it, and record nothing. During a change of the key a server has several: the first one seals, all are accepted, and each start of an actor seals its rows anew. A row whose key is not here: pass it on with the state `waiting`, not `runnable` and without a time, answer `unknown` for its number, and give the actor back after a moment. Refuse an ordinary `ask`, `cancel` or `again` under a number that has the form of a request ([model/README.md](../model/README.md)).
13. **Takeover.** Only the newest image takes over, only a frame, and only if its author declared this place. Its function gets a copy and may refuse; then send nothing. Keep the saved place of each open call, so that `converted` can be made again after a new default. Rules in [model/README.md](../model/README.md), "Frames".
14. **History lines** before and after each act, as in [history/FORMAT.md](../history/FORMAT.md).

## Plugging in a program

`sim/run.py --decisions COMMAND` starts COMMAND and talks to it over standard input and output. One JSON object per line in, one JSON array per line out, flushed. `actor` numbers the objects; many live at the same time.

```
> {"actor": 1, "new": {"life": 3, "me": ["n", "a1"], "rows": [{"call": "c7", "step": 2, "state": "waiting", ...}]}}
< []
> {"event": "opened", "actor": 1}
< [["set_alarm"], ["wake_at", "c7", 1800000009000000000, 2]]
> {"conn": ["c8", 1], "call": "c8", "input": "5e0c", "parent": null, "actor": 1, "event": "ask"}
< []
> {"actor": 1, "event": "alarm_set"}
< [["commit", 1, {"kind": "accepted", "call": "c8", "step": 0, "input": "5e0c", "parent": null}]]
```

- Actions are arrays: the name, then the fields in the order of the table. `conn` comes back unchanged. `payload` is a handle like `"p12"`.
- `sim/run.py --decisions "COMMAND"` must be green: that is the requirement.
- `sim/test_remote.py 2 "COMMAND"` compares with the reference line by line. That is stricter than needed: another order of independent actions is allowed. It finds differences quickly.

## Open

- **A request without a deadline whose receiver lost its image for good** waits until a person cancels one of them. That is decided, not a gap.
- An answer for another actor whose own actor never starts again stays stored: nothing wakes an actor only to clean up.
- After `cancel` of an asking call, the other actor is not told and finishes its work.
- **The C decisions** leave outward requests and scheduled calls to the server, so `sim/pipe_check.py` runs `planned` with them and not `outward`.
- The database changes between builds are not covered.
