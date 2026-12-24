"""The parts of a run on Rivet's real engine: an engine of our own, servers that can be stopped and paused, callers, one history.

Every line of the history is one JSON object (docs/contract.md, section 6). The driver writes what callers sent and heard and
the faults, each server writes what it did (lab/shim.c), and at the end the driver copies in the actors' journals and tables.
"""
import asyncio, hashlib, json, os, shutil, signal, socket, subprocess, time, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.environ.get("FC_BUILD", ROOT + "/build")
IMAGE = next((p for p in (ROOT + "/build/images/waiter.elf", BUILD + "/images/waiter.elf") if os.path.exists(p)), "")    # must be linked from this checkout's runner/
ENGINE = os.environ.get("RIVET_ENGINE", os.path.expanduser("~/.rivetkit/engine/v3/3.1.4/rivet-engine-aarch64-apple-darwin"))
now = lambda: time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def out(cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as e: return f"unknown ({type(e).__name__})"


def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]


class History:
    def __init__(self, folder, name):
        self.path, self.run, self.seq = f"{folder}/{name}.jsonl", name, 0
        open(self.path, "w").close()
        self.write("run", versions=dict(engine=out([ENGINE, "--version"]), engine_sha=sha(ENGINE), server_sha=sha(ROOT + "/build/lab/server"),
            image_sha=sha(IMAGE), kit=out(["git", "-C", BUILD + "/rivet", "rev-parse", "HEAD"]),
            repo=out(["git", "-C", ROOT, "describe", "--always", "--dirty"]), os=out(["sw_vers", "-productVersion"])))

    def write(self, event, /, writer="driver", **more):
        self.seq += 1
        line = dict(run=self.run, writer=writer, seq=self.seq, mono_ns=now(), wall_ns=time.time_ns(), event=event, **more)
        with open(self.path, "a") as f: f.write(json.dumps(line) + "\n")
        return line

    def lines(self): return [json.loads(l) for l in open(self.path)]

    async def until(self, what, limit, /, **match):
        """Waits for a line where every given field has the given value. Returns it, or None after `limit` seconds."""
        end = time.time() + limit
        while True:
            for l in self.lines():
                if l["event"] == what and all(l.get(k) == v for k, v in match.items()): return l
            if time.time() > end: return None
            await asyncio.sleep(0.05)


class Engine:
    """A Rivet engine with its own ports (three from `port`) and a data folder that is deleted at the end."""
    def __init__(self, folder, port, **pegboard):
        self.folder, self.port, self.pegboard = folder, port, pegboard

    async def start(self):
        for p in (self.port, self.port + 1, self.port + 2):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", p)) == 0: raise SystemExit(f"port {p} is in use; that is not our engine")
        for d in ("log", "objects"): os.makedirs(f"{self.folder}/depot/{d}")
        json.dump({"topology": {"datacenter_label": 1, "datacenters": {"default": {"datacenter_label": 1, "is_leader": True,
            "peer_url": f"http://127.0.0.1:{self.port + 1}", "public_url": f"http://127.0.0.1:{self.port}/"}}}}, open(self.folder + "/config.json", "w"))
        env = {k: v for k, v in os.environ.items() if not k.startswith("RIVET")}
        env |= {"RIVET__API_PEER__HOST": "127.0.0.1", "RIVET__API_PEER__PORT": str(self.port + 1), "RIVET__GUARD__HOST": "127.0.0.1",
            "RIVET__GUARD__PORT": str(self.port), "RIVET__METRICS__HOST": "127.0.0.1", "RIVET__METRICS__PORT": str(self.port + 2),
            "RIVET__OBJECT_STORAGE__PRIMARY__FILE_SYSTEM__PATH": self.folder + "/depot/objects", "RIVET__AUTH__ADMIN_TOKEN": "default",
            "RIVET__RUNTIME__FORCE_SHUTDOWN_DURATION": "10", "RIVET__RUNTIME__GUARD_SHUTDOWN_DURATION": "1", "RIVET__RUNTIME__WORKER_SHUTDOWN_DURATION": "1",
            "RIVET__STORAGE__AUTO_PROVISION_PARTITIONS": "1", "RIVET__STORAGE__BALANCING__ENABLED": "false",
            "RIVET__STORAGE__COLD_STORE__DISK_CACHE_BYTES": "0", "RIVET__STORAGE__LOG_DIRECTORY": self.folder + "/depot/log",
            "RIVET__STORAGE__LOG_SHARD__MAX_DISK_BYTES": "1073741824", "RIVET__STORAGE__STOP_TEARDOWN_MS": "2000",
            "RIVET__STORAGE__STOP_TIMEOUT_MS": "6000", "RIVET__STORAGE__WRITE_TO_COLD_AFTER_MS": "5000"}
        env |= {"RIVET__PEGBOARD__" + k.upper(): str(v) for k, v in self.pegboard.items()}
        self.p = subprocess.Popen([ENGINE, "--config", self.folder + "/config.json"], env=env, stdout=open(self.folder + "/engine.log", "w"), stderr=subprocess.STDOUT)
        for _ in range(300):
            if self.p.poll() is not None: raise SystemExit("the engine stopped: " + open(self.folder + "/engine.log").read()[-1500:])
            try:
                if (await http(self.port, "GET", "/health", limit=2))[0] == 200: return self
            except Exception: pass
            await asyncio.sleep(0.1)
        raise SystemExit("the engine did not become healthy")

    def stop(self):
        self.p.terminate()
        try: self.p.wait(15)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        shutil.rmtree(self.folder + "/depot", ignore_errors=True)


