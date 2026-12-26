#!/usr/bin/env python3
"""The one gate of the repository. See check.sh.

A part passes only if its command ends with 0, in time, AND its output shows that it did its work (`proof`). A command that did
nothing and ended well is a failure. What cannot run here is SKIPPED, with the reason; a part without any result is a failure.
The last line is the verdict. Exit code: 0 GREEN, 1 RED, 2 it did not begin, 3 NOT COMPLETE: nothing failed, but something was skipped."""
import argparse
import concurrent.futures
import datetime
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "sim"))
LOGS, PY = os.path.join(ROOT, "build", "check"), sys.executable
# A story that grows without end must fail as its part. Otherwise the machine stops the whole gate, and nobody knows which part it was.
MEMORY = 1200000  # KB for each process of a part in Python


class Part:
    """`needs` gives the reason why this part cannot run here, or None. `seconds` is its limit.
    `proof`: this must be in what it prints, or (this, how often). Never count with a repeated `.*` inside one pattern: that can take for ever."""
    def __init__(self, name, seconds, proof, *command, needs=None, env=None):
        self.name, self.seconds, self.proof, self.command, self.needs, self.env = name, seconds, proof, command, needs, env or {}


def blood():
    if not (shutil.which("blood") or os.path.exists(os.path.expanduser("~/.blood/bin/blood"))):
        return "Blood is not installed"
    package = os.environ.get("BLOOD_VERIFY") or os.path.join(ROOT, "build", "inside", "pkg", "verify")
    if not any(os.path.exists(os.path.join(p, "package.blood")) for p in (os.path.join(ROOT, "model", "pkg", "verify"), package)):
        return "Blood's package `verify` is not here: use tools/blood.sh after installation or set BLOOD_VERIFY"


def wrong_setting():
    """A variable that is set and useless must stop the gate. Otherwise all models are skipped, and nobody notices."""
    folder = os.environ.get("BLOOD_VERIFY")
    if folder and not os.path.isfile(os.path.join(folder, "package.blood")):
        return "BLOOD_VERIFY is set to %r, and that is %s. It must be the folder of Blood's package `verify`, or not be set" % (
            folder, "a folder without package.blood" if os.path.isdir(folder) else "not a folder")


def compiler():
    if not shutil.which("cc"):
        return "no C compiler"


def c_decisions():
    if not os.path.exists(os.path.join(ROOT, "calls", "pipe.c")):
        return "calls/pipe.c is not in this checkout"
    return compiler()


