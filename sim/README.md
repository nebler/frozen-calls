# A cluster in one program

Pretend servers, storage, placement service, callers, network and clock. One seed decides everything, so every story can be repeated. Every story is written in the project's history format and judged by `history/check.py`. Python 3, no packages.

```sh
sim/run.py --seeds 250                                 # all scenarios
sim/run.py leaving --first 17 --seeds 1 --keep out     # one story, with its files
sim/measure.py --seeds 3                               # machines taken away at a steady rate
sim/test_payload.py && sim/test_remote.py              # the payload does not matter; the interface over a pipe
sim/leaving_full.py --calls 1000                       # a machine leaves whose calls only some others can continue
sim/test_plan.py                                       # when the repeating job of an actor has to fire (plan.py)
sim/wake.py --seeds 16                                 # ways to close the gap in the wake-up
planted/gate.py --models                               # every planted mistake must be found
./check.sh                                             # all of this and the models, in short form; --full for the night
```

Two parts of the gate, `build-calls` and `build-everypoint`, build the servers against their stand-ins for Rivet (`sim/build_check.py`). They need Rivet's C header at `build/include/rivetkit.h`, or the kit where `setup.sh` puts it. Run `tools/server/header.sh` once in each checkout. Without the header, a compiler or SQLite's library these parts are skipped, and the gate says NOT COMPLETE. No other part needs the header.

| Scenario | What happens |
|---|---|
| `leaving` | 20 servers, 200 calls, about one fault a second for 30 s: stop, leave with 0 to 5 s notice, hang, split, slow link. 2% of messages lost |
| `crowded` | 3 servers, 2 actors, 5% lost: handover after handover |
| `drains` | Machines only leave, with enough notice, so all limits must hold |
| `returning` | A server is given up on, comes back, and gets its actors again |
| `late_start` | A server hangs, and wakes with an old order to start actors while the next server is leaving with them |
| `kinds` | Six machines, two with a hypervisor. A third of the calls are memory images, which only those two can continue, the others are frames. For 15 s neither of the two is there |
| `between` | Calls ask calls of other actors, two deep and sometimes back again, while machines go. Outcomes are kept for 5 s only. Some requests have deadlines, some go where nobody answers, some rows go bad |
| `deploys` | A second build replaces the first. In every other story the old image is deleted by force, and sometimes put back |
| `forks` | One actor is copied, then the whole namespace. Copies are asked for old and new numbers. Some rows go bad |
| `failing` | Storage and placement service go away and come back, servers hang but still report, a refused commit is only told as an error, actors set schedules of their own |
| `engine` | 6 servers, 60 calls, faults for 60 s, on a placement service with the habits of Rivet's real engine, see [LAB.md](LAB.md) |
| `resting` | Calls wait for up to a minute; their actors sleep meanwhile, without a server. 5% of messages lost |
| `clocks` | The machines' clocks are up to ten minutes apart and jump by ten minutes. Servers use the placement service's time |
| `releases` | Twelve days, a new image every day, calls that wait for up to a week. Tables change, sometimes so that old images cannot live with them. Rollbacks for six hours, images deleted two days after their replacement if nothing needs them, new server programs, calls cancelled or started again. Every machine fetches the images it needs; one in ten fetches fails, and in half of the stories one machine cannot reach them for three days |
| `takeovers` | Five images within 20 s. Most say how they take over the saved frames of the last one, some of all before; their function refuses one frame in five and is sometimes slow. Calls ask other actors and wait meanwhile. Tables change, old images are retired or, in every third story, some are deleted by force |
| `forged` | A stranger forges, changes and repeats the messages between actors, about 30 a second, and takes the numbers of requests. Meanwhile the servers get a new key in three steps. In every other story the first two overtake each other and old servers are started again. Afterwards the stranger has the old key |
| `outward` | Calls broadcast to clients that come and go, ask services outside, and schedule other calls (A22). One service and half of the clients drop a number that they know. Servers often stop within 8 ms of sending or scheduling; some scheduled calls are cancelled just when they are due |
| `planned` | The same stories as `outward` on a server like the one in `calls/`: it keeps scheduled calls to itself until they are due and sends from the saved row ([INTERFACE.md](INTERFACE.md), "A server that works from the rows") |
| `waking` | The placement service hears of a confirmed wake-up up to 0.1 s later. Servers die just after the first save of a call, some together with the watcher's server. Nobody asks twice. The three ways that are proved in `model/wake` take turns |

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

**In one sentence:** in this simulation, 20 machines that each live only 20 minutes lose no work that was saved: without any notice about 1.5% of the computing is done again (0.9 to 1.6% in five runs), and the median call is 22 s later instead of 17 s.

`sim/economics.py --seeds 5`, simulator 5, Python 3.14.4. **Each cell is the median of five seeds, in brackets the smallest and the largest.** 20 machines with one processor, busy for 60% of the time; a call computes 20 s in 1 to 5 parts and saves after each. A new machine is ordered when the old one gets its notice, or is taken, and needs 30 s to join. "Machines paid for" is the average number at one time, "redone" the part of the computing that was done again. "Later by" also counts the queue: it is 17 s when no machine is ever taken. "Kept up" says in how many of the five runs the queue did not grow: at the end no more than one and a half times the calls waiting at half time, plus 15. The times are simulated and follow from these assumptions; they are not measurements of real machines, and five seeds show the spread, not a confidence interval.

