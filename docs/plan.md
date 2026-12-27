# Tightening the primitive

> **History.** This is the plan from the first days, kept for its reasons. It is not a description of what is here now: since then calls have got numbers and answers that can be fetched later ([calls/README.md](../calls/README.md)), a server loads the programs of older builds, and saved calls move between machines. For the present state read the [README](../README.md) and [runner/README.md](../runner/README.md).

## The promise

> Once a call is accepted, it finishes. Each of its writes happens once. It runs on the version it started on, and its answer can be collected later.

Today only "each of its writes happens once" holds, plus "it finishes" if something wakes the actor. Everything below serves this one sentence. Anything that doesn't is left out.

## In this order

### 1. A test that kills at every point (done)
`tests/everypoint` runs the real `runner/server.c` against a stand-in for Rivet with a real SQLite file. Two orders and a tour (a loop whose state lives only in local variables) run at the same time. The server is killed at each of the 107 moments, started again, and killed at each moment of the restart: 11,556 stories, 0 wrong (2026-12-23).

Controls show that the check notices faults: without one transaction for write and save 285 of 1,284 stories go wrong, without saved calls 20 of 37. When a caller without an answer sends the same order again, 82 of 107 go wrong. That is what step 2 is for.

It doesn't cover: power loss, faults inside Rivet's real engine, and more than one actor.

### 2. A call number and a kept answer
The caller sends a call number. The first write saves that number together with the frozen call. If the caller loses the connection and asks again with the same number, it gets the running call or the finished answer, never a second run. The last save replaces the frozen call with its answer, which is kept for a set time.

A call that never writes or waits needs none of this, because running it again is harmless. So ordinary reads stay as cheap as now.

### 3. Old versions keep running
Save each program image under its hash (about 0.7 MB). A frozen call names its image, and the server loads that image next to the new one. An image can be deleted when no frozen call uses it. `runner/wall.c` holds one image in global variables today, so this is the largest change to the runner.

Database changes need a rule too: an old call may meet a table that a newer version changed. The first rule should be simple: refuse a migration that removes or renames something while old calls are frozen.

### 4. Actors sleep while calls are frozen
Stop keeping the actor awake. Set Rivet's alarm (`rk_actor_ctx_set_alarm`) to the earliest time a frozen call wants to continue. Waiting for a week then costs one database row, and a call continues after a crash without a visitor. Not tried yet: how the alarm behaves together with an actor's own schedules.

### 5. One way to wait for the outside
Waiting for time, a person, a payment or an AI model becomes the same request: "ask this, and freeze until the answer arrives". The question is saved before it is sent. It always carries the same key, made of the call number and the position in the call, so a service that supports such keys can ignore a repeat.

A service without such keys can still receive a question twice after a crash. No design on our side removes that, and the documentation must say so.

## Later

- **Smaller saves.** The counter's frozen call is 3,612 bytes: about half stack, 42% heap, the rest registers and program data. Storing distances between positions makes it 2,715 bytes, and zlib makes that 754. Worth doing after the promise holds.
- **Linux (KVM).** Needed before anybody can run this on a server. The interface of `runner/wall.h` is small, so the rest should not change much.
- **Transactions, schedules, connections and HTTP in the server.**
- **A security review** before running code from strangers.

## Not now

Copying a running call, rewinding it, moving it between machines, and TypeScript inside the computer. Each is interesting, and each depends on the promise above.