def parts(full):
    import build_check
    import run
    sim, planted = os.path.join(ROOT, "sim"), os.path.join(ROOT, "planted", "gate.py")
    day = datetime.date.today().toordinal()
    seeds = {s: "250" if full else "8" if s == "releases" else "15" if s == "leaving" else "25" for s in run.SCENARIOS}
    out = [
        Part("gate-itself", 60, gate_proof(no_limit()), PY, sim + "/test_check_all.py"),
        Part("history-checker", 60, r"^OK$", PY, ROOT + "/history/test_check.py"),
        Part("watcher", 60, r"^[1-9]\d* stories of the watcher: all as the table says", PY, sim + "/test_watcher.py", "20000" if full else "3000"),
        Part("sim-repeating-job", 120, r"^[1-9]\d* stories, .*: all rows began on time$", PY, sim + "/test_plan.py", "30000" if full else "6000"),
        Part("sim-planned-on-time", 60, r"^40 stories: every scheduled call began on time$", PY, sim + "/test_rows.py"),
        Part("sim-told-gap", 30, r"^[1-9]\d* kills as by hand, [1-9]\d* planted mistakes, all found$", PY, sim + "/told_gap.py", "--test"),
        Part("interface", 300, r"(?s)all the same.*all documented", PY, sim + "/test_remote.py", *(["2"] if full else ["1", "", "releases"])),
        Part("payload", 300, r"all the same", PY, sim + "/test_payload.py", *(["2"] if full else ["1", "releases"])),
    ]
    out += [Part("sim-" + s, 900 if full else 300, r"seeds 1 to %s: %s pass, 0 broken, 0 do not count" % (seeds[s], seeds[s]), PY, sim + "/run.py", s, "--seeds", seeds[s], "--jobs", "1")
            for s in run.SCENARIOS]
    out += [Part("sim-as-lab", 600, (r"^ok .*$", 28), PY, sim + "/as_lab.py", "--seeds", "20" if full else "2"),
            Part("sim-wake-table", 300, r"^as proved: every good way strands nothing", PY, sim + "/wake.py", "--seeds", "30" if full else "3", "--jobs", "1"),
            Part("sim-scale", 300, r"all limits hold", PY, sim + "/scale.py", *(["busy", "query", "sparse"] if full else ["busy"])),
            Part("sim-leaving-full", 300, r"rules broken: none", PY, sim + "/leaving_full.py", "--calls", "2000" if full else "200", "--jobs", "1"),
            Part("planted-0", 1200, r"^[1-9]\d* planted mistakes, all found", PY, planted, "--half", "0", "--only-planted", "--jobs", "1"),
            Part("planted-1", 1200, r"^[1-9]\d* planted mistakes, all found", PY, planted, "--half", "1", "--only-planted", "--jobs", "1"),
            Part("planted-in-models-listed", 30, r"^[1-9]\d* planted mistakes in the models, all listed", PY, planted, "--listed")]
    model, slow = os.path.join(ROOT, "model", "run.sh"), ("handover:only our life", "handover:only the storage", "handover:refused only",
                                                                    "handover:short notice", "handover:reply is lost", "handover:same machine",
                                                                    "handover:a machine that hangs", "images:slow")
    models = subprocess.run([model, "--list"], capture_output=True, text=True, check=True).stdout.splitlines()
    assert all(m in models for m in slow), "the slow proofs have other names now"
    if not full:  # both parts of a small model at once: most of their time goes into compiling
        # `first` is the oldest model; the handover contains it.
        small = {m[:-6]: m[:-6] + (":proof+planted" if m[:-5] + "slow" in models else "") for m in models if m.endswith(":proof") and m != "first:proof"}
        models = [small.get(m[:-6], m) for m in models if not (m.endswith(":planted") and m[:-8] in small) and not m.startswith("first:")]
    out += [Part("model-" + m.replace(":proof+planted", "").replace(" ", "-").replace(":", "-"), 300, r"executed=[1-9]\d* passed=[1-9]\d* failed=0 skipped=0", model, m, needs=blood)
            for m in models if full or m not in slow]
    if full:
        out.append(Part("sim-clock-table", 300, r"placement service", PY, sim + "/clocks.py"))
        out += [Part("sim-new-seeds-" + s, 3000, r"0 broken, 0 do not count", PY, sim + "/run.py", s, "--first", str(day * 1000), "--seeds", "1000", "--quiet", "5", "--jobs", "1")
                for s in run.SCENARIOS]
        out.append(Part("sim-measure", 900, (r"^\|.*\| 0 \| 0 \|.*$", 27), PY, sim + "/measure.py", "--seeds", "5", "--jobs", "1"))
        out.append(Part("sim-economics", 1800, r"rules broken: none", PY, sim + "/economics.py", "--quick", "--seeds", "1", "--jobs", "1"))
        out.append(Part("sim-scale-wakes", 900, r"all limits hold", PY, sim + "/scale.py", "wakes"))
    out.append(Part("job-to-runner", 60, r"^([1-9]\d* questions about the repeating job, 0 answered otherwise|left out: .*)$", PY, sim + "/plan_check.py", os.path.join(ROOT, "build", "check", "plan"), needs=compiler))
    out.append(Part("runner-step-decisions", 60, r"^[1-9]\d* steps, 0 wrong", "sh", "-c",
                    "cc -w -Irunner tests/everypoint/steptest.c runner/step.c -o build/check/steptest && build/check/steptest", needs=compiler))
    for name in build_check.MADE:  # these two need Rivet's C header
        out.append(Part("build-" + name, 300, r"^%d files built in this run; without one declaration the build fails$" % len(build_check.MADE[name]),
                        PY, sim + "/build_check.py", name, needs=lambda name=name: build_check.missing(name)))
    decide = os.path.join(ROOT, "build", "check", "decide")
    out.append(Part("pipe-to-calls-c", 1800 if full else 600, r"every scenario passes", PY, sim + "/pipe_check.py", decide, "--seeds", "40" if full else "3", *([] if full else ["--one-mode"]), needs=c_decisions))
    return out


