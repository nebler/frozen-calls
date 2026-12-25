# One line

A single Blood call travels back and forth across 48 rows of a 64 by 48 image. The pen moves farther from each row's centre for darker samples. It commits a point and waits one millisecond before advancing. Position, direction and the next sample live in the suspended function. The actor never reads the drawing to find its place.

The driver starts one local Rivet engine. At a random interior point it holds the actor server after the engine confirms a commit and before the server sees the confirmation. It sends SIGKILL, checks the exit code and starts a fresh server in the same pool. A and B are processes on one Mac. The engine and the database stay up.

## Run

Use the same Apple silicon setup and optional absolute `FC_BUILD` path as [Still here](../still-here/README.md). Run from this directory. Use an upright landscape image and open the printed loopback address. Only run on a trusted machine because the lab exposes SQL.

```sh
./build.sh
./proof one-line picture.png --from A --to B
```

The browser reads confirmed inserts from the lab log. It connects them in order and colours each segment by the process that stored its endpoint. It receives neither the source image nor a predicted path. At the end the driver compares the displayed sequence with SQL and the journal.

## Checks

```sh
python3 -m unittest test_line
./proof one-line picture.png --auto --control
# Set control to the run directory printed above.
./proof one-line picture.png --auto --saving off --against "$control"
./series.sh picture.png "$control"
```

The control must match an independent calculation at every coordinate. The series uses that same control and image, alternating directions ten times each. Each run writes its own result, raw log and shared history under `build/line`. Pass the recorded seed with `--seed` to repeat the choice of stop.

With saving off, a test trigger deletes the saved computer in the transaction that draws the chosen point. The replacement must receive its own wake-up job, load nothing and leave exactly the prefix behind. This deliberately breaks A1. Successful calls on the stock runner have a known A2 failure because the runner discards the outcome. The result keeps the raw checker verdict and lists that specific issue separately.

## Recorded checks

On one Mac with Rivet 3.1.4, kit cfa0e60 and Blood 0.0.19, revision fbcbfe1, the [control](results/run-u048ci7k.json) drew 3,072 points. All [20 restarts](results/) matched those points in order, with exactly one load each. Ten ran A to B and ten B to A. The earliest stop was after point 67 and the latest after 2,587. The [deletion](results/run-x7sgh5ux.json) stopped at 947. The checker reported only the known A2 for each success and A1 for the deletion. These runs used the generated paper card from the Still here Chrome rehearsal. This shared machine's times are unsuitable for publication.

Run `python3 verify_series.py` to check the records and `python3 -m unittest test_line test_series` for the planted errors. For the individual run logs, use `python3 ../../history/check.py RUN_DIRECTORY` and expect the raw verdict described above.

An [extra Chrome run](browser.json) used `--seed 88 --against "$control"` without `--auto`. Chrome 159 showed the line stop at 1,630 points and finish with both colours at 3,072 points.

## Pen and hatch

The page draws only stored points and computes stroke width from the horizontal and vertical differences between consecutive points alone. The edge turn stays thin. With the default `--style hatch`, each sample drives two steps, one up and one down, for 128 columns and 6,144 points. Both still draw one continuous path. The page has no access to the sampled shades.

Rebuild before changing from the old 64-column image. Run a control with the same style, then `node browser.mjs picture.png "$control" hatch` or use `--style pen` for the control and replace `hatch` with `pen`. Before the default changed, the [two controls and Chrome restarts](styles/) used the generated card. Both paths matched point for point. The pen makes heavier marks with half as many writes. Run `node test_paint.mjs` to check stroke contrast.

## Choosing a server

By default both processes run locally. Use `--keeper` for the local supervisor to start the replacement and notify the engine. The [paired runs](../TIMINGS.md) measure the pause until the first new point.

For two machines, use the same checkout including the lab agent on both. Build each native server on its own host. Give both the **same** Blood ELF and its adjacent `.map` file. Override `LAB_IMAGE` and `LAB_BIN` with absolute paths if needed. The agent checks the ELF digest. The driver runs the engine and reads the picture. On ARM64 Linux, set `RIVET` to the kit's static library, `RIVET_H` to its header and `RIVET_ENGINE` to the engine executable. The Linux reader accepts a 64 by 48, 8-bit grayscale PNG without interlacing or transparency, such as the output of `../still-here/sample.py`. Linux uses the test wall in a process without isolation. Use trusted code and inputs only.

On the agent host forward its loopback ports 27870 and 7610 to the same loopback ports on the driver over SSH. Keep the agent private. From the repository root on the agent run

```sh
LAB_BIN="$PWD/build/line/server" LAB_IMAGE="$PWD/build/line/line.elf" python3 lab/far.py worker
```

On the driver make a fresh uninterrupted control locally. Then run from this directory with the same card and style.

```sh
FAR=A TOLD=on ./proof one-line card.png --from A --to B --against "$control"
FAR=A TOLD=settings ./proof one-line card.png --from B --to A --against "$control"
```

`FAR` selects A or B irrespective of direction. `LINE_PORT` sets the engine port (27870), with the page four ports higher. `FAR_PORT` sets the agent port (7610). Adjust the tunnel accordingly. The result records the agent identity and half the shortest ping round trip in nanoseconds as the clock uncertainty estimate.

With `FAR`, `--keeper` means `TOLD=on`. The driver chooses the successor. Only the source's parent can report its death, after obtaining the exit code. Losing the connection cannot stand in for that confirmation. A stop with notices enabled needs exactly one successful notice for the source in the history. This mode needs `lab/told.py` on both hosts. It also works locally as `TOLD=on` without `--keeper`. The default `TOLD=settings` uses the same three shorter engine intervals (200, 100 and 100 ms) without sending a notice. `TOLD=off` omits those overrides.

For a single-host transport check use `python3 -m unittest test_far test_line` and `python3 loopback.py card.png` after building. This checks both placements through the real agent on loopback. It cannot measure a network outage or a machine losing power.

The loopback check defaults to `LINE_PORT=27910 FAR_PORT=27919`. The page unit test uses `LINE_PORT + 4` (default 27874). Set both variables explicitly on hosts with a restricted port range.

## Two-machine results

At `35bd346` the machines team ran A on a Mac under Apple's Hypervisor and B with the engine and driver on Linux behind the test process wall. The wall provides no security boundary. Both machines stayed running. In all 26 process kills the stored tables showed all 3,072 pen points exactly once, in order. The second server loaded the call once and drew the entire remaining path. Only the known A2 appeared.

With the keeper's notice, all ten stops in each direction finished. The median gap to the first new point was 3.6 seconds from Mac to Linux and 5.3 seconds from Linux to Mac. With the same engine settings and no notice, three stops each way gave medians of 15.0 and 17.4 seconds respectively. **The notice did not help in two runs.** Their gaps were 14.8 and 15.5 seconds despite a confirmed notice in each. See the [ranges and possible explanation](../TIMINGS.md#one-line-on-two-machines). These shared-machine rehearsal times are unsuitable for publication.
