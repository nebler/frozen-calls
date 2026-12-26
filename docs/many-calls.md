# Many calls of one actor at once

Rivet lets 128 requests of one actor to its database wait, and refuses the next at once with `sqlite.transaction_queue_full`. The server took that for a failing storage: seven tries in about 1.6 s, then it stopped the actor, also for the calls that were doing well. Seen by the engine team on Rivet's engine 3.1.4 (Linux, one run each): with 129 saved calls at once and the engine 25 ms away the actor stopped and none of the 129 callers got an answer; with 1,000 calls near the engine 129 were answered. No call ran twice, and no call that had started was lost.

## What takes a place

Read in Rivet's library (`actor/sqlite/tx.rs`): a statement outside a transaction holds a place from the moment it is asked until it is answered. A `BEGIN` holds one until the transaction is open. An open transaction holds none, and its own statements and its commit need none.

So these requests of a call count: the `BEGIN` of a step, the statement of a call that is not saved, a plain read that is not saved ([skip-reads.md](skip-reads.md)), the save before a wait or an event, the save of a refused commit, reading the row back, and the end.

## The server's own line

At most **64** of an actor's calls have such a request on its way (`MOST_ASKING` in `runner/dispatch.c`). The others stand in a line in the server's memory, first come, first served. When an answer comes, the first in the line asks, before the call that got the answer can ask again. So no call is passed for ever.

Why 64 and not more: an actor's transactions run one at a time, so a longer queue at Rivet makes nothing faster. A few that stand ready there are enough, because the server refills the queue at each answer. The other 64 places are for requests that do not stand in this line: the repeating job, a start that reads its saved calls, the table of calls with a number, and what Rivet writes for itself. Most of them come one at a time. **One kind has no limit: each caller who fetches the answer of a numbered call that is over takes a place** (`O_LOOK` in `calls/calls.c`). Many of them at once can fill the queue. The server asks again then and nobody loses anything, but if it happens while the actor starts, the start can fail, because Rivet reads its overdue jobs at that moment (read, not run). A limit for these fetches is still to come. It also keeps the time short that a `BEGIN` waits at Rivet, which gives up on it after 60 s.

A call in the line has no request on its way. If its actor has to leave and its time is up, a saved call is handed on when its turn comes. A call that has saved nothing yet stays in the line until its turn or until Rivet ends the actor; nothing of it was written then.

## If Rivet's queue is full all the same

`sqlite.transaction_queue_full` is a definite "not done". The request is sent again after 25 ms. It does not count as a failure of the storage and does not stop the actor.

There is no limit on how often. What bounds it: a place at Rivet becomes free whenever a request in the queue is answered, and Rivet itself ends each of them, a transaction after at most 60 s. If the storage is broken, those requests fail with other errors, which do count. A call also stops trying when its actor ends or leaves.

## What it does not change

The steps of one actor still run one after the other. A thousand calls at once are all answered, but the last of them waits for the commits of the others, and with an engine far away that can take longer than its caller or Rivet waits. Spread such calls over several actors.

Calls with a number have their own way to the database, one write at a time (`calls/`), and answered all 200 of 200 in the same runs, some after up to 50 s. They do not stand in the line above, and they do not count towards the 64.

## Calls with a number

The table of calls has at most one write on its way, and besides that a request for each caller who fetches the answer of a call that is over. If Rivet's queue is full, the same request is sent again after 25 ms, as if it had been on its way all the time (`put_off` in `calls/calls.c`). It is no doubt: nobody hears "unknown", no row is read again, no computer is given up, and it does not count towards the seven doubts in a row that stop an actor. That holds for a new call, a step, an end, a cancel, a start that takes the actor over and reads its open calls, the planned calls that are due, and whoever fetches an answer.

While it waits, the request counts as one of the actor's calls, so the actor does not go to sleep over it. If the actor ends, the request is dropped; nothing of it was written, and the next server goes on from the row.

Four requests are not repeated, because losing them does no harm: the cleaning of old answers comes again after a minute, the thanks of another actor and its question whether an answer is still needed are asked again by themselves, and the noted ID of another actor only spares the next start a question.

What another request of the same actor inside an open transaction hears is not repeated here: Rivet does not refuse those for a full queue.

## Tests

`tests/everypoint/faults.py`, against a stand-in that refuses the 129th request as Rivet does: `many calls at once` (100, 129, 200 and 1,000 calls, saved and not, with commits of 25 ms), `a full queue is no failure` (room for 40, 5 and 1), `many calls and a stop` (killed, told to leave, or the actor ends, with calls in both lines). `queuetest` checks the line alone. Six planted mistakes.

`tests/calls/run.py full`, for calls with a number: the queue is full for a second, 40 refusals in a row, from every moment on. With calls that wait, fail or plan others; undisturbed, stopped, told to leave with much and with little time, cancelled; and once more at the next start, where others fetch the answers. In an undisturbed run the actor's calls keep their life, everybody hears an answer and nobody "unknown". Before this change the actor stopped. Ten planted mistakes.

The server with this change has not run on Rivet's engine yet.