| one machine taken every | that is, each machine lives | notice | given up after | machines paid for | redone | later by, median | later by, 99 of 100 | waiting at half time | waiting at the end | kept up |
|---|---|---|---|---|---|---|---|---|---|---|
| never | - | none | 46 s | 20.0 | 0.0% | 17 (16 to 21) s | 122 (115 to 137) s | 27 (23 to 30) | 22 (19 to 27) | yes |
| 1 h | 20 h | 2 min | - | 20.0 | 0.0% | 18 (17 to 18) s | 143 (121 to 152) s | 24 (20 to 34) | 28 (22 to 31) | yes |
| 1 h | 20 h | 30 s | - | 20.0 | 0.0% | 18 (17 to 18) s | 135 (129 to 153) s | 31 (27 to 31) | 27 (27 to 30) | yes |
| 1 h | 20 h | 5 s | - | 20.0 | 0.0 (0.0 to 0.1)% | 17 (16 to 19) s | 155 (131 to 178) s | 28 (21 to 41) | 30 (20 to 38) | yes |
| 1 h | 20 h | none | 46 s | 20.0 | 0.0% | 17 (17 to 19) s | 147 (136 to 269) s | 28 (24 to 31) | 28 (23 to 31) | yes |
| 1 h | 20 h | none | 13 s | 20.0 | 0.0% | 18 (17 to 19) s | 140 (121 to 170) s | 26 (25 to 27) | 28 (25 to 33) | yes |
| 5 min | 1.67 h | 2 min | - | 20.3 | 0.0% | 18 (17 to 18) s | 151 (138 to 181) s | 31 (19 to 40) | 25 (17 to 29) | yes |
| 5 min | 1.67 h | 30 s | - | 20.0 | 0.1 (0.0 to 0.2)% | 18 (16 to 19) s | 149 (130 to 169) s | 28 (25 to 37) | 33 (23 to 38) | yes |
| 5 min | 1.67 h | 5 s | - | 19.9 | 0.2 (0.1 to 0.2)% | 18 (17 to 19) s | 143 (129 to 159) s | 29 (22 to 35) | 27 (24 to 32) | yes |
| 5 min | 1.67 h | none | 46 s | 19.9 | 0.2 (0.1 to 0.4)% | 17 (17 to 19) s | 149 (130 to 154) s | 29 (28 to 37) | 25 (21 to 37) | yes |
| 5 min | 1.67 h | none | 13 s | 19.9 | 0.2 (0.1 to 0.3)% | 18 (16 to 18) s | 159 (129 to 174) s | 27 (25 to 36) | 28 (23 to 29) | yes |
| 1 min | 20 min | 2 min | - | 21.4 | 0.0% | 19 (18 to 20) s | 136 (108 to 139) s | 30 (25 to 32) | 26 (17 to 39) | yes |
| 1 min | 20 min | 30 s | - | 20.0 | 0.6 (0.1 to 0.7)% | 18 (18 to 19) s | 165 (116 to 272) s | 32 (24 to 38) | 25 (22 to 31) | yes |
| 1 min | 20 min | 5 s | - | 19.6 | 1.0 (0.8 to 1.1)% | 18 (18 to 20) s | 152 (125 to 187) s | 37 (31 to 44) | 28 (20 to 35) | yes |
| 1 min | 20 min | none | 46 s | 19.5 | 1.5 (0.9 to 1.6)% | 22 (18 to 24) s | 158 (117 to 190) s | 38 (36 to 41) | 31 (26 to 37) | yes |
| 1 min | 20 min | none | 13 s | 19.5 | 1.1 (0.8 to 1.7)% | 19 (18 to 22) s | 159 (137 to 212) s | 32 (24 to 41) | 31 (25 to 33) | yes |
| 20 s | 6.67 min | 2 min | - | 24.2 | 0.0% | 21 (18 to 22) s | 142 (95 to 261) s | 32 (31 to 42) | 25 (23 to 40) | yes |
| 20 s | 6.67 min | 30 s | - | 20.0 | 1.1 (0.6 to 2.9)% | 19 (18 to 28) s | 133 (119 to 196) s | 28 (27 to 35) | 34 (27 to 38) | yes |
| 20 s | 6.67 min | 5 s | - | 18.8 | 4.6 (2.3 to 5.7)% | 26 (20 to 26) s | 149 (133 to 228) s | 39 (33 to 50) | 34 (26 to 41) | yes |
| 20 s | 6.67 min | none | 46 s | 18.5 | 4.1 (2.9 to 5.8)% | 30 (29 to 35) s | 195 (169 to 323) s | 42 (36 to 51) | 40 (31 to 60) | yes |
| 20 s | 6.67 min | none | 13 s | 18.5 | 4.8 (3.2 to 6.0)% | 26 (24 to 28) s | 215 (161 to 297) s | 40 (31 to 49) | 45 (31 to 58) | yes |
| 10 s | 3.33 min | 2 min | - | 28.4 | 0.0% | 21 (18 to 24) s | 157 (115 to 186) s | 36 (25 to 39) | 27 (26 to 37) | yes |
| 10 s | 3.33 min | 30 s | - | 20.0 | 1.5 (1.0 to 3.3)% | 23 (20 to 25) s | 143 (126 to 170) s | 37 (28 to 38) | 30 (26 to 32) | yes |
| 10 s | 3.33 min | 5 s | - | 17.5 | 14.1 (9.8 to 17.0)% | 48 (39 to 73) s | 275 (228 to 398) s | 60 (54 to 85) | 55 (54 to 104) | **4 of 5** |
| 10 s | 3.33 min | none | 46 s | 17.0 | 12.8 (11.4 to 18.2)% | 67 (65 to 79) s | 429 (377 to 582) s | 72 (68 to 92) | 107 (89 to 136) | yes |
| 10 s | 3.33 min | none | 13 s | 17.0 | 11.5 (10.7 to 15.5)% | 50 (42 to 61) s | 299 (254 to 463) s | 65 (52 to 70) | 71 (64 to 113) | **4 of 5** |
| 5 s | 1.67 min | 2 min | - | 36.9 | 0.0 (0.0 to 0.1)% | 31 (29 to 33) s | 166 (145 to 195) s | 35 (27 to 50) | 42 (40 to 44) | yes |
| 5 s | 1.67 min | 30 s | - | 20.0 | 20.1 (13.5 to 34.0)% | 58 (44 to 102) s | 370 (290 to 631) s | 67 (55 to 83) | 107 (82 to 233) | **3 of 5** |
| 5 s | 1.67 min | 5 s | - | 15.1 | 63.5 (60.4 to 69.2)% | 318 (282 to 370) s | 1057 (1003 to 1063) s | 208 (196 to 238) | 549 (502 to 577) | **no** |
| 5 s | 1.67 min | none | 46 s | 14.1 | 48.2 (45.9 to 49.8)% | 265 (254 to 277) s | 1023 (948 to 1062) s | 190 (180 to 202) | 453 (432 to 461) | **no** |
| 5 s | 1.67 min | none | 13 s | 14.1 | 61.3 (58.3 to 67.9)% | 347 (290 to 351) s | 1052 (1022 to 1070) s | 228 (207 to 236) | 548 (515 to 564) | **no** |
| 3 s | 1 min | 2 min | - | 48.1 | 0.7 (0.0 to 1.4)% | 40 (39 to 42) s | 228 (153 to 233) s | 52 (35 to 52) | 37 (31 to 51) | yes |
| 3 s | 1 min | 30 s | - | 20.0 | 67.0 (65.4 to 70.9)% | 258 (242 to 318) s | 997 (962 to 1055) s | 180 (165 to 214) | 507 (485 to 540) | **no** |
| 3 s | 1 min | 5 s | - | 11.8 | 89.1 (87.9 to 89.7)% | 548 (538 to 553) s | 1143 (1137 to 1145) s | 341 (335 to 344) | 699 (693 to 702) | **no** |
| 3 s | 1 min | none | 46 s | 10.1 | 74.6 (71.6 to 76.6)% | 480 (467 to 497) s | 1142 (1138 to 1152) s | 306 (299 to 312) | 653 (639 to 662) | **no** |
| 3 s | 1 min | none | 13 s | 10.1 | 86.4 (84.8 to 89.2)% | 542 (525 to 547) s | 1147 (1135 to 1153) s | 338 (328 to 340) | 695 (683 to 698) | **no** |

