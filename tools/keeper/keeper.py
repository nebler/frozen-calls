#!/usr/bin/env python3
"""Runs one server and starts it again whenever it ends. When the server died, tells Rivet's engine, so that its actors move at once and
not only after the engine's own wait of 45 s and more. See README.md.

usage: keeper.py COMMAND...     with the server's own settings: RIVET_ENDPOINT, RIVET_NAMESPACE, RIVET_TOKEN, RIVET_POOL
  KEEPER_TELL=0     only starts it again
SIGTERM and SIGINT go on to the server; when it has ended, the keeper ends with its exit code.
"""
import asyncio, json, os, signal, ssl, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notice

KNOWN = "3.1.4", "3.1.5"    # the engines whose protocol 14 was read and tried
LOOK_S = 0.25, 5     # how often the engine is asked which servers it has: in the first SOON_S after a start, and later
ENGINE_S = 10        # how long a start waits for an engine that does not answer. Without it the server has nothing to do either
VANISH_S = 3         # how long after the death its name may still be listed
ALONE_S = 0.03       # how long a name that has gone is watched before it is told, if it is the only new one
AMONG_S = 0.1, 1     # and if there are others: 3 times what the last request to the engine took, but at least and at most this
KEEP_S = 1           # a new name that a look no longer finds stays a candidate for so long: the look may fall between the death and our hearing of it
SOON_S = 10          # a server that lived for less waits longer and longer before the next start, at most MOST_S
FIRST_S, MOST_S = 0.1, 10


def say(what):
    print("keeper:", what, file=sys.stderr, flush=True); return what


class Engine:
    """What the keeper asks the engine. Errors never repeat the address or the token."""
    def __init__(self, env):
        u = urllib.parse.urlsplit(env.get("RIVET_ENDPOINT") or "http://127.0.0.1:6420")
        if u.scheme not in ("http", "https") or not u.hostname: raise ValueError("RIVET_ENDPOINT is no http or https address")
        self.host, self.tls = u.hostname, ssl.create_default_context() if u.scheme == "https" else None
        self.port, self.base = u.port or (443 if self.tls else 80), u.path.rstrip("/")
        self.space = env.get("RIVET_NAMESPACE") or urllib.parse.unquote(u.username or "") or "default"
        self.token = env.get("RIVET_TOKEN") or urllib.parse.unquote(u.password or "") or "default"
        self.pool = env.get("RIVET_POOL") or "default"

    async def get(self, path, limit=3):
        async def go():
            r, w = await asyncio.open_connection(self.host, self.port, ssl=self.tls)
            try:
                w.write(f"GET {self.base}{path} HTTP/1.0\r\nHost: {self.host}\r\nConnection: close\r\nAuthorization: Bearer {self.token}\r\n\r\n".encode())
                head, _, body = (await r.read()).partition(b"\r\n\r\n")
            finally: w.close()
            if b" 200" not in head.split(b"\r\n")[0]: raise ConnectionError("the engine answers with an error")
            return json.loads(body)
        return await asyncio.wait_for(go(), limit)

    async def version(self): return (await self.get("/health")).get("version")

    async def names(self):
        """The names of the pool's servers that are connected."""
        out, cursor = set(), None
        while True:
            q = {"namespace": self.space, "limit": 100} | ({"cursor": cursor} if cursor else {})
            page = await self.get(f"/pools/{urllib.parse.quote(self.pool)}/nodes?{urllib.parse.urlencode(q)}")
            out |= {n["key"] for n in page["nodes"] if n["connected"]}
            cursor = (page.get("pagination") or {}).get("cursor")
            if not cursor: return out

    async def tell(self, name):
        await notice.gone(self.port, name, self.pool, namespace=self.space, token=self.token, host=self.host, tls=self.tls)


TROUBLE = (OSError, EOFError, ValueError, KeyError, asyncio.TimeoutError)


