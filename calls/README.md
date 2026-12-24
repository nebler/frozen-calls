# The table of calls

A caller gives a call a number and may send it as often as it likes. The work is done once, and everybody who asks with that number gets the one recorded outcome, also after a restart.

| File | What it is |
|---|---|
| `decide.c`, `decide.h` | The decisions, without input or output. The C counterpart of `sim/decisions.py` |
| `calls.c`, `calls.h` | The shell: carries the decisions out with Rivet's C interface and the parts of `runner/`: `store.c` sends the statements, `row.c` writes and checks a place, `owner.c` says whose it is |
| `client.mjs` | The caller's side |
| `pipe.c` | `decide.c` as a program that the simulator can ask |
| `linux/` | what `runner/wall.c` takes from macOS, for `build.sh` on Linux |

`runner/dispatch.c` hands a request with a number to `calls_action`. After that the call runs like any other, except that its statements, its long waits and its end go to the table (`calls.h`).

## What a caller and an author see

**A caller** sends the number as a second argument of the action: `[input, {"frozen_call": "a number"}]`, a text of 1 to 200 bytes. Two reserved actions fetch: `_attach [number]` waits for the outcome, `_peek [number]` looks once. Neither starts anything. `client.mjs` does the retries.

**How the outcome comes back.** With `"frozen_reply": "value"` in the same map (for the two reserved actions: in a second argument), the table tells every outcome as an ordinary value: `{"frozen_call": "answered", "value": ...}`, or for a failure `{"frozen_call": word, "group": ..., "code": ..., "message": ...}`. `client.mjs` always asks for this. The reason is Rivet's real route: of an error only the group and the code arrive; the message is replaced and the metadata is gone. An author may use any group and code, so nobody could tell a recorded failure from trouble on the way. So for a caller that asks for values there is one rule: **an error is never an outcome; ask again with the same number.** A value without the word comes from a server that knows no numbers. The client then stops, because each attempt would run the action again.

**An author** sees nothing new. The program never sees the number, and an error it fails with is recorded as the outcome.

Without `frozen_reply`, the answer comes as the action returned it, and an error of the table carries `{"frozen_call": word}` as metadata where the route keeps it. An error **without** this mark is trouble on the way.

| Word | Error | Meaning |
|---|---|---|
| `failed` | the author's own, or `call.damaged` | the call ran and failed; final |
| `conflict` | `call.conflict` | the number was used with another input; nothing was run |
| `gone` | `call.gone` | the call has ended and its answer is no longer kept |
| `refused` | `call.refused` | this actor is a copy and inherited the number |
| `not_found` | `call.not_found` | only when fetching: no such call here |
| `too_large` | `call.too_large` | input over 65,472 bytes; nothing was run |
| `bad_number` | `call.bad_number` | not a text of 1 to 200 bytes |
| `running`, `unknown` | `call.running`, `call.unknown` | not known now; ask again |

A call without a number works as before and has none of these promises.

## The table

`_life(one, life, who)` has one row. `life` rises with every start of the actor. `who` is a random name of that start, by which a server recognises its own start when the reply to it was lost.

`_calls`, one row per number:

| Column | Meaning |
|---|---|
| `number` | primary key |
| `input` | SHA-256 over the action's name and the bytes of its first argument. The same bytes are the same input |
| `owner` | namespace and actor, as in `runner/owner.c`. A copy has another one |
| `state` | 0 open, 1 answered, 2 failed, 3 forgotten |
| `step` | how many saves the call has behind it |
| `due` | when a wait ends, or 0 |
| `place` | the frozen computer and what it gets when it goes on, in the form of `runner/row.c`. Before the first save: the input. Empty once the call has ended |
| `answer`, `fault_group`, `fault_code`, `fault_message` | the outcome |
| `life`, `build` | who wrote the row; the program image that can continue it |
| `accepted`, `saved`, `ended` | times of day |
| `seal` | SHA-256 over all other columns: notices damage. An actor that writes to its own table can forge it, so the place is checked as well |

## Transitions

T: an action of `model/table`. H: an action of `model/handover`.

