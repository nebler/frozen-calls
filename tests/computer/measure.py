#!/usr/bin/env python3
"""Measures what a computer costs, for docs/computer.md. Needs ./build.sh and then tests/computer/build.sh, and no engine.

usage: [BEFORE=DIR] measure.py [ROUNDS] [make|call|crash|memory|many|side]...      (5 rounds, all parts)

Every round takes each row once, in turn, so that a busy minute hits all rows and not one of them. Printed for each row: the
median, the lowest and the highest round, and the load of the Mac (the average of the last minute, as `uptime` says) while the
row was measured. build/computer/measured.json keeps every round.

BEFORE=DIR also measures an older version, a row of it right before the same row of this one, for one call, a crash and calls a
second. DIR holds that version's `cost`, `everypoint` and `waiter.elf`.
MOST_PROCESSES=n: no row with more server processes. FROZEN_LOCK_PAGES=1 measures with that setting (runner/README.md).
"""
import collections, json, os, platform, re, shutil, signal, statistics, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(ROOT)
KINDS = {"waiter": "as built", "z": "GUEST_OPT=z", "small": "heap of 32 KiB", "both": "both"}
BEFORE = os.environ.get("BEFORE")
VERSIONS = [(BEFORE, BEFORE, "before: ")] * bool(BEFORE) + [("build/bin", "build/computer", "")]  # programs, images, the row's name
COUNTS = [n for n in (1, 4, 8, 12) if n <= int(os.environ.get("MOST_PROCESSES", 12))]
SHORT, LONG = "order:" + "#" * 7, "order:" + "#" * 200
rows, loads, units = collections.defaultdict(list), collections.defaultdict(list), {}


def put(name, value, unit):
    rows[name].append(value), loads[name].append(os.getloadavg()[0])
    units[name] = unit


def numbers(*command, programs="build/bin"):
    """Runs `cost` and reads its `name number` pairs."""
    p = subprocess.run([programs + "/cost", *map(str, command)], capture_output=True, text=True, timeout=120)
    if p.returncode: raise SystemExit(f"cost {command}: exit {p.returncode}\n{p.stdout}{p.stderr}")
    return {k: float(v) for k, v in re.findall(r"(\w+) ([\d.]+)", p.stdout)}


def make():
    """A fresh process each time, as when a server starts; the median of 20."""
    for kind in ("waiter", "both"):
        runs = [numbers("boot", f"build/computer/{kind}.elf") for _ in range(20)]
        for key, name in (("vm", "the virtual machine"), ("cpu", "its processor"), ("warm", "the program's first start"), ("all", "all, with reading the program")):
            put(f"make, {KINDS[kind]}: {name}", statistics.median(r[key] for r in runs) / 1000, "µs")
        put(f"shared memory, {KINDS[kind]}", runs[0]["shared"] / 1024, "KiB")
        put(f"private memory, {KINDS[kind]}", runs[0]["private"] / 1024, "KiB")
    for kind in ("z", "small"):
        r = numbers("boot", f"build/computer/{kind}.elf")
        put(f"shared memory, {KINDS[kind]}", r["shared"] / 1024, "KiB")
        put(f"private memory, {KINDS[kind]}", r["private"] / 1024, "KiB")


def call():
    for what in ("increment", "saved", "away", "order"):
        for programs, images, version in VERSIONS:
            if version and what in ("saved", "away"): continue  # it knew only one way
            for kind in ["waiter"] if version or what in ("saved", "away") else KINDS:
                r = numbers(what, f"{images}/{kind}.elf", 10000, programs=programs)
                for key, name in (("all_ns", "all"), ("enter_ns", "enter"), ("guest_ns", "the program's own work"), ("run_ns", "in the processor"), ("leave_ns", "leave and reset")):
                    if key == "all_ns" or kind == "waiter":
                        put(f"{version}{what}, {KINDS[kind]}: {name}", r[key] / 1000, "µs")
                put(f"{version}{what}: steps", r["steps"], "")


def crash():
    for programs, images, version in VERSIONS[:-1]:
        r = numbers("crash", images + "/waiter.elf", 20000, programs=programs)
        put(version + "crash: one call that crashes", r["crash_ns"] / 1000, "µs")
        put(version + "crash: one call beside them", r["neighbour_ns"] / 1000, "µs")
    r = numbers("crash", "build/computer/waiter.elf", 20000)
    put("crash: calls that divided by zero", r["crashed"], "")
    put("crash: wrong answers among the others", r["wrong"], "")
    put("crash: virtual machines and processors made", r["machines"] + r["processors"], "")
    put("crash: one call that crashes", r["crash_ns"] / 1000, "µs")
    put("crash: one call beside them", r["neighbour_ns"] / 1000, "µs")


def server(folder, image, calls, action, version=VERSIONS[-1], **settings):
    env = dict(os.environ, LOOP=str(calls), LOOP_CALL=action, LOG=folder + "/log", DB=folder + "/db", HOURS="100", FROZEN_ACTOR_CALLS="1000000", FROZEN_ACTOR_BYTES="100000000000")
    env.update(settings)
    return subprocess.Popen([version[0] + "/everypoint", f"{version[1]}/{image}.elf"], env=env, stdout=subprocess.DEVNULL, stderr=open(folder + "/said", "w"))


