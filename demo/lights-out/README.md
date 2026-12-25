# Lights out

Five actor server processes on one Mac share a Rivet engine. A picture has 50 columns and 40 rows of short lines. Each column is an actor. One Blood call draws each line, writing two points, sleeping and then writing two more. The sample controls the height of the stroke. The page connects stored points in order and colours each segment by the process that committed its endpoint.

## Run

Use the Apple silicon build environment from [Still here](../still-here/README.md), including the optional absolute `FC_BUILD` path. Run here on a trusted machine. The lab exposes SQL through its gateway.

```sh
./build.sh
./proof lights-out picture.png --auto --control
# Set control to the folder printed above.
./proof lights-out picture.png --against "$control" --seed 41
./series.sh picture.png "$control"
```

Open the loopback address in the interactive run. The server names across the top go dark as they stop. The original marks keep their colours. For an automated browser rehearsal run `node browser.mjs picture.png "$control" 41` from here with Chrome and Node installed. It keeps screenshots under the local build folder.

## What the driver checks

The driver waits for 2,000 calls to reach their middle wait and all five processes to have made marks. It kills four in a seeded order. Each time it waits for the operating system to confirm the process has ended, then uses the keeper's engine client to announce its departure. It asks for the actors again with SQL reads. The calls have staggered wake times, in four groups of 500, so the driver sees progress before the next kill. The survivor must draw the last 500 endings. The stopped four start again as fresh processes and must draw new strokes on new actors. Those probes come after the audited picture and do not count towards its 2,000 lines.

The driver compares all 8,000 points with an independent calculation and checks that the uninterrupted control drew exactly that path. It checks SQL against the journal and the display log. Within each call it checks the server events for loading, writing, waiting and ending. A change of process needs an earlier confirmed exit of the previous process, on this Mac's monotonic clock. Every stopped colour must have lines that finish in another colour. The shared history checker must agree apart from the runner's known A2 failure for discarded successful outcomes. The raw verdict remains in the result. The series compresses local histories with gzip. Decompress them before running `python3 ../../history/check.py RUN_DIRECTORY`.

Run `python3 -m unittest test_lights test_records` and `python3 verify.py` for the planted faults and result checks.

## Scope

This exercises process death, reassignment, storage and recovery on one machine. It cannot establish behaviour on a network partition, a storage outage or a machine losing power. A real setup needs five workers with compatible images, an independent engine and storage, and a separate observer. A silent machine has no surviving parent to announce its death. Let the engine expire the owner or use independently confirmed fencing. To check for overlap across machines, record ownership and commits at the shared authority. Local monotonic clocks cannot be ordered across hosts.

## Rehearsal results

[Twenty distinct stop orders](results/) matched their uninterrupted controls. Each completed 2,000 lines and 8,000 points. Each of the four stopped colours handed work to another process, and all four returned as fresh processes and wrote new work. The shared checker retained its known A2 for every successful call. No other violation or missing check was reported.

Seeds 41–56 and 58 used revision 9748557. Seeds 59–61 used 66fdee7 after the keeper fix in 2af6709 and a fresh control. The driver, audit, server and image hashes stayed the same. Seed 57 would have repeated an order. An earlier [attempt at 59](missed-barrier.json) missed the starting condition under load. Eight lines had already finished before the first kill. It is excluded from the count. A separate [Chrome run](browser.json) repeated seed 41 for the [shooting notes](../SCRIPT.md).
