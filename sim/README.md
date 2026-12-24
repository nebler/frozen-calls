# A cluster in one program

Pretend servers, storage, placement service, callers, network and clock. One seed decides everything, so every story can be repeated. Every story is written in the project's history format and judged by `history/check.py`. Python 3, no packages.

```sh
sim/run.py --seeds 250                                 # all scenarios
sim/run.py leaving --first 17 --seeds 1 --keep out     # one story, with its files
sim/measure.py --seeds 3                               # machines taken away at a steady rate
sim/test_payload.py && sim/test_remote.py              # the payload does not matter; the interface over a pipe
planted/gate.py --models                               # every planted mistake must be found
```

| Scenario | What happens |
|---|---|
| `leaving` | 20 servers, 200 calls, about one fault a second for 30 s: stop, leave with 0 to 5 s notice, hang, split, slow link. 2% of messages lost |
| `crowded` | 3 servers, 2 actors, 5% lost: handover after handover |
| `drains` | Machines only leave, with enough notice, so all limits must hold |
| `returning` | A server is given up on, comes back, and gets its actors again |
| `late_start` | A server hangs, and wakes with an old order to start actors while the next server is leaving with them |
| `between` | Calls ask calls of other actors, two deep and sometimes back again, while machines go. Outcomes are kept for 5 s only. Some requests have deadlines, some go where nobody answers, some rows go bad |
| `deploys` | A second build replaces the first. In every other story the old image is deleted by force, and sometimes put back |
| `forks` | One actor is copied, then the whole namespace. Copies are asked for old and new numbers. Some rows go bad |
| `failing` | Storage and placement service go away and come back, servers hang but still report, a refused commit is only told as an error, actors set schedules of their own |
| `engine` | 6 servers, 60 calls, faults for 60 s, on a placement service with the habits of Rivet's real engine, see [LAB.md](LAB.md) |

Then the faults end, **nobody asks any more**, and every accepted call must end within 90 s, or within twice its undisturbed length plus 30 s if that is more. Only after that may callers fetch what they missed.

## Plugging in other decisions

`decisions.py` holds all rules as functions of events, without input, output or clock. [INTERFACE.md](INTERFACE.md) defines the interface. `sim/run.py --decisions COMMAND` puts another program in its place.

## What removal costs

`sim/measure.py --seeds 3`, simulator 2. 20 machines, 300 calls per story, parts that compute up to 20 s. One machine is removed every "every" seconds for 240 s and a new one joins. "Redone" is computing thrown away, as a share of useful computing. "Delay" is time beyond the undisturbed length of the call. "Given up after" is how long the cluster needs to notice: 46 s after a stop and 59 s after a pause were seen once each on the real engine with its usual deadline, 13 s and 26 s with a deadline of 7 s. "Pause" means that the machine hangs for good and says nothing. **All times are simulated. They follow from these assumptions and are no measurement of a real cluster.**

| every | notice | cut after | how | given up after | finished by 240 s | lost | doubled | redone | delay p50 | delay p99 | drain max |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2 s | 120 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 10.2% | 0.9 s | 14.9 s | 1.00 s |
| 2 s | 120 s | 118 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.7 s | 17.00 s |
| 2 s | 30 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 14.7% | 0.9 s | 18.8 s | 1.00 s |
| 2 s | 30 s | 28 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.6 s | 19.38 s |
| 2 s | 2 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 12.1% | 0.9 s | 17.5 s | 1.00 s |
| 2 s | 0 s | none | stop | 46 s | 72.2% | 0 | 0 | 13.7% | 1.4 s | 217.6 s | none |
| 2 s | 0 s | none | pause | 59 s | 60.2% | 0 | 0 | 12.6% | 1.2 s | 244.8 s | none |
| 2 s | 0 s | none | stop | 13 s | 99.9% | 0 | 0 | 16.9% | 1.3 s | 67.8 s | none |
| 2 s | 0 s | none | pause | 26 s | 94.7% | 0 | 0 | 16.8% | 1.5 s | 139.6 s | none |
| 5 s | 120 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 6.1% | 0.8 s | 12.0 s | 1.00 s |
| 5 s | 120 s | 118 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.6 s | 14.39 s |
| 5 s | 30 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 3.7% | 0.8 s | 7.5 s | 1.00 s |
| 5 s | 30 s | 28 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.9 s | 1.7 s | 17.44 s |
| 5 s | 2 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 5.3% | 0.9 s | 13.0 s | 1.00 s |
| 5 s | 0 s | none | stop | 46 s | 89.2% | 0 | 0 | 5.1% | 1.1 s | 130.9 s | none |
| 5 s | 0 s | none | pause | 59 s | 82.8% | 0 | 0 | 4.3% | 1.0 s | 153.6 s | none |
| 5 s | 0 s | none | stop | 13 s | 100.0% | 0 | 0 | 3.8% | 1.0 s | 32.5 s | none |
| 5 s | 0 s | none | pause | 26 s | 99.1% | 0 | 0 | 4.2% | 1.1 s | 59.8 s | none |
| 20 s | 120 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 0.9% | 0.9 s | 1.5 s | 1.00 s |
| 20 s | 120 s | 118 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.5 s | 16.26 s |
| 20 s | 30 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 1.0% | 0.8 s | 3.1 s | 1.00 s |
| 20 s | 30 s | 28 s | stop | 46 s | 100.0% | 0 | 0 | 0.0% | 0.8 s | 1.5 s | 10.56 s |
| 20 s | 2 s | 1 s | stop | 46 s | 100.0% | 0 | 0 | 1.1% | 0.8 s | 2.8 s | 1.00 s |
| 20 s | 0 s | none | stop | 46 s | 97.9% | 0 | 0 | 1.8% | 0.9 s | 53.0 s | none |
| 20 s | 0 s | none | pause | 59 s | 95.7% | 0 | 0 | 1.9% | 0.9 s | 68.4 s | none |
| 20 s | 0 s | none | stop | 13 s | 100.0% | 0 | 0 | 1.2% | 0.9 s | 16.7 s | none |
| 20 s | 0 s | none | pause | 26 s | 100.0% | 0 | 0 | 1.1% | 0.9 s | 33.0 s | none |

- Nothing was lost and nothing took effect twice, in any row.
- A long notice is worth using: letting calls compute on until shortly before the end removes the redone work, and the machine is still empty after at most 20 s here. Leaving within a second costs up to 15%.
- Two seconds of notice are nearly as good as two minutes when leaving fast.
- Without notice the cluster still finishes everything, but late. What costs time is noticing the loss, not repeating the work. With one machine lost every 2 s, 72% (stopped) or 60% (paused) are finished in time with the usual deadline, 99.9% or 95% with the short one.
- A part that computes longer than machines live would never finish. A call needs a save more often than its machine is taken away.

## What this does not show

- Whether Rivet behaves like the stand-in. That needs the same scenarios on the real engine.
- A storage that loses writes it had confirmed. No rule here survives that; the checker only notices it (planted `storage_rolls_back`).
- A placement service that forgets its alarms (planted `placement_forgets_alarms`): then nothing wakes the calls.
- Processor limits per server, and actors with very many calls. Reads are part of the start transaction.
- Many builds at once, and rollbacks: those are only in the model `deploy`. A fork whose author lets it go on is also only there.
