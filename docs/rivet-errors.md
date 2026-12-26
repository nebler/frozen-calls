# Every error of Rivet's library, and what our server does with it

What a request of ours can hear, what it means, what `runner/` and `calls/` make of it today, and where the two do not fit.

- **Versions.** Rivet's library read at `cfa0e60`. Our server: main e862a48 with the two fixes for a refused commit and a full queue (93d83ff). Line numbers are of that state.
- **Ran** means against the stand-in for Rivet (`tests/everypoint/rivet.c`), on Linux for ARM64: it shows what **our** server does when it hears this, not that Rivet ever says it. On the real engine three stories were run by others (3.1.4, Linux, one run each, before the repairs): 1, 2 and 3 happen there, in every variant tried; 4 with "disk I/O error" happened only when that life of the actor was already over, and the false error could not be saved. With one lost request for a page it happens at an actor that lives on: the statement hears the error after 30 s, later writes succeed, and so the false error could be saved. After the repairs, stories 1 (with a number) and 3 and the net behind them were run there again, and it held. **Read** means found in the source, ours or Rivet's. How often any of these errors occurs is not known.
- **Again:** `tests/everypoint/rivet_errors.py` runs the stories marked *ran*, after `tools/server/everypoint.sh`. Each is noted there as "wrong" until it is repaired; the repaired ones have tests of their own in `faults.py`. A story that has been repaired reports "right", and then its note and this page have to change. `PROGRAM=name` takes another build.
- **Short paths:** `core` = `rivetkit-rust/packages/rivetkit-core/src`, `ffi` = `rivetkit-rust/packages/rivetkit-ffi/src`.

Left out, because they are known and described elsewhere: the foreign key at commit and the commit over 128 MiB ([refused-commit.md](refused-commit.md)), the full queue of transactions ([many-calls.md](many-calls.md)), and the variables for backtraces.

## The stories, worst first

