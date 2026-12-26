#!/usr/bin/env python3
"""The keeper with real child processes and an engine that is only pretended. About fifteen seconds, no Rivet needed.
Afterwards the same with twelve mistakes put into the keeper, each of which a test has to notice."""
import asyncio, os, re, signal, sys, tempfile, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE)); import atmost; atmost.programs(800)    # a limit that refuses
SOURCE = open(HERE + "/keeper.py").read()
TOLD = "told the engine that"


class Pretended:
    """The engine's list of names. A server's name appears when its process has started and goes when the process has ended."""
    known, others, dying, down, lag, breaks = "3.1.4", set(), set(), False, 0, None    # lag: so late it sees that a connection has closed; breaks: so many s after the start `late` loses its own
    def __init__(self, env): self.told, self.lied, self.pids, self.ended, self.since = [], [], set(), {}, time.monotonic()
    def alive(self, pid):
        try: os.kill(pid, 0); return True
        except OSError: return False
    async def version(self):
        if self.down: raise ConnectionError
        return self.known
    async def names(self):
        if self.down: raise ConnectionError
        self.pids |= {int(x) for x in open(self.file).read().split()} if os.path.exists(self.file) else set()
        t = time.monotonic()
        for p in self.pids:
            if not self.alive(p): self.ended.setdefault(p, t)
        now = {f"s{p}" for p in self.pids if t < self.ended.get(p, t) + self.lag or p not in self.ended}
        if self.breaks: return now | self.others - ({"late"} if t > self.since + self.breaks else set())
        return now | (self.others if len(now) == len(self.pids) else self.others - self.dying)
    async def tell(self, name):
        self.told.append(name)
        if name[0] != "s" or self.alive(int(name[1:])): self.lied.append(name)


async def run(source, script, stop=None, seconds=2.5, tell="1", **how):
    """Runs the keeper on a shell script; `stop`: after so many s it gets SIGTERM. Returns (what it told, lies, its words, its code, starts)."""
    k = types.ModuleType("keeper"); k.__file__ = HERE + "/keeper.py"; exec(compile(source, "keeper", "exec"), k.__dict__)
    words, made = [], []
    k.say, k.ENGINE_S = words.append, 0.2
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:    # a shell just started may still write into it
        class E(Pretended):
            file = d + "/started"
            def __init__(self, env): super().__init__(env); made.append(self)
        for a, b in how.items(): setattr(E, a, b)
        k.Engine = E
        job = asyncio.create_task(k.main(["/bin/sh", "-c", f"echo $$ >> {d}/started; {script}"], {"KEEPER_TELL": tell}))
        async def late(e):    # another server that comes and is seen before ours dies
            await asyncio.sleep(0.2); e.others = e.others | {"late"}
        code = "runs"
        await asyncio.sleep(0.1)
        if made and (how.get("dying") or how.get("breaks")): asyncio.create_task(late(made[0]))
        if stop: await asyncio.sleep(stop); os.kill(os.getpid(), signal.SIGTERM)
        done, _ = await asyncio.wait([job], timeout=seconds)
        if done: code = job.result()
        else: job.cancel(); await asyncio.gather(job, return_exceptions=True)
        starts = [int(x) for x in open(d + "/started").read().split()]
        for p in starts:
            try: os.kill(p, signal.SIGKILL)
            except OSError: pass
        e = made[0] if made else Pretended({})
        return e.told, e.lied, words, code, starts


class Clock(asyncio.SelectorEventLoop):
    """A loop whose time jumps to the next thing that is due. So the stories about milliseconds do not depend on how busy the machine is."""
    now = 0.0
    def time(self): return self.now
    def _run_once(self):
        if not self._ready and self._scheduled: self.now = max(self.now, self._scheduled[0]._when)
        super()._run_once()


def settles(source, slow, lag, breaks=None, others=("late",)):
    """Our server `ours` dies at 0. A request to the engine takes `slow` s, and the engine sees `lag` s after the death that our connection is closed. `late` lives; with `breaks` the engine
    loses it at that time. Returns (the name that would be told, why none, how long the keeper waited after it had seen the first name go)."""
    loop = Clock(); seen = []
    class E:
        async def names(self):
            at = loop.time(); await asyncio.sleep(slow / 2); t = loop.time()
            now = {"old"} | ({"ours"} if t < lag else set()) | {o for o in others if breaks is None or t < breaks}
            await asyncio.sleep(slow / 2); seen.append((at, loop.time(), now)); return now
    k = types.ModuleType("keeper"); k.__file__ = HERE + "/keeper.py"; exec(compile(source, "keeper", "exec"), k.__dict__)
    k.time = types.SimpleNamespace(monotonic=loop.time)
    w = k.Watch(E()); w.before, w.new = {"old"}, {"ours", *others}
    try: name, why = loop.run_until_complete(w.dead())
    finally: loop.close()
    first = next((i for i, x in enumerate(seen) if w.new - x[2]), None)
    return name, why, round(seen[first + 1][0] - seen[first][1], 3) if first is not None and first + 1 < len(seen) else None


