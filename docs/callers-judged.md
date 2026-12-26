# What a caller can do to the other callers of the same actor

26 December 2026. Everything a caller controls, and whether it can slow, stop or mislead others: the number, the key, the arguments, the encoding, how many requests and how fast, cancelling, fetching answers, connections. The question came from two stories of [rivet-errors.md](rivet-errors.md): one bad number disturbed the neighbours.

- **Versions.** Our server at d56521e; the stories gave the same at c15282d. Rivet's library at `cfa0e60`. Nothing in `runner/` or `calls/` was changed.
- **Ran** means against the stand-in for Rivet, on Linux for ARM64: `tests/everypoint/callers.py`, 12 stories, after `tools/server/everypoint.sh`. A story that is repaired reports "right"; then its note there and this page have to change. **Read** means found in the source, **inferred** is a conclusion. Nothing here ran on Rivet's engine.

## Who is a caller

**Anybody who may send an action to the actor.** The server asks Rivet for no event at which an author could refuse a connection or a request (read, `runner/server.c`), and it does not know callers apart. So today an author has to put something in front that decides who gets through. Behind that, all callers of an actor are equals, and this page is about what equals can do to each other.

## Ranked by harm

| # | What a caller does | What it does to others | How we know |
|---|---|---|---|
| 1 | **Sends many numbered calls with large inputs at once** | **Repaired:** what the requests and open calls of an actor hold counts against `FROZEN_ACTOR_BYTES`, and a new call over it hears `wall.too_much_memory`. Before: **The whole server.** 60 inputs of 60,000 bytes were all taken where 1 MB was allowed. With the limit of 10,000 calls that is about 600 MB for each actor; if the server ends for lack of memory, all its actors end | Ran; the last sentence is inferred |
| 2 | **Sends many different numbers at once** | **The whole server.** Each new one looks through all that wait, several times over. Four times as many cost 13 times the processor time (300 and 1,200). One thread serves all actors, so they all wait | Ran, one run each, on a shared machine; that others wait is read |
| 3 | **Waits for one long call many times** (`_attach`, or the same number again) | **Repaired:** whoever waits for longer than the action's own time is let go, and at most 100 wait for one call. Before: **Nobody else gets into the actor**: `wall.too_many_calls`. Each of the 10,000 places costs one small request, and it stays taken until that call ends, also when Rivet has long told the one who waits that its time is over, or it has gone. A call can wait for days | Ran with a limit of 20. That a place stays after the caller has left is read: `on_left` in `calls/decide.c` is there for it, and nothing calls it |
| 4 | the same, and somebody wants to end that call | **Repaired:** a full actor takes up to 16 cancels at a time. Before: **The full actor refuses the cancel too.** So nobody can free it | Ran |
| 5 | **Starts a numbered call that takes long**: many writes, many short waits, much computing | **All other numbered calls of the actor stand still** until it ends or waits for longer than 100 ms. The limit of one second counts only computing, not the commits. 400 writes with an engine 25 ms away are 10 s | Ran: a neighbour waited to the very end. Without a number it did not wait at all. The 400 writes are inferred |
| 6 | **Uses somebody else's number first**: cancels it, or sends another input with it | The rightful caller hears `call.cancelled` or `call.conflict`, **and its call never runs**. The number is used for ever | Ran, both |
| 7 | **Cancels or fetches somebody else's call** | The call ends; or its answer is read by a stranger | Ran. Intended: whoever knows the number may ([calls/README.md](../calls/README.md)) |
| 8 | **Cancels numbers that nobody has used** | Each leaves a row in the actor's database for ever, and costs a commit. The same holds for calls that ran | Ran: 50 of 50 rows were still there after the time for which answers are kept |
| 9 | **Sends many calls** | The others wait for their commits, first come, first served. Behind 400 calls that write, wait and write, with commits of 25 ms, a neighbour was answered after 10 s with a number and after 20 s without | Ran. Known: [many-calls.md](many-calls.md) |
| 10 | Sends 10,000 calls that wait long, if the program lets a caller choose that | As 3, but each costs a computer and commits | Ran with a limit of 20 |

Numbers 1 to 5 need no knowledge of anybody else. 6 and 7 need the other's number: a random one of 16 bytes cannot be guessed, `order-17` can.

### The worst ones told

**Filling an actor (3, 4), before the repair.** Mallory finds an action that waits, say a reminder for next week, and starts it with a number of their own. Then they send `_attach` with that number, 10,000 times. After 60 s Rivet tells each of these requests that its time is over. Our server does not notice: it still keeps 10,000 who wait. Ann's order hears "this actor has as many calls as this server allows", for a week. The operator sends `_cancel` for the reminder and hears the same words. Restarting the server helps, until Mallory does it again.

**One call at a time (5).** With a number the actor computes one call after the other, and a commit does not give the turn away: after it the same call goes on. A program that writes one row for each line of its input lets its caller decide how long that takes.

**The number that was taken (6).** A shop uses the order's number as the call's number. Somebody sends `_cancel ["order-18"]` before order 18 exists. When it comes it is told that it was cancelled. Nothing is wrong with the rule itself, which protects against late requests; it only has to be known that **a number is a secret**.

