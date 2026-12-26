# Patches to Blood's compiler

**The public build and short gate use stock Blood 0.0.23. They need no compiler patches.**

Three experimental changes to the compiler of [Blood](https://github.com/anomalyco/blood), against its commit `ebbe9d95bb0fc595ed6564d691bbbf600e70199f`. They have not been sent to Blood's developers and are not proposed for Blood as they stand.

The frame kind of saved call ([docs/frames.md](../../docs/frames.md)) needs a function that is split at a wait: at the wait it writes the values it still needs into a small buffer and returns, and later it is entered again at that place. Blood's compiler already has the code that splits a function like this and lays out those values; it uses it for its own purposes. A released Blood has no way to ask for it for a function of your own. These patches switch it on for functions picked by name, so that the tests of frames in this repository could be built at all.

| File | Lines | What it does |
|---|---|---|
| `01-split-one-function.patch` | 69 | The first proof. For one function and one wait, both named by their internal IDs, it marks the wait as having effects, finds the one place where the function calls it, asks the existing splitter to rewrite the function and lay out its live values, and hands the result to the existing code generator. With it an ordinary loop paused at each round with 24 bytes saved and continued in a fresh process, also on another machine |
| `02-split-named-workers.patch` | 93 | The same, widened: it also picks functions whose symbol contains the name of a test worker, allows more than one wait in a function, and writes the layout of each saved field as a comment in the output. Every frame test and every number about frames in this repository was made with a compiler built from this patch |
| `03-smaller-command-line.patch` | 87 | Removes parts of the compiler's command line that the experiment does not need, so that the compiler builds in less memory on a laptop. No change to what is compiled |

For the experimental split workers on [0.0.23](https://github.com/anomalyco/blood/tree/f3fc22cb0beab5bef698feaf274a7d472deb61af), apply `02-split-named-workers.patch` and `03-smaller-command-line-0.0.23.patch` to that source tree. The latter adapts the startup code removed by the smaller build. It only reduces the compiler build. The original `03-smaller-command-line.patch` goes with `02` on ebbe9d95. Leave `01` out of both builds. It records an earlier experiment.

The split workers are selected by name. A text held across a wait is refused by the compiler's own checks. Keep the original image with each saved call. A new compiler does not make old frames interchangeable with new ones.

Blood is under the MIT licence, copyright (c) 2026 Anomaly. The patches contain lines of its source as context and are offered under the same licence.