- **30 s of notice is the best buy, as long as a new machine joins in 30 s.** Nothing extra is paid for, and 0.6% is redone at 20 minutes of life, 1.1% at 6.7 minutes, 1.5% at 3.3 minutes (at most 3.3% in any run). Those runs all kept up. With a slower start of the new machine it would be less good; that was not tried.
- **Two minutes of notice cost machines, not time.** Old and new one are paid side by side: 7% more at 20 minutes of life, 42% more at 3.3 minutes. Almost nothing is redone, and it kept up in every row.
- **5 s or no notice costs repeated work.** 1.0 to 1.5% at 20 minutes of life, 4 to 5% at 6.7 minutes, 12 to 14% at 3.3 minutes. At 3.3 minutes the cluster is at its edge: two of these 15 runs did not keep up, and the calls that wait grew in most of the others.
- **It stops working** at 1.7 minutes of life with 5 s or no notice, and at 1 minute also with 30 s. With 30 s of notice at 1.7 minutes it kept up in only three of five runs. (One seed had said "yes" here.)
- Giving up on a silent machine after 13 s instead of 46 s shows no clear gain in the ranges, except at 3.3 minutes of life: the median call is 50 s later instead of 67 s. At 1.7 minutes and less, where nothing keeps up, it is worse: more is redone.
- **Rules:** none was broken in any of the 180 runs. A1, "every accepted call ends", is not judged here, because the clock stops while calls are still open.

### How much does the time until a call continues matter?

**In one sentence:** for the whole cluster it decides little: machines that live 20 minutes or longer show no clear difference between 0.4 s and 45 s, and at 1.67 minutes and less, without notice, no recovery time helps; it matters to the calls that were on the lost machine.

`sim/economics.py --recovery --seeds 5`, 330 runs of 1,200 simulated seconds, no rule broken; 20 machines, the work and the replacement as above. "Recovery" is the time from the loss of a machine until its saved calls may compute elsewhere. Measured on the real engine (`tests/real/RESULTS.md`, section 3) are about 0.4 s, when the parent of a killed process tells the engine, 6.4 s with the engine's lowest settings, and 45 s with its default. When a whole machine is lost nobody can tell, and the threshold of the engine's settings counts. The other times are there for the shape.