| # | What happens | What goes wrong today | How we know |
|---|---|---|---|
| 1 | **A program fails with a text that is not UTF-8**, after a write | **Repaired.** Each byte that belongs to no letter becomes U+FFFD where the text leaves the program (`keep_error`; `take_outcome` with a number), so what is saved and what is told are the same. Before: Rivet refuses the text at once (`INVALID_ARG`), so the failure can never be saved. We take that for a storage that does not answer: seven tries, the actor stops, starts, computes the same failure, and stops again, **without end**. All its other calls stop with it. The caller hears "unknown" | **Happened on the engine**, in all variants, before the repair. With a number, also before any write: 12 to 13 stops of the actor in 25 s, and nobody could use it. After the repair (with a number) it held there. Ran, with and without a number: the actor had stopped more than 40 times when the stand-in gave up |
| 2 | The same without a number and before any write | **Repaired.** Before: We do not look at what `rk_reply_error` returns, so **the caller is never told**. On Rivet it waits until the action's own time is over | **Happened on the engine** (one of the variants of story 1). Ran; the last sentence is read |
| 3 | **Somebody sends a call number that is not UTF-8** | The number passes `good_number`. Its insert is refused, we call that "in doubt", and every caller who waits at this actor hears "unknown". Seven such requests with nothing saved in between stop the actor. So one caller can disturb all others. Such bytes reach us by the encoding `bare`, which Rivet hands on unchecked; with `cbor` Rivet refuses the request itself. **Repaired:** such a number gets `call.bad_number`, and nobody else notices | **Happened on the engine**, through `bare`: one request disturbed a neighbour, seven stopped the actor. After the repair it held there. Ran; the way in was read first (`core/registry/http.rs`) |
| 4 | **A page cannot be read or written while a statement runs** (the engine answers with an error, SQLite says "disk I/O error"; or it does not send the page within 30 s: "sqlite storage get_pages timed out before storage answered") | **Repaired** where the call has written before. As the first statement of a call without a number it is tried once more (story 9). Before: Rivet has no code for it: it comes as `core.internal_error`, like a mistake in the statement. **The program is told that its statement was wrong**, goes on, and the call can end well without its write. With a number the false error is even saved as a step | **Happened on the engine.** With "disk I/O error" only when that life of the actor was over; with one lost request for a page at an actor that lives on, after 30 s, and its later writes succeeded. So the false error could be saved. The repair ran only in the stand-in |
| 5 | **A numbered call ends while another call holds a `BEGIN` that it sent as an ordinary statement** (only without `DURABLE`) | **Repaired:** `BEGIN`, `COMMIT`, `SAVEPOINT` and the like are refused in every call with `wall.no_transactions`. Before: The number's row lands in the other call's transaction. The caller hears its answer, then the other call rolls back, and **the row of an answered call is gone**: the same number would run again | Ran. That others write into such a transaction on the real engine: §29 of [RESULTS.md](../tests/real/RESULTS.md) |
| 6 | **An answer of the library is lost** | A call waits for ever at its begin or its commit. If it was the answer about the repeating job, every new saved call of the actor waits. We have no limit on how long an answer may take | Ran. The only cause found is a full completion queue (4,096), whose refusal the library throws away (`ffi/registry.rs:927`): read |
| 7 | **The storage asks for a pause** (`storage_overloaded`: refused before it ran, "retry after N ms") while numbered calls are under way | `calls/` tries again **without any pause**. Seven refusals are used up within the same millisecond and the actor stops, just when the engine has too much to do. One refusal is enough for all who wait to hear "unknown", though nothing happened. Without a number we pause, 1.6 s in all **Repaired with a number:** see below | Ran |
| 8 | **A transaction that always takes more than 60 s** (Rivet's limit for one, which we do not change) | **Repaired, but for one place.** The program hears `wall.not_committed`: it took longer than a minute, nothing of it is there, split it. That is saved outside the transaction, like a refused commit. With a number the statement itself is told as `sqlite.transaction_expired`. **Open:** with a number, when the time runs out at the save between the statement and the commit (`written` in `calls/calls.c`), it is still a doubt. Before: The save after it hears `transaction_expired`. It is definitely not done, but we count it as doubt, do it all again seven times, and stop; after the start the same once more, without end | Ran with an error at every commit; that a long statement leads to it is read |
| 9 | **The first statement of a call without a number is refused once** | **Repaired:** nothing of it is there, so the whole step is done once more; if that fails too, the caller hears `wall.not_saved`. Before: The call ends with `wall.not_saved`, without a second try. The begin before it is tried seven times | Ran. True, but needless |
| 10 | **The engine refuses this server when it registers** | **Repaired.** Before: We do not look at the status of the event. The log says "serving", then "ended", and the server leaves with **exit code 0** and no reason. Whoever watches it believes in an orderly end | Ran |
| 11 | **Rivet does not let the actor stop itself** (`actor.starting`) | **Open.** We ignore the answer and believe that the actor is stopping. It stays, and everybody who comes hears "unknown" | Ran. Whether Rivet can say this at such a moment is not known |
| 12 | One statement that makes our tables is refused once | **Repaired:** if the storage did not even begin (`storage_overloaded`, `storage_timeout`, `writer_busy`, `actor.overloaded`, a full queue), it is asked again, seven times with growing pauses. Anything else ends the start, and the log names the table and the code. Before: The start fails with `sql.migration`, and Rivet starts the actor again. That works, but costs a start, and hides the reason | Ran |
| 13 | The watcher's job cannot be set once | The watcher stops at the first failure. Every other request of the watcher has seven tries **Repaired:** seven tries with growing pauses | Read: `calls/watching.c:213` |
| 14 | One failed look at the planned calls | Everything in memory is thrown away and all who wait hear "unknown", though only a read failed **Repaired:** the read is repeated, up to six times in a row, and nothing in memory is given up | Read: `calls/calls.c`, `O_PLANNED` in `calls_done` |

**An old owner that tells something false: none found.** After it has lost the actor every request fails with a code of the groups `sqlite` or `actor`. We take all of them for a failure of the storage, so a caller hears "unknown" at worst. Only read here; [rivet-assumptions.md](rivet-assumptions.md) row 2 has the runs on the real engine.

## "Not done" with a number

`storage_overloaded`, `storage_timeout`, `writer_busy` and `actor.overloaded` say that a request was not carried out. The table of numbered calls (`not_done` in `calls/calls.c`) sends the same request again after a pause: 25 ms, doubled each time up to 1.6 s, until something is answered. Inside a transaction the whole step begins again: roll back, pause, `BEGIN`, the program's statement, the save, the commit. It is no doubt: nobody hears "unknown", nothing is read again, and it never stops the actor. There is no limit, because a new start would meet the same storage; a caller gives up by its own time, and the call stays.

**A server that leaves is the exception.** Once the time to finish (`FROZEN_FINISH_MS`) is over, these codes are a doubt like any other, also for a start that is still under way: after seven of them in a row the actor stops by itself, its callers hear "unknown", and the calls stay for the next server. Without that the actor went on asking until Rivet cut it off after 15 s; its callers heard nothing from us, and the end of such an actor is never reported on the engine ([answer-limit-judged.md](answer-limit-judged.md#what-the-engine-showed)). Ran: `the storage asks for a pause and the server leaves`, and the kind `leaves` in `tests/calls/run.py busy`. Not run on Rivet's engine.

If one of these codes were wrong and the request had been carried out after all, nothing would run twice: each write names the step it goes on from, so a repeated one finds no row, and then the rows are read again.

A doubt still counts, seven in a row, but from the second in a row on there is a pause before the rows are read again. Before, all seven could pass within a millisecond.

Tests: `tests/calls/run.py busy` (the storage refuses everything for a second, from every moment on), `numbers`, `tests/calls/watcher.py job`.

## What a request can hear

"Not done" means definitely not. The **seven** are the tries of `after_failure` (`runner/step.c:6`): pauses of 25 ms, doubled each time, then the actor stops. The **doubts** are those of `failed` (`calls/calls.c:1156`): everything is read again, from the second in a row on after a pause, and at the seventh in a row the actor stops.

### The status of a function, before anything is asked

| Status | Means | We do |
|---|---|---|
| `OK` | Accepted. The result comes as a completion | |
| `INVALID_ARG` | Not done, and never will be: a text that is not UTF-8, a handle that is unknown or released, a wrong value | The program's statement: it hears the error, right. Our own requests without a number (`EV_NEVER` in `runner/step.c`): a failure whose text is refused is recorded and told as `wall.bad_error`; inside a transaction the step gets another one, up to seven times; everything else ends that one call with "unknown", its row stays for the next start, and the actor goes on. With a number: a failure whose texts are refused ends that call alone (`update` in `calls/calls.c`); anything else is still a doubt (`op_refused`), but no text of a caller or a program gets there |
| `INVALID_STATE`, `STALE_REPLY` | This request was answered already, or Rivet has given it up | Ignored, which is right: nobody waits |
| `POISONED`, `PANIC` | A bug inside the library. Every later call fails too | One of the seven, then a stop, which fails as well. `rk_cq_wait` fails too, and the server ends with exit code 1 (`runner/server.c`) |
| `CLOSED`, `NOT_FOUND`, `OVERLOADED` | Not given by any function that we use for the database | As any failure |

### Statements, transactions and commits

These come as status `ERROR` with a group and a code. The columns are the places where it is heard: the begin, the program's statement, our save with the commit. All of `sqlite` unless another group is named.

| Code | Means | Begin, save, commit | The program's statement |
|---|---|---|---|
| `storage_overloaded` | Not done. Again after the given time | Seven; with a number again after a pause, not counted | Without a number: the row is read, then again; the first statement of a call: the step once more. With one: the step again after a pause, not counted |
| `storage_timeout` | Not done | The same | The same |
| `actor.overloaded` | Not done: the queue of SQLite's thread (128) is full | The same | The same |
| `transaction_queue_full` | Not done | Again after 25 ms, not counted; see [many-calls.md](many-calls.md) | Does not occur there |
| `manual_transaction_open` | Not done: for 60 s another transaction, sent as a text, was open | Seven, so up to seven minutes; or a doubt | Does not occur |
| `transaction_expired` | Not done: open for more than 60 s, or it waited behind one that was | The begin: seven, it only waited. The save and the commit: the program hears that it took too long; with a number the save is still a doubt (**story 8**) | The program hears it. Right |
| `transaction_closed`, `transaction_terminal`, `transaction_unknown` | Not done **by this request**. The transaction ended before: if a commit of ours went first, only the row tells | The row is read. Right | The row is read. Right |
| `transaction_invalid_argument` | Not done, a mistake of ours | Seven | As a failure |
| `transaction_too_large` | Not done | At a save the program hears it. Right | The program hears it. Right |
| `invalid_bind_parameter` | Not done, the statement's mistake | Does not occur | The program hears it. Right |
| `remote_indeterminate_result` | **Unknown** | The row is read, or a new life. Right | The row is read. Right |
| `transaction_connection_lost`, `remote_unavailable`, `remote_execution_failed` | Only with Rivet's database at a distance, which we do not use | As a failure | The last one: the program hears it. If that database is ever used, this needs a new look |
| `remote_fence_mismatch` | **No longer the owner** | Seven or doubts, then a stop. Rivet ends the actor itself, mostly before that. Nothing false is told | The same |
| `closed`, `unavailable`, `not_configured`, `actor.stopping`, `actor.destroyed` | Not done, and nothing more in this life of the actor. After a commit that got no clear answer that one stays unknown | The same | The same |
| `writer_busy` | Not done | Seven, or a doubt | The row is read, then again |
| `core.internal_error` | **Everything else.** Mostly a mistake in the statement (not done). But also a page that could not be read ("disk I/O error"), or a commit that the database refused. Only the text in the metadata tells them apart | At the commit the two known refusals are told, everything else is unknown. Right | The program hears it. Right for its own mistakes. For the page the row is read, then again (`page_failed`) |

If a rollback fails, Rivet closes the database and ends the actor. We do not wait for the answers to most rollbacks, and need not.

### The repeating job

| Code | Means | We do |
|---|---|---|
| `schedule.invalid_name`, `invalid_interval` (under 5 s), `invalid_cron_expression`, `invalid_timezone`, `invalid_max_history`, `max_schedules_exceeded` | Not done, and never will be | The seven, then the call hears "unknown" and the actor stops. With our settings none of them occurs |
| `schedule.interrupted`, `timeout`, `invalid_schedule_row` | Unknown | The same request again. Right: the job has one name and is replaced |
| Every code of the database | As above. The job is written before the engine hears of its alarm, so an error can also come after it was written: unknown | The same, also the watcher. The slower beat of planned calls stays as it was after seven tries, and the log says so (`runner/dispatch.c:582`) |

### Events, requests to other actors, answers

| Request | Can hear | We do |
|---|---|---|
| `rk_actor_ctx_broadcast` | Only `INVALID_ARG`: the name is no UTF-8. It never tells whether anybody got the event | The program hears it (`runner/dispatch.c:277`). Right |
| A request to another actor (HTTP, `calls/post.c`) | No connection, a time limit, any status | 200 with an answer counts. 404 at the watcher: it is not there. Everything else is silence: the same request again with growing pauses, until the call's deadline. Right, because the other actor knows the number |
| `rk_reply_bytes`, `rk_reply_unit`, `rk_reply_error` | `INVALID_ARG`: a text is no UTF-8. **The request is then still open** | The texts of a program's error are brought to UTF-8 before (`keep_error`). If one is refused all the same, the caller hears `wall.bad_error` (`tell_error`). `calls/calls.c` does not look |
| A caller | `actor.overloaded`, `actor.stopping`, `actor.dropped_reply`, `actor.action_timed_out` and others that Rivet gives without us | Not ours to change. The client treats an error without our answer as unknown |

### Start and stop of an actor and of the server

| Request or event | Can hear | We do |
|---|---|---|
| Start: tables, `_life`, reading the rows | Every code of the database | Tables: seven if it was not begun, else the start fails and the log says why. Reading saved calls without a number: the seven. The table of numbered calls: doubts, then the start fails, and Rivet starts again |
| `rk_actor_ctx_stop_with_error` | `actor.starting`, `actor.stopping`, `actor.destroying` | Not looked at: **story 11** |
| `rk_actor_ctx_sleep` | `actor.starting`, `actor.stopping` | The watcher asks again later (`calls/watching.c:256`). Right |
| `rk_actor_ctx_keep_awake_begin`, releases | Only an unknown handle | Not looked at. Right |
| The events of the registry | Status `ERROR` and the reason: the engine has refused this server, or it was asked in a wrong state | The reason is printed, without a password in an address, and the server leaves with exit code 1. Right |
| The connection to the engine is lost | No error: the library connects again by itself | Nothing. Right |
| `rk_cq_wait` | An error only if the library is broken | Exit code 1. Right |

Key-value storage (`kv.value_too_large`, `kv.key_too_large`): our server uses none of its functions.

## What would repair them

Proposals. Done: 1 to 5, 7 with a number, 8 but for the save of a call with a number, 9, 10, 12, 13, 14, and the net under 1 to 3. The others are open. Those marked ✓ were tried as a rough patch in a copy: the stories then report "right". That is no review of the patch.

| Stories | Repair | Where |
|---|---|---|
| 1, 2 ✓ | Bring the texts of an error to UTF-8 **once, where they leave the program**, so that the saved text and the one that is told are the same. Look for texts that we cut ourselves, too: `record` cuts the code at 199 bytes, which can split a letter | `keep_error`, `record` (`take_outcome` does it already) |
| 1, 3 | As a net under both: `INVALID_ARG` for a request of our own is no doubt. It will never work, so end that one call and leave the actor alone | `store_send`, `op_refused` |
| 4 ✓ | `core.internal_error` with "disk I/O error" or "… get_pages timed out before storage answered" is a failure of the storage. Look only at the **end** of the text, as `commit_refused` does: a statement can contain these words. The rough patch looks anywhere | `store_event` |
| 7, 9 without a number | Make "definitely not done" a kind of its own there too, as `not_done` in `calls/calls.c` | `store_event` |
| 8 | After `transaction_expired` following the program's own statement, tell the program that it took too long, instead of repeating it | `store_event`, `next_step` |
| 5 | Refuse `BEGIN`, `COMMIT`, `SAVEPOINT` and the like as statements also without `DURABLE`, at least while numbers are in use | `send_statement` |
| 6 | A limit for how long an answer may take, above Rivet's 60 s; then the actor stops, because nobody knows. It also covers causes that we have not found. Judged in [answer-limit-judged.md](answer-limit-judged.md) | one place for all requests |
| 10 ✓ | If the event has an error, print it and leave with an exit code that is not 0 | the event of the registry in `handle` |
| 11, 12 | Try again instead of giving up at the first refusal | the places named above |

For Rivet: the library should not throw away a completion that its queue refuses (story 6), and a page that cannot be read deserves a code of its own (story 4).

## The errors that the stand-in can give

`FAIL=kind:n:how[:times]` lets the n-th request of a kind fail; the top of `tests/everypoint/rivet.c` has the list. New for this page: `slow` (`storage_overloaded`), `never` (carried out, but the answer is lost), `REJECTED=x` (the engine refuses the server, for the reason x), `invalid` (`INVALID_ARG` at once), `getpages` (a page did not come in time), `NOREPLY=n` (an error answer is refused), `PLAIN=1` (a mistake in a statement comes as `core.internal_error`), `NOSTOP=n` (the actor may not stop itself), the switches for [late answers and ends that nobody hears of](answer-limit-judged.md#for-the-teams-that-build-it), texts that are not UTF-8 are refused as Rust does it, and a `BEGIN` sent as a text holds up Rivet's own transactions for up to 60 s. Not built: a queue of completions that is really full, a panic inside the library, and Rivet's database at a distance.