## Everything a caller controls

| | Can it harm others? |
|---|---|
| **The number:** length, zero byte, `ask:` or `due:` in front | No: refused as `bad_number`, nothing runs (ran) |
| not UTF-8 | No longer: refused with `call.bad_number` (story 3 of [rivet-errors.md](rivet-errors.md), repaired) |
| somebody else's | Yes: 6 and 7 |
| **The actor's key** | Not found. It stands in Rivet's error texts, and we compare only their end (read) |
| **The arguments:** broken CBOR, nested deeply, lengths that lie, a field twice | No. 25 runs of 150 random or damaged requests each, over ordinary actions and all reserved names, with the address checker: the neighbour was answered, nothing stopped, everybody got one reply (ran; 18,000 more before that, the same). Nesting ends at 64 levels (read) |
| too large | Over 65,472 bytes: refused (read; `calls/README.md`). Below that: 1 |
| the same value written in other bytes | Misleads only its sender: `call.conflict`, because the input is compared byte by byte (ran) |
| content that the program repeats in an error or a statement | The program's own matter. Text that is not UTF-8 stopped the actor before (story 1 of [rivet-errors.md](rivet-errors.md), repaired) |
| content that lets the program compute | One second for each call. Turns go round the actors and the calls without a number; numbered neighbours wait: 5 |
| **The encoding** (`bare`, `cbor`, JSON) | Only as the way in for texts that are not UTF-8 |
| **The action's name** | An unknown one starts a computer that then fails: the price of a small call. `_visit`, `_thanks`, `_needed` need a server's seal: `not_allowed` (ran). `_frozen` from outside is an ordinary name (ran) |
| **How many, how fast** | 1, 2, 9, 10 |
| **Fetching** (`_peek`) | No. 400 at once are more than Rivet's queue holds, so at most 32 of them ask the database at a time; two neighbours, with and without a number, were answered within a second of their time and nothing stopped (ran) |
| **Waiting** (`_attach`) | 3, 4. When the call ends all of them get its answer, each a copy: 10,000 times up to 64 KB (inferred) |
| **Cancelling** | 6, 7, 8. A cancel gets through a crowd of 300 other numbered calls (ran) |
| **Connections** that are opened and dropped | Our server keeps nothing for a connection (read). What one costs Rivet, and whether it has a limit there, was not looked at. A dropped one does not end its call, which is intended, and does not free its place: 3 |
| **Events** | A caller cannot send one, only a program can. Everybody who is connected can listen to all events of the actor: we do not ask for the callback with which that could be refused (read) |

## What would repair them

Proposals, not built. ✓: tried as a rough patch in a copy.

| # | Repair | Where |
|---|---|---|
| 3 | **Let go of whoever has waited for longer than the action's own time.** Rivet has answered it already, so nobody is there. The server knows that time (`action_ms`). It needs no message from Rivet. `rk_cancel_token_watch` could tell sooner; whether an action gets such a token was not looked at | a clock over `wants`, then `on_left` |
| 4 | Let `_cancel` pass the limit, up to a small number of its own | `calls_action` |
| 3 | Count those who wait apart from the calls, with a limit for each number (say 100) | `calls_action` |
| 1 | Count what a waiting request and an accepted input hold in `a->bytes` | `calls_action`, `want_done`, `commit` |
| 2 ✓ | `full` counts all rows and all who wait although the server sets no such limit: skip it then. `accept_held` looks at all who wait for each new one: only the new one needs it. With both, four times as many cost 6 times as much instead of 13. The rest is the walk over all calls at the end of `pump`, which only has to look at what has ended | `calls/decide.c`, `pump` |
| 5 | After a commit give the turn to the next numbered call that is ready, and put this one behind it. The order of commits stays one by one. **This changes the rules that the models prove, so model first** | `on_committed` in `calls/decide.c`, `model/table` |
| 6, 7 | Say it plainly to authors: a number that others can guess is no protection; take 16 random bytes, or put a check in front. A second secret beside the number would be the next step, and is a decision about the interface | README, `client.mjs` |
| 8 | A row for a cancelled number that never came protects only against a request that is still on its way. It could go after the time for which answers are kept, if a request that old cannot arrive any more. That needs the deadline in each request that the first model describes (rule 4 of the table in [model/README.md](../model/README.md)). Until then: known and accepted | |

**The order:** 3 and 4 first, because one person with one small script can do it today and both are small; then 1; then 2; 5 after a model.

1, 3 and 4 are repaired ([calls/README.md](../calls/README.md), "Who waits"; stories `inputs` and `crowd` in `tests/calls/run.py`; not run on Rivet's engine). Until they are repaired, 2 and 5 stand in the README's known problems.

## Questions for the engine team

1. An `_attach` whose action has timed out, and one whose connection was closed: does our server get any sign of it (the cancel token of the completion, or an error of the later reply)?
2. Does such a request keep the actor awake at Rivet after its time is over?
3. How many connections and open actions does Rivet allow for one actor and one client, and what do others hear beyond that?
4. Story 3 on the engine with `FROZEN_ACTOR_CALLS=20` and an `action_ms` of 5 s: is the actor still full after a minute?
