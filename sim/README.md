# A cluster in one program

Pretend servers, storage, placement service, callers, network and clock. One seed decides everything, so every story can be repeated. Every story is written in the project's history format and judged by `history/check.py`. Python 3, no packages.

```sh
sim/run.py --seeds 250                                 # all scenarios
sim/run.py leaving --first 17 --seeds 1 --keep out     # one story, with its files
sim/measure.py --seeds 3                               # machines taken away at a steady rate
planted/gate.py --models                               # every planted mistake must be found
```

| Scenario | What happens |
|---|---|
| `leaving` | 20 servers, 200 calls, about one fault a second for 30 s: stop, leave with 0 to 5 s notice, hang, split, slow link. 2% of messages lost |
| `crowded` | 3 servers, 2 actors, 5% lost: handover after handover |
| `drains` | Machines only leave, with enough notice, so all limits must hold |
| `returning` | A server is given up on, comes back, and gets its actors again |

Then the faults end, **nobody asks any more**, and every accepted call must end within 90 s. Only after that may callers fetch what they missed.

## Plugging in other decisions

`decisions.py` holds all rules as functions of events, without input, output or clock. Its first lines describe the interface: `Actor(life, rows, limits)` and `on(event, ...)`, which returns actions. The decision functions of the real runner fit behind the same two calls.

## What removal costs

`sim/measure.py --seeds 3`, simulator 1. 20 machines, 300 calls per story, parts that compute up to 20 s. One machine is removed every "every" seconds for 240 s and a new one joins. "Redone" is computing thrown away, as a share of useful computing. "Delay" is time beyond the undisturbed length of the call. 45 s is how long Rivet by default needs to give up on a lost server (read, not measured). **All times are simulated. They follow from these assumptions and are no measurement of a real cluster.**

| every | notice | cut after | lost after | finished by 240 s | lost | doubled | redone | delay p50 | delay p99 | drain max |
|---|---|---|---|---|---|---|---|---|---|---|
| 2 s | 120 s | 1 s | 45 s | 100.0% | 0 | 0 | 10.2% | 0.9 s | 14.9 s | 1.00 s |
| 2 s | 120 s | 118 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.7 s | 17.00 s |
| 2 s | 30 s | 1 s | 45 s | 100.0% | 0 | 0 | 14.7% | 0.9 s | 18.8 s | 1.00 s |
| 2 s | 30 s | 28 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.6 s | 19.38 s |
| 2 s | 2 s | 1 s | 45 s | 100.0% | 0 | 0 | 12.1% | 0.9 s | 17.5 s | 1.00 s |
| 2 s | 0 s | none | 45 s | 72.7% | 0 | 0 | 11.4% | 1.3 s | 190.8 s | none |
| 2 s | 0 s | none | 3 s | 100.0% | 0 | 0 | 14.5% | 1.0 s | 28.6 s | none |
| 5 s | 120 s | 1 s | 45 s | 100.0% | 0 | 0 | 6.1% | 0.8 s | 12.0 s | 1.00 s |
| 5 s | 120 s | 118 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.6 s | 14.39 s |
| 5 s | 30 s | 1 s | 45 s | 100.0% | 0 | 0 | 3.7% | 0.8 s | 7.5 s | 1.00 s |
| 5 s | 30 s | 28 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.9 s | 1.7 s | 17.44 s |
| 5 s | 2 s | 1 s | 45 s | 100.0% | 0 | 0 | 5.3% | 0.9 s | 13.0 s | 1.00 s |
| 5 s | 0 s | none | 45 s | 90.9% | 0 | 0 | 6.5% | 1.1 s | 123.9 s | none |
| 5 s | 0 s | none | 3 s | 100.0% | 0 | 0 | 5.6% | 0.9 s | 15.9 s | none |
| 20 s | 120 s | 1 s | 45 s | 100.0% | 0 | 0 | 0.9% | 0.9 s | 1.5 s | 1.00 s |
| 20 s | 120 s | 118 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.5 s | 16.26 s |
| 20 s | 30 s | 1 s | 45 s | 100.0% | 0 | 0 | 1.0% | 0.8 s | 3.1 s | 1.00 s |
| 20 s | 30 s | 28 s | 45 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.5 s | 10.56 s |
| 20 s | 2 s | 1 s | 45 s | 100.0% | 0 | 0 | 1.1% | 0.8 s | 2.8 s | 1.00 s |
| 20 s | 0 s | none | 45 s | 97.7% | 0 | 0 | 1.2% | 0.9 s | 54.4 s | none |
| 20 s | 0 s | none | 3 s | 100.0% | 0 | 0 | 1.7% | 0.9 s | 6.7 s | none |

- Nothing was lost and nothing took effect twice, in any row.
- A long notice is worth using: letting calls compute on until shortly before the end removes the redone work, and the machine is still empty after at most 20 s here. Leaving within a second costs up to 15%.
- Two seconds of notice are nearly as good as two minutes when leaving fast.
- Without notice the cluster still finishes everything, but late. What costs time is noticing the loss, not repeating the work: 3 s instead of 45 s brings back 100% finished in time.
- A part that computes longer than machines live would never finish. A call needs a save more often than its machine is taken away.

## What this does not show

The storage and the placement service never fail here; only their messages do. Reads are part of the start transaction. There is no processor limit per server. Whether Rivet behaves like the stand-in needs the same scenarios on the real engine. Calls between actors, deploys, forks and damaged rows are not simulated.
