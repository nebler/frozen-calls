#!/usr/bin/env python3
"""On a real engine: deploys while calls wait. Do they finish on the new server, on their old image, when the old server is gone?

usage: deploy.py [SERVER [ACTORS]]     needs an engine on port 6420 (start-engine.sh), build/bin/SERVER and the images of build.sh
Each actor gets one call `tale:9000` on build A; it waits twice for 9 s. Then the server of build B starts, that of A is told to
leave (every second round: is killed), and B is replaced by C in the same way. The servers share a folder of images and nothing
else. Nobody asks for anything until all calls have ended. Exits with 1 if a call is lost, repeated, or went on in another
build. `deploy.py SERVER ACTORS alone` is the control: without the folder no old call may end.
"""
import http.client, json, os, re, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor

server, actors, alone = (sys.argv[1:] + ["server"])[0], int((sys.argv[2:] + ["4"])[0]), "alone" in sys.argv[3:]
os.chdir(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))); os.makedirs("build/logs", exist_ok=True)
WAIT = 9000
WANT = {"A": ["A0 9000", "A1 16", "A2 167"], "B": ["B0 9000", f"B1 {300 * 9000 + 299 * 150}", f"B2 {300 * 9000 + 299 * 150 + 9299}"]} # 9000 % 7 == 5


def call(key, action, text, timeout=60):
    c = http.client.HTTPConnection("127.0.0.1", 6420, timeout=timeout)
    c.request("POST", f"/gateway/probe/action/{action}?rvt-namespace=default&rvt-method=getOrCreate&rvt-key={key}&rvt-pool={server}",
              json.dumps({"args": [text]}), {"x-rivet-token": "default", "Content-Type": "application/json"})
    return json.loads(c.getresponse().read())


def begin(key):
    try: call(key, "tale", str(WAIT))
    except Exception: pass # its server goes away


def round_(killed):
    run = f"deploy-{int(time.time() * 1000)}"; logs = {b: f"build/logs/deploy-{'killed' if killed else 'left'}-{b}.log" for b in "ABC"}
    with tempfile.TemporaryDirectory() as store:
        def start(build, version):
            env = dict(os.environ, RIVET_ENDPOINT="http://127.0.0.1:6420", RIVET_TOKEN="default", RIVET_POOL=server, RIVET_ENVOY_VERSION=str(version), DURABLE="1", FROZEN_WAKE_MS="10000")
            if not alone: env["FROZEN_IMAGES"] = store
            log = open(logs[build], "wb")
            return subprocess.Popen(["./build/bin/" + server, "build/images/probe" + {"A": "", "B": "-b", "C": "-c"}[build] + ".elf"], env=env, stdout=log, stderr=log)
        def go(p):
            p.kill() if killed else p.terminate()
            p.wait(60)
        servers = [start("A", 1)]; time.sleep(3)
        try:
            for a in range(actors): threading.Thread(target=begin, args=(f"{run}-A{a}",), daemon=True).start()
            time.sleep(2); servers.append(start("B", 2)); time.sleep(3)
            for a in range(actors): threading.Thread(target=begin, args=(f"{run}-B{a}",), daemon=True).start()
            time.sleep(1.5); go(servers[0]); servers.append(start("C", 3)); time.sleep(3); go(servers[1]); t = time.time()
            done = lambda: max([int(n) for n in re.findall(r"(\d+) done", open(logs["C"]).read())] or [0])
            while time.time() < t + (30 if alone else 90) and "C" in logs and done() < 2 * actors: time.sleep(0.5)
            took = time.time() - t; ended = done(); time.sleep(1)
            told = {(b, a): call(f"{run}-{b}{a}", "told", "0")["output"].split(",") for b in "AB" for a in range(actors)}
        finally:
            for p in servers:
                if p.poll() is None: p.kill()
    text = open(logs["C"]).read(); loaded = text.count("loaded image"); right = sum(lines == WANT[b] for (b, _), lines in told.items())
    good = right == 2 * actors and loaded >= 1 and ended <= 2 * actors if not alone else right == 0 and "other_build" in text
    print(f"{'ok ' if good else 'BAD'} old servers {'killed' if killed else 'told to leave'}{', no store' if alone else ''}: {right} of {2 * actors} calls of A and B ended as in their own build; "
          f"C continued {ended} and loaded {loaded} old images, {took:.0f} s after B went" + ("" if good else f"\n    {told}"))
    return good


if __name__ == "__main__": sys.exit(not all([round_(False), round_(True)][:1 if alone else 2]))
