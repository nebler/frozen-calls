# The history format, field by field

[docs/contract.md](../docs/contract.md), section 6, fixes the fields and the events. This page says how the checker reads them. It is the reference for writers of histories.

**A run is a folder** with three files: `history.jsonl`, `final.json` (the databases after the run) and `undisturbed.json` (what the test knows beforehand). `python3 history/check.py FOLDER` judges it: exit code 0 pass, 1 broken, 3 does not count.

## history.jsonl

The first line describes the run: `run`, `seed`, `versions` (of everything), `lines` (number of lines of each writer, counted when the files are collected, so that a lost end is noticed), `expect` (moments or rules that must be reached), `end_ns` (how long after the last fault every call must have ended), `ended_ns` (the driver's clock when the run ended), `forks_continue` (copies, as `namespace/actor`, whose author allowed them to continue).

Every other line has `run`, `seed`, `writer`, `seq`, `event`, and the fields that make sense for it. `seq` counts 1, 2, 3 per driver, per `server`, and per actor's journal.

| Field | Meaning |
|---|---|
| `server` | One server **process**. A restarted server gets a new name |
| `life` | The actor's life number, raised by the journal's `woke` |
| `call`, `attempt` | The call number; one attempt is one `sent` with its `heard` or `gave_up` |
| `step` | 0 for `accepted`, then +1 for each commit of this call. A step of `outgoing` and `incoming` counts for `parent_call` |
| `parent_call` | For a request between actors: the call that asks. `call` is then the number of the request |
| `value_hash`, `fault` | An answer has `value_hash`. A failure has its reason in `fault`; `cancelled` is one. `damaged` is the reason of a call whose row was damaged. On `incoming`, `deadline` is the asker's own outcome: the time was over. `conflict` (other input under a used number) `refused` (a copy does not have this call) and `busy` (too many open calls) mean: turned away, nothing ran. For a damaged row, `damaged` may stand where `conflict` would: the saved input cannot be trusted |
| `build` | On `accepted` the build that made the call, on later lines the build that ran it |
| `input_hash` | The input of a request. On `outgoing` the input that the asker saved, on `accepted` the one the receiver works on |
| `wall_ns` | The wall clock of the server that wrote the line, or that sent the commit |
| `due_ns` | On `waiting`: the wall time at which the wait ends. Computed once, saved, never changed. On `outgoing`: the deadline of the request, if it has one |
| `elapsed_ns` | On commits: the time this call has seen pass since it was accepted. Saved with the call; it never falls, also when a server with a slower clock goes on |

| `tables` | On journal lines, if images change the actors' tables: the version of the tables this commit found (or left, for a change) |
| `successor`, `restart_of` | A call was started again on new code. The old call's `ended` (fault `cancelled`) names the `successor`, whose `accepted` names it back in `restart_of` |

In the journal, `woke`, `accepted`, `saved`, `waiting`, `due`, `outgoing`, `incoming`, `ended`, `forgotten`, `taken_over` and `closed` are commits. Only `saved` writes data. If the last write and the outcome share a transaction, the journal has both lines.

Events beyond the first list of the contract:

| Writer | Event | Meaning |
|---|---|---|
| driver | `drain` | This server is told to leave |
| driver | `damaged` | The test damaged the row of this call |
| driver | `image_deleted` | The image `build` is gone, by the rule and not by force |
| server | `emptied` | Nothing of this actor is left on this server; it writes no more lines for it, unless it starts the actor again. An actor whose calls all wait does this too, to sleep |
| server, journal | `forgotten` | The kept outcome was deleted on purpose, the number was kept. Later callers hear the fault `gone` |

A caller that does not know writes `gave_up`, never `heard`. The same holds for a server: `replied` with a `fault` says that this failure is recorded. If it is not, A7 is broken, also when the caller had left. Doubt is no `replied` line. A server that answers from a kept outcome writes `loaded` with it before `replied`.

## final.json and undisturbed.json

- `final.json`: `builds` (still available), and per actor `namespace`, `actor`, `data` (rows of `call`, `step`, `value_hash`) and `calls` (rows of `call`, `build`, `ended`, `value_hash`, `fault`).
- With `tables`, `final.json` also has `lives_with`: for each build the versions of the tables it can work on.
- `undisturbed.json`: `calls`, by number: `steps` (step to value), `outcome` (value and fault). `moves`: see below.

## Moving on purpose (A15 to A17)

A15 reads the server's own lines. A16 and A17 compare times on one clock, so the driver's view stands in `moves`: `server`, `namespace`, `actor`, `told_ns`, `limit_ns`, `empty_ns`, `next_ns` (the next start elsewhere), `stopped_ns`, `lost_ns`, `disturbed` (the test hung or cut off this server, so A17 does not apply). All times are the driver's.

- **A15** After a machine said "empty" for an actor, it writes no line for it.
- **A16** The next start of the actor comes after "empty", unless the old machine stopped or was given up on.
- **A17** From "told" to "empty" is never longer than the limit.

## Deploys (A18, A19)

- **A18** No commit of a call finds tables that the call's image cannot live with. Ending a call by hand is no commit of the image.
- **A19** A call that was started again has one successor, made in the commit that ended it: two neighbouring journal lines of one life.

## Takeover: a newer image goes on with a saved frame (part of A12)

The author of an image may declare how it takes over frames of an older one. One commit does it, and the call keeps its number.

- Server and journal write `taken_over`: `call`, `step` (+1, like every commit) and the new `build`. Only after this line may commits of the call name that build.
- The journal's `closed` (`build`) says: no open call of this actor needs this image, and none may get it any more. An `accepted` or `taken_over` with this build after it breaks A12.
- `final.json` has `takes`: for each build the older ones whose frames it may take over. A takeover without that breaks A12.
- `undisturbed.json` counts the steps of the program. A takeover is none of them, so the checker leaves it out when it compares values.
- The time of a wait and the deadline of a request go along. A11 looks past the takeover.

## Answers for other actors (A20)

- **A20** The answer to a request of another actor goes once the asker is over. The lines do not show how long an actor had the time for it, so whoever makes the history measures that: `answers_left` in `final.json` lists the requests whose answers are still stored although they should be gone. Without this field the rule is not checked.

## Machines of two kinds (A21)

- **A21** An actor is started only on a machine that can continue all its open calls. `final.json` has `frame_machines` (servers without a hypervisor) and `memory_calls` (calls that are saved as a memory image). Without these fields the rule is not checked.

## Outward requests (A22)

- **A22** Every outward request of a call (a broadcast, a request to a service outside) has one number, saved before it is first sent. Every attempt to send a number has the same receiver and the same bytes. A receiver that keeps numbers does it at most once. A call that has ended has tried each of its requests at least once. Where the receiver confirms, each was also done.

**A broadcast is tried, not promised.** Nobody confirms it, and a client that is not connected at that moment does not see it. Ran on the real engine, killed between sending and recording (9 runs): two attempts each time, with the same number and bytes; the connected client saw the number not at all in 4 runs, once in 2, twice in 3. So "attempted, not delivered" passes for a broadcast, and a client that comes back reads the state.

| Writer | Event | When | Fields besides `namespace`, `actor` |
|---|---|---|---|
| journal | `effect` | The commit that saves the request | `call`, `step`, `life`, `build`, `wall_ns`, `effect` (its number, unique in this actor), `kind` (`broadcast`, `request` or `schedule`), `to`, `input_hash` (of the content); for `schedule` also `due_ns` |
| server | `effect` | The server knows that this commit happened. Not for `schedule` | `call`, `step`, `life`, `effect` |
| server | `sending` | Before each attempt | `call`, `life`, `effect`, `to`, `input_hash` (of the bytes that go out now, not copied from the row) |
| receiver | `performed` | Each time that the request takes effect; a repeat that was dropped is no line | `receiver`, `effect`, `input_hash` (of the bytes that came in) |
| journal | `effect_done` | The commit after which the request is not sent again. For `request` it records the confirmation, for `broadcast` only that it was handed over | `call`, `step`, `life`, `build`, `wall_ns`, `effect` |
| server | `effect_done` | The server knows that this commit happened | `call`, `step`, `life`, `effect` |

- **Steps.** An `effect` or `effect_done` that shares its commit with another line of the call stands right before that line and has the same `step`. If it is a commit of its own, it has a step of its own.
- **`receiver`** is a new writer. Its name stands in the field `receiver`, and `seq` counts per receiver. `actor` is the actor that asked. Only runs with outward requests have this writer. Each client of a broadcast is a receiver.
- **`final.json`** has `keeps_numbers`: for each receiver, true or false. For false, more than one `performed` is allowed. A client keeps numbers if its library drops repeats.
- **`undisturbed.json`** may name for each call its `effects`: step to list of numbers. If a request was lost before it had a row, no line tells of it. Only with this field does the checker see that a step was committed without its request.
- **The first line** of a run with scheduled calls has `ended_wall_ns`: the driver's wall clock at the end.

The checker also takes the meaning of `effect_done` at its word: a `sending` after it breaks A22. A call that was cancelled or damaged may leave requests untried. One life is one server, so a server's own `effect` line before `sending` shows that it knew of the commit; a later life has read the row.

A request between actors has these lines already: `outgoing`, `accepted` and `incoming`. A10 is A22 for it.

### Scheduled calls

A scheduled call is no outward request: it is a row that the caller's own commit writes.

- The caller's commit has a journal line `effect` with `kind` `schedule`, `effect` = the number of the new call (`due:...`), `to` = the actor, `input_hash`, `due_ns`. No `sending` and no `effect_done`.
- When it is due, the scheduled call's own `accepted` follows (`call` = the `due:` number, `step` 0, the same `input_hash`, no `parent_call`). From here on it is a call like any other: A1 to A4, A11, A12.
- `accepted` before `due_ns` breaks A11, twice breaks A2. With another input, without an `effect` line, or never although `end_ns` have passed since `due_ns`: A22. A run that ends between `due_ns` and that limit does not count. A row that is not due at the end is no fault.
- Cancelled before it is due: `accepted` and `ended` with `cancelled` as neighbours in the journal, at any time.
- An implementation that starts the call without a commit of its own writes `accepted` right before the first step, from the same commit.

## Verdicts

A history that breaks the format or misses a line **does not count**, and nothing else is said about it. Otherwise any broken rule makes the run **broken**. A run that breaks nothing but misses an expected moment, or accepted no call, **does not count**.

`history.h` writes the lines from C. `test_check.py` holds a good story, one story with one fault for each rule and some more, and the check that each rule is the only one that finds its fault.
