#!/usr/bin/env python3
"""On a real engine: do saved calls go on after their server died, when nobody visits their actors?

usage: unvisited.py [SERVER [ACTORS]]     needs an engine on port 6420 (start-engine.sh) and build/bin/SERVER
One order per actor, with a wait of 5 s. The server is killed during the waits and started again, and nobody asks for
anything until its log says that all calls have ended. Exits with 1 if they have not after 90 s.
"""
import http.client, json, os, re, subprocess, sys, threading, time

server, actors = (sys.argv[1:] + ["server"])[0], int((sys.argv[2:] + ["4"])[0]); run = str(int(time.time() * 1000)); WAIT = 5000
env = dict(os.environ, RIVET_ENDPOINT="http://127.0.0.1:6420", RIVET_TOKEN="default", RIVET_POOL=server, DURABLE="1", FROZEN_WAKE_MS=os.environ.get("FROZEN_WAKE_MS", "10000"))


def call(actor, action, *args):
    c = http.client.HTTPConnection("127.0.0.1", 6420, timeout=30)
    c.request("POST", f"/gateway/waiter/action/{action}?rvt-namespace=default&rvt-method=getOrCreate&rvt-key=quiet-{run}-{actor}&rvt-pool={server}",
              json.dumps({"args": args}), {"x-rivet-token": "default", "Content-Type": "application/json"})
    return json.loads(c.getresponse().read())


def order(actor):
    try: call(actor, "order", {"text": "x", "wait_ms": WAIT})
    except Exception: pass # its server dies


def start(log): return subprocess.Popen(["./build/bin/" + server], env=env, stdout=log, stderr=log)


os.chdir(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))); os.makedirs("build/logs", exist_ok=True)


def main():
    with open("build/logs/unvisited-1.log", "wb") as one, open("build/logs/unvisited-2.log", "wb") as two:
        p = start(one); time.sleep(3)
        for a in range(actors): threading.Thread(target=order, args=(a,), daemon=True).start()
        time.sleep(3.5); p.kill(); p.wait(); killed = time.time(); p = start(two)
        try:
            ended = resumed = 0
            while time.time() < killed + 90 and ended < actors:
                time.sleep(0.5); log = open("build/logs/unvisited-2.log").read()
                ended = max([int(n) for n in re.findall(r"(\d+) done", log)] or [0]); resumed = max([int(n) for n in re.findall(r"(\d+) continued", log)] or [0])
            took = time.time() - killed; totals = [call(a, "check")["output"] for a in range(actors)]
        finally: p.terminate(); p.wait(10)
    sums = {k: sum(t[k] for t in totals) for k in ("started", "finished", "twice")}
    good = resumed == ended == actors and sums == {"started": actors, "finished": actors, "twice": 0}
    print(f"{'ok ' if good else 'BAD'} {resumed} of {actors} calls continued and {ended} ended without a visit, {took:.0f} s after the kill. Then: {sums}")
    sys.exit(not good)


if __name__ == "__main__": main()
