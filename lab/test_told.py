#!/usr/bin/env python3
"""far.py and told.py with real processes, a real connection and an engine that is only pretended: when is the engine told that a server on the
other machine is dead? About ten seconds. At the same time the same with four planted mistakes, each of which has to be noticed.   Port PORT (7619) and the four below."""
import asyncio, json, os, subprocess, sys, tempfile, threading, time, types
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.dont_write_bytecode = True
import lab
sys.path.insert(1, os.path.join(os.path.dirname(HERE), "tools")); import atmost; atmost.programs(60)    # five checks, each a few git and engine questions and four servers: a limit that refuses
PORT = int(os.environ.get("PORT", 7619)); FAR, TOLD = open(HERE + "/far.py").read(), open(HERE + "/told.py").read()
MISTAKES = {    # file, what is there, what takes its place
    "tells when it sends the signal": ("far", "mine[m[\"id\"]].send_signal(SIGNALS[m[\"signal\"]])", "mine[m[\"id\"]].send_signal(SIGNALS[m[\"signal\"]]), threading.Thread(target=lambda: asyncio.run(keeper_now(mine[m[\"id\"]].pid))).start()"),
    "tells after a good end": ("told", "if code == 0 else", "if False else"),
    "a broken connection counts as an end": ("told", "if type(code) is not int:", "if False:"),
    "says nothing at all": ("far", "if notice: threading", "if False: threading"),
}


def alive(pid):
    try: return open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0] != "Z"
    except ProcessLookupError: return False    # it went while we read
    except FileNotFoundError:
        if os.path.exists("/proc/self/stat"): return False
    try: os.kill(pid, 0); return True
    except OSError: return False


def check(changes={}):
    src = dict(far=FAR, told=TOLD); [src.update({f: src[f].replace(a, b)}) for f, a, b in changes.values() if src[f].count(a) == 1 or sys.exit("the mistake does not fit: " + a)]
    bad, tells, pids, went = [], [], set(), {}
    listed = lambda p: alive(p) or time.monotonic() - went.setdefault(p, time.monotonic()) < 0.05    # the engine sees the end a little later than the system says it
    class Engine:
        def __init__(self, env): pass
        async def version(self): return "3.1.4"
        async def names(self): return {f"s{p}" for p in list(pids) if listed(p)} | {"other"}
        async def tell(self, name): tells.append((name, name[0] == "s" and not alive(int(name[1:]))))
    mods = {}
    for n in ("told", "far"):
        m = types.ModuleType(n); m.__file__ = f"{HERE}/{n}.py"; sys.modules[n] = m; exec(compile(src[n], n, "exec"), m.__dict__); mods[n] = m
    far = mods["far"]; mods["told"].keeper.Engine = Engine; mods["told"].keeper.say = lambda what: what
    async def keeper_now(pid): await Engine({}).tell(f"s{pid}")
    far.keeper_now = keeper_now
    def want(what, ok, got):
        if not ok: bad.append(f"{what}: {got}")
    with tempfile.TemporaryDirectory() as d:
        lab.SERVER, lab.IMAGE = d + "/server", d + "/image"; open(lab.IMAGE, "w").write("x"); path = d + "/h"; open(path, "w").close()
        open(lab.SERVER, "w").write('#!/bin/sh\necho $$ >>' + d + '/pids\necho \'{"event":"ready","mono_ns":1,"wall_ns":1}\' >>"$LAB_LOG"\n[ "$LAB_END" = 0 ] && sleep 1 && exit 0\nexec sleep 20\n'); os.chmod(lab.SERVER, 0o755)
        h = types.SimpleNamespace(path=path, write=lambda event, **m: open(path, "a").write(json.dumps(dict(event=event, **m)) + "\n"))
        l = types.SimpleNamespace(h=h, name="t", servers=[], engine=types.SimpleNamespace(port=1), folder=d)
        lines = lambda e, n: [x for x in map(json.loads, open(path)) if x["event"] == e and x.get("server") == n]
        def until(f, limit=5):
            end = time.time() + limit
            while not f() and time.time() < end: time.sleep(0.02)
            return f()
        driver = far.Far(PORT); os.chdir(d); agent = threading.Thread(target=lambda: far.one_driver("there", f"127.0.0.1:{PORT}"), daemon=True); agent.start(); asyncio.run(driver.machine(10))
        def server(name, **more):
            s = driver.server(l, name, told=True, **more); until(lambda: s.p.pid); pids.add(s.p.pid); time.sleep(0.6); return s    # long enough to be seen
        a, b, c, e = server("killed"), server("paused"), server("good", LAB_END=0), server("lost")
        b.p.send_signal(19 if sys.platform == "linux" else 17); time.sleep(1); want("silence is not told", not [t for t in tells if t[0] == f"s{b.p.pid}"], tells)
        a.p.kill(); until(lambda: lines("keeper", "killed"))
        want("a killed server is told, by its name, after its end, and the driver hears it", (f"s{a.p.pid}", True) in tells and "told the engine" in str(lines("keeper", "killed")), (tells, lines("keeper", "killed")))
        want("a server that left in good order is not told", until(lambda: lines("keeper", "good")) and not [t for t in tells if t[0] == f"s{c.p.pid}"], (tells, lines("keeper", "good")))
        b.p.kill(); until(lambda: lines("keeper", "paused"))    # so that the next one goes alone
        driver.close(); until(lambda: e.p.returncode is not None); want("a broken connection is no exit code", e.p.returncode == "lost" and not lines("keeper", "lost"), e.p.returncode)
        want("the other machine kills its server then, and tells that true death", until(lambda: (f"s{e.p.pid}", True) in tells), tells)
        t = mods["told"].Told({})
        try: t.ended("lost"); want("and nobody can take it for one", False, "accepted")
        except ValueError: pass
        want("nothing was said about a living server", all(ok for _, ok in tells), tells)
        agent.join(10); want("the other machine stops what it started", not any(map(alive, pids)), pids)
        os.chdir(HERE)
    return bad


def main():
    if len(sys.argv) > 1:    # one check in this process: whoever has an argument never starts another copy
        got = check({n: MISTAKES[n] for n in sys.argv[1:] if n != "none"}); print("BAD " + got[0] if got else "right"); return 0
    ps = {n: subprocess.Popen([sys.executable, __file__, n], env=os.environ | {"PORT": str(PORT - i)}, stdout=subprocess.PIPE, text=True) for i, n in enumerate(["none", *MISTAKES])}; wrong = 0
    for n, p in ps.items():    # each in a process and with a port of its own, at the same time
        try: out = p.communicate(timeout=60)[0].strip().splitlines()[-1:] or ["nothing"]
        except subprocess.TimeoutExpired: p.kill(); out = ["too slow"]
        good = p.returncode == 0 and out[0].startswith("right" if n == "none" else "BAD "); wrong += not good
        print(f"without a mistake: {out[0]}" if n == "none" else f"mistake '{n}': " + (f"noticed ({out[0][4:].split(':')[0]})" if good else "NOT NOTICED"))
    return bool(wrong)


if __name__ == "__main__": sys.exit(main())