class Server:
    """One process of build/lab/server. `more` are the LAB_ settings of lab/shim.c."""
    def __init__(self, lab, name, port=0, **more):
        self.lab, self.name = lab, name
        self.go = f"{lab.folder}/{lab.name}.{name}.go"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "LAB_"))}
        env |= dict(DURABLE="1", RIVET_ENDPOINT=f"http://127.0.0.1:{port or lab.engine.port}", RIVET_TOKEN="default", RIVET_POOL=lab.name,
                    LAB_LOG=lab.h.path, LAB_SERVER=name, LAB_RUN=lab.name, LAB_GO=self.go, **more)
        self.p = subprocess.Popen([ROOT + "/build/lab/server", IMAGE], env=env, cwd=lab.folder,
                                  stdout=open(f"{lab.folder}/{lab.name}.{name}.log", "w"), stderr=subprocess.STDOUT)
        lab.servers.append(self)
        lab.h.write("started", server=name, pid=self.p.pid, settings=more)

    async def ready(self):
        if not await self.lab.h.until("registry", 20, server=self.name, what=2): raise RuntimeError(f"{self.name} did not become ready")
        return self

    def fault(self, what):    # stop: kill -9; pause: SIGSTOP; heal: SIGCONT; go: ends "stuck"
        self.lab.h.write("fault", fault=what, server=self.name)
        if what == "go": return open(self.go, "w").close()
        self.p.send_signal({"stop": signal.SIGKILL, "pause": signal.SIGSTOP, "heal": signal.SIGCONT}[what])
        if what == "stop": self.p.wait()


class Wire:
    """A network between a server and the engine that can be cut. While it is cut nothing passes and nobody is told;
    what was sent meanwhile arrives when it is healed."""
    async def start(self, lab, to):
        self.h, self.open, self.held, self.tasks = lab.h, asyncio.Event(), 0, set()
        self.open.set()
        async def pump(r, w, up):
            try:
                while d := await r.read(65536):
                    if up and not self.open.is_set(): self.held += len(d)
                    await self.open.wait()
                    w.write(d); await w.drain()
            except OSError: pass
            finally: w.close()
        async def conn(r, w):
            self.tasks.add(asyncio.current_task())
            await self.open.wait()
            try: r2, w2 = await asyncio.open_connection("127.0.0.1", to)
            except OSError: return w.close()
            await asyncio.gather(pump(r, w2, True), pump(r2, w, False))
        self.s = await asyncio.start_server(conn, "127.0.0.1", 0)
        self.port = self.s.sockets[0].getsockname()[1]
        lab.wires.append(self)
        return self
    def cut(self): self.h.write("fault", fault="split"); self.open.clear()
    def heal(self): self.h.write("fault", fault="heal", held_bytes=self.held); self.open.set()
    def close(self):
        self.s.close()
        for t in self.tasks: t.cancel()


