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