LIMIT = "ulimit -v %d" % MEMORY


def no_limit():
    """macOS refuses this limit. The parts run there without it."""
    if subprocess.run(["sh", "-c", LIMIT], stderr=subprocess.DEVNULL).returncode:
        return "this system does not let a process limit its memory (`ulimit -v`)"


def gate_proof(reason):
    """Where memory has no limit, the test of the limit must be skipped for exactly this reason. No other test may be skipped anywhere."""
    return r"(?s)\.\.\. skipped '%s'$.*^OK \(skipped=1\)$" % re.escape(reason) if reason else r"^OK$"


def run_part(p, logs=LOGS):
    """(ok, FAILED or SKIPPED, seconds, one line about it)"""
    reason = p.needs and p.needs()
    if reason:
        return "SKIPPED", 0, reason
    began, log = time.time(), os.path.join(logs, p.name + ".log")
    with open(log, "w") as f:
        # A session of its own, so that everything the part has started ends with it.
        limited = ("sh", "-c", LIMIT + ' 2>/dev/null; exec "$@"', "sh") if p.command[0] == PY else ()
        process = subprocess.Popen(limited + tuple(p.command), stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=ROOT, start_new_session=True, env=dict(os.environ, **p.env))
        RUNNING[process] = (p.name, began, p.command)
        try:
            code = process.wait(p.seconds)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            stop(process)
            RUNNING.pop(process, None)
    took = time.time() - began
    with open(log, errors="replace") as f:
        text = f.read()
    lines = [x for x in text.splitlines() if x.strip()]
    if code is None:
        drop_store(p.command)
        return "FAILED", took, "did not end within %d s, see %s" % (p.seconds, os.path.relpath(log, ROOT))
    if code:
        return "FAILED", took, "exit %d: %s, see %s" % (code, lines[-1].strip()[:90] if lines else "no output", os.path.relpath(log, ROOT))
    proof, times = p.proof if isinstance(p.proof, tuple) else (p.proof, None)
    found = list(re.finditer(proof, text, re.M))
    if not found or times and len(found) != times:
        return "FAILED", took, "ended well, but nothing shows that it did its work, see %s" % os.path.relpath(log, ROOT)
    return "ok", took, (found[0].group(0).splitlines()[-1].strip() if not times else "%d lines as they must be" % times)[:90]


RUNNING = {}  # process: name of its part, when it began, its command


MADE = []  # folders that go when the gate ends, whatever ends it


def own_folder():
    """Copies of the simulator and all other temporary files of the parts stand in one folder. A part that is killed cannot remove them."""
    MADE.append(tempfile.mkdtemp(prefix="gate-"))
    os.environ["TMPDIR"] = MADE[0]


def clean():
    for folder in MADE:
        shutil.rmtree(folder, ignore_errors=True)


def drop_store(command):
    """A model part removes its own store (30 to 50 MB), but not if it was killed. Never touch the others: somebody may be using them."""
    if command[0].endswith("model/run.sh"):
        shutil.rmtree(os.path.join(ROOT, "model", ".blood", command[1].replace(":", "-").replace(" ", "_")), ignore_errors=True)


def stop(process):
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        pass