def looks(source, death, handled, late=None, lag=0.0, back=None):
    """The same clock, but the keeper's own periodic look runs from 0 on, and `handled` is when the keeper hears that our server ended at `death`.
    `late` is lost by the engine at that time and is there again at `back`. Returns (the name that would be told, why none, the looks between the two)."""
    loop = Clock(); seen = []
    class E:
        async def names(self):
            await asyncio.sleep(0.005); t = loop.time(); seen.append(t); await asyncio.sleep(0.005)
            return {"old"} | ({"ours"} if t < death + lag else set()) | ({"late"} if late is not None and (t < late or back is not None and t >= back) else set())
    k = types.ModuleType("keeper"); k.__file__ = HERE + "/keeper.py"; exec(compile(source, "keeper", "exec"), k.__dict__)
    k.time = types.SimpleNamespace(monotonic=loop.time)
    w = k.Watch(E()); w.before = {"old"}
    async def story():
        look = asyncio.create_task(w.look()); await asyncio.sleep(handled); look.cancel()
        between = sum(death + lag < t < handled for t in seen)
        w.ended(); await asyncio.sleep(2)    # the question for the version takes long
        return *await w.dead(), between
    try: return loop.run_until_complete(story())
    finally: loop.close()


async def check(source):
    bad = []
    def want(what, ok, got):
        if not ok: bad.append(f"{what}: {got}")
    dies = "sleep 0.8; kill -9 $$"
    got = await asyncio.gather(
        run(source, dies), run(source, dies, others={"o1", "o2"}), run(source, dies, dying={"late"}), run(source, dies, known="3.2.0"),
        run(source, dies, down=True), run(source, dies, tell="0"), run(source, "sleep 0.8; exit 0"), run(source, "exec sleep 30"),
        run(source, dies, breaks=99, lag=0.4, seconds=4), run(source, dies, known="3.1.5"))
    quick, slow, slower, alone, late, late_slow = await asyncio.to_thread(lambda: [settles(source, *a) for a in (
        (0.01, 0.005), (0.2, 0.1), (0.8, 0.4), (0.2, 0.1, None, ()), (0.01, 0.09, -0.01), (0.2, 0.5, -0.01))])
    between, both, before, again = await asyncio.to_thread(lambda: [looks(source, **a) for a in (
        dict(death=0.6, handled=0.9), dict(death=0.6, handled=0.9, late=0.6), dict(death=6, handled=6.01, late=3), dict(death=0.9, handled=0.9, late=0.6, lag=2.05, back=9))])
    (told, lied, words, code, starts) = got[0]
    want("a dead server is told, by its name, and the next one started", len(told) >= 1 and told[0] == f"s{starts[0]}" and len(starts) >= 2 and not lied, got[0])
    want("others in the pool do not disturb that", got[1][0][:1] == [f"s{got[1][4][0]}"] and not got[1][1], got[1])
    want("two that go at the same moment: silence", not {f"s{got[2][4][0]}", "late"} & set(got[2][0]) and any("same moment" in w for w in got[2][2]), got[2])
    want("an engine of another version: silence, and a new start", not got[3][0] and len(got[3][4]) >= 2 and any("version 3.2.0" in w for w in got[3][2]), got[3])
    want("the second version that it knows: told as well", len(got[9][0]) >= 1 and got[9][0][0] == f"s{got[9][4][0]}" and not got[9][1], got[9])
    want("no engine: silence, and a new start", not got[4][0] and len(got[4][4]) >= 2 and got[4][3] == "runs", got[4])
    want("switched off: silence, and a new start", not got[5][0] and len(got[5][4]) >= 2, got[5])
    want("a server that ends in good order is not told", not got[6][0] and len(got[6][4]) >= 2 and any("nothing to tell" in w for w in got[6][2]), got[6])
    want("nothing is said about a living server", not got[7][0] and len(got[7][4]) == 1, got[7])
    want("ours is found among other new ones", got[8][0][:1] == [f"s{got[8][4][0]}"] and not got[8][1], got[8])
    want("a quick engine: the wait is short", quick[0] == "ours" and 0.1 <= quick[2] <= 0.101, quick)
    want("a slow engine: the wait is three requests long", slow[0] == "ours" and 0.599 <= slow[2] <= 0.601, slow)
    want("a very slow engine: the wait is never above 1 s", slower[0] == "ours" and 0.999 <= slower[2] <= 1.001, slower)
    want("no other new server: hardly a wait, also if the engine is slow", alone[0] == "ours" and alone[2] <= 0.031, alone)
    want("another server's connection breaks just before ours is seen to go: silence", late[0] is None and "same moment" in late[1], late)
    want("the same with a slow engine: silence", late_slow[0] is None and "same moment" in late_slow[1], late_slow)
    want("a look falls between the death and its handling: told all the same", between[0] == "ours" and between[2] >= 1, between)
    want("the same, and another one went with it: silence", both[0] is None and "same moment" in both[1] and both[2] >= 1, both)
    want("another new one that went long before does not disturb", before[0] == "ours", before)
    want("another's connection broke at the last look, ours is still listed: silence", again[0] is None and "same moment" in again[1], again)
    # signals are for the whole process, so these run alone
    x = await run(source, "trap 'sleep 0.3; exit 7' TERM; while :; do sleep 0.05; done", stop=0.5, seconds=2)
    want("a request to end reaches the server, and its code comes back", x[3] == 7 and len(x[4]) == 1 and not x[1], x)
    x = await run(source, "kill -9 $$", seconds=4)
    want("a server that dies at once is started less and less often", 3 <= len(x[4]) <= 7, x)
    return bad


