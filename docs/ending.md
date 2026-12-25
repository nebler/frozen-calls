# The end of a call and its last write in one commit

A saved call ends by deleting its row. That used to be a commit of its own, so a call with three writes made four commits, and on a busy engine each commit is a wait of its own. This page says when the end can go into the commit of the last write, and why nothing is lost by it. It is about calls without a number of their caller (`runner/`). Calls with a number do it when they answer right after the write (`place_ahead` in `calls/`).

## What was considered

| Way | Verdict |
|---|---|
| Leave the row until the next commit of the actor deletes it | No. The next commit may never come. Until then the row is a call that has not ended: it keeps the job, wakes the actor, and runs its last part again. If that part reads a clock it may decide otherwise and write, after its caller has heard the end |
| The same with a mark "ended" on the row, and cleaning in batches | The mark has to be durable before the caller hears the end, so it is a commit as well, unless it goes into the last write's. Then the row can go in that commit too, and nothing is left to clean |
| **Find out before the commit that the last write is the last one** | Built |

## The rule

When a statement has been answered and before its commit, a **copy** of the call runs on with that answer. The end goes into this commit only if the copy

1. gets to an answer for its caller, not to an error,
2. and on the way asks for nothing but waits, of at most 100 ms together. A single wait of that length is never saved anyway.

Then the commit holds the write and the deletion of the row. The answer of the copy is kept and told after the commit and after the waits. The program does not run a second time, so there is nothing that could come out differently. In every other case nothing changes: the copy is thrown away and the call is saved as before. A clock is a request, so whoever asks for the time after the last write has an end of its own.

## Why it is safe

- **The end is committed before anybody hears it** (A5), and in the same commit as the last write: there is no moment at which one is there without the other.
- **A finished call cannot come back**, because its row is gone with the last write. After a stop there is nothing to continue.
- **Nothing is lost by a stop during the waits.** The copy has shown that nothing follows which anybody but the caller could notice. The caller hears of the stop as before: its server is gone.
- **A commit in doubt** is settled by reading the row, as before. The row is still there: the commit did not happen, and the call goes on from the row. It is gone: only this commit deletes it, so it did happen, and the kept answer counts.
- **The first save of a call is not joined.** There is no row yet whose absence would say that the commit happened. A call with a single write therefore keeps its two commits. It could do with one if its caller heard "unknown" when that commit is in doubt. That is a decision, not a detail.

## What it costs

Every write runs the call a second time up to its next request, on the copy. An endless loop ends with its turn. `FROZEN_JOIN_END=0` switches it off, for comparing and for tools that expect the deletion alone.

## The budget

`tests/everypoint/faults.py budget` counts what a call sends to the storage, for three rounds of "write, wait 1 ms". It counts and does not measure time, so a busy machine changes nothing.

| | Commits | Requests |
|---|---:|---:|
| Not saved | 3 | 3 |
| Saved | 3 | 12 |
| Saved, `FROZEN_JOIN_END=0` | 4 | 13 |

The 12 are begin, statement, row and commit, three times. Only the commits travel to the engine. Two of the four could go together in some cases:

- `rk_sql_execute_batch` runs several statements in one request and one transaction. But the row holds the answer to the statement, and that is known only when it has run. So it cannot carry the row of the same step.
- Rivet's C interface has no request "this statement, then commit" and none "begin, then this statement". Either would save a turn through the library for each step.