async def http(port, method, path, body=None, limit=20):
    r, w = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), limit)
    try:
        b = b"" if body is None else json.dumps(body).encode()
        w.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nx-rivet-token: default\r\nAuthorization: Bearer default\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b)
        d = await asyncio.wait_for(r.read(), limit)
    finally: w.close()
    h, _, b = d.partition(b"\r\n\r\n")
    if not h: raise ConnectionError("no answer")
    if b"chunked" in h.lower():
        o = b""
        while b:
            n, _, b = b.partition(b"\r\n"); n = int(n, 16)
            if not n: break
            o += b[:n]; b = b[n + 2:]
        b = o
    try: b = json.loads(b)
    except ValueError: b = b.decode(errors="replace")
    return int(h.split()[1]), b


class Lab:
    """One scenario: a pool of its own on an engine, its servers, its callers and its history."""
    def __init__(self, folder, name, engine):
        self.folder, self.name, self.engine, self.servers = folder, name, engine, []
        self.wires = []
        self.h = History(folder, name)
        self.h.write("engine", settings=engine.pegboard)

    async def action(self, key, action, arg=None, limit=20):
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.name}-{key}", "rvt-pool": self.name})
        return await http(self.engine.port, "POST", f"/gateway/waiter/action/{action}?{q}", {"args": [] if arg is None else [arg]}, limit)

    async def order(self, key, number, wait_ms, action="order", limit=30):
        """A caller. `number` is its call number; it is part of the text, because the server has no call numbers yet."""
        self.h.write("sent", key=key, call=number, action=action)
        try:
            code, b = await self.action(key, action, {"text": f"#{number}#", "wait_ms": wait_ms}, limit)
            ok = isinstance(b, dict) and "output" in b
            self.h.write("heard", key=key, call=number, ok=ok, http=code, value=b["output"] if ok else b)
        except (asyncio.TimeoutError, OSError) as e: self.h.write("gave_up", key=key, call=number, why=type(e).__name__)

    async def visit(self, key, limit=60, each=5):
        """Asks the actor something until it answers. Returns when it did, in ns, or None."""
        self.h.write("visit", key=key)
        end = time.time() + limit
        while time.time() < end:
            try:
                code, b = await self.action(key, "check", limit=each)
                if isinstance(b, dict) and "output" in b:
                    return self.h.write("visit_answered", key=key, value=b["output"])["mono_ns"]
                last = b
            except (asyncio.TimeoutError, OSError) as e: last = type(e).__name__
            await asyncio.sleep(0.2)
        self.h.write("visit_failed", key=key, last=last)

    async def actors(self):
        code, b = await http(self.engine.port, "GET", "/actors?namespace=default&name=waiter&limit=100")
        return b

    async def sql(self, key, q):
        for _ in range(40):
            try:
                code, b = await self.action(key, "lab_sql", "SQL:" + q + ";;", 10)
                if isinstance(b, dict) and "output" in b: return json.loads(b["output"])
            except (asyncio.TimeoutError, OSError): b = "no answer"
            await asyncio.sleep(0.25)
        raise RuntimeError(f"cannot read {key}: {b}")

    async def collect(self, keys):
        """Copies the journals and tables into the history. This visits the actors, so it comes last."""
        for key in keys:
            t = {n: await self.sql(key, q) for n, q in dict(
                journal="SELECT pos, call, number, step, life, server, wall_ms FROM _journal ORDER BY pos",
                started="SELECT id, name FROM started ORDER BY id", finished="SELECT id, name, first FROM finished ORDER BY id",
                steps="SELECT id, name, step, total FROM steps ORDER BY id", frozen="SELECT id, due FROM _frozen").items()}
            for r in t["journal"] if isinstance(t["journal"], list) else []:
                self.h.write("commit", writer="journal", key=key, pos=r[0], row=str(r[1]), call=r[2], step=r[3], life=r[4], server=r[5], at_ms=r[6])
            self.h.write("final", key=key, tables=t)

    def close(self):
        for s in self.servers:
            if s.p.poll() is None: s.p.kill(); s.p.wait()
        for w in self.wires: w.close()