| What happens | One transaction | Model |
|---|---|---|
| The actor starts | life + 1; then the open rows are read | T: Start, Load; H: Open, Load |
| First request with a number | first the job is confirmed; then one statement looks and inserts | T: Arrive; H: Register, Save |
| The same number again | nothing, or the same statement, which returns the row that is there | T: Arrive, Fetch |
| A write | the write, the new place, step + 1 | T: Step |
| The last write | the write **and the outcome**, step + 2 | T: Step, twice in one commit |
| The end without a write before it | the outcome, step + 1 | T: Step, or Trap for a failure |
| A wait | the place and `due`, step + 1 | T: Step |
| The reply | none; only after the commit was confirmed | T: Reply |
| A commit whose result is unknown | everything of the actor leaves memory; a new life; the rows are read again | T: Step with fate Lost or Refused; H: Doubt, Raise |
| An answer was kept for 7 days | state 3, the answer goes, the number stays | T: Forget |
| Nothing is open | the job is removed | H: Retire |

Every save has three conditions in its `WHERE`: the newest life is this one, the row is at the step this server started from, and the call is open. If no row matches, somebody else has the actor: this server stops working for it and tells its callers "unknown".

To know whether a write is the last one, a copy of the frozen computer runs on inside the open transaction. If it ends without asking for anything, write and outcome are committed together. Otherwise the copy is dropped and the call continues after the commit. So the code between two saves can compute twice; it can do nothing else.

## Waking up

Rivet does not start the actors of a lost server by itself. The runner's repeating job `_frozen` (`FROZEN_WAKE_MS`) serves both kinds of saved calls. For the table it is set and confirmed **before** the first accept. It is removed only when it fires and finds nothing open, nothing in memory and no commit in doubt. While the removal is on its way, whoever needs the job waits until it is set again.

If seven commits or starts in a row stay without a clear answer, the actor stops, because Rivet closes a database for good after some errors. Its open calls keep the job, so it starts again.

**A confirmed job does not promise that the actor is woken.** Rivet confirms the job before its engine has the alarm. If the server dies in between, a saved call waits until somebody visits the actor (`tests/real/RESULTS.md`). Until there is a second safety net, a caller that needs the call to go on has to ask again with its number.

**Sleep.** The job stays when Rivet puts the actor to sleep. With `FROZEN_SLEEP_REMOVES_JOB=1` it goes then if nothing is saved; it still stays as long as a call is open, a commit is in doubt or the rows are not read yet.

## When the machine under a computer fails

This is no failure of the call: its row is right, so nothing is recorded. A new computer goes on from the row after a pause (25 ms, then twice as long each time). After seven failures in a row without a save in between, the actor stops; row and job stay, and callers hear "unknown".

## Stopping a server

When Rivet wants the actor to leave (`settled` in `runner/dispatch.c`), the table takes nothing new. What waits is in its row already. What computes goes on until its next save, at most for `FROZEN_FINISH_MS`; then it is thrown away and goes on elsewhere from its row. Callers hear "unknown" as soon as the storage owes the actor no answer. Until then their open requests keep the actor here.

## Limits

- Answers are kept for 7 days (`CALL_KEEP_MS`) and at least that long: they go at the next start or request after it. The numbers stay for ever, so the table grows by one small row per call.
- One numbered call of an actor computes at a time, and the actor has one commit on its way at a time.
- A call whose program image is missing stays, is named in the log at every start and keeps the job, so its actor is woken again and again. Nothing here ends such a call yet.
- `cancel` and requests between actors with their deadlines exist in `decide.c`, but the shell does not offer them.
- The removal of the job does not carry a life number. That an old server cannot remove the job of a newer one rests on Rivet's fencing. The Real engine team ran exactly that on Rivet's engine (`stale-remove` in [tests/real/RESULTS.md](../tests/real/RESULTS.md)) with its own test server, not with this one.
- An older server ignores the number and runs the call each time.

## Tests

    calls/build.sh                    the server of runner/server.files against the stand-in for Rivet
    tests/calls/image.sh              the test program (KIT=Rivet's Blood kit)
    tests/calls/run.py                every mode; they are described in its first lines
    tests/calls/planted.py            removes each check once; a test must turn red
    OUT=build/bin/everypoint STANDIN=tests/everypoint/rivet.c calls/build.sh    the same server for tests/everypoint
    node tests/calls/client.mjs       the client, with planted faults
    cc -O2 -o build/bin/decide calls/pipe.c calls/decide.c && sim/run.py --decisions build/bin/decide --sleeps
    tests/calls/decide.py 5           decide.c gives the same histories as the reference, also asleep and at the limit of open calls

The stand-in is not Rivet. Nothing here has run on Rivet's real engine yet.
