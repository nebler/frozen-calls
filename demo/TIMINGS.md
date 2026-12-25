# Pause after SIGKILL

These rehearsal times come from shared machines and are unsuitable for publication. The first two experiments ran on one Mac. The clock starts at the driver's stop event and ends at database confirmation on the replacement. No browser ran. Each local pair used the plain driver first and the local keeper second. Both used the same short engine intervals. The keeper also starts the successor, so the comparison includes that difference.

## One line

Seconds to the first point after the stop. Each default hatch drew all 6,144 points in the same order as its uninterrupted control and loaded exactly once.

| Seed | Stop after | Plain | Keeper |
| ---: | ---: | ---: | ---: |
| 101 | 4762 | 16.992 | 3.419 |
| 102 | 1215 | 18.459 | 6.880 |
| 103 | 5853 | 16.840 | 5.057 |
| 104 | 162 | 17.029 | 6.909 |
| 105 | 4846 | 18.180 | 4.538 |
| 106 | 5823 | 15.427 | 2.982 |
| 107 | 2021 | 15.735 | 4.297 |
| 108 | 1071 | 15.811 | 4.627 |
| 109 | 2292 | 16.357 | 3.084 |
| 110 | 3180 | 14.160 | 3.792 |

Median pause across the ten pairs was 16.60 seconds plain and 4.42 seconds with the keeper. The keeper shortened the pause in every pair.

## Still here

Seconds to the first and last finished pixels. All six runs loaded 3,072 calls and matched 3,071 pixels, leaving the planted crash. The wake target was 45 seconds from submission. The first pixel took about 33 seconds from the stop in either case. Earlier process notification leaves the scheduled wait in place.

| Pair | Plain first | Plain last | Keeper first | Keeper last |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 33.292 | 39.088 | 33.399 | 39.257 |
| 2 | 33.405 | 39.047 | 33.334 | 39.112 |
| 3 | 33.283 | 38.534 | 33.465 | 39.361 |

## Reproduce the one-Mac pairs

Rivet 3.1.4, kit cfa0e60, Blood 0.0.19. All three dot pairs and seeds 101–109 used 9748557. Seed 110 used 4426dad with a fresh control after the keeper fix in 2af6709. That fix extends the wait to one second with multiple candidates. These pairs used only one replacement. Each result preserves the raw checker verdict including the known A2 for discarded successful outcomes.

From this directory, after building both demos and obtaining an uninterrupted hatch control, run `./measure.sh "$absolute_photo" "$absolute_control"`. The recorded runs used the paper from the Still here browser rehearsal. See the [paired results and controls](timings/) and run `python3 timings.py` and `python3 -m unittest test_timings` to check the summaries.

## One line on two machines

The machines team used revision `35bd346` and the 3,072-point pen. A ran on a Mac under Apple's Hypervisor. B ran on Linux alongside the engine and driver. The Linux process wall is for testing and provides no security boundary. Both machines stayed up. The driver killed only the source server process. Both groups used the same short engine intervals. Only `TOLD=on` sent the keeper's notice.

The gap runs from the stop to the first point confirmed on the successor. Times are medians with ranges on shared machines, unsuitable for publication.

| Stopped → continued | With notice, complete | Gap with notice | Without notice, complete | Gap without notice |
| --- | ---: | ---: | ---: | ---: |
| Mac → Linux | 10 of 10 | 3.6 s (2.9–14.8) | 3 of 3 | 15.0 s (13.9–16.3) |
| Linux → Mac | 10 of 10 | 5.3 s (2.7–15.5) | 3 of 3 | 17.4 s (16.7–17.7) |

Across all 26 stops, the machines team checked the stored tables. Each point appeared once and in order. The successor loaded the call once and drew every point after the stop. The checker reported only the known A2 for discarded successful outcomes. Each of the 20 runs with notices recorded exactly one, 66–100 ms after the Linux process exited or 321–429 ms after the Mac process exited.

**The notice did not help in two of the 20 stops.** Those gaps were 14.8 and 15.5 seconds. The other 18 lasted at most 7.8 seconds. One possible explanation is that no client requested the actor again and its five-second wake-up fell between the exit and the notice. The engine may have sent that wake-up to the dead process. This explanation remains unconfirmed.

In a separate earlier check with both servers on Linux, A → B took 2.0 seconds with the notice and 18.1 without. B → A took 4.5 seconds with it and 15.0 without. Each figure comes from a single run. These checks are separate from the local pairs summarised by `timings.py`.
