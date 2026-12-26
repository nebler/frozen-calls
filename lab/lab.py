"""The parts of a run on Rivet's real engine: an engine of our own, servers that can be stopped and paused, callers, one history.

Every line of the history is one JSON object (docs/contract.md, section 6). The driver writes what callers sent and heard and
the faults, each server writes what it did (lab/shim.c), and at the end the driver copies in the actors' journals and tables.
"""
import asyncio, hashlib, json, os, shutil, signal, socket, subprocess, sys, time, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/tools/keeper")
import ws
BUILD = os.environ.get("FC_BUILD", ROOT + "/build")
IMAGE = os.environ.get("LAB_IMAGE") or next((p for p in (ROOT + "/build/images/waiter.elf", BUILD + "/images/waiter.elf") if os.path.exists(p)), "")    # must be linked from this checkout's runner/
ENGINE = os.environ.get("RIVET_ENGINE", os.path.expanduser("~/.rivetkit/engine/v3/3.1.4/rivet-engine-aarch64-apple-darwin"))
SERVER = os.path.abspath(os.environ.get("LAB_BIN", ROOT + "/build/lab/server"))
now = lambda: time.clock_gettime_ns(time.CLOCK_MONOTONIC_RAW)


def out(cmd):
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
    except Exception as e: return f"unknown ({type(e).__name__})"


def sha(path): return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]


class History:
    def __init__(self, folder, name):
        self.path, self.run, self.seq = f"{folder}/{name}.jsonl", name, 0
        open(self.path, "w").close()
        self.write("run", versions=dict(engine=out([ENGINE, "--version"]), engine_sha=sha(ENGINE), server_sha=sha(SERVER),
            image_sha=sha(IMAGE), kit=out(["git", "-C", BUILD + "/rivet", "rev-parse", "HEAD"]),
            repo=out(["git", "-C", ROOT, "describe", "--always", "--dirty"]), os=out(["sw_vers", "-productVersion"])))

    def write(self, event, /, writer="driver", **more):
        self.seq += 1
        line = dict(run=self.run, writer=writer, seq=self.seq, mono_ns=now(), wall_ns=time.time_ns(), event=event, **more)
        with open(self.path, "a") as f: f.write(json.dumps(line) + "\n")
        return line

    def lines(self): return [json.loads(l) for l in open(self.path) if l.endswith("\n")]    # the last one may still be on its way

    async def until(self, what, limit, /, **match):
        """Waits for a line where every given field has the given value. Returns it, or None after `limit` seconds."""
        end = time.time() + limit
        while True:
            for l in self.lines():
                if l["event"] == what and all(l.get(k) == v for k, v in match.items()): return l
            if time.time() > end: return None
            await asyncio.sleep(0.05)


TOKEN, KEY = "lab-token-4b1d77", "5e" * 31 + "a7"    # of the lab's own engines only; words that are easy to look for where they must not be


