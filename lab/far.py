#!/usr/bin/env python3
"""A lab server on another machine. The engine and the driver are on one machine, `far.py` runs on the other:

  LAB_BIN=server LAB_IMAGE=image.elf python3 lab/far.py NAME [HOST:PORT]     (default 127.0.0.1:7610, the driver, usually through a tunnel)

It connects to the driver and runs one program only, LAB_BIN with LAB_IMAGE, with the settings that the driver may give. It sends back every line the
server writes. When the driver goes away it kills what it started and waits for the next one. The engine must be reachable on this machine under
the port that it has on the driver's machine. In the driver: `far = Far(port); await far.machine(limit)`, then `far.server(l, "A", ...)` in the place
of `lab.Server(l, "A", ...)`. With `told=True` the other machine, which started the process and gets its exit code from the system, tells the engine
that it has ended (told.py), and what it said is in the history as `keeper`. If the connection to the driver breaks, the other machine kills its
servers, and that is told to the engine too: they have really ended. (Of several at once nothing is told, as always.) The driver hears none of it.
Times of the other machine are turned into the driver's; how well that is known is in `far.known_ns`."""
import asyncio, json, os, platform, signal, socket, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lab, told
ALLOWED = ("LAB_", "FROZEN_", "RIVET_ENDPOINT", "RIVET_TOKEN", "RIVET_POOL", "DURABLE")
SIGNALS = {s.name: s for s in (signal.SIGKILL, signal.SIGSTOP, signal.SIGCONT, signal.SIGTERM)}


class Line:
    """One JSON object per line in both directions."""
    def __init__(self, s): self.s, self.lock, self.f = s, threading.Lock(), s.makefile()
    def tell(self, **m):
        try:
            with self.lock: self.s.sendall((json.dumps(m) + "\n").encode())
        except OSError: pass    # the reader notices it


# ---- the other machine
def one_driver(name, where):
    host, port = where.rsplit(":", 1); s = socket.create_connection((host, int(port)), 20); s.settimeout(60); c = Line(s); mine = {}; met = False
    c.tell(name=name, system=platform.system(), image=lab.sha(lab.IMAGE), server=lab.sha(lab.SERVER))
    def follow(n, p, log, notice):
        with open(log) as f:
            rest, ended = "", False
            while True:
                rest += f.read(); *whole, rest = rest.split("\n")
                for l in whole: c.tell(id=n, line=json.loads(l))
                if ended: break
                ended = p.poll() is not None    # and then once more for the last lines
                if not ended: time.sleep(0.005)
        if notice: threading.Thread(target=lambda: c.tell(id=n, keeper=notice.ended(p.returncode)), daemon=True).start()
        c.tell(id=n, gone=p.returncode)
    try:
        with tempfile.TemporaryDirectory() as d:
            for m in map(json.loads, c.f):
                if not met: met = True; print(f"{name}: the driver answers", flush=True)
                if "ping" in m: c.tell(pong=m["ping"], mono=lab.now(), wall=time.time_ns())
                elif "start" in m:
                    n = m["start"]; log = f"{d}/{n}.jsonl"; open(log, "w").close()
                    env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "LAB_", "FROZEN_"))} | {k: str(v) for k, v in m["env"].items() if k.startswith(ALLOWED)}
                    env |= dict(LAB_LOG=log, LAB_GO=f"{d}/{n}.go")
                    notice = told.Told(env) if m.get("told") else None
                    if len(mine) == 20: raise ValueError("a driver that wants more than 20 servers")
                    mine[n] = p = subprocess.Popen([lab.SERVER, lab.IMAGE], env=env, cwd=d, stdout=open(f"far-{name}.log", "a"), stderr=subprocess.STDOUT)
                    if notice: notice.follow(p)
                    c.tell(id=n, pid=p.pid); threading.Thread(target=follow, args=(n, p, log, notice), daemon=True).start()
                elif m.get("signal") in SIGNALS and m.get("id") in mine and mine[m["id"]].poll() is None: mine[m["id"]].send_signal(SIGNALS[m["signal"]])
                elif "go" in m and m["go"] in mine: open(f"{d}/{m['go']}.go", "w").close()
    finally:
        for p in mine.values():
            if p.poll() is None: p.kill(); p.wait()
        s.close()
    return met