**Taken without notice.** Each cell: the median call is later by (smallest and largest of five seeds); redone, median. In bold: how many of the five runs kept up, if not all.

| a machine lives | 0.2 s | 0.4 s | 2 s | 6.4 s | 15 s | 45 s | 1 min |
|---|---|---|---|---|---|---|---|
| 1 h | 17 (16 to 19) s; 0.2% | 18 (15 to 21) s; 0.2% | 17 (16 to 19) s; 0.3% | 18 (16 to 21) s; 0.4% | 17 (15 to 22) s; 0.4% | 19 (17 to 21) s; 0.4% | 18 (16 to 18) s; 0.2% |
| 20 min | 18 (17 to 20) s; 1.3% | 20 (16 to 22) s; 1.6% | 17 (17 to 19) s; 1.2% | 19 (19 to 22) s; 1.0% | 18 (16 to 20) s; 1.0% | 20 (19 to 22) s; 1.1% | 20 (19 to 21) s; 0.8% |
| 6.67 min | 25 (23 to 27) s; 3.9% | 26 (23 to 28) s; 4.5% | 26 (23 to 34) s; 4.1% | 25 (22 to 31) s; 4.2% | 28 (23 to 31) s; 4.2% | 32 (28 to 33) s; 4.7% | 33 (27 to 36) s; 4.2% |
| 3.33 min | 62 (45 to 65) s; 13.6% | 50 (41 to 58) s; 11.0% | 54 (48 to 66) s; 14.1% | 56 (36 to 63) s; 11.6% **4 of 5** | 63 (57 to 66) s; 16.2% **4 of 5** | 70 (55 to 90) s; 12.5% | 71 (66 to 80) s; 11.8% |
| 1.67 min | 359 (321 to 373) s; 67.3% **0 of 5** | 356 (328 to 405) s; 68.4% **0 of 5** | 362 (335 to 402) s; 66.0% **0 of 5** | 340 (303 to 370) s; 64.4% **0 of 5** | 355 (332 to 401) s; 64.1% **0 of 5** | 277 (247 to 287) s; 50.9% **0 of 5** | 250 (246 to 273) s; 45.5% **0 of 5** |
| 1 min | 550 (542 to 562) s; 89.7% **0 of 5** | 545 (542 to 553) s; 88.8% **0 of 5** | 555 (540 to 562) s; 89.4% **0 of 5** | 558 (532 to 560) s; 88.7% **0 of 5** | 545 (523 to 558) s; 87.2% **0 of 5** | 502 (493 to 508) s; 75.8% **0 of 5** | 473 (455 to 488) s; 69.5% **0 of 5** |

**With 30 s of notice.** Nobody has to notice a loss; the same time is taken as the start of an actor on its new machine.

| a machine lives | 0.2 s | 2 s | 15 s | 1 min |
|---|---|---|---|---|
| 1 h | 18 (16 to 18) s; 0.0% | 16 (14 to 18) s; 0.1% | 16 (14 to 18) s; 0.0% | 16 (14 to 17) s; 0.0% |
| 20 min | 16 (16 to 18) s; 0.3% | 17 (15 to 18) s; 0.3% | 18 (17 to 19) s; 0.2% | 18 (17 to 20) s; 0.1% |
| 6.67 min | 20 (18 to 23) s; 1.5% | 19 (17 to 23) s; 0.6% | 22 (18 to 24) s; 0.8% | 21 (18 to 27) s; 1.5% |
| 3.33 min | 26 (23 to 27) s; 2.8% | 27 (23 to 29) s; 2.7% | 28 (25 to 31) s; 3.3% | 29 (24 to 34) s; 3.7% |
| 1.67 min | 60 (49 to 71) s; 19.0% **3 of 5** | 80 (52 to 108) s; 27.1% **1 of 5** | 110 (71 to 115) s; 32.6% **0 of 5** | 79 (71 to 82) s; 19.3% **0 of 5** |
| 1 min | 290 (262 to 322) s; 69.1% **0 of 5** | 317 (308 to 353) s; 70.0% **0 of 5** | 350 (315 to 372) s; 63.1% **0 of 5** | 243 (215 to 258) s; 22.9% **0 of 5** |

- **20 minutes and longer: no clear difference** in the median call, in the slowest one of 100, or in redone work. Few calls are hit, and the queue hides the rest.
- **3 to 7 minutes: some seconds.** Without notice the median call is about 25 s late with 6.4 s or less and 32 s with 45 s, at 6.67 minutes of life; 50 to 62 s against 70 s at 3.33 minutes. Whether the cluster keeps up does not depend on it.
- **At 1.67 minutes and less without notice it never kept up,** whatever the recovery. There a long one even looks better, because a call that is not started is not lost again; that is no gain.
- **The one place where it seems to decide:** 1.67 minutes of life with 30 s of notice. With 0.2 s three of five runs kept up, with 2 s one, with 15 s or more none.
- The recovery time is the same for each actor here, however many move at once: no line for starts. With at most a few calls on each machine that makes little difference; with thousands of waiting actors see "Leaving when only some machines can take the calls".
- So the notice of a killed process is worth building for the caller who waits (0.4 s instead of 45 s), not for the number of machines. How often machines are taken, and whether they say so, counts for much more.
- Five seeds: a few seconds or one percent between neighbouring cells mean nothing.

