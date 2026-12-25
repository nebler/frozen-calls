#!/usr/bin/env python3
"""The keeper with real child processes and an engine that is only pretended. About fifteen seconds, no Rivet needed.
Afterwards the same with seven mistakes put into the keeper, each of which a test has to notice."""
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


async def check(source):
    bad = []
    def want(what, ok, got):
        if not ok: bad.append(f"{what}: {got}")
    dies = "sleep 0.8; kill -9 $$"
    got = await asyncio.gather(
        run(source, dies), run(source, dies, others={"o1", "o2"}), run(source, dies, dying={"late"}), run(source, dies, known="3.2.0"),
        run(source, dies, down=True), run(source, dies, tell="0"), run(source, "sleep 0.8; exit 0"), run(source, "exec sleep 30"),
        run(source, dies, breaks=0.85, lag=0.4, seconds=4), run(source, dies, breaks=99, lag=0.4, seconds=4))
    (told, lied, words, code, starts) = got[0]
    want("a dead server is told, by its name, and the next one started", len(told) >= 1 and told[0] == f"s{starts[0]}" and len(starts) >= 2 and not lied, got[0])
    want("others in the pool do not disturb that", got[1][0][:1] == [f"s{got[1][4][0]}"] and not got[1][1], got[1])
    want("two that go at the same moment: silence", not {f"s{got[2][4][0]}", "late"} & set(got[2][0]) and any("same moment" in w for w in got[2][2]), got[2])
    want("an engine of another version: silence, and a new start", not got[3][0] and len(got[3][4]) >= 2 and any("version 3.2.0" in w for w in got[3][2]), got[3])
    want("no engine: silence, and a new start", not got[4][0] and len(got[4][4]) >= 2 and got[4][3] == "runs", got[4])
    want("switched off: silence, and a new start", not got[5][0] and len(got[5][4]) >= 2, got[5])
    want("a server that ends in good order is not told", not got[6][0] and len(got[6][4]) >= 2 and any("nothing to tell" in w for w in got[6][2]), got[6])
    want("nothing is said about a living server", not got[7][0] and len(got[7][4]) == 1, got[7])
    want("another server's connection breaks just before ours is seen to go: silence about it", "late" not in got[8][0] and any("same moment" in w for w in got[8][2]), got[8])
    want("ours is found among other new ones", got[9][0][:1] == [f"s{got[9][4][0]}"] and not got[9][1], got[9])
    # signals are for the whole process, so these run alone
    x = await run(source, "trap 'sleep 0.3; exit 7' TERM; while :; do sleep 0.05; done", stop=0.5, seconds=2)
    want("a request to end reaches the server, and its code comes back", x[3] == 7 and len(x[4]) == 1 and not x[1], x)
    x = await run(source, "kill -9 $$", seconds=4)
    want("a server that dies at once is started less and less often", 3 <= len(x[4]) <= 7, x)
    return bad


MISTAKES = {    # what is there, what takes its place, the story that must go wrong
    "tells while the server lives": ("        code = await child.wait()    #", "        await asyncio.sleep(0.6); watch and await engine.tell('s%d' % child.pid); code = await child.wait()    #", "nothing is said about a living server"),
    "takes any new name": ("gone = self.new - await self.engine.names()\n            if len(gone)", "gone = await self.engine.names()\n            if len(gone)", "others in the pool do not disturb that"),
    "takes one of two": ("if len(gone) == 1:", "if gone:", "two that go at the same moment"),
    "takes the first that goes": ("SETTLE_S = 0.03, 1 ", "SETTLE_S = 0.03, 0.03 ", "another server's connection breaks"),
    "does not look at the version": ("if v != KNOWN:", "if False:", "an engine of another version"),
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
    print("the keeper is right in 12 of 12 stories" if not bad else f"{len(bad)} of 12 stories went wrong")
    unseen = 0
    for name, out in await mistakes:
        story = MISTAKES[name][2]; ok = any(x.startswith(story) for x in out.splitlines()); unseen += not ok
        print(f"mistake '{name}': " + (f"noticed ({story})" if ok else f"NOT NOTICED {out}"))
    sys.exit(bool(bad or unseen))

asyncio.run(main())