def run_all(todo, jobs, logs=LOGS, say=lambda x: print(x, flush=True), about=None):
    os.makedirs(logs, exist_ok=True)
    results = {}
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        futures = {pool.submit(run_part, p, logs): p for p in todo}
        left = set(futures)
        while left and not TOLD.is_set():
            done, left = concurrent.futures.wait(left, 0.1, concurrent.futures.FIRST_COMPLETED)
            for f in done:
                p = futures[f]
                try:
                    results[p.name] = f.result()
                except Exception as e:
                    results[p.name] = ("FAILED", 0, "%s: %s" % (type(e).__name__, e))
                word, took, text = results[p.name]
                say("%-7s %-34s %5.0f s  %s" % (word, p.name, took, text))
        if left:
            stopped(todo, futures, pool, results, say)
    for p in todo:
        if p.name not in results:
            results[p.name] = ("FAILED", 0, "no result")
            say("FAILED  %s: no result" % p.name)
    count = {w: sum(r[0] == w for r in results.values()) for w in ("ok", "FAILED", "SKIPPED")}
    word = "RED" if count["FAILED"] or len(results) != len(todo) else "NOT COMPLETE" if count["SKIPPED"] or not count["ok"] else "GREEN"
    if about:
        say(about())
    say("%s: %d of %d parts passed, %d failed, %d skipped%s" % (word, count["ok"], len(todo), count["FAILED"], count["SKIPPED"],
        " (" + ", ".join(n for n, r in results.items() if r[0] == "SKIPPED") + ")" if count["SKIPPED"] else ""))
    return word


TOLD = threading.Event()


def stop_when_told():
    """`timeout 300 ./check.sh` ends with the names of the parts that were still running. The signal only leaves a note: it can come at
    any moment, also while a part is being started, and more than once."""
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: TOLD.set())


def stopped(todo, futures, pool, results, say):
    pool.shutdown(wait=False, cancel_futures=True)
    ran, until = {}, time.time() + 10
    while time.time() < until and not all(f.done() for f in futures):  # a part that is just starting comes into the list later
        for process, about in list(RUNNING.items()):
            if process not in ran:
                ran[process] = about
                stop(process)
                drop_store(about[2])
        time.sleep(0.02)
    clean()  # first this, then the words: nobody may be listening any more
    names = {name for name, _, _ in ran.values()}
    try:
        for name, since, _ in ran.values():
            say("FAILED  %-34s %5.0f s  still ran when the gate was stopped from outside" % (name, time.time() - since))
        say("RED: stopped from outside. Not run: %s" % (", ".join(p.name for p in todo if p.name not in results and p.name not in names) or "none"))
    except BrokenPipeError:
        pass
    os._exit(1)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("names", nargs="*", help="only the parts whose name begins so")
    a.add_argument("--full", action="store_true")
    a.add_argument("--jobs", type=int, default=2, help="parts at the same time")
    a.add_argument("--list", action="store_true")
    a = a.parse_args()
    stop_when_told()
    todo = parts(a.full)
    unknown = [n for n in a.names if not any(p.name.startswith(n) for p in todo)]
    if unknown:
        sys.exit("no such part: " + ", ".join(unknown))
    todo = [p for p in todo if not a.names or any(p.name.startswith(n) for n in a.names)]
    if a.list:
        return print("\n".join("%-34s at most %d s%s" % (p.name, p.seconds, "; SKIPPED here: " + p.needs() if p.needs and p.needs() else "") for p in todo))
    if wrong_setting():
        print("NOT RUN: " + wrong_setting())
        sys.exit(2)
    began = time.time()
    about = lambda: "%s mode, %d s, logs in build/check" % ("full" if a.full else "short", time.time() - began) + ("" if a.full or a.names else "; only with --full: eight slow proofs (seven of the handover, the largest of the images), the model `first`, the second mode of the C decisions, the table of clocks and the large tables of scale.py")
    own_folder()
    try:
        word = run_all(sorted(todo, key=lambda p: not p.name.startswith(("model-handover", "planted"))), a.jobs, about=about)
    finally:
        clean()
    sys.exit({"GREEN": 0, "RED": 1, "NOT COMPLETE": 3}[word])


if __name__ == "__main__":
    main()