class Watch:
    """Finds out under which name the engine knows our server. Rivet makes the name up and does not hand it to anybody, so it is found by what
    happens: it was not there before our server started, it was connected, and right after the death it is not. Only if exactly one
    name fits is it told."""
    def __init__(self, engine): self.engine, self.before, self.new, self.went, self.took = engine, None, set(), {}, 0

    async def start(self):    # before the server starts. Names seen here belong to others
        end = time.monotonic() + ENGINE_S
        while self.before is None and time.monotonic() < end:
            try: self.before = await self.engine.names()
            except TROUBLE: await asyncio.sleep(0.1)

    async def look(self):
        since = time.monotonic()
        while True:
            await asyncio.sleep(LOOK_S[time.monotonic() - since > SOON_S])
            try: now = await self.engine.names()
            except TROUBLE: continue
            if self.before is None: continue
            new, t = now - self.before, time.monotonic()
            self.went = {n: self.went.get(n, t) for n in (self.new | set(self.went)) - new}
            self.new = new

    def ended(self):    # at once when we hear that our server has ended: a process closes its connections before the system says that it has ended
        t = time.monotonic()
        self.new |= {n for n, at in self.went.items() if t - at < KEEP_S}

    async def left(self):    # which of the new names have gone, and how long it took to ask
        at = time.monotonic(); now = await self.engine.names(); self.took = time.monotonic() - at
        return self.new - now

    def settle(self): return ALONE_S if len(self.new) < 2 else min(max(AMONG_S[0], 3 * self.took), AMONG_S[1])

    async def dead(self):
        """Our server has ended. Its name, or why it is not known."""
        if self.before is None: return None, "the engine could not be asked before the server started"
        end = time.monotonic() + VANISH_S
        while time.monotonic() < end:
            gone = await self.left()
            if gone:
                # A second one that goes at the same moment? If other servers came after ours, the one that has gone may be a living one whose
                # connection broke, while the engine has not noticed yet that ours is closed. Ours goes for certain, so waiting shows both.
                # The closing of its connection takes the way that our requests take, and left before them: a slow way needs a longer wait.
                await asyncio.sleep(self.settle())
                gone = await self.left()
            if len(gone) == 1: return gone.pop(), None
            if gone: return None, f"{len(gone)} servers went at the same moment"
            await asyncio.sleep(0.02)
        return None, "no server of this pool has gone" if self.new else "it was never seen at the engine"


async def report(engine, watch, code):
    """Tells the engine, or says why not, and returns what it said. Whatever goes wrong here, the engine's own wait still applies."""
    at = time.monotonic()
    try:
        v = await engine.version()
        if v not in KNOWN: return say(f"nothing told: this engine is version {v}, and only {' and '.join(KNOWN)} are known")
        name, why = await watch.dead()
        if not name: return say(f"nothing told: {why}")
        await engine.tell(name)
        return say(f"told the engine that {name} is dead, {round((time.monotonic() - at) * 1000)} ms after its end")
    except TROUBLE as e: return say(f"nothing told: the engine cannot be reached or refuses ({type(e).__name__})")


async def main(command, env=os.environ):
    engine = Engine(env) if env.get("KEEPER_TELL", "1") != "0" else None
    leaving, child, pause, reports, loop = [], None, FIRST_S, set(), asyncio.get_running_loop()
    def leave(s):
        leaving.append(s)
        if child and child.returncode is None: child.send_signal(s)
    for s in (signal.SIGTERM, signal.SIGINT): loop.add_signal_handler(s, leave, s)
    while True:
        watch = engine and Watch(engine)
        if watch: await watch.start()
        if leaving: return 0
        since = time.monotonic()
        child = await asyncio.create_subprocess_exec(*command, start_new_session=True)    # Ctrl+C reaches it through us only
        if leaving: child.send_signal(leaving[-1])
        say(f"started server {child.pid}")
        look = asyncio.create_task(watch.look()) if watch else None
        code = await child.wait()    # the system says that the process has ended. Before this line nothing is told
        if look: look.cancel(); watch.ended()
        say(f"server {child.pid} ended with {code}")
        if code == 0: say("nothing to tell: it left in good order")
        elif watch:
            t = asyncio.create_task(report(engine, watch, code))    # while the next one already starts
            reports.add(t); t.add_done_callback(reports.discard)
        if leaving:
            await asyncio.gather(*reports)
            return code if code >= 0 else 128 - code
        pause = min(pause * 2, MOST_S) if time.monotonic() - since < SOON_S else FIRST_S
        await asyncio.sleep(pause if pause > FIRST_S else 0)


if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    try: sys.exit(asyncio.run(main(sys.argv[1:])))
    except (ValueError, FileNotFoundError, PermissionError) as e: sys.exit(f"keeper: {e}")
