#!/usr/bin/env python3
"""A green result is worth nothing until a planted mistake turns it red. This gate fails if any planted mistake survives.

  planted/gate.py [NAME...] [--jobs 2] [--seeds 60] [--models] [--half 0|1] [--only-planted] [--listed]

Each planted/NAME.json changes a few lines of the simulator or its decisions (`edits`) and names the rule that must break. The
change is made in a copy. The unchanged copy must pass the same stories. `first` is the seed to begin with: one that was seen to
find it, so that the gate does not search again every time. With --models, every planted mistake written in the
models must be listed in planted/models.txt and be found; --listed only compares the lists. --half does one half of the work.
--only-planted leaves out the unchanged copy, for check.sh, which tells the unchanged stories in other parts. Mistakes of the checker are in history/test_check.py."""
import argparse
import concurrent.futures
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "sim"))
from run import SCENARIOS as ALL  # noqa: E402
SCENARIOS = tuple(ALL)


def run_copy(edits, args, script="run.py"):
    folder = tempfile.mkdtemp(prefix="planted-")
    try:
        for part in ("sim", "history"):
            shutil.copytree(os.path.join(ROOT, part), os.path.join(folder, part), ignore=shutil.ignore_patterns("__pycache__", "out"))
        for e in edits:
            path, old, new = os.path.join(folder, e["file"]), "\n".join(e["old"]), "\n".join(e["new"])
            with open(path) as f:
                text = f.read()
            if text.count(old) != 1:
                return None, "its lines occur %d times in %s: the mistake must be written again" % (text.count(old), e["file"])
            with open(path, "w") as f:
                f.write(text.replace(old, new))
        r = subprocess.run([sys.executable, os.path.join(folder, "sim", script)] + args, capture_output=True, text=True, timeout=900)
        return r.returncode, (r.stdout.strip() or r.stderr.strip()[-600:])
    except subprocess.TimeoutExpired:
        return None, "it did not end within 15 minutes"
    finally:
        shutil.rmtree(folder)


def check(name, seeds):
    with open(os.path.join(HERE, name + ".json")) as f:
        p = json.load(f)
    if p["scenario"] == "payload":
        code, text = run_copy(p["edits"], ["1", "releases"], "test_payload.py")
        found = code == 1 and text.endswith("differ")
        return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text.splitlines()[-1])
    if p["scenario"] == "watcher":
        code, text = run_copy(p["edits"], ["1000"], "test_watcher.py")
        found = code == 1 and text.endswith("wrong")
        return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text.splitlines()[0] if text else "")
    if p["scenario"] in ("job", "rows"):  # the repeating job of an actor, and a scheduled call of one that sleeps. `breaks` says it in words
        code, text = run_copy(p["edits"], [], {"job": "test_plan.py", "rows": "test_rows.py"}[p["scenario"]])
        found = code == 1 and re.search(r": [1-9]\d* wrong$", text, re.M) is not None
        return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text.splitlines()[0] if text else "")
    if p["scenario"] == "as_lab":  # one scenario of the lab must end with another verdict than on the real engine
        code, text = run_copy(p["edits"], [p["breaks"], "--seeds", "5"], "as_lab.py")
        found = code == 1 and text.startswith("BAD " + p["breaks"])
        return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text.splitlines()[0] if text else "")
    if p["scenario"] == "scale":
        code, text = run_copy(p["edits"], [p["breaks"]], "scale.py")
        found = code == 1 and "BROKEN" in text
        return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text.splitlines()[-1] if text else "")
    code, text = run_copy(p["edits"], [p["scenario"], "--first", str(p.get("first", 1)), "--seeds", str(seeds), "--until", p["breaks"]])
    found = code == 1 and text.startswith(p["breaks"] + " broken by seed")
    seed = int(re.search(r"by seed (\d+)", text).group(1)) if found else 0
    if seed > (8 if p["scenario"] == "releases" else 15):  # the gate has not shown that this story is green without the mistake
        if run_copy([], [p["scenario"], "--first", str(seed), "--seeds", "1", "--jobs", "1"])[0] == 1:
            found, text = False, "seed %d is red without the mistake too, so this proves nothing" % seed
    return found, "%s %s: %s" % ("found   " if found else "SURVIVED", name, text)


def listing():
    with open(os.path.join(HERE, "models.txt")) as f:
        listed = {tuple(line.split()) for line in f if line.strip() and not line.startswith("#")}
    written = set()
    for path in glob.glob(os.path.join(ROOT, "model", "*", "*_tests.blood")):
        with open(path) as f:
            written |= {(os.path.basename(os.path.dirname(path)), n) for n in re.findall(r'^test "planted: (\w+)"', f.read(), re.M)}
    bad = ["SURVIVED model %s %s: written but not listed" % x for x in sorted(written - listed)]
    bad += ["SURVIVED model %s %s: listed but not written" % x for x in sorted(listed - written)]
    return bad, written


def models():
    bad, written = listing()
    parts = sorted({"%s:planted" % m for m, _ in written})
    r = subprocess.run([os.path.join(ROOT, "model", "run.sh")] + parts, capture_output=True, text=True)
    if r.returncode:
        bad.append("SURVIVED models: %s%s" % (r.stdout[-1500:], r.stderr[-500:]))
    return bad, "found    %d planted mistakes in the models" % len(written)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--seeds", type=int, default=60)
    p.add_argument("--models", action="store_true")
    p.add_argument("--half", type=int, choices=(0, 1))
    p.add_argument("--only-planted", action="store_true")
    p.add_argument("--listed", action="store_true")
    a = p.parse_args()
    if a.listed:
        problems, written = listing()
        print("\n".join(problems + ["%d planted mistakes in the models, %s" % (len(written), "%d problems" % len(problems) if problems else "all listed")]))
        return 1 if problems else 0
    names = a.names or sorted(os.path.basename(f)[:-5] for f in glob.glob(os.path.join(HERE, "*.json")))
    scenarios, bad = SCENARIOS, 0
    if a.half is not None:
        names, scenarios = names[a.half::2], SCENARIOS[a.half::2]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        clean = []
        if not a.only_planted:
            clean = [pool.submit(run_copy, [], [s, "--seeds", "20", "--jobs", "1"]) for s in scenarios]
            clean.append(pool.submit(run_copy, [], ["1", "releases"], "test_payload.py"))
        for found, text in pool.map(lambda n: check(n, a.seeds), names):
            print(text, flush=True)
            bad += not found
        for c in clean:
            code, text = c.result()
            if code:
                bad += 1
                print("the unchanged simulator is not green: " + text)
    if a.models:
        lines, summary = models()
        bad += len(lines)
        print("\n".join(lines or [summary]))
    print("%d planted mistakes, %s" % (len(names), "all found" if not bad else "%d problems" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
