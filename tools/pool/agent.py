#!/usr/bin/env python3
"""One machine of the test. agent.py NAME [HOST:PORT]   (default 127.0.0.1:7610, the driver, directly or through a tunnel)

Connects to pool.py and does what it says with one program only, build/bin/server-journal: start it, stop it (kill -9),
pause it, let it go on, tell it to leave (SIGTERM). Sends back each line of its history. When there is no driver, or a test is
over, it stops everything it started and waits for the next driver, as long as it takes. Ctrl+C ends it."""
import hashlib, json, os, platform, signal, socket, subprocess, sys, threading, time
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.environ.get("SERVER", ROOT + "/build/bin/server-journal")
IMAGE = os.environ.get("IMAGE", ROOT + "/build/move/waiter.elf")
SETTINGS = {"POOL_RUN", "POOL_SEED", "POOL_KILL", "POOL_STOP", "RIVET_POOL", "FROZEN_WAKE_MS", "FROZEN_FRAMES"}
HOW = {"stop": signal.SIGKILL, "pause": signal.SIGSTOP, "heal": signal.SIGCONT, "drain": signal.SIGTERM}


def one_test(name, where):
    """Returns why it ended. A tunnel accepts connections even when nobody is behind it, so only a word from the driver counts."""
    host, port = where.rsplit(":", 1)
    s = socket.create_connection((host, int(port)), 20); s.settimeout(90)  # the driver says something every 20 s
    lock, running = threading.Lock(), {}

    def tell(**m):
        try:
            with lock: s.sendall((json.dumps(m) + "\n").encode())
        except OSError: pass  # the loop below notices it

    def follow(server, p, r):
        with os.fdopen(r) as f:
            for line in f: tell(line=json.loads(line))
        tell(gone=server, code=p.wait()); running.pop(server, None)

    def log(server, p):
        with open(f"{ROOT}/build/logs/pool-{server}.log", "w") as f:
            for line in p.stderr:
                f.write(line); f.flush()
                if line.startswith("one: serving"): tell(ready=server)  # Rivet's library says it is registered

    tell(name=name, system=platform.system(), machine=platform.machine(), release=platform.release(), image=hashlib.sha256(open(IMAGE, "rb").read()).hexdigest()[:16])
    met = False
    try:
        for m in map(json.loads, s.makefile()):
            if not met: met = True; print(f"{name}: the driver answers", flush=True)
            if "ping" in m: tell(pong=m["ping"], wall=time.time_ns())
            elif "start" in m:
                r, w = os.pipe()
                env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "POOL_"))}
                env |= {k: str(v) for k, v in m["env"].items() if k in SETTINGS}
                env |= dict(DURABLE="1", POOL_SERVER=m["start"], RIVET_ENDPOINT=f"http://127.0.0.1:{int(m['engine'])}", RIVET_TOKEN="default")
                env["POOL_OUT"] = str(w)
                p = subprocess.Popen([SERVER, IMAGE], env=env, pass_fds=[w],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                os.close(w); running[m["start"]] = p
                threading.Thread(target=log, args=(m["start"], p), daemon=True).start()
                threading.Thread(target=follow, args=(m["start"], p, r), daemon=True).start()
            elif m.get("do") in HOW and m.get("server") in running: running[m["server"]].send_signal(HOW[m["do"]])
            elif "bye" in m: return m["bye"]
        return "the driver is gone" if met else None
    finally:
        for p in list(running.values()): p.kill()
        s.close()


def main(name, where="127.0.0.1:7610"):
    for f in (SERVER, IMAGE, IMAGE + ".map"):
        if not os.path.exists(f): sys.exit(f"missing: {f}")
    os.makedirs(ROOT + "/build/logs", exist_ok=True)
    said = False
    while True:
        try: why = one_test(name, where)
        except (OSError, ValueError): why = None  # ValueError: the connection was cut in the middle of a line
        if why: print(f"{name}: {why}", flush=True); said = False
        if not said: print(f"{name}: waiting for a driver on {where}", flush=True); said = True
        time.sleep(3)


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3: sys.exit(__doc__)
    try: main(*sys.argv[1:])
    except KeyboardInterrupt: pass
