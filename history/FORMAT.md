# The history format, field by field

[docs/contract.md](../docs/contract.md), section 6, fixes the fields and the events. This page says how the checker reads them. It adds no field and no event.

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
| `value_hash`, `fault` | An answer has `value_hash`. A failure has its reason in `fault`; `cancelled` is one. `conflict` (other input under a used number) and `refused` mean: turned away, nothing ran |
| `build` | On `accepted` the build that made the call, on later lines the build that ran it |
| `wall_ns` | On `waiting`: the reading that the end of the wait was computed from. On `due`: the reading that ended it |

In the journal, `woke`, `accepted`, `saved`, `waiting`, `due`, `outgoing`, `incoming` and `ended` are commits. Only `saved` writes data. If the last write and the outcome share a transaction, the journal has both lines.

A caller that does not know writes `gave_up`, never `heard`. A server that answers from a kept outcome writes `loaded` with it before `replied`.

## final.json and undisturbed.json

- `final.json`: `builds` (still available), and per actor `namespace`, `actor`, `data` (rows of `call`, `step`, `value_hash`) and `calls` (rows of `call`, `build`, `ended`, `value_hash`, `fault`).
- `undisturbed.json`: `calls`, by number: `steps` (step to value), `outcome` (value and fault), `waits` (step of `waiting` to nanoseconds). `damaged`: rows the test damaged, as namespace, actor and call. `moves`: see below.

## Moving on purpose (proposed rules A15 to A17)

The format has no events for "leave" and "empty", so the driver's view stands in `moves`: `server`, `namespace`, `actor`, `told_ns`, `limit_ns`, `empty_ns`, `empty_seq` (the server's last line when it said "empty"), `next_ns` (the next start elsewhere), `stopped_ns`, `lost_ns`, `disturbed` (the test hung or cut off this server, so A17 does not apply). All times are the driver's. Proposed events instead: driver `drain`, server `emptied`.

- **A15** After a machine said "empty" for an actor, it writes no line for it.
- **A16** The next start of the actor comes after "empty", unless the old machine stopped or was given up on.
- **A17** From "told" to "empty" is never longer than the limit.

## Verdicts

A history that breaks the format or misses a line **does not count**, and nothing else is said about it. Otherwise any broken rule makes the run **broken**. A run that breaks nothing but misses an expected moment, or accepted no call, **does not count**.

## What the format cannot say yet

- When a wait is due. The checker uses `undisturbed.json`, so A11 only works for waits the test knows.
- The elapsed time a call has seen. **The second half of A11 is not checked.**
- That an outcome was forgotten on purpose. The checker treats every missing outcome as a break of A2, so a checked run must be shorter than the time outcomes are kept.
- That a row was damaged on purpose. `undisturbed.json` says it.

`history.h` writes the lines from C. `test_check.py` holds a good story, 17 stories with one fault each, and the check that each rule is the only one that finds its fault.
