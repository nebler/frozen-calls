# Still here

One Blood call per dot. A row is a Rivet actor. Each call writes its slot number, sleeps with the destination and brightness in local variables, then writes its destination and the finished pixel. The input order is shuffled independently in every row. The actor stores no permutation table. The salt makes the lab's input digest difficult to match against the small set of possible pixels. The source photo still exists on disk. The driver opens it again to grade the finished picture. The page never gets it.

## Run on Apple silicon

Start with the project's built kit and inside workspace. Set `FC_BUILD` to that absolute build folder if it is in another checkout. Run these commands from this directory. The private build copies the inside workspace, replaces the waiter actor, and compiles the stock lab with one change. The lab records an input digest in place of its usual copy of every argument.

```sh
./build.sh
python3 sample.py > ../../build/still/test.png
./proof still-here ../../build/still/test.png
```

Open the loopback address printed by the driver. When all the dots are waiting, click once. The actor stores the clicked coordinate. It appears black immediately as a mark. The actual division by zero happens **after** the restart, when the call going to that coordinate checks the marker. Only a recorded crash and a missing finished pixel there count. The driver sends SIGKILL to the actor server and starts a fresh process. Rivet's engine and its data stay up. The display waits for all the actors' own jobs before reading any of them. A lost alarm can fail this test.

Use a landscape image, already rotated upright. The system decoder stretches to 64 by 48 and reserves black for the fault. The grey noise comes from hashing the stored slot numbers. No photo values are in it. The lab permits arbitrary SQL on its gateway. Run only on a trusted machine.

## Reproduce the checks

```sh
image=../../build/still/test.png
./proof still-here "$image" --auto --control --wait-ms 40000
# Use the directory printed by the control.
./series.sh "$image" "$control"
./proof still-here "$image" --auto --saving off --wait-ms 33000
```

Each run has a fresh engine. In the control the actor runs uninterrupted without a click. Each recovery compares against the same source and verifies that the uninterrupted output matches that source byte for byte. `--saving off` deliberately deletes all the saved computers at the barrier, verifies zero remain, then kills the server. It must leave the same noise with the marked hole. This negative test succeeds only if the shared checker finds every missing end.

The run directory contains the raw lab log, the three history files and a result file. Run `python3 ../../history/check.py "$run"` for the raw verdict. The lab's unnumbered calls have no retained successful answers, so the raw verdict is broken under A2. The result file counts these separately using the lab's own classification. A second outcome, a changed step, a missing line or an unrecorded crash still fails the demo.

Timings on a busy machine are unsuitable for publication.

## Why a row per actor

Both [layout probes](layouts.json) got all 256 requests to wait. The single actor logged 16 lines containing `transaction_queue_full`. The many-actor run logged none. Spreading writes across rows keeps the actors below that burst size and makes a whole row readable with a single query. The full demo tests the resulting compromise separately.

To rerun the probe from the repository root, build the stock lab with `lab/build.sh`, run `mkdir -p build/probe`, then `lab/variants.sh "$FC_BUILD/obj/waiter.a" build/probe`. Use the command in the layout file. The probe counts waiting events. The demo requires a stronger check, a fresh join of each stored computer to the matching wait in its journal before the kill.

## Recorded checks

The [control](results/1b6jg6yn.json) finished all 3,072 calls. In [one](results/evliiyde.json), [two](results/p2lpycgs.json) and [three](results/8dzbfcel.json), all 3,072 saved computers loaded again. Each time 3,071 pixels matched and one call crashed as requested. The 3,072 original callers each got an error. In the [deletion](results/26vifb3e.json), none loaded and the noise stayed put. These are counts from the generated test card on one Mac. The `right` total includes the expected crash. The `matched` total counts only successful pixels.

Run `python3 verify.py` to check the records and `python3 -m unittest test_proof` for the corruptions. Run `python3 rehearsal.py "$image"` to exercise the page endpoints with a different click. The rehearsal does not launch a browser.

The separate [loopback rehearsal](rehearsal.json) clicked position 901, checked the marked hole before and after the blackout and received empty frames while the server was down. It exercises HTTP and the live driver. It does not check browser rendering or include the real photograph.

The original deletion read the empty tables before the last scheduled wake. The [repeat after the deadline](late-deletion.json) used the same binaries and photo with a driver that waits past the latest stored deadline. All 48 jobs woke their actors, no call loaded and the frame still matched the noise. Reproduce this additional check with `./proof still-here "$image" --auto --saving off`. The current driver enforces that wait for every deletion. The default verifier checks both records.

## Chrome rehearsal

Run `node browser.mjs` here after building. It uses a temporary Chrome profile under `build/still/rehearsal`, draws a paper card there and saves five PNGs. It checks the painted centres of the dots as well as the counter and the page captions. A single black hole must appear at the click, disappear with the entire canvas during the stop, and return in the finished picture.

[Chrome 159.0.8154.113](browser.json) on the Mac loaded all 3,072 calls. The deliberate division by zero at slot 1504 left one black hole. Both large, thick words on the simulated paper were legible at 64 by 48. This says little about small cursive or a camera photo. The shared checker still reports A2 for every successful call because its outcome is discarded.

## Time after the kill

`python3 dark.py` reads the three original automatic restart logs from the local build folder. Seconds from the driver's stop event to the replacement server confirming the first and last finished pixels follow. These are database confirmations. The automatic runs had no browser. Rivet 3.1.4, kit cfa0e60, Blood 0.0.19, repo 6ff8fdf, busy Mac. These times are unsuitable for publication.

| Run | All 48 jobs fired | First pixel | Last pixel |
| --- | ---: | ---: | ---: |
| evliiyde | 18.908 | 31.865 | 39.073 |
| p2lpycgs | 18.909 | 26.388 | 36.873 |
| 8dzbfcel | 18.731 | 32.108 | 39.983 |

The calls sleep until a common target 45 seconds after submission starts. All jobs fired before the first finished pixel in each run. The [engine notice experiment](../../tests/real/RESULTS.md) suggests that earlier reassignment could leave more room to shorten that target. These original runs had no notice. Use `--keeper` to supervise the local process and notify the engine on exit. The [paired runs](../TIMINGS.md) kept the same wake target.