class Engine:
    """A Rivet engine with its own ports (three from `port`) and a data folder that is deleted at the end."""
    def __init__(self, folder, port, **pegboard):
        self.folder, self.port, self.pegboard, self.labs = folder, port, pegboard, []

    def config(self):
        return json.dumps({"topology": {"datacenter_label": 1, "datacenters": {"default": {"datacenter_label": 1, "is_leader": True,
            "peer_url": f"http://127.0.0.1:{self.port + 1}", "public_url": f"http://127.0.0.1:{self.port}/"}}}})

    def settings(self, folder):
        env = {"API_PEER__HOST": "127.0.0.1", "API_PEER__PORT": self.port + 1, "GUARD__HOST": "127.0.0.1", "GUARD__PORT": self.port,
            "METRICS__HOST": "127.0.0.1", "METRICS__PORT": self.port + 2, "OBJECT_STORAGE__PRIMARY__FILE_SYSTEM__PATH": folder + "/depot/objects",
            "AUTH__ADMIN_TOKEN": TOKEN, "RUNTIME__FORCE_SHUTDOWN_DURATION": 10, "RUNTIME__GUARD_SHUTDOWN_DURATION": 1,
            "RUNTIME__WORKER_SHUTDOWN_DURATION": 1, "STORAGE__AUTO_PROVISION_PARTITIONS": 1, "STORAGE__BALANCING__ENABLED": "false",
            "STORAGE__COLD_STORE__DISK_CACHE_BYTES": 0, "STORAGE__LOG_DIRECTORY": folder + "/depot/log",
            "STORAGE__LOG_SHARD__MAX_DISK_BYTES": 1073741824, "STORAGE__STOP_TEARDOWN_MS": 2000, "STORAGE__STOP_TIMEOUT_MS": 6000,
            "STORAGE__WRITE_TO_COLD_AFTER_MS": 5000}
        env |= {"PEGBOARD__" + k.upper(): v for k, v in self.pegboard.items()}
        return {"RIVET__" + k: str(v) for k, v in env.items()}

    def free(self):
        for p in (self.port, self.port + 1, self.port + 2):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", p)) == 0: raise SystemExit(f"port {p} is in use; that is not our engine")

    async def start(self):
        self.free()
        for d in ("log", "objects"): os.makedirs(f"{self.folder}/depot/{d}")
        with open(self.folder + "/config.json", "w") as f: f.write(self.config())
        env = {k: v for k, v in os.environ.items() if not k.startswith("RIVET")} | self.settings(self.folder)
        self.p = subprocess.Popen([ENGINE, "--config", self.folder + "/config.json"], env=env, stdout=open(self.folder + "/engine.log", "w"), stderr=subprocess.STDOUT)
        return await self.healthy()

    def restart(self):
        """The same engine with the same data. Our own process only."""
        self.p.terminate()
        try: self.p.wait(15)
        except subprocess.TimeoutExpired: self.p.kill(); self.p.wait()
        env = {k: v for k, v in os.environ.items() if not k.startswith("RIVET")} | self.settings(self.folder)
        self.p = subprocess.Popen([ENGINE, "--config", self.folder + "/config.json"], env=env, stdout=open(self.folder + "/engine.log", "a"), stderr=subprocess.STDOUT)

    async def healthy(self):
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


def settings(lab, name, go, port=0, pool=None, **more):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RIVET", "LAB_"))}
    env |= dict(DURABLE="1", RIVET_ENDPOINT=f"http://127.0.0.1:{port or lab.engine.port}", RIVET_TOKEN=TOKEN, FROZEN_KEY=KEY, RIVET_POOL=pool or lab.name,
                      LAB_LOG=lab.h.path, LAB_SERVER=name, LAB_RUN=lab.name, LAB_GO=go) | more
    return {k: v for k, v in env.items() if v is not None}    # None: not set


class Kept:
    """A server under tools/keeper/keeper.py. Each process of it has a name of its own in the history: `name` and its process number."""
    def __init__(self, lab, name, image=None, **more):
        self.lab, self.name, self.log = lab, name, f"{lab.folder}/{lab.name}.{name}.log"
        self.p = subprocess.Popen([sys.executable, ROOT + "/tools/keeper/keeper.py", "/bin/sh", "-c", f'LAB_SERVER={name}$$ exec "$0" "$1"', SERVER, image or IMAGE],
                                  env=settings(lab, name, f"{lab.folder}/{lab.name}.{name}.go", **more), cwd=lab.folder, stdout=open(self.log, "w"), stderr=subprocess.STDOUT)
        lab.servers.append(self)
        lab.h.write("started", server=name, pid=self.p.pid, settings=more | {"keeper": True}, image=os.path.basename(image or IMAGE), pool=lab.name)

    def lives(self): return [x["server"] for x in self.lab.h.lines() if x["event"] == "registry" and x["what"] == 2 and x["server"][:len(self.name)] == self.name and x["server"][len(self.name):].isdigit()]

    async def up(self, n=1, limit=30):
        """The name of its n-th server, once that is ready."""
        end = time.time() + limit
        while len(self.lives()) < n:
            if time.time() > end: raise RuntimeError(f"server {n} of keeper {self.name} did not become ready")
            await asyncio.sleep(0.05)
        return self.lives()[n - 1]

    def kill(self, server, keeper=False):
        self.lab.h.write("fault", fault="stop", server=server)
        if keeper: self.p.kill(); self.p.wait()
        os.kill(int(server[len(self.name):]), signal.SIGKILL)

    def orphans(self):    # what a dead keeper leaves behind; only processes that are still our server
        for pid in {x.split()[-1] for x in self.said() if x.startswith("started server ")}:
            if out(["ps", "-o", "command=", "-p", pid]).startswith(SERVER): os.kill(int(pid), signal.SIGKILL)

    def said(self): return [x[8:].strip() for x in open(self.log, errors="replace") if x.startswith("keeper: ")]