### Frames that any machine can continue, and some memory images

**In one sentence:** if nine of ten calls are frames and the rest memory images, and each kind gets its own machines, the same work needs about as many machines as with memory images only, but just 2 or 3 of them need a hypervisor instead of 17 to 26.

`sim/frames_economics.py`, Python 3.14.4, three seeds, 1,200 simulated seconds each, 1,338 runs; no rule was broken (A1 is not judged). The work keeps 12 machines busy; calls as above. A machine that is taken is replaced by one of its kind, which joins 30 s later. The table gives the **smallest fleet that was enough**: in every seed the queue did not grow, and the median call of each kind ended at most 30 s later than on a machine of its own. Sizes were tried upwards, from one machine less than the row above needed. "2 + 16" means 2 machines with a hypervisor and 16 without. "Redone" is the median, in brackets the smallest and the largest.

- *One pool:* a frame goes to any machine, also to one with a hypervisor. Tried with 2, 3, 4, 5, 6, 8, 10 and 12 of these (the first five in an earlier run of the same program, in which 23 or more machines were always needed).
- *Two pools:* a frame goes to a machine without a hypervisor as long as there is one. Tried with 2 to 6.

| a machine lives | notice | all memory images | redone | one pool | redone | two pools | redone | two pools, those with a hypervisor are never taken | redone |
|---|---|---|---|---|---|---|---|---|---|
| for ever | none | 17 | 0.0% | 10 + 8 | 0.0% | 2 + 16 | 0.0% | 2 + 16 | 0.0% |
| 1 h | 30 s | 17 | 0.0 (0.0 to 0.1)% | 12 + 7 | 0.2 (0.0 to 0.6)% | 2 + 17 | 0.5 (0.2 to 0.8)% | 2 + 16 | 0.0% |
| 1 h | none | 18 | 0.5 (0.2 to 0.9)% | 12 + 6 | 0.3 (0.2 to 0.3)% | 2 + 16 | 0.3 (0.3 to 0.6)% | 2 + 16 | 0.1 (0.1 to 0.4)% |
| 20 min | 30 s | 17 | 0.0 (0.0 to 0.4)% | 12 + 6 | 0.6 (0.4 to 0.7)% | 3 + 16 | 0.2 (0.1 to 0.2)% | 2 + 16 | 0.5 (0.1 to 0.5)% |
| 20 min | none | 18 | 1.3 (1.1 to 1.9)% | 10 + 10 | 1.3 (1.2 to 1.6)% | 2 + 17 | 1.5 (1.4 to 1.8)% | 2 + 17 | 1.6 (1.1 to 1.9)% |
| 6.67 min | 30 s | 19 | 1.5 (1.3 to 2.1)% | 10 + 10 | 1.2 (0.5 to 1.8)% | 2 + 17 | 2.0 (1.2 to 2.0)% | 2 + 18 | 0.8 (0.8 to 0.8)% |
| 6.67 min | none | 21 | 4.0 (3.6 to 4.9)% | 12 + 13 | 3.2 (2.3 to 3.7)% | 3 + 19 | 3.7 (3.3 to 4.0)% | 3 + 19 | 2.8 (2.6 to 3.6)% |
| 3.33 min | 30 s | 20 | 4.1 (1.3 to 4.2)% | 12 + 10 | 2.8 (1.9 to 3.8)% | 2 + 20 | 2.0 (1.4 to 2.7)% | 2 + 19 | 2.3 (1.9 to 2.5)% |
| 3.33 min | none | 26 | 6.1 (5.5 to 8.6)% | 12 + 22 | 6.4 (5.1 to 7.2)% | 3 + 26 | 6.3 (5.4 to 7.3)% | 3 + 26 | 7.2 (6.3 to 7.7)% |

- **Separate the two kinds.** In one pool, frames fill the machines with a hypervisor, and the memory images, which can go nowhere else, wait. That needs 10 to 12 of these machines (12 was the most that was tried), or many more machines in all.
- **When machines are taken without notice, more are needed:** at 6.67 minutes of life 21 or 22 instead of 17 or 18, at 3.33 minutes 26 to 29 (in one pool 25 and 34). With 30 s of notice 17 to 22 are enough in every row.
- **Redone work hardly depends on the kind of call here:** without notice 1 to 2% at 20 minutes, 3 to 4% at 6.67 minutes, 6 to 7% at 3.33 minutes. It cannot, because both kinds save equally often and read and write equally fast in this simulation. What a smaller save gains beyond that is not in this table.
- **Keeping the few machines with a hypervisor** saves at most one machine and shows no clear gain in redone work.
- Three seeds and whole machines: a difference of one or two machines, or of one percent, means nothing. Shares of redone work in one row belong to fleets of different sizes.

### Leaving when only some machines can take the calls

**In one sentence:** calls that wait are in their rows already, so nothing is lost; what takes time is giving their actors back one after another and starting them elsewhere, and what goes wrong is that a scheduler which does not know who is full sends them to full machines.

