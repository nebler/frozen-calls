#!/usr/bin/env python3
"""On a real engine: calls of split code, saved as frames or as memory. Do they finish on another server when theirs is gone?

usage: split.py [SERVER [ACTORS]]     needs an engine on port 6420 (start-engine.sh), build/bin/SERVER, build/images/split.elf
and order.elf (docs/frames.md says why they are not in this repository; without one its rounds are skipped).
Each actor gets one call. `split:9000` of the test actor writes, waits for 9 s, writes and waits again. `order` of an actor
written in Blood writes, waits for 14 s, reads and writes; it is a frame only while it waits. In the first wait the server
goes. (When it is told to leave, 10 s of an order's wait are left: with less than FROZEN_FINISH_MS it would finish the call
itself.) Another server with the same image starts, and nobody asks for anything until all calls have ended. Exits with 1 if
a call is lost or repeated, ends with a wrong result, or was not saved in the way that was asked for. The test actor can look
at its rows; for `order` the server's own report of its saves has to do.
"""
import http.client, json, os, re, secrets, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

SERVER, ACTORS = (sys.argv[1:] + ["server"])[0], int((sys.argv[2:] + ["4"])[0])
os.chdir(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))); os.makedirs("build/logs", exist_ok=True)
WANT = ["S9000 1", "S9000 3", "S9000 = 9024"]


def call(pool, key, action, arg, actor="probe"):
    c = http.client.HTTPConnection("127.0.0.1", 6420, timeout=60)
    c.request("POST", f"/gateway/{actor}/action/{action}?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={key}&rvt-pool={pool}",
              json.dumps({"args": [arg]}), {"x-rivet-token": "default", "Content-Type": "application/json"})
    return json.loads(c.getresponse().read())


def begin(*a):
    try: call(*a)
    except Exception: pass # its server goes away


def round_(program, name, killed, **settings):
    pool = "f-" + name.replace(" ", "-"); run = f"{pool}-{int(time.time() * 1000)}"; keys = [f"{run}-{a}" for a in range(ACTORS)]; logs = [f"build/logs/{pool}-{i}.log" for i in (1, 2)]
    def start(i):
        env = dict(os.environ, RIVET_ENDPOINT="http://127.0.0.1:6420", RIVET_TOKEN="default", RIVET_POOL=pool, RIVET_ENVOY_VERSION=str(i + 1), DURABLE="1", FROZEN_WAKE_MS="10000", **settings)
        log = open(logs[i], "wb"); return subprocess.Popen(["./build/bin/" + SERVER, f"build/images/{program}.elf"], env=env, stdout=log, stderr=log)
    servers = [start(0)]; time.sleep(3); told = []
    try:
        for k in keys: threading.Thread(target=begin, args=(pool, k, *(("split", "9000") if program == "split" else ("order", {"text": "tea", "wait_ms": 14000}, "waiter"))), daemon=True).start()
        time.sleep(4); rows = [call(pool, k, "kinds", "0").get("output") for k in keys] if program == "split" else re.findall(r"(\d+) saves of (\d+) bytes", open(logs[0]).read())[-1:]
        servers[0].kill() if killed else servers[0].terminate()
        servers[0].wait(60); servers.append(start(1)); t = time.time()
        done = lambda: max([int(n) for n in re.findall(r"(\d+) done", open(logs[1]).read())] or [0])
        while time.time() < t + 80 and done() < ACTORS: time.sleep(0.5)
        took, ended = time.time() - t, done(); time.sleep(1)
        told = [call(pool, k, "told", "0")["output"].split(",") for k in keys] if program == "split" else [call(pool, k, "check", {}, "waiter").get("output") for k in keys]
    finally:
        for p in servers:
            if p.poll() is None: p.kill()
    form = ("06" if "FROZEN_KEY" in settings else "05") + "00" + ("01" if settings["FROZEN_FRAMES"] == "1" else "00") + "00"
    right = sum(l == (WANT if program == "split" else dict(started=1, finished=1, twice=0)) for l in told)
    if program == "split": kinds = sum(bool(r) and re.fullmatch(form + r" \d+", r) is not None for r in rows)
    else: # each has saved its insert, always as memory, and its wait: 5.6 KB and 0.2 or 5 KB on average
        saves, size = map(int, (rows or [(0, 0)])[0]); kinds = ACTORS * (saves == 2 * ACTORS and (size < 3500) == (settings["FROZEN_FRAMES"] == "1"))
    good = right == kinds == ACTORS <= ended
    print(f"{'ok ' if good else 'BAD'} {name}: {right} of {ACTORS} calls right, {kinds} saved as asked, {ended} finished by the next server {took:.0f} s after the first one went; rows {sorted(set(map(str, rows)))}" + ("" if good else f"\n    {told}"), flush=True)
    return good


if __name__ == "__main__":
    F = dict(FROZEN_FRAMES="1"); rounds = [(p, f"{p} {name}", killed, settings) for p in ("split", "order") if os.path.exists(f"build/images/{p}.elf") for name, killed, settings in
        (("frames killed", True, F), ("frames left", False, F), ("sealed frames killed", True, dict(F, FROZEN_KEY=secrets.token_hex(32))), ("memory killed", True, dict(FROZEN_FRAMES="0")))]
    if not rounds: sys.exit(print("skipped: no frame program"))
    with ThreadPoolExecutor(4) as pool: sys.exit(not all(list(pool.map(lambda r: round_(r[0], r[1], r[2], **r[3]), rounds))))
