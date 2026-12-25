# Which machine an actor goes to

A21 in [contract.md](contract.md): an actor is started only on a machine that can continue all its open calls. A call saved as a memory image needs a machine with a hypervisor of the same kind; a call saved as a frame goes anywhere. This page says what the placing of actors must know for that, what Rivet does today, and what is missing.

**In one sentence:** Rivet can keep the two kinds of machines apart by the actor's name, so A21 holds today if each kind of call has actors of its own; what Rivet does not know is which machine is *full*, and that makes calls late, not wrong.

**How we know.** *Ran*: on the real engine 3.1.4, see [rivet-assumptions.md](rivet-assumptions.md). *Read*: in Rivet's source at `cfa0e60`, and not run. *Simulated*: `sim/leaving_full.py` with assumed times, no measurement.

## What the placing must know

| | What | Why | If it does not know |
|---|---|---|---|
| 1 | Of each machine: does it have a hypervisor, and of which kind | A21 | The call stands still on a machine that cannot continue it, until the actor moves |
| 2 | Of each actor: does any open call need one | A21. It must be stored **before** the first such call is accepted, and goes only when no call of the actor is open | A stop right after the accept brings the actor to the wrong kind of machine |
| 3 | Of each machine: how many of its places for computing are free (64 here) | Time | Due calls queue on a full machine while another one is free |
| 4 | Of each machine: is it leaving | Time | Actors are started where they must leave at once |
| 5 | That no machine of the right kind has room | Time | The actor queues somewhere, and nobody orders a machine |

About 2: one memory call ties *all* calls of its actor to these machines, its frames too. With one memory call in ten and ten open calls in each actor, that is two actors in three (calculated, 1 - 0.9^10). So the two kinds belong in different actors.

## What Rivet offers today

| | Rivet | How we know |
|---|---|---|
| 1 | **By the actor's name: yes.** A server gets only actors whose names it registered | Ran, row 23: 16 of 16 |
| | **By pool: not alone.** A sleeping actor that is asked for by key under another pool starts there | Ran, [RESULTS](../tests/real/RESULTS.md) §0 |
| 2 | **Only for the whole life of the actor.** The name is part of what the actor is, so it cannot change when a memory call begins or ends | Follows from row 23 (inferred) |
| 3 | **It counts actors, not places.** Among the servers with the highest version that serve the name, it takes two at random and gives the actor to the one that has fewer actors. No limit is read there: a server cannot say "full" | Read: `engine/packages/pegboard/src/envoy_ring.rs`, `pick_envoy`, and `envoy_lb.rs` |
| 4 | **Yes.** A server that stops is passed over, and its actors start elsewhere without a request | Ran, row 21: 0 of 600 stranded. Read: the same file |
| 5 | **Only if there is no machine at all.** Then a due alarm is tried again after 1 s, then after up to 30 s, and a pool can have an address that is asked for a machine. A machine that is there and full does not count as none | Read: `actor_machine/mod.rs`, `AlarmTimeout`; `config/src/config/pegboard.rs`. The address was never tried |

Two things follow from this choice:

- A sleeping actor is not counted. One that is awake counts the same, whether its call computes or waits for a week. So actors whose calls only wait should sleep, also so that the count means something.
- The highest version comes first, however full its servers are. A new version on one machine draws every start to that machine.

## What it costs not to know who is full

A machine with 1,000 open memory calls leaves with 30 s of notice; the calls are due over the next ten minutes. The two others of its kind are full for five minutes. A new machine joins after 30 s. *Simulated*, five seeds, with the times for moving an actor that were measured on the real engine ([RESULTS](../tests/real/RESULTS.md) §18, one busy Mac), among them one start every 16 ms on average:

| Who chooses | The latest due call is late by |
|---|---|
| Any machine of the right kind, at random | 301 to 302 s |
| **As Rivet: of two at random, the one with fewer actors** | **301 to 302 s** |
| The same, and a full server gives an actor back and lets its job start it again after 5 s | 86 to 101 s |
| The same, and actors whose calls only wait are put to sleep before the machine is emptied | 42 to 68 s |
| Told who is full; an actor stays in its rows as long as nobody has room | 37 to 42 s |
| The same, and put to sleep first | 25 to 26 s |

Counting actors does not help here, because in the first 30 s only full machines are there, and whoever is started on one waits behind its work. No call was lost or done twice in any of these runs: the checker judged all of them.

## What to do now, without a change in Rivet

1. **Two actor names, one for each kind.** Machines without a hypervisor register only the name for frames. Machines with one register both, or only theirs if they should stay free. An actor for frames then refuses a program that can only be saved as memory. That is all A21 needs.
2. **Do not rely on pools for this.** Use them beside the names, to keep products or tests apart.
3. **A full server gives back what is just starting:** if all its places are taken and a queue stands, it sets the actor's job to the shortest period (5 s) and lets it sleep. Rivet then chooses again. It must *start and sleep*, not fail the start: after ten failed starts in a row Rivet gives the actor up (read: `FAILURE_RETRY_MAX`). Simulated only; nobody has built it.
4. **Let actors sleep whose calls only wait**, and before a machine is emptied send `rest` to all of them ([sim/README.md](../sim/README.md), "Leaving when only some machines can take the calls"). At 8 ms each, 30 s of notice are enough for 3,000 to 5,500 actors; with 10,000 the gain was gone. So better let them sleep all the time while their calls wait.
5. **Order the new machine when the old one is told to leave**, by our own tools. Rivet asks for one only when none is left.

## What is missing in Rivet

In the order of what it would save:

1. **"I am full", said by a server with its heartbeat**, and passed over like one that is leaving. If all are full: the same path as "no machine", which exists (try again later, ask for a machine).
2. **A number of places for each server**, so that the choice compares free places instead of actors.
3. **A mark on the actor that can change** ("needs a hypervisor"), stored with its alarm. Then one actor could hold both kinds of calls and be tied only while it must be. With two names we can live without it.

## Not known

- Whether the choice behaves as read. To run: two servers of one name, one with 100 awake actors and one empty; then 100 new actors. By the source nearly all go to the empty one until the counts meet.
- Two servers with *different* hypervisors under one name. We give each kind a name of its own.
- What sets the pace at which actors start. It is not constant: the means of single runs were 7.7 to 43 ms. A second receiving server did not make it faster, but all shared one Mac ([RESULTS](../tests/real/RESULTS.md) §18). In the table above the two rows "told who is full" become 34 to 35 s and 26 s with a start every 8 ms, and 58 to 64 s and 27 s with 40 ms; the order of these rows stays. The others were not run again.
- What it costs to put an actor to sleep. Assumed above: as much as giving it back. The server of today cannot do it.
