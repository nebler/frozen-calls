# Requests that leave an actor

25 December 2026. Labels: **ran**, **read**, **inferred**.

A saved call keeps its writes and its place in the code in one transaction. A request that leaves the actor cannot be part of that transaction. If the server dies after sending and before the next save, the call goes on from the older place and sends again. No server can prevent this alone. What it can do is let the receiver see that both are the same request.

## The rule

Every such request of a call has a number. The number is saved before the request is sent. A call that goes on sends the same bytes with the same number, and never takes a new number for an old request.

## What this server offers

| Request | Today |
|---|---|
| Event to the connected clients (25) | sent. With `FROZEN_EFFECTS=1` as this page says |
| Planning a later call (10) | refused as `wall.no_such_door`. With `FROZEN_PLANS=1` see "Later calls" |
| Request to another actor (15) | refused in the same way, nothing is sent. Calls with a number of their caller have their own way (`calls/README.md`) |

## The number

`ask:` and 64 hexadecimal digits, made as [calls/README.md](../calls/README.md) says. It is a SHA-256 over the namespace, the actor, the call and a counter. The server counts, from 1, over all numbered requests of a call; the program does not have to do anything. The server's own number of a call is random with 62 bits.

## Before it is sent

1. The program asks for an event. The server raises the counter and builds the whole request with its number.
2. It saves the call: its place, the counter, and the request itself. This is one more commit for each event.
3. Then it sends, and the program goes on.
4. The next save of the call says that the request was sent, since it has the later place.

If the server dies between 2 and 4, the next one finds the request in the row and sends exactly these bytes, without asking the program for them again. If the save fails, nothing was sent. When the actor has to leave after step 2, the next server sends.

In the row (`runner/row.c`) bit 49 of the first word says that the call has a counter. The number at byte 64 is then the stage in its first byte and the counter above it. Stage 2 is new: the request in the answer's place is to be sent. A call that never sent a numbered request has the row it always had, byte for byte. A server that does not know the bit says `format` and leaves the row alone.

## Where a receiver finds it

**Events.** The arguments of an event are a list. The number is one more argument at the end: `{"frozen_ask": "ask:..."}`. A JavaScript listener that takes one argument does not notice it, and Rivet's client for Blood gives a stream its first argument, with the rest in `next_args` (**read**). A listener that takes any number of arguments, or checks how many there are, does notice: that is why the setting is off by default. A client that wants each event once keeps the numbers it has seen. An event is still not a promise: a client that is not connected does not get it.

## Later calls

Built in the server behind `FROZEN_PLANS=1`, with the table of numbered calls (`calls/README.md`, "Planned calls"). `tests/calls/run.py later` runs the server and that table together with a real program. `tests/everypoint` has a simpler table that starts nothing. On Rivet's engine it ran with bb43c74, on a Mac behind Apple's hypervisor and on Linux behind the process wall, a test wall ([tests/real/RESULTS.md](../tests/real/RESULTS.md), section 23).

- **The row is the truth.** Planning a call is a step like a statement: one transaction holds the new row with its due time, the save of the call that plans, and the row's number as the answer. Nothing leaves the actor, so nothing is sent twice. The number is made like the others and begins with `due:`; both kinds share one counter. A call with a number of its caller has no counter: there the caller's number and the step make it.
- **One repeating job wakes the actor.** While a call is open its period is `FROZEN_WAKE_MS`. When none is open, the server asks the table for the earliest row that waits. If there is one, the job's period becomes the time until then, but at most `FROZEN_SLOW_WAKE_MS`; if there is none, the job goes. Before a new call computes, the job gets its usual period back, or a shorter one: another period counts from the moment it is set (**read**), so the usual one could push the job past a call that is due sooner. A start asks for the earliest call first, for the same reason. An answer from before a call was planned is not used.
- **On time also while a call is open.** Whenever the server reads or writes such rows, it moves the next beat to the earliest of them, if that is sooner. Otherwise an actor that dies or falls asleep right after planning would be up to one `FROZEN_WAKE_MS` late.
- **One change of the job at a time.** Rivet gives two changes that are on their way together no order, so the older time could win. The next one is sent when the one before is answered, and its period is computed only then. If a call was planned meanwhile, the earliest is asked for again. A change that fails is tried again, and leaves a line in the log.
- **There is no moment without the job.** Rivet changes a job of the same name in one statement (**read**). If the server dies when the job fires, the job is still there and fires again one period later: that is how late a call can be for each death of a server, plus the time until the engine gives that server up.
- **No one-time job.** Rivet deletes it before it starts the action, so it can be lost with its server. It also has a random ID, so nobody could tell at a start whether it is missing (**read**).
- The shortest period that Rivet takes is 5 s. If the job is changed when a call is due sooner than that, and the server then dies, the call is late by up to 5 s.
- Only single calls can be planned: now, after some time, or at a time of day. The arguments have to be a CBOR array.

A server from before this removes the job when no call is open. Rows can then be stranded even if the newer build comes back before they are due, so after going back past this change somebody has to visit every actor that has such rows. The watcher (`FROZEN_WATCHER`) does not help: it does not know rows that only wait. On the engine the rows were not stranded: the actors still had their job. With `FROZEN_KEY` it is worse: a build from before sealed rows ends such a row as damaged, for good ([contract.md](contract.md), "Rolling back past scheduled calls").

## Tests

`faults.py`: `an event has one number` stops the server at every moment of a call with five events, and once more after the restart. Attempts may repeat, but only with the same number and the same bytes, and none may leave before the row counts it. The control runs without the setting: there events repeat and nothing tells. `a row with a request` changes such rows behind a right sum and lets the save fail. `the number of a request` checks the value given in `calls/README.md`.

**On Rivet's engine** (commit 5e8fd5b, [tests/real/RESULTS.md](../tests/real/RESULTS.md), section 13) a client stayed connected while the server was killed: an event that was sent twice had the same number and the same bytes, and the client saw it twice, once or never.

**Two living servers that both have the actor** (bb43c74, Linux, process wall, section 25): the old owner and the new one both sent the event of the same call, with the same number and the same content, in 12 of 12 runs. The client got it not at all in 4, once in 4 and twice in 4; where it got both, `onceEach` of `calls/client.mjs` passed one on. The counter in the database was right each time: Rivet's fencing decides whose save counts. A number makes a repeat visible; it does not bring back what was missed.