`sim/leaving_full.py`, simulator 8. A machine with a hypervisor gets 30 s of notice while many calls saved as memory are open on it, one in each actor. Each is due at some moment of the next ten minutes. A new machine is ordered at once and joins after 30 s. "Full": two others exist, and for about five minutes calls that compute hold all 64 places of each.

**The times for moving an actor** are measured: engine 3.1.4 and server cd25f6b on one busy Mac, 100 and 1,000 waiting actors ([RESULTS](../tests/real/RESULTS.md) §18). Actors are given back one after another, 8 ms each (5 to 11), are up elsewhere 2.15 s after that, and start 16 ms apart **on average**. With these numbers the simulator has all actors elsewhere after 3.8 s and 18.2 s (measured: 3.5 to 4.0 and 15.7 to 20.5), as it must, because they were fitted to that. **Assumed:** an actor that slept is up after 120 ms, in the same line (81 to 151 ms were measured for one alone); putting one to sleep costs as much as giving it back, which the server of today cannot do; actors start evenly, one after another, in one line for all machines.

**The 16 ms are not a constant of the engine.** Later runs (§18, "Two servers that take the actors") had means between 7.7 and 43 ms, and in the fastest one half of the starts came in bunches. So read the seconds below as one example, and this as the range (three seeds with 1,000 calls, one with 10,000):

| Latest due call is late by, if one actor starts every | 8 ms | 16 ms | 40 ms |
|---|---|---|---|
| 1,000 calls, two others have room | 1.2 to 1.4 s | 6 to 8 s | 31 s |
| The same, put to sleep first | 1.1 to 1.2 s | 1.2 s | 1.2 s |
| 1,000 calls, the others full, the scheduler knows | 34 to 35 s | 37 to 42 s | 58 to 64 s |
| The same, put to sleep first | 26 s | 25 to 26 s | 27 s |
| 10,000 calls, two others have room | 93 s | 134 s | 354 s |
| The same, put to sleep first (not all in time) | 91 s | 138 s | 280 s |

**Putting to sleep first makes the result independent of that pace**, as long as all get their turn within the notice. **More receiving machines do not shorten the line:** with 100 actors the starts came every 20 ms to two servers as to one. All servers shared one Mac there, so whether the pace belongs to the engine or to the machine is open.

1,000 calls, the lowest and highest of five seeds (the last column: of two). In no run was a call missing, and the checker judged all of them (A21 and A15 to A17 included; A1 is replaced by "never ended"):

| Memory images, if not said otherwise | All started elsewhere after | Latest due call is late by | The same if a start took 120 ms and nothing else |
|---|---|---|---|
| Two others have room | 18 s | **6 to 8 s** | 1 s |
| The same, put to sleep first | when due | **1.2 s** | 1 s |
| The others are full, no new machine | 18 s | 301 to 302 s | 302 s |
| The others are full, a new one comes | 18 s | **301 to 302 s** | 302 s |
| The same, chosen as Rivet does: of two at random, the one with fewer actors | 18 s | **301 to 302 s** | 302 s |
| The same, and a full machine gives the actor back for 5 s | 119 to 170 s | 86 to 101 s | 47 to 52 s |
| The same, and put to sleep first | when due | 42 to 68 s | 42 to 57 s |
| A new one comes, the scheduler knows who is full | 49 s | **37 to 42 s** | 27 to 28 s |
| The same, and put to sleep first | when due | **25 to 26 s** | 26 s |
| It was the only one, a new one comes | 49 s | 38 to 43 s | 27 s |
| The same, put to sleep first | when due | 26 to 27 s | 26 s |
| Frames, 16 others without a hypervisor | 18 s | 7 to 10 s | 1 s |

**More calls**, one seed, two others have room or the scheduler knows who is full. The checker judged these too:

| Calls | The machine is empty after | Two have room | The same, put to sleep first | Others full, scheduler knows | The same, put to sleep first |
|---|---|---|---|---|---|
| 1,000 | 8 s | 6 to 8 s | 1.2 s | 37 to 42 s | 25 to 26 s |
| 3,000 | 24 s | 24 s | **1.2 s** | not run | not run |
| 10,000 | not within 30 s | 134 s | **138 s** | 155 s | 133 s |

- **Sleeping first helps as long as all get their turn within the notice.** 30 s are enough for about 3,000 to 5,500 actors (calculated: 8 ms each, 5 to 11). Whoever is still awake when the machine goes waits until it is given up (46 s after its last sign of life), and then all of them stand in line for a start, due or not. With 10,000 that eats up the whole gain.
- So with more actors: let them sleep all the time while their calls wait, not only at the end. If that cannot be, begin with those that are due first. (That alone gave 101 s instead of 138 s for 10,000 calls, `--order due`.)
- **100,000 calls, two others have room:** the latest call was **1,520 s** late with one start every 16 ms. One seed; a run of this size keeps no history, so its calls were counted (none missing) and not judged by the checker. The time is little more than 100,000 starts in one line. At 8 to 43 ms that is 13 to 72 minutes (calculated). With sleep first it was not run; if all sleep, 167 are due in a second, and one line keeps up with that only below 6 ms for a start (calculated). An earlier version of this page also gave 539 s for a line of its own for each machine (`--lanes each`). **No measurement supports that**, so it is withdrawn. A still earlier one said 89 s and, with sleep first, 1.3 s: it assumed 120 ms for a start, 64 at once on each machine, and nothing for giving back.