def held(image, calls, action, examples):
    """The server with the stand-in for Rivet, and `calls` calls that all wait: what they take by our count, by the allocator's and by the system's."""
    folder = tempfile.mkdtemp()
    try:
        p = server(folder, image, calls, action, LOOP_OPEN="1", HELD="1", DURABLE="1", FROZEN_EXAMPLES=str(examples))
        p.wait(timeout=300)
        said = open(folder + "/said").read()
        log = open(folder + "/log").read()
        lines = [tuple(map(int, m)) for m in re.findall(r"held (\d+) calls, (\d+) bytes, process (\d+), in use (\d+)", log)]
        full = next((l for l in lines if l[0] == calls), None)
        if p.returncode or not full or "looped" not in log or " 0 failed" not in log: raise SystemExit(f"held {image} {action[:12]}: {said[-500:]}{log[-500:]}")
        return full[1] / calls, (full[3] - lines[0][3]) / calls, (full[2] - lines[0][2]) / calls
    finally: shutil.rmtree(folder)


def memory():
    for text, action in (("short", SHORT), ("200 letters", LONG)):
        for examples in (0, 8):
            for kind in KINDS:
                ours, _, _ = held(kind, 1000, action, examples)
                put(f"a stopped call, {text}, FROZEN_EXAMPLES={examples}, {KINDS[kind]}", ours, "bytes")
    for text, action in (("short", SHORT), ("200 letters", LONG)):
        for examples in (0, 8):
            ours, used, process = held("waiter", 20000 if examples and text == "short" else 5000, action, examples)
            for name, v in (("counted", ours), ("allocated", used), ("the whole process grew by", process)):
                put(f"many stopped calls, {text}, FROZEN_EXAMPLES={examples}, each: {name}", v, "bytes")
            put(f"stopped calls in 1 GB, {text}, FROZEN_EXAMPLES={examples}", 1e9 / process, "calls")


def together(processes, calls, saved, version):
    """All processes begin at the same moment. Every one has an actor and a database (in memory) of its own."""
    folder = tempfile.mkdtemp()
    p = None
    try:
        settings = dict(DB=":memory:", DURABLE=str(saved), FROZEN_PROCESSES=str(processes), LOOP_AT=str(int(time.time() * 1000) + 700))
        p = server(folder, "waiter", calls, "increment:0x81a166616d6f756e7401", version, ACTOR="counter", **settings)
        end, logs = time.time() + 120, []
        while time.time() < end:
            logs = [open(f"{folder}/{f}").read() for f in os.listdir(folder) if f.startswith("log")]
            done = [l for l in logs if "looped" in l]
            if len(done) == processes: break
            time.sleep(0.05)
        else: raise SystemExit(f"many {processes}: {len(done)} of {processes} finished")
        times = [re.search(r"looped (\d+) calls in (\d+) ns, (\d+) failed", l) for l in logs]
        if any(int(t[3]) for t in times): raise SystemExit("calls failed")
        each = [int(t[1]) * 1e9 / int(t[2]) for t in times]
        return sum(each), min(each), max(each)
    finally:
        if p:
            if p.poll() is None: p.send_signal(signal.SIGTERM)
            p.wait(timeout=100)
        shutil.rmtree(folder)


def many():
    for saved in (0, 1):
        for processes in COUNTS:
            for version in VERSIONS:
                total, least, most = together(processes, 20000 if saved else 40000, saved, version)
                name = f"{version[2]}calls a second, {'saved' if saved else 'not saved'}, {processes} process{'es' * (processes > 1)}"
                put(name, total, "calls/s"), put(name + ", the slowest one", least, "calls/s")


def side():
    """Only the computers, without the server: which step gets slower when more processes run, beside plain arithmetic."""
    for n in COUNTS:
        with ThreadPoolExecutor(n) as pool:
            r = list(pool.map(lambda _: numbers("increment", "build/computer/waiter.elf", 50000), range(n)))
            plain = list(pool.map(lambda _: numbers("spin", "-", 400), range(n)))
        mean = lambda key: statistics.mean(x[key] for x in r) / 1000
        put(f"side by side, {n}: one increment", mean("all_ns"), "µs")
        put(f"side by side, {n}: the program's own work", mean("guest_ns"), "µs")
        put(f"side by side, {n}: the rest", mean("all_ns") - mean("guest_ns"), "µs")
        put(f"side by side, {n}: computers alone", sum(1e9 / x["all_ns"] for x in r), "calls/s")
        put(f"side by side, {n}: plain arithmetic", sum(400e9 / x["spin_ns"] for x in plain), "steps/µs")


if __name__ == "__main__":
    words = sys.argv[1:]
    rounds = int(words.pop(0)) if words and words[0].isdigit() else 5
    parts = [make, call, crash, memory, many, side]
    chosen = [p for p in parts if not words or p.__name__ in words]
    model = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    print(f"{model}, macOS {platform.mac_ver()[0]}, load {os.getloadavg()[0]:.1f}, {time.strftime('%Y-%m-%d')}, {rounds} rounds", flush=True)
    took = collections.Counter()
    for _ in range(rounds):
        for part in chosen:
            t = time.time()
            part()
            took[part.__name__] += time.time() - t
    os.makedirs("build/computer", exist_ok=True)
    json.dump({"machine": model, "rounds": rounds, "rows": rows, "loads": loads, "units": units}, open("build/computer/measured.json", "w"), indent=1)
    for name, v in rows.items():
        digits = 0 if statistics.median(v) >= 1000 or all(x == int(x) for x in v) else 1 if statistics.median(v) >= 100 else 2
        print(f"{name:<75} {statistics.median(v):>12,.{digits}f} {units[name]:<8} {min(v):>12,.{digits}f} to {max(v):<12,.{digits}f} load {min(loads[name]):.1f} to {max(loads[name]):.1f}")
    print("took " + ", ".join(f"{k} {v:.0f} s" for k, v in took.items()))
