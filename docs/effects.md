# Requests that leave an actor

25 December 2026. Labels: **ran**, **read**, **inferred**.

A saved call keeps its writes and its place in the code in one transaction. A request that leaves the actor cannot be part of that transaction. If the server dies after sending and before the next save, the call goes on from the older place and sends again. No server can prevent this alone. What it can do is let the receiver see that both are the same request.

## The rule

Every such request of a call has a number. The number is saved before the request is sent. A call that goes on sends the same bytes with the same number, and never takes a new number for an old request.

## What this server offers

| Request | Today |
|---|---|
| Event to the connected clients (25) | sent. With `FROZEN_EFFECTS=1` as this page says |
| Planning a later call (10) | refused as `wall.no_such_door`, nothing is sent |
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

**Later calls: agreed, not built.** Rivet deletes a one-shot job before it starts the action (**read**), so a job alone can be lost with its server. The truth is a row in the table of numbered calls, with its due time, written in the same transaction as the save of the call that plans it. The job only wakes the actor and carries only the number, which begins with `due:`. Every start of the actor sets missing jobs again, and two jobs for one row do no harm.

## Tests

`faults.py`: `an event has one number` stops the server at every moment of a call with five events, and once more after the restart. Attempts may repeat, but only with the same number and the same bytes, and none may leave before the row counts it. The control runs without the setting: there events repeat and nothing tells. `a row with a request` changes such rows behind a right sum and lets the save fail. `the number of a request` checks the value given in `calls/README.md`.

**Not tested:** clients on Rivet's engine, and two servers that believe they own the actor at once. Rivet's fencing decides whose save counts; an event sent before that is known may still go out.