What follows:

- **Where do they go when the others are full? Into their rows, where they are already.** The calls stay saved, the alarm stays, and a call that is not due needs no machine.
- **What is read elsewhere** is small: 7 MB of memory images for 1,000 calls, 0.4 MB of frames at most. Frames save size, not time.
- **Without knowing who is full**, the scheduler sends actors to full machines, also while the new one has free places. There they wait behind the work of these, up to five minutes here.
- **Put to sleep first:** an actor whose calls only wait sets its alarm to the first due time and gives itself back. Then nobody starts it before it is due, and due calls do not queue behind actors that have nothing to do yet. With 1,000 calls and a start every 16 ms that saves 5 to 7 s if others have room, and 11 to 17 s if they are full and the scheduler knows it; with 8 ms nearly nothing and 8 to 9 s, with 40 ms 30 s and 31 to 37 s. It needs no new rule: the server says that it is leaving, so that it gets no new actors, and sends `rest` to all it has before `drain`.
- **Rivet's own choice does not help here**, because in the first 30 s only full machines are there. If a full machine gives an actor back, it does. What Rivet offers and what is missing: [docs/placing.md](../docs/placing.md).

What the scheduler has to know (for A21 and for this):

1. For each machine: has it a hypervisor, how many of its 64 places are free, is it leaving.
2. For each actor: does it need a hypervisor. This must be stored before the first such call is accepted. It goes only when no call of the actor is open. So one memory call ties all calls of its actor, also its frames, to these machines: with one call in ten a memory image and ten open calls in each actor, that is two actors in three (calculated, 1 - 0.9^10). Keep the two kinds in different actors.
3. If no machine of the right kind has a free place: leave the actor where it is, and order a machine. Never start it on a machine without a hypervisor.
4. Order the new machine when the old one is told to leave, not when it is empty.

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
- **The restart storm has no pace for starts:** an actor starts there as soon as its messages are through, up to 64 at once on each server. The real engine started one every 8 to 43 ms on average, and not faster with a second server ([RESULTS](../tests/real/RESULTS.md) §18). 10,000 actors would then need 80 to 430 s and not 5.6 s (calculated). What the row shows is that no call is lost, doubled or skipped.
- 64 calls that compute for a long time fill a server's 64 places. Then a quiet call waits for one of them to save. Nothing here protects against that.

## A wake-up that is confirmed too early

`sim/wake.py --seeds 16`, simulator 6. Rivet confirms a wake-up job before its engine has the alarm. 20 actors, 30 calls, one hour, nobody asks twice. In the lower half six servers die within milliseconds of a call's first save. "Kept" means: the job is moved to every 10 minutes and never removed. How late the engine hears of a job is an assumption: 1 ms in three of four cases, otherwise up to 100 ms. So the number of stranded calls is no forecast; that there are any, or none, is the result. Simulated times.

| way | servers killed | stranded | starts per call | job writes per call | watcher commits per call | visits per call | ask to first save, median | 99 of 100 | longest |
|---|---|---|---|---|---|---|---|---|---|
| today: the job is confirmed | none | 0 of 480 | 0.98 | 3.05 | 0.00 | 0.00 | 15 ms | 21 ms | 0.0 s |
| a: the job is kept | none | 0 of 480 | 3.94 | 8.82 | 0.00 | 0.00 | 15 ms | 22 ms | 0.0 s |
| b: wait for the engine | none | 0 of 480 | 0.98 | 2.03 | 0.00 | 0.00 | 18 ms | 113 ms | 0.1 s |
| c: a watcher | none | 0 of 480 | 0.98 | 2.08 | 2.01 | 0.00 | 18 ms | 24 ms | 0.0 s |
| a and c: kept, a watcher for new actors | none | 0 of 480 | 4.15 | 8.51 | 2.52 | 0.88 | 17 ms | 24 ms | 0.0 s |
| today: the job is confirmed | 6 | 14 of 480 | 1.24 | 3.24 | 0.00 | 0.00 | 15 ms | 21 ms | 0.0 s |
| a: the job is kept | 6 | 12 of 480 | 4.00 | 8.83 | 0.00 | 0.00 | 15 ms | 21 ms | 0.0 s |
| b: wait for the engine | 6 | 0 of 480 | 1.27 | 2.41 | 0.00 | 0.00 | 18 ms | 114 ms | 0.1 s |
| c: a watcher | 6 | 0 of 478 | 1.35 | 2.66 | 2.49 | 0.12 | 18 ms | 12015 ms | 20.0 s |
| a and c: kept, a watcher for new actors | 6 | 0 of 479 | 4.39 | 8.82 | 2.34 | 0.97 | 17 ms | 10020 ms | 16.0 s |

- **Only waiting for the engine (b) or a watcher (c) strands nothing.** Keeping the job (a) helps an actor that was used before, not a new one.
- **(b) is the cheapest:** no write and no start more than today. The first save waits for one more round trip, 3 ms at the median here, and for the time that the message stands in the server.
- **(c) costs two commits for each call that finds its actor idle**, fewer when several come at once, because the watcher puts all that has come into one commit. **It is also one more thing that can be away:** when its server dies, new calls of idle actors are first saved after 14 to 16 s (loss deadline 7 s). Calls that are already saved are not affected. Several watchers, each for a part of the actors, make such a pause smaller, not rarer.
- **(a) costs starts for ever:** a million actors that were ever used, each every 10 minutes, are 1,667 starts a second with nothing to do. And a lost message makes a call late by up to that interval.
- So: (b) as soon as the C interface offers the acknowledgement for one actor. Until then (c). (a) together with (c) saves no commits here and has the costs of both.
- Not covered: an engine that loses an alarm it had. Then only (c) helps.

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

