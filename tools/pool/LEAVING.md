# When a server has to leave: the one rule

**Calls that can end soon end here. All others are handed on, at a place that is saved. The time for "soon" is never longer than the order allows.**

1. A leaving server takes nothing new.
2. It has a finish time: `F = min(FROZEN_FINISH_MS, L - R)`, at least 0. `L` is the time limit of the order to leave, `R` a reserve for the last commit and for Rivet's answer.
3. Until F is over, a call that computes goes on, and so does a wait that ends within F.
4. An actor leaves as soon as it has nothing of that kind and the storage owes it no answer. It leaves whole, because Rivet gives an actor to one server. So a short call can keep a long wait here a little longer, which costs the wait nothing.
5. When F is over, a call goes at its next save. One that still computes is cut off, and goes on elsewhere from its last row.
6. The caller of a call that is handed on hears "unknown", never "failed". With a number it asks again and gets the outcome.

At short notice (`L` less than `R`) F is 0. Then this is "hand everything on at once"; no second rule is needed.

## Why

**Both ways are safe, so this is a question of cost.** A call is only ever continued from a row that was committed, and the old server writes nothing after it said "empty" (A15, A16). A server that is killed in the middle of leaving loses nothing either. So F can be chosen freely.

**Handing on is not free.** The caller loses its connection and has to ask again. The actor has to start elsewhere: in the test with a limit of 7 s that took up to 6.3 s. A call that is cut off computes again what it did since its last save. A wait of 2 s that is handed on can so be answered late; one that stays is on time.

**Staying is not free either.** It delays the server's end by at most F. A long wait gains nothing from staying, since a row waits as well as a server does.

So the border is the time a hand-over takes: what ends sooner than that should stay. That is why 6 s is a fair default, and why a longer one brings little. It was measured on one busy test machine and must be measured again where the server will run.

## What the server does today

| | Today | To do |
|---|---|---|
| 1, 3, 4, 5, 6 | `settled`, `soon` and `too_late` in `runner/dispatch.c`, `calls_leave` in `calls/calls.c` | |
| 5, a call without a number that was never saved | It holds the actor until it ends or saves, at most until Rivet cuts it off: no row could carry it on | |
| 2 | F is `FROZEN_FINISH_MS` alone, 6 s | Take the smaller one. SIGTERM carries no limit, so L is `FROZEN_LEAVE_MS`. An order with its own limit should pass it |

Without step 2 a server with `FROZEN_LEAVE_MS=5000` ends itself while calls still use their 6 s. Nothing is lost, but it is no orderly leaving, and A17 is broken. `FROZEN_LEAVE_MS` must in turn be shorter than the time after which the platform kills the server. For R, 2 s is a first guess that nothing has measured.

## Tested

With row format 5, on Linux: `leave` passed 10 of 10 runs with F = 500 ms (40 calls handed on) and all its runs with F = 6 s (few handed on). The history checker found nothing lost, repeated or stranded with either. Not tested: a limit shorter than F, which needs step 2.