class Server:
    """One process of build/lab/server. `more` are the LAB_ settings of lab/shim.c."""
    def __init__(self, lab, name, port=0, image=None, pool=None, binary=None, **more):
        self.lab, self.name, self.pool = lab, name, pool or lab.name
        self.go = f"{lab.folder}/{lab.name}.{name}.go"
        env = settings(lab, name, self.go, port, pool, **more)
        self.p = subprocess.Popen([binary or SERVER, image or IMAGE], env=env, cwd=lab.folder,
                                  stdout=open(f"{lab.folder}/{lab.name}.{name}.log", "w"), stderr=subprocess.STDOUT)
        lab.servers.append(self)
        lab.h.write("started", server=name, pid=self.p.pid, settings=more, image=os.path.basename(image or IMAGE), pool=pool or lab.name, **({"binary": sha(binary)} if binary else {}))

    async def envoy(self):
        """What the engine lists for this server's pool. The server must be the only one in it."""
        code, b = await http(self.lab.engine.port, "GET", f"/pools/{self.pool}/nodes?namespace=default")
        return b

    async def ready(self):
        if not await self.lab.h.until("registry", 20, server=self.name, what=2): raise RuntimeError(f"{self.name} did not become ready")
        return self

    def fault(self, what):    # stop: kill -9; pause: SIGSTOP; heal: SIGCONT; go: ends "stuck"; drain: SIGTERM, "leave in good order"
        self.lab.h.write("fault", fault=what, server=self.name)
        if what == "go": return open(self.go, "w").close()
        self.p.send_signal({"stop": signal.SIGKILL, "pause": signal.SIGSTOP, "heal": signal.SIGCONT, "drain": signal.SIGTERM}[what])
        if what == "stop": self.p.wait()

    async def gone(self, limit):
        """Waits until the process has ended by itself. Its end is a line in the history."""
        try: code = await asyncio.to_thread(self.p.wait, limit)
        except subprocess.TimeoutExpired: return self.lab.h.write("still_there", server=self.name)
        return self.lab.h.write("exited", server=self.name, code=code)