## A notice that comes just after the beat

**The rule for callers: ask again with the same call number, and keep asking until answered.** Then a killed server costs no long wait as soon as the engine is told. If nobody asks, a few kills in a hundred still wait for the engine's threshold.

`sim/told_gap.py`, a calculation and no story. The rule behind it was read in the source of engine 3.1.4: at an actor's alarm or at a request the engine looks at the actor's server once, and again only after the threshold and 5 s. A notice starts no look. The machines team's stops on the engine agree with it (below).

An actor that nobody asks for beats every P. The notice arrives d after the death. **In d of P kills the beat falls before the notice**, and the actor is back only after threshold + 5 s + at most d + the engine's restart. Otherwise it is back at its next beat, at most P after the death, + the restart.

**The restart is measured, not read, and not explained.** When nobody waits for the actor, it starts elsewhere 1.1 to 2.8 s after threshold + 5 s, and 1.4 to 2.6 s after a beat that comes after the notice. Nobody knows where this time goes; `actor_stop_resend_ms` is ruled out, it was 200 ms in these runs. It passes before the engine starts the actor; the new server then needs 0.05 to 0.4 s to the first step, which is not in the table.

| told after (P = 5 s) | wait for the threshold | back after, threshold 7 s | threshold 40 s (default), calculated |
|---|---|---|---|
| 100 ms | 2.0% | 13.1 to 14.9 s | 46.1 to 47.9 s |
| 170 ms: the keeper's server was the only new one | 3.4% | 13.1 to 15.0 s | 46.1 to 48.0 s |
| 240 ms: the same keeper has seen other new servers | 4.8% | 13.1 to 15.0 s | 46.1 to 48.0 s |
| 440 ms: the same, and its request to the engine takes 100 ms | 8.8% | 13.1 to 15.2 s | 46.1 to 48.2 s |
| 1140 ms: the same, and it takes a third of a second or more | 22.8% | 13.1 to 15.9 s | 46.1 to 48.9 s |

The last three rows follow from the keeper's wait: 0.03 s if its server was the only new one, otherwise 3 times its last request to the engine, at least 0.1 s and at most 1 s. With a fast engine the wait for others costs 1.4 kills in a hundred. A wait that is always 1 s would cost 19.

**Ran by the machines team**: 41 stops on Linux, both servers on one machine, threshold 7 s. In this table the beat was due between the death and the notice:

| who asks | the actor is back, polls every 100 ms | the engine's own polling times |
|---|---|---|
| nobody | 13.1 to 14.4 s after the beat (6 stops) | 14.8 s after the beat (1) |
| one request before the notice, given up after 0.5 s | 13.4 to 14.8 s after the beat (5) | not run |
| one request right after the notice | 0.1 to 0.2 s after the notice (5) | 1.7 to 2.1 s after the notice (3) |
| the caller asks again at once and keeps waiting | 0.4 to 0.5 s after the notice (5) | 1.3 to 2.4 s after the notice (5) |
| the caller repeats every 2 s, same call number | 0.2 to 0.5 s after the notice (5) | not run |

In all 41 stops the call ended once, at the second server, and each of its lines was written once. Every kill that should be told gave exactly one notice. The long wait counts from the beat, not from the death: with the beat 0.3, 1.5 and 3 s after the death the actor was back about 14.5, 15.8 and 16 to 17 s after it.

- **A request that has ended before the notice does not help. One that is still open when the notice comes does.**
- **Not run:** the engine's default threshold, and this case made on purpose between two machines.
- **This is per actor.** Of 100 actors on a server that is told gone after 100 ms, at least one waits in 87% of the kills, if their beats are independent.
- **How often, in runs where nobody asked and no beat was placed:** 2 of 20 kills waited (0.8 to 1.1 expected; two or more in 18 to 29% of such series), and 0 of 48 actors in one other kill (1.6 expected; none in 19%). Together 2 of 68, 2.4 to 2.7 expected. That fits, but so few kills would also fit half or twice the share.
- **The two that waited** had their beat between death and notice (beat 0.1 s and notice 0.5 s after the death; 0.08 and 0.10 s, a margin of about 25 ms where beats vary by about 20). They took 14.8 and 15.5 s to the first saved step, which leaves 2.7 and 3.4 s for restart and first step. The second is more than the ranges above add up to (3.2 s): two machines, and not explained.

## What this does not show

- Whether Rivet behaves like the stand-in. That needs the same scenarios on the real engine.
- A storage that loses writes it had confirmed. No rule here survives that; the checker only notices it (planted `storage_rolls_back`).
- A placement service that forgets its alarms (planted `placement_forgets_alarms`): then nothing wakes the calls.
- Whether a change of tables is harmless to an old image. `releases` is told so.
- Real speed. The sections above with limited processors show counts and proportions, not what a server can do.
- A fork whose author lets it go on: that is only in the model `deploy`.
