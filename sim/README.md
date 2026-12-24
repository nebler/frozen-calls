# A cluster in one program

Pretend servers, storage, placement service, callers, network and clock. One seed decides everything, so every story can be repeated. Every story is written in the project's history format and judged by `history/check.py`. Python 3, no packages.

```sh
sim/run.py --seeds 250                                 # all scenarios
sim/run.py leaving --first 17 --seeds 1 --keep out     # one story, with its files
sim/measure.py --seeds 3                               # machines taken away at a steady rate
sim/test_payload.py && sim/test_remote.py              # the payload does not matter; the interface over a pipe
planted/gate.py --models                               # every planted mistake must be found
./check.sh                                             # all of this and the models, in short form; --full for the night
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
| `resting` | Calls wait for up to a minute; their actors sleep meanwhile, without a server. 5% of messages lost |
| `clocks` | The machines' clocks are up to ten minutes apart and jump by ten minutes. Servers use the placement service's time |
| `releases` | Twelve days, a new image every day, calls that wait for up to a week. Tables change, sometimes so that old images cannot live with them. Rollbacks for six hours, images deleted two days after their replacement if nothing needs them, new server programs, calls cancelled or started again |

Then the faults end, **nobody asks any more**, and every accepted call must end within 90 s, or within twice its undisturbed length plus 30 s if that is more (`releases`: twelve days). Only after that may callers fetch what they missed.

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

## Machines that can be taken away: the economics

**In one sentence:** cheap machines that can be taken away are safe for frozen calls and worth it whenever they cost clearly less, because even if each one lives only 20 minutes and vanishes without notice, every call still ends once, 2% of the work is done again, and the median call is not noticeably later.

`sim/economics.py`, simulator 4, one seed for each row. 20 machines with one processor, busy for 60% of the time; a call computes 20 s in 1 to 5 parts and saves after each. A new machine is ordered when the old one gets its notice, or is taken, and needs 30 s to join. "Machines paid for" is the average number at one time, "redone" the part of the computing that was done again. The times are simulated and follow from these assumptions; they are not measurements of real machines.

| one machine taken every | that is, each machine lives | notice | given up after | machines paid for | redone | later by, median | later by, 99 of 100 | waiting at half time | waiting at the end | keeps up |
|---|---|---|---|---|---|---|---|---|---|---|
| never | - | none | 46 s | 20.0 | 0.0% | 21 s | 137 s | 27 | 25 | yes |
| 1 h | 20 h | 2 min | - | 20.0 | 0.0% | 18 s | 121 s | 34 | 23 | yes |
| 1 h | 20 h | 30 s | - | 20.0 | 0.0% | 17 s | 129 s | 31 | 29 | yes |
| 1 h | 20 h | 5 s | - | 20.0 | 0.0% | 17 s | 131 s | 34 | 30 | yes |
| 1 h | 20 h | none | 46 s | 20.0 | 0.0% | 17 s | 141 s | 24 | 24 | yes |
| 1 h | 20 h | none | 13 s | 20.0 | 0.0% | 17 s | 124 s | 25 | 28 | yes |
| 5 min | 1.67 h | 2 min | - | 20.3 | 0.0% | 18 s | 151 s | 19 | 25 | yes |
| 5 min | 1.67 h | 30 s | - | 20.0 | 0.0% | 19 s | 144 s | 34 | 38 | yes |
| 5 min | 1.67 h | 5 s | - | 19.9 | 0.2% | 18 s | 159 s | 35 | 31 | yes |
| 5 min | 1.67 h | none | 46 s | 19.9 | 0.2% | 18 s | 146 s | 37 | 32 | yes |
| 5 min | 1.67 h | none | 13 s | 19.9 | 0.3% | 18 s | 129 s | 25 | 28 | yes |
| 1 min | 20 min | 2 min | - | 21.4 | 0.0% | 19 s | 136 s | 30 | 17 | yes |
| 1 min | 20 min | 30 s | - | 20.0 | 0.7% | 19 s | 182 s | 24 | 25 | yes |
| 1 min | 20 min | 5 s | - | 19.6 | 1.0% | 20 s | 187 s | 44 | 31 | yes |
| 1 min | 20 min | none | 46 s | 19.5 | 1.6% | 22 s | 178 s | 36 | 26 | yes |
| 1 min | 20 min | none | 13 s | 19.5 | 1.7% | 20 s | 137 s | 36 | 33 | yes |
| 20 s | 6.67 min | 2 min | - | 24.2 | 0.0% | 19 s | 139 s | 33 | 23 | yes |
| 20 s | 6.67 min | 30 s | - | 20.0 | 1.1% | 19 s | 129 s | 28 | 31 | yes |
| 20 s | 6.67 min | 5 s | - | 18.8 | 4.6% | 26 s | 228 s | 43 | 37 | yes |
| 20 s | 6.67 min | none | 46 s | 18.5 | 2.9% | 29 s | 169 s | 42 | 31 | yes |
| 20 s | 6.67 min | none | 13 s | 18.5 | 3.2% | 25 s | 161 s | 31 | 45 | yes |
| 10 s | 3.33 min | 2 min | - | 28.4 | 0.0% | 18 s | 115 s | 25 | 27 | yes |
| 10 s | 3.33 min | 30 s | - | 20.0 | 1.5% | 20 s | 143 s | 38 | 26 | yes |
| 10 s | 3.33 min | 5 s | - | 17.5 | 17.0% | 73 s | 398 s | 85 | 95 | yes |
| 10 s | 3.33 min | none | 46 s | 17.0 | 11.7% | 65 s | 378 s | 71 | 89 | yes |
| 10 s | 3.33 min | none | 13 s | 17.0 | 10.7% | 52 s | 299 s | 70 | 69 | yes |
| 5 s | 1.67 min | 2 min | - | 36.9 | 0.0% | 33 s | 159 s | 35 | 42 | yes |
| 5 s | 1.67 min | 30 s | - | 20.0 | 16.7% | 58 s | 357 s | 67 | 82 | yes |
| 5 s | 1.67 min | 5 s | - | 15.1 | 65.2% | 340 s | 1022 s | 229 | 552 | **no** |
| 5 s | 1.67 min | none | 46 s | 14.1 | 45.9% | 265 s | 1033 s | 190 | 439 | **no** |
| 5 s | 1.67 min | none | 13 s | 14.1 | 58.5% | 290 s | 1022 s | 207 | 515 | **no** |
| 3 s | 1 min | 2 min | - | 48.1 | 0.9% | 42 s | 231 s | 46 | 31 | yes |
| 3 s | 1 min | 30 s | - | 20.0 | 70.9% | 318 s | 1055 s | 214 | 540 | **no** |
| 3 s | 1 min | 5 s | - | 11.8 | 89.7% | 552 s | 1142 s | 343 | 700 | **no** |
| 3 s | 1 min | none | 46 s | 10.1 | 73.6% | 478 s | 1143 s | 304 | 648 | **no** |
| 3 s | 1 min | none | 13 s | 10.1 | 87.9% | 545 s | 1150 s | 339 | 696 | **no** |

- **Two minutes of notice cost machines, not time.** Old and new one are paid side by side: 7% more at 20 minutes of life, 42% more at 3.3 minutes. Nothing is redone.
- **Little or no notice costs repeated work.** 1 to 2% at 20 minutes of life, 3 to 5% at 7 minutes, 11 to 17% at 3.3 minutes.
- **It stops working** when machines live about as long as one part of a call computes (up to 20 s here) plus the 30 s that a new one needs: at 1.7 minutes of life without real notice, at 1 minute even with 30 s of notice. Two minutes of notice still kept up there. No rule was broken in any row.
- Giving up on a silent machine after 13 s instead of 46 s makes the late calls less late, and changes little else.

## Many calls, many actors (A15 to A17)

`sim/scale.py`, simulator 4. A server here has one processor, slices of 10 ms, at most 64 saved calls in memory and at most 64 actors starting.

| What | Result | Planted, or for comparison |
|---|---|---|
| **Busy actor.** 2,000 calls for one actor in 20 s, at most 100 open; 20 quiet actors with a short call every second each | 384 accepted, 1,615 turned away with `busy` before anything was saved, never more than 100 open. A ready quiet call waits for **1 turn** of another actor; 99 of 100 end within 0.03 s | Today's rule (every call of an actor is ready at once): 62 turns, half of the quiet calls need 20 s. No limit: 1,721 open |
| **Restart storm.** 10,000 calls due at the same moment, all four servers restarted | 10,000 ended, none twice, none missing; at most 64 loaded and 64 starting on a server. 10,000 actors: all done after 5.6 s. 100 actors: 6.9 s. **One actor: 148 s** | Next page by time only: 9,936 of 10,000 skipped |
| **Sparse.** 1,000 or 1,000,000 actors asleep, ten of them due | Ten started, 20 alarms looked at in 60 s, the same for both sizes | |
| **The query** for the next due calls, on real SQLite 3.46.1, 1,000,000 rows, ten due | Uses the index, 76 steps of SQLite's machine | Without the index: 3,000,044 steps |

- **An actor must sleep while its calls wait.** The rules of the first rounds kept every actor with an open call on a server, and the repeating job of [LAB.md](LAB.md) would wake each one every 5 s. With a million waiting actors that is 200,000 starts a second. Now the actor sets the alarm to its earliest due time, waits until that is confirmed, and gives the server back. Proved in `model/sleep`.
- **One actor is slow**, because it sends one commit at a time: about 70 calls a second at 0.2 to 3 ms for each message. Many calls belong into many actors, or several calls into one commit (not tried).
- 64 calls that compute for a long time fill a server's 64 places. Then a quiet call waits for one of them to save. Nothing here protects against that.

## Clocks (C15)

`sim/clocks.py`, simulator 4, 6 seeds each. Machines stop or leave every 4 s. "Short" and "long" are in true time, which only the simulator knows.

| clocks apart | jumps | time taken from | calls ended | waits too short by, at most | too long by, at most | exact to 5 s | `elapsed` wrong by | answers kept at least | starts of actors | rules broken |
|---|---|---|---|---|---|---|---|---|---|---|
| 0 s | 0 s | own clock | 347 | 0 s | 4 s | 100% | -0 to 0 s | 40 s | 708 | none |
| 600 s | 0 s | own clock | 353 | 56 s | 1124 s | 34% | -953 to 1069 s | 40 s | 642 | none |
| 0 s | 600 s | own clock | 350 | 55 s | 2400 s | 52% | -1800 to 2400 s | 40 s | 584 | A1 |
| 600 s | 600 s | own clock | 353 | 56 s | 3049 s | 33% | -1563 to 2791 s | 40 s | 602 | none |
| 600 s | 0 s | placement service | 349 | 0 s | 3 s | 100% | -0 to 0 s | 40 s | 720 | none |
| 600 s | 600 s | placement service | 348 | 0 s | 3 s | 100% | -0 to 0 s | 40 s | 710 | none |

In the third row one call had still not ended more than an hour after the faults: its waits had each grown by a jump.

- **A11 as written is too weak.** It holds "on the waking server's clock" in every row, while up to 56 of 60 seconds of a wait are skipped, or it ends 19 minutes late.
- With the placement service's time, every wait is exact to 3 s, whatever the machines' clocks do. This is the rule in [INTERFACE.md](INTERFACE.md).
- Answers are kept for a time that each server counts itself, so no clock can shorten it. The price: every new life starts counting again, so an answer may be kept longer.

## What this does not show

- Whether Rivet behaves like the stand-in. That needs the same scenarios on the real engine.
- A storage that loses writes it had confirmed. No rule here survives that; the checker only notices it (planted `storage_rolls_back`).
- A placement service that forgets its alarms (planted `placement_forgets_alarms`): then nothing wakes the calls.
- Whether a change of tables is harmless to an old image. `releases` is told so.
- Real speed. The sections above with limited processors show counts and proportions, not what a server can do.
- A fork whose author lets it go on: that is only in the model `deploy`.