MISTAKES = {    # what is there, what takes its place, the story that must go wrong
    "tells while the server lives": ("        code = await child.wait()    #", "        await asyncio.sleep(0.6); watch and await engine.tell('s%d' % child.pid); code = await child.wait()    #", "nothing is said about a living server"),
    "takes any new name": ("return self.new - now", "return now", "others in the pool do not disturb that"),
    "takes one of two": ("if len(gone) == 1:", "if gone:", "two that go at the same moment"),
    "takes the first that goes": ("if len(self.new) < 2 else", "if True else", "another server's connection breaks"),
    "waits 0.1 s whatever the engine's speed": ("max(AMONG_S[0], 3 * self.took)", "AMONG_S[0]", "the same with a slow engine"),
    "waits without a limit": ("min(max(AMONG_S[0], 3 * self.took), AMONG_S[1])", "max(AMONG_S[0], 3 * self.took)", "a very slow engine"),
    "forgets a name at the next look": ("KEEP_S = 1 ", "KEEP_S = 0 ", "a look falls between the death and its handling"),
    "never forgets a name": ("KEEP_S = 1 ", "KEEP_S = 1e9 ", "another new one that went long before"),
    "does not look at the version": ("if v not in KNOWN:", "if False:", "an engine of another version"),
    "knows one version only": ("if v not in KNOWN:", "if v != KNOWN[0]:", "the second version that it knows"),
    "tells after a good end": ("if code == 0:", "if False:", "a server that ends in good order"),
    "keeps a request to end for itself": ("child.send_signal(s)", "pass", "a request to end reaches the server"),
}


async def main():
    if sys.argv[1:]:    # a process of its own for each mistake, because signals go to a whole process
        a, b, _ = MISTAKES[sys.argv[1]]
        assert SOURCE.count(a) == 1, sys.argv[1]
        return print(*await check(SOURCE.replace(a, b)), sep="\n")
    async def seen(name):
        p = await asyncio.create_subprocess_exec(sys.executable, __file__, name, stdout=asyncio.subprocess.PIPE)
        out = (await p.communicate())[0].decode().strip()
        assert p.returncode == 0, name
        return name, out
    mistakes = asyncio.gather(*map(seen, MISTAKES))
    bad = await check(SOURCE)
    for b in bad: print("BAD", b)
    print("the keeper is right in 21 of 21 stories" if not bad else f"{len(bad)} of 21 stories went wrong")
    unseen = 0
    for name, out in await mistakes:
        story = MISTAKES[name][2]; ok = any(x.startswith(story) for x in out.splitlines()); unseen += not ok
        print(f"mistake '{name}': " + (f"noticed ({story})" if ok else f"NOT NOTICED {out}"))
    sys.exit(bool(bad or unseen))

asyncio.run(main())
