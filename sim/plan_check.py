#!/usr/bin/env python3
"""Compares the runner's own rules for the repeating job with plan.py: the period until a row is due, the period while a call is open, and
what follows from the answer to "which row waits for later?". What the runner does between these is spread over runner/dispatch.c and
needs the runner itself; plan.py says in one place what must come out. The functions are cut out of runner/plan.c as they are.

  sim/plan_check.py PROGRAM [--root FOLDER]     PROGRAM is where the built program goes, FOLDER another checkout with runner/"""
import argparse
import os
import random
import re
import subprocess
import sys

import plan

HERE = os.path.dirname(os.path.abspath(__file__))
MS = 1_000_000
MAIN = """
#include <stdio.h>
#include "step.h"
// What the two functions of plan.c use of the runner. Its own headers need Rivet's, which are not in every checkout.
typedef unsigned long long u;
struct actor { u earliest; int up; };
static struct { u wake_ms; } set;
static u day;
static u wallclock(void) { return day; }
%s
int main(void) {
    char what;
    unsigned long long a, b, c, d;
    while (scanf(" %%c %%llu %%llu %%llu %%llu", &what, &a, &b, &c, &d) == 5) {
        if (what == 'p') printf("%%llu\\n", (unsigned long long)plan_period(a, b, c));
        else if (what == 'b') {
            static struct actor x;
            x.earliest = a, x.up = (int)d, day = b, set.wake_ms = c;
            printf("%%llu\\n", (unsigned long long)plan_beat(&x));
        } else {
            struct next n = next_step(AT_EARLIEST, a == 0 ? EV_NO_ROW : a == 1 ? EV_DONE : EV_BROKEN, (int)b, (int)c);
            puts(n.act == DO_FORGET ? "keep" : n.act != DO_SEND ? "something else" : n.place == AT_SLOWER ? "slow" : n.place == AT_NO_WAKE_UP ? "gone" : "something else");
        }
    }
}
"""


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("program")
    p.add_argument("--root", default=os.path.dirname(HERE))
    a = p.parse_args()
    root = os.path.abspath(a.root)
    if not os.path.exists(os.path.join(root, "runner", "plan.c")):
        print("left out: runner/plan.c is not in this checkout yet")
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(a.program)), exist_ok=True)
    with open(os.path.join(root, "runner", "plan.c")) as f:
        code = f.read()
    functions = [re.search(r"^u %s\(.*?^}" % name, code, re.M | re.S) for name in ("plan_period", "plan_beat")]
    if not all(functions):
        print("runner/plan.c has no function plan_period or plan_beat any more: write this check again")
        return 1
    subprocess.run(["cc", "-w", "-I" + os.path.join(root, "runner"), "-xc", "-", os.path.join(root, "runner", "step.c"), "-o", a.program],
                   input=MAIN % "\n".join(f.group(0) for f in functions), text=True, check=True)
    rng, now = random.Random(1), 1_800_000_000 * 1000 * MS
    asked = []
    edges = [0, 1, MS - 1, MS, MS + 1, 4999 * MS, 5000 * MS, 5000 * MS + 1, 14_999 * MS, 15_000 * MS, 15_000 * MS + 1, 600_000 * MS, 600_000 * MS + 1]
    for ahead in edges + [-x for x in edges] + [rng.randrange(-60_000 * MS, 1_200_000 * MS) for _ in range(2000)]:
        due = now + ahead
        for longest in (5000, 15_000, 600_000):
            asked.append(("p %d %d %d 0" % (due, now, longest), plan.period(due, now, longest)))
            asked += [("b %d %d %d %d" % (due, now, longest, up), plan.beat(due, bool(up), now, longest)) for up in (0, 1)]
    asked += [("b 0 %d 15000 %d" % (now, up), plan.beat(None, bool(up), now, 15_000)) for up in (0, 1)]
    asked += [("e %d %d %d 0" % (answer, failed, saved), out) for answer, out in enumerate(("gone", "slow", "keep")) for failed in (0, 6) for saved in (0, 1)]
    said = subprocess.run([os.path.abspath(a.program)], input="\n".join(x for x, _ in asked) + "\n", capture_output=True, text=True, check=True).stdout.split("\n")[:-1]
    bad = [(x, good, c) for (x, good), c in zip(asked, said) if str(good) != c]
    for x, good, c in bad[:5]:
        print("%s: plan.py says %s, the runner %s" % (x, good, c))
    if len(said) != len(asked):
        bad.append(0)
    print("%d questions about the repeating job, %d answered otherwise" % (len(asked), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
