# The lab: the runner on Rivet's real engine, with faults on purpose

```sh
lab/all.sh                                    # build and run every scenario, about three minutes; or do it in two steps:
lab/build.sh                                  # build/lab/server; needs the kit and the images (./setup.sh and ./build.sh)
python3 tests/real/run.py                     # every scenario, side by side
python3 tests/real/run.py owner-paused        # one scenario
python3 lab/show.py  build/lab/runs/RUN/owner-paused.jsonl        # what happened, as a timeline
python3 lab/check.py build/lab/runs/RUN/*.jsonl                   # judged by the contract
python3 lab/check.py --planted build/lab/runs/RUN/owner-paused.jsonl   # can the judge see mistakes?
```

`FC_BUILD=folder` takes the kit, and the image if there is none here, from another checkout's `build` folder. The image has to be linked from this checkout's `runner/`: `tests/everypoint/build.sh` does that in seconds. The lab starts engines of its own on ports 27420 to 27442, refuses to start if those ports are in use, and deletes their data at the end. The histories stay in `build/lab/runs/`.

| File | What it is |
|---|---|
| `shim.c`, `shim.h` | sit between the server (`runner/server.files`), which is not changed, and Rivet. They write the server's side of the history, add one journal row to every saved step in the same transaction, and stop or hold the server at an exact point. The settings are listed at the top of `shim.c` |
| `lab.py` | engine, servers, callers, faults and the history file |
| `check.py` | the judge, with planted mistakes |
| `show.py` | prints a history |
| `../tests/real/run.py` | the scenarios, a few lines each |

## Writing a scenario

A scenario is an async function that gets a `Lab`: start servers with `Server(l, "A", LAB_HOLD="before_commit:2:stop")`, send calls with `l.order(...)`, wait for a moment with `l.h.until("fault", 15, server="A")`, and use `server.fault("stop" | "pause" | "heal" | "go")`. Moments are lines in the history, never guessed delays. Add what must have happened to `REACHED` in `check.py`; a run that never got there does not count.

## Limits

- The runner has no call numbers yet. The driver puts a number in the text of each order, so the judge can follow it, but A2, A6, A8 and A10 to A14 cannot be judged.
- The journal makes every saved step one row longer, and the server slower. Do not measure speed here.
- One Mac: all clocks are the same clock.
