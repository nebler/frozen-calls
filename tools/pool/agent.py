#!/usr/bin/env python3
"""One machine of the test. agent.py NAME [HOST:PORT]   (default 127.0.0.1:7610, the driver, directly or through a tunnel)

Connects to pool.py and does what it says with one program only, build/bin/server-journal: start it, stop it (kill -9),
pause it, let it go on. Sends back each line of its history. Ctrl+C, or the end of the driver, stops everything it started."""
import json, os, platform, signal, socket, subprocess, sys, threading
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SERVER = os.environ.get("SERVER", ROOT + "/build/bin/server-journal")
IMAGE = os.environ.get("IMAGE", ROOT + "/build/move/waiter.elf")
SETTINGS = {"POOL_RUN", "POOL_SEED", "POOL_KILL", "RIVET_POOL"}
HOW = {"stop": signal.SIGKILL, "pause": signal.SIGSTOP, "heal": signal.SIGCONT}


def main(name, where="127.0.0.1:7610"):
    for f in (SERVER, IMAGE, IMAGE + ".map"):
        if not os.path.exists(f): sys.exit(f"missing: {f}")
    host, port = where.rsplit(":", 1)
    s = socket.create_connection((host, int(port)), 20); s.settimeout(None)
    lock, running = threading.Lock(), {}
    os.makedirs(ROOT + "/build/logs", exist_ok=True)

    def tell(**m):
        with lock: s.sendall((json.dumps(m) + "\n").encode())

    def follow(server, p, r):
        with os.fdopen(r) as f:
            for line in f: tell(line=json.loads(line))
        tell(gone=server, code=p.wait()); running.pop(server, None)

    def log(server, p):
        with open(f"{ROOT}/build/logs/pool-{server}.log", "w") as f:
            for line in p.stderr:
                f.write(line); f.flush()
                if line.startswith("one: serving"): tell(ready=server)  # Rivet's library says it is registered

    tell(name=name, system=platform.system(), machine=platform.machine(), release=platform.release())
    print(f"{name}: connected to {where}", flush=True)
    try:
        for m in map(json.loads, s.makefile()):
            if "start" in m:
                r, w = os.pipe()
                env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "POOL_"))}
                env |= {k: str(v) for k, v in m["env"].items() if k in SETTINGS}
                env |= dict(DURABLE="1", POOL_SERVER=m["start"], RIVET_ENDPOINT=f"http://127.0.0.1:{int(m['engine'])}", RIVET_TOKEN="default")
                # The history goes to descriptor 3 of the server.
                p = subprocess.Popen(["/bin/sh", "-c", f'exec "$0" "$1" 3>&{w} {w}>&-' if w != 3 else 'exec "$0" "$1"', SERVER, IMAGE], env=env, pass_fds=[w],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
                os.close(w); running[m["start"]] = p
                threading.Thread(target=log, args=(m["start"], p), daemon=True).start()
                threading.Thread(target=follow, args=(m["start"], p, r), daemon=True).start()
            elif m.get("do") in HOW and m.get("server") in running: running[m["server"]].send_signal(HOW[m["do"]])
            elif "bye" in m: print(m["bye"], flush=True); break
    except KeyboardInterrupt: pass
    finally:
        for p in list(running.values()): p.kill()


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3: sys.exit(__doc__)
    main(*sys.argv[1:])