def main(name, where="127.0.0.1:7610"):
    said = False
    while True:
        try: met = one_driver(name, where)
        except (OSError, ValueError): met = False
        if met or not said: print(f"{name}: waiting for a driver on {where}", flush=True); said = True
        time.sleep(1)


# ---- the driver
class Process:
    """What lab.Server needs of a process. The reader is a thread, so `wait` may block the driver."""
    def __init__(self, far, n): self.far, self.n, self.returncode, self.pid, self.over = far, n, None, 0, threading.Event()
    def poll(self): return self.returncode
    def send_signal(self, s): self.far.c.tell(id=self.n, signal=signal.Signals(s).name)
    def kill(self): self.send_signal(signal.SIGKILL)
    def terminate(self): self.send_signal(signal.SIGTERM)
    def wait(self, limit=30):
        if not self.over.wait(limit): raise subprocess.TimeoutExpired(self.n, limit)
        return self.returncode


class FarServer(lab.Server):
    def __init__(self, far, l, name, image=None, binary=None, told=False, **more):
        if image or binary: raise ValueError("the other machine has one program")
        self.lab, self.name, self.pool, self.far, self.go = l, name, l.name, far, None; n = f"{l.name}.{name}"
        self.p = far.runs[n] = Process(far, n); self.p.path, self.p.h, self.p.name = l.h.path, l.h, name
        env = lab.settings(l, name, "", **more); far.c.tell(start=n, told=told, env={k: v for k, v in env.items() if k.startswith(ALLOWED) and k not in ("LAB_LOG", "LAB_GO")})
        l.servers.append(self); l.h.write("started", server=name, settings=more, pool=l.name, machine=far.hello)
    def fault(self, what):
        if what != "go": return super().fault(what)
        self.lab.h.write("fault", fault=what, server=self.name); self.far.c.tell(go=self.p.n)


class Far:
    def __init__(self, port):
        self.listen = socket.create_server(("127.0.0.1", port)); self.hello, self.runs, self.pongs, self.c, self.lost = None, {}, [], None, False
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        while True:
            try: s, _ = self.listen.accept()
            except OSError: return
            c = Line(s)
            try: hello = json.loads(c.f.readline())
            except (OSError, ValueError): continue
            if self.c: s.close(); continue    # one machine
            self.c, self.hello = c, hello; threading.Thread(target=self.read, daemon=True).start(); threading.Thread(target=self.ping, daemon=True).start()

    def ping(self):
        while not self.lost: self.c.tell(ping=lab.now()); time.sleep(0.05 if len(self.pongs) < 30 else 2)

    def read(self):
        try:
            for m in map(json.loads, self.c.f):
                if "pong" in m:
                    t = lab.now(); self.pongs.append(((t - m["pong"]) // 2, (t + m["pong"]) // 2 - m["mono"], time.time_ns() - (t - m["pong"]) // 2 - m["wall"]))
                    continue
                p = self.runs[m["id"]]
                if "pid" in m: p.pid = m["pid"]
                elif "line" in m:
                    l = m["line"]; _, mono, wall = min(self.pongs); l["mono_ns"] += mono; l["wall_ns"] += wall
                    with open(p.path, "a") as f: f.write(json.dumps(l) + "\n")
                elif "keeper" in m: p.h.write("keeper", server=p.name, said=m["keeper"])
                elif "gone" in m: p.returncode = m["gone"]; p.over.set()
        except (OSError, ValueError): pass
        self.lost = True
        for p in self.runs.values():
            if p.returncode is None: p.returncode = "lost"; p.over.set()    # no exit code: a test that asks for one fails

    @property
    def known_ns(self): return min(self.pongs)[0]

    async def machine(self, limit=60):
        end = time.time() + limit
        while len(self.pongs) < 30:
            if time.time() > end: raise SystemExit("the other machine did not come")
            await asyncio.sleep(0.05)
        if self.hello["image"] != lab.sha(lab.IMAGE): raise SystemExit("the other machine has another program (LAB_IMAGE)")
        return self

    def server(self, l, name, **more): return FarServer(self, l, name, **more)
    def close(self):
        try: self.listen.shutdown(socket.SHUT_RDWR)    # or, on Linux, the thread that accepts keeps the port
        except OSError: pass
        self.listen.close()
        if self.c: self.c.s.shutdown(socket.SHUT_RDWR)


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3: sys.exit(__doc__)
    try: main(*sys.argv[1:])
    except KeyboardInterrupt: pass
