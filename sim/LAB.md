# Is the stand-in like Rivet?

```sh
sim/as_lab.py --seeds 20                              # 28 scenarios of the lab, on the simulator
sim/as_lab.py --against build/lab/runs/RUN            # also compares each server's and call's events with the engine's history
history/real/lab.py OUT build/lab/runs/RUN/*.jsonl    # the engine's histories in our format, for model/replay
```

The scenario functions and the judge are the lab's files at commit f72e93b, unchanged, kept in `sim/lab28`. The lab has 63 scenarios and another note format since; the 35 newer ones (the wake-up guard, leaving, random faults, refused commits) do not run here. Their histories are replayed through the model, see [model/README.md](../model/README.md). Only the module `lab` is replaced: its engine, servers and callers are the simulator's, with a clock of their own. Servers decide like today's runner ([today.py](today.py)); the placement service has the habits seen on the engine ([rivet.py](rivet.py)).

**Ran** on 24 December 2026, simulator 4, 20 seeds each: **all 28 scenarios end with the verdict that the engine gave.** Four planted changes of the engine's behaviour (`planted/engine_*.json`) each turn one verdict.

**Event by event** (lab run `1224T170337`, one run on the engine for each scenario, 8 seeds here, the closest seed counts): **17 of 28 scenarios are the same**, for each server and each call. The order among the wake-up lines of one actor (`armed`, `arm_confirmed`, `due`) is not compared; they are milliseconds apart. The other 11:

| Scenario | What differs |
|---|---|
| `wake-gap`, `wake-gap-cronfirst`, `wake-schedule-now1`, `wake-schedule-now2` | The kill finds the other calls a few milliseconds earlier or later. `cronfirst`: the engine confirms the job before the rows are read, here after |
| `owner-paused`, `owner-paused-after`, `owner-split`, `owner-stuck` | When the old owner is back, the engine tells it that its actor has ended. Here it is not told, or for another actor |
| `owner-paused-after` | The old owner's second error comes when it saves the wait, here at the save after it |
| `wake-neighbour` | The visited neighbour goes to sleep again before the run ends, here not |
| `awake-raw` | The engine stops the actor for its unanswered alarm; the caller hears an error, and the same server starts the actor again. Here the actor stays asleep. In both the call is stranded in the time watched |

No difference is in what reaches the database. The last one is a real gap of the stand-in.

| Seconds after the fault | Engine | Simulator |
|---|---|---|
| Takeover after a stop, 7 s and 40 s setting | 13, 46 | 13.2, 46.2 |
| Takeover after a pause | 26 to 28, 59 to 61 | 28.6, 61.6 |
| Wake-up without a visit | 18 to 19, 50 to 51 | 18.2, 51.2 |

These times agree because they were **put in**. They are no prediction.

## What the stand-in had wrong, or did not know

| # | On the engine | The stand-in before | Now |
|---|---|---|---|
| 1 | Nobody starts the actors of a lost server; a visit or an alarm does | Started them itself, as soon as an alarm was set | `rivet.py`, scenario `engine` |
| 2 | One alarm for each actor; a later schedule replaces it | An alarm and a schedule had a place each | `rivet.py` (the models knew this) |
| 3 | An alarm that nobody acknowledges ends in the actor being stopped | Unknown | `rivet.py` |
| 4 | A schedule is confirmed before the engine knows of it | Confirmed when known | `as_lab.py`; share of 30% chosen, not measured |
| 5 | A cut connection keeps its bytes and delivers them after it heals | Cut messages were lost, so an old commit never arrived late this way | `cluster.py`: in half of all splits; no story broke |
| 6 | After one error at a commit the actor's handle is dead for good | The server opened a new life by itself | `rivet.py`: the actor is given back and started again |
| 7 | A request to a sleeping actor waits for the start | "Ask again" | `rivet.py` |
| 8 | Callers of a stopped server hear an error early | Heard nothing until their patience ended | `as_lab.py`; inferred from the 18 s |
| 9 | A stop is noticed at once, a silent server after about 15 s | One time for both | `rivet.py` |

The reference rules hold with all of this: scenario `engine`, see the README for the number of stories. What it costs: a move or a doubtful commit without a visitor waits for the next turn of the repeating job, up to 5 s.

## What nobody has seen yet

- **Is an alarm that started an actor gone, if that start then fails?** If yes, a second stop at that moment leaves the call asleep: 27 of 200 simulated stories (`planted/alarm_gone_after_ringing.json`). To run in the lab: kill the second server just after `woke`, before its library has set the job again.
- **Does a confirmed repeating job reach the engine if the server is killed at that moment?** One confirmed schedule in twelve did not. The accept must wait for something that proves the engine knows.

## What cannot be compared

- Rules A2, A6, A8 and A10 to A14: today's runner has no call numbers and records no outcomes.
- The program's memory: here it is a hash. So "the finished row remembers the right first row" says nothing here.
- The words of errors. The engine has three (`internal_error`, `remote_indeterminate_result`, `transaction_closed`); here an error has no name.
- Reads and writes of the old owner (`LAB_PROBE`): in both none succeeds, but here the storage refuses them, and there Rivet's library did before the engine was asked.
- How long a move by hand takes, and whether the actor lands on the same hanging server again: both were seen once.
- How often anything happens. The lab has a handful of repeats.