class Wire:
    """A network between a server and the engine that can be cut. While it is cut nothing passes and nobody is told;
    what was sent meanwhile arrives when it is healed. With `catch` it instead holds back one message, the first WebSocket frame
    from the server to the engine that contains these bytes (or for which this function says yes); everything else passes. With `every` set to True no such message ever arrives. `let_go` sends it on, and what the engine
    then says is noted as `engine_said`. With `lose` set to True it drops every message that gives the engine an actor's new alarm;
    the server is not told, which is what happens when it dies before the message has left. `spare`: actor IDs whose alarms still pass.
    `stall` (says yes to a message): from the first alarm that it wants on, nothing more goes from the server to the engine on that connection, in the
    order in which it was said; the engine's words still arrive. `delay`: every piece waits so many seconds in both directions, a slow engine. `mute`: the engine's words are lost (break the connections before it ends). `snap` breaks the connection, and what was held is gone, as on a real network."""
    def frames(self, buf):
        """Cuts whole WebSocket frames off the front of `buf`: (bytes, content without its mask)."""
        while len(buf) >= 2:
            n, at = buf[1] & 127, 2
            if n > 125: w = 2 if n == 126 else 8; n, at = int.from_bytes(buf[2:2 + w], "big"), 2 + w
            m = buf[at:at + 4] if buf[1] & 128 else b""; at += len(m)
            if len(buf) < at + n: return
            body = bytes(buf[at:at + n]); raw = bytes(buf[:at + n]); del buf[:at + n]
            if m and n: body = (int.from_bytes(body, "big") ^ int.from_bytes((bytes(m) * (n // 4 + 1))[:n], "big")).to_bytes(n, "big")
            yield raw, body

    async def pump_frames(self, r, w, up):
        """After the greeting, which is plain HTTP, passes frame by frame. Sending is locked, because a held frame returns later."""
        buf, greeted = bytearray(), False
        try:
            while d := await r.read(65536):
                if up and not self.open.is_set(): self.held += len(d)
                await self.open.wait(); buf += d
                if not greeted:
                    if b"\r\n\r\n" not in buf: continue
                    h, _, rest = bytes(buf).partition(b"\r\n\r\n")
                    if b"upgrade: websocket" not in h.lower(): w.write(bytes(buf)); buf.clear(); continue    # an ordinary request
                    w.write(h + b"\r\n\r\n"); buf[:], greeted = rest, True
                    if not up: self.h.write("greeted")
                for raw, body in self.frames(buf):
                    if not up and self.hear:    # looks for a time of day in small messages: the engine's clock, as every server gets it
                        for i in range(len(body) - 7) if len(body) < 24 else ():
                            t = int.from_bytes(body[i:i + 8], "little")
                            if abs(t - time.time() * 1000) < 86400000: self.h.write("engine_time", ms=t, ahead_ms=round(t - time.time() * 1000, 1), size=len(body), at=i); break
                    small = up and 9 < len(body) < 200 and int.from_bytes(body[-8:], "little") - time.time() * 1000
                    if small and body[-9] == 1 and 0 < small < 20000: self.h.write("alarm_passes", size=len(body), lost=bool(self.lose) and not any(x in body for x in self.spare), tail=body[:-9].hex()[-120:])
                    if small and body[-9] == 3 and -20000 < small <= 5: self.h.write("answer_passes", held=self.stalled is w, lost=bool(self.lose_answers), ago_ms=round(-small))
                    # an event of one actor that ends in "every alarm up to this time is dealt with"
                    if small and self.lose_answers and body[-9] == 3 and -20000 < small <= 5: self.answers += 1; self.h.write("answer_lost", ago_ms=round(-small)); continue
                    # an event of one actor that ends in "there is an alarm" and its time, up to `within` ms ahead
                    if up and self.lose and not any(x in body for x in self.spare) and 9 < len(body) < 200 and body[-9] == 1 and 0 < int.from_bytes(body[-8:], "little") - time.time() * 1000 < self.within:
                        self.lost += 1; self.h.write("alarm_lost", size=len(body), in_ms=round(int.from_bytes(body[-8:], "little") - time.time() * 1000)); continue
                    if up and small and body[-9] == 1 and self.stall and not self.stalled and self.stall(body): self.stalled = w; self.h.write("stalled", held="the alarm and everything after it")
                    if up and 9 < len(body) and body[-2:] == b"\x02\x00" and any(x in body for x in self.clears):    # "this actor has no alarm any more"
                        if self.hold_clear and not self.stalled: self.stalled = w; self.h.write("stalled", held="that there is no alarm any more, and everything after it")
                        else: self.h.write("clear_passes", size=len(body), held=self.stalled is w)
                    if self.stalled is w: self.after.append(raw); continue
                    if up and self.catch and (self.every or not self.caught) and (self.catch(body) if callable(self.catch) else self.catch in body):
                        self.caught = (raw, w); self.h.write("caught", size=len(body)); continue
                    if not up and self.listen and len(body) > 8:
                        self.listen -= 1
                        self.h.write("engine_said", size=len(body), text="".join(chr(c) if 32 <= c < 127 else "." for c in body[:600]))
                    w.write(raw)
                await w.drain()
        except OSError: pass
        finally: w.close()

    def snap(self):
        self.h.write("snapped", lost_messages=len(self.after)); self.stall = None; self.stalled.close(); self.after = []

    def let_go(self):
        raw, w = self.caught
        self.h.write("let_go", size=len(raw), closed=w.is_closing())
        self.listen = 12
        if not w.is_closing(): w.write(raw)

    async def start(self, lab, to, catch=None, hear=False, frames=False):
        self.lose, self.lost, self.within, self.spare, self.every = False, 0, 20000, [], False
        self.lose_answers, self.answers = False, 0
        self.stall, self.stalled, self.after = None, None, []
        self.clears, self.hold_clear, self.delay, self.mute = [], False, 0, False
        self.catch, self.caught, self.listen, self.hear, self.passed = catch, None, 0, hear, 0
        self.h, self.open, self.held, self.tasks = lab.h, asyncio.Event(), 0, set()
        self.open.set()
        async def pump(r, w, up):
            try:
                while d := await r.read(65536):
                    self.passed += len(d)
                    if up and not self.open.is_set(): self.held += len(d)
                    await self.open.wait()
                    if self.mute and not up: continue
                    if self.delay: await asyncio.sleep(self.delay)
                    w.write(d); await w.drain()
            except OSError: pass
            finally: w.close()
        async def conn(r, w):
            self.tasks.add(asyncio.current_task())
            await self.open.wait()
            try: r2, w2 = await asyncio.open_connection("127.0.0.1", to)
            except OSError: return w.close()
            p = self.pump_frames if catch or hear or frames else pump
            await asyncio.gather(p(r, w2, True), p(r2, w, False))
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
        w.write(f"{method} {path} HTTP/1.1\r\nHost: x\r\nConnection: close\r\nx-rivet-token: {TOKEN}\r\nAuthorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\nContent-Length: {len(b)}\r\n\r\n".encode() + b)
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
        engine.labs.append(self)
        self.wires = []
        self.h = History(folder, name)
        self.h.write("engine", settings=engine.pegboard)

    async def action(self, key, action, arg=None, limit=20, pool=None, actor="waiter", number=None):    # `number`: of the caller
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.name}-{key}", "rvt-pool": pool or self.name})
        return await http(self.engine.port, "POST", f"/gateway/{actor}/action/{action}?{q}", {"args": ([] if arg is None else [arg]) + ([{"frozen_call": number, "frozen_reply": "value"}] if number else [])}, limit)

    async def order(self, key, number, wait_ms, action="order", limit=30):
        """A caller. `number` is its call number; it is part of the text, because the server has no call numbers yet."""
        asks = {"text": f"#{number}#", "wait_ms": wait_ms}
        self.h.write("sent", key=key, call=number, action=action, input=asks)
        try:
            code, b = await self.action(key, action, asks, limit)
            ok = isinstance(b, dict) and "output" in b
            self.h.write("heard", key=key, call=number, ok=ok, http=code, value=b["output"] if ok else b)
        except (asyncio.TimeoutError, OSError) as e: self.h.write("gave_up", key=key, call=number, why=type(e).__name__)

    async def numbered(self, key, number, wait_ms, limit=30, again=0):
        """A caller with a call number that the server knows. With `again` it asks for so many seconds until it has an outcome."""
        q = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.name}-{key}", "rvt-pool": self.name})
        args, end = [{"text": f"#{number}#", "wait_ms": wait_ms}, {"frozen_call": number, "frozen_reply": "value"}], time.time() + again
        self.h.write("sent", key=key, call=number, action="order", input=args)
        while True:
            try:
                code, b = await http(self.engine.port, "POST", f"/gateway/waiter/action/order?{q}", {"args": args}, limit)
                word = b["output"].get("frozen_call") if isinstance(b, dict) and isinstance(b.get("output"), dict) else None
                self.h.write("heard", key=key, call=number, ok=word == "answered", http=code, value=b)
                if word == "answered" or time.time() > end: return word
            except (asyncio.TimeoutError, OSError) as e:
                self.h.write("gave_up", key=key, call=number, why=type(e).__name__)
                if time.time() > end: return
            await asyncio.sleep(0.5)

    async def judge_numbered(self, keys, answered=False):
        """Numbered calls are not in the lab's journal. What counts is the server's own table and what the calls wrote: an accepted call that
        had no end when the watch was over is stranded (A1), and every accepted call has written each of its lines once (A3).
        `answered`: every caller has heard an outcome, too, and no other word than "unknown" before it (A4)."""
        over, bad, n, stay = next(l["wall_ns"] for l in self.h.lines() if l["event"] == "watch_over"), [], 0, []
        for k in keys:
            rows = await self.sql(k, "SELECT number, state, accepted, ended, due FROM _calls")
            for number, state, accepted, ended, due in rows:
                n += 1
                if not state or ended > over: bad.append(f"A1 call {number}: accepted, and no end when the watch was over"); stay.append(number)
            done = {r[0] for r in rows if r[1]}
            for t in ("started", "finished"):
                got = [r[0] for r in await self.sql(k, f"SELECT name FROM {t}")]
                for number in done:
                    if got.count(f"#{number}#") != 1 : bad.append(f"A3 call {number}: {got.count(f'#{number}#')} lines in {t}")
        if answered:
            sent = {l["call"]: 0 for l in self.h.lines() if l["event"] == "sent"}
            for l in self.h.lines():
                if l["event"] != "heard": continue
                o = l["value"].get("output") if isinstance(l["value"], dict) else None
                word = o.get("frozen_call") if isinstance(o, dict) else None
                sent[l["call"]] += word == "answered"
                if word not in ("answered", "unknown", None): bad.append(f"A4 call {l['call']}: the caller heard {word}: {str(o)[:120]}")
            bad += [f"A4 call {c}: its caller never heard the outcome" for c, k in sent.items() if not k]
        self.h.write("numbered", accepted=n, stranded=len(stay), bad=bad)

    async def visit(self, key, limit=60, each=5):
        """Asks the actor something until it answers: a read by the lab, which is no call of the runner's. Returns when, in ns."""
        self.h.write("visit", key=key)
        end = time.time() + limit
        while time.time() < end:
            try:
                code, b = await self.action(key, "lab_sql", "SQL:SELECT 1;;", each)
                if isinstance(b, dict) and "output" in b: return self.h.write("visit_answered", key=key)["mono_ns"]
                last = b
            except (asyncio.TimeoutError, OSError) as e: last = type(e).__name__
            await asyncio.sleep(0.2)
        self.h.write("visit_failed", key=key, last=last)

    async def viewer(self, key, event, actor):
        """A client that wants every event of this name. When the connection is lost it comes back. Each event is a line `seen`."""
        q, seen = urllib.parse.urlencode({"rvt-namespace": "default", "rvt-method": "getOrCreate", "rvt-key": f"{self.name}-{key}", "rvt-pool": self.name}), 0
        while True:
            try:
                s = await ws.Socket().open(self.engine.port, f"/gateway/{actor}/connect?{q}", ["rivet", "rivet_token." + TOKEN, "rivet_encoding.json"])
                s.send(json.dumps({"body": {"tag": "SubscriptionRequest", "val": {"eventName": event, "subscribe": True}}}).encode(), 1)
                while True:
                    b = json.loads(await s.next())["body"]
                    seen += b["tag"] == "Event"
                    self.h.write({"Init": "viewing", "Event": "seen"}.get(b["tag"], "viewer_told"), key=key, value=b["val"], n=seen)
            except (OSError, EOFError) as e: self.h.write("view_lost", key=key, why=str(e)[:200])
            await asyncio.sleep(0.2)

    async def sql(self, key, q, actor="waiter"):
        for _ in range(40):
            try:
                code, b = await self.action(key, "lab_sql", "SQL:" + q + ";;", 10, actor=actor)
                if isinstance(b, dict) and "output" in b: return json.loads(b["output"])
            except (asyncio.TimeoutError, OSError): b = "no answer"
            await asyncio.sleep(0.25)
        raise RuntimeError(f"cannot read {key}: {b}")

    async def collect(self, keys, job_ms=0):
        """Copies the journals and tables into the notes. This visits the actors, so it comes last. Starting an actor makes its
        repeating job again; with `job_ms` this waits until the job, with no saved call left, has removed itself."""
        self.h.write("end")
        async def one(key):
            # One statement, so that all tables are of the same moment: the actor may be working while it is read.
            none = lambda n: ", NULL" * n
            q = ("SELECT 'journal', pos, event, call, number, step, life, server, value, due, wall FROM _journal"
                f" UNION ALL SELECT 'started', id, name{none(8)} FROM started UNION ALL SELECT 'finished', id, name, first{none(7)} FROM finished"
                f" UNION ALL SELECT 'frozen', id, due{none(8)} FROM _frozen"
                f" UNION ALL SELECT 'failed', id, code{none(8)} FROM _frozen_failed"
                f" UNION ALL SELECT 'jobs', trigger_at, event_id, interval_ms{none(7)} FROM _rivet_schedule_events")
            end = time.time() + job_ms / 1000 + 4
            while True:
                rows = await self.sql(key, q)
                if not isinstance(rows, list): raise RuntimeError(f"cannot read {key}: {rows}")
                width = dict(journal=10, started=2, finished=3, frozen=2, failed=2, jobs=3)
                t = {n: sorted((r[1:1 + w] for r in rows if r[0] == n), key=lambda r: r[0]) for n, w in width.items()}
                if t["frozen"] or not t["jobs"] or not job_ms or time.time() > end: break
                await asyncio.sleep(0.5)
            self.h.write("final", key=key, tables=t)
        await asyncio.gather(*(one(k) for k in keys))

    def plan(self, **p):
        """What the run is meant to show: `expect` (moments of history/check.py), `end_s`, `seed`, `guard_gone`, `limit_s` to leave,
        `strict`: rules whose known gaps count in this run."""
        self.h.write("plan", **p)

    def close(self):
        for s in self.servers:
            if s.p.poll() is None: s.p.kill(); s.p.wait()
            if isinstance(s, Kept): s.orphans()
        for w in self.wires: w.close()
