#!/usr/bin/env python3
"""On a real engine: what an operator can do (docs/saved-calls.md), and a deploy that switches it on.

usage: operators.py [upgrade] [calls] [count]     needs an engine (start-engine.sh), build/bin/server and tests/everypoint/build.sh
  upgrade  calls of an older server (OLDER=folder of its checkout, built) go on after a server with FROZEN_ADMIN=1 has taken over, which adds a
           column; the actors start again three times; then the older one is back, and the newer one again
  calls    the list against what was asked for, ending a call, a crash and its record, a call that gets too large
  count    ACTORS (130) actors, more than one page of Rivet's list: awake, asleep, destroyed, created meanwhile. The count has to be the truth. Then a
           program is refused, removed, missed, brought back, and put back by a server that starts
Each part has a namespace of its own. PORT is the engine's (6420). The ten minutes that a program must be unused are not waited for: the test sets the
time of its note back. NOTHING else is pretended."""
import http.client, json, os, re, subprocess, sys, tempfile, threading, time
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); PORT = int(os.environ.get("PORT", 6420)); KEY = "5a" * 32
sys.path.insert(0, ROOT + "/tools"); import programs, saved
OLDER = os.environ.get("OLDER"); ACTORS = int(os.environ.get("ACTORS", 130)); wrong = []; RUN = f"{int(time.time())}-{os.getpid()}"


def check(good, what, *more):
    print(("ok   " if good else "BAD  ") + what + ("" if good else ": " + " ".join(map(str, more))[:700]), flush=True)
    if not good: wrong.append(what)


class World:
    def __init__(self, name, folder):
        self.space, self.f, self.on, self.n = f"ops-{name}-{RUN}", folder, [], 0; self.store = folder + "/images"; os.makedirs(self.store)
        self.env = {k: v for k, v in os.environ.items() if not re.match("RIVET|FROZEN|DURABLE", k)} | dict(RIVET_ENDPOINT=f"http://127.0.0.1:{PORT}", RIVET_TOKEN="default", RIVET_NAMESPACE=self.space, FROZEN_KEY=KEY, FROZEN_IMAGES=self.store)
        c, b = self.http("POST", "/namespaces", {"name": self.space}); assert c == 200, (c, b)

    def http(self, how, path, body=None, timeout=90):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=timeout); c.request(how, path, json.dumps(body) if body is not None else None, {"authorization": "Bearer default", "x-rivet-token": "default", "Content-Type": "application/json"})
        r = c.getresponse(); b = r.read(); c.close()
        try: return r.status, json.loads(b)
        except ValueError: return r.status, b

    def call(self, key, action, v="0", name="probe"): return self.http("POST", f"/gateway/{name}/action/{action}?rvt-namespace={self.space}&rvt-method=getOrCreate&rvt-key={key}&rvt-pool=ops", {"args": [v]})
    def told(self, key): return (self.call(key, "told")[1] or {}).get("output", "?").split(",")

    def later(self, key, action, v):
        """Asks without waiting for the answer. It is in the list that comes back, once it is there."""
        out = []; t = threading.Thread(target=lambda: out.append(self.quiet(key, action, v)), daemon=True); t.start(); return out
    def quiet(self, *a):
        try: return self.call(*a)
        except OSError as e: return 0, str(e)

    def server(self, image="probe", root=ROOT, admin=1, **more):
        """Starts one, and comes back when Rivet knows it."""
        self.n += 1; log = f"{self.f}/server-{self.n}.log"; env = self.env | dict(RIVET_POOL="ops", RIVET_ENVOY_VERSION=str(self.n), DURABLE="1", FROZEN_WAKE_MS="5000") | (dict(FROZEN_ADMIN="1") if admin else {}) | {k: str(v) for k, v in more.items()}
        p = subprocess.Popen([root + "/build/bin/server", f"{root}/build/images/{image}.elf"], env=env, stdout=open(log, "wb"), stderr=subprocess.STDOUT, cwd=self.f); p.log = log; self.on.append(p)
        for _ in range(150):
            if p.poll() is not None: raise SystemExit("the server stopped: " + open(log).read()[-800:])
            if "serving" in open(log).read() and self.http("GET", f"/actors/names?namespace={self.space}")[1].get("names"): break
            time.sleep(0.1)
        time.sleep(1); return p

    def stop(self, p, how="kill"): getattr(p, how)(); p.wait(60); self.on.remove(p); time.sleep(0.5)
    def swap(self, p, how="terminate", **more): q = self.server(**more); self.stop(p, how); return q
    def tool(self, *argv): r = subprocess.run([sys.executable, *argv], env=self.env, capture_output=True, text=True); return r.returncode, r.stdout + r.stderr
    def list(self, key): return [r for t in (0, 1) for r in saved.Actor(self.env, "probe", [key]).rows(t)]
    def __enter__(self): return self
    def __exit__(self, *_): [(p.kill(), p.wait()) for p in self.on]


def until(what, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if what(): return True
        except (OSError, saved.Wrong, programs.Wrong): pass
        time.sleep(0.5)
    return False


def upgrade(w):
    if not OLDER: print("--   upgrade: skipped: OLDER is not set"); return
    keys = [f"u{i}" for i in range(4)]; old = w.server(root=OLDER, admin=0)
    for k in keys: w.later(k, "wait", "12000")
    time.sleep(3); new = w.swap(old, "kill") # a killed server: Rivet starts the actors elsewhere
    check(until(lambda: all(w.told(k) == ["before", "after"] for k in keys)), "calls of the older server go on after the column was added, each once", [w.told(k) for k in keys])
    for n in range(3):
        new = w.swap(new, "kill" if n % 2 else "terminate"); said = [w.call(k, "wait", "50")[0] for k in keys]
        check(said == [200] * 4, f"start {n + 2} with the column: the actors answer", said, open(new.log).read()[-300:])
    for k in keys: w.later(k, "wait", "20000")
    time.sleep(3); rows = [r for k in keys for r in w.list(k)]; check(len(rows) == 4 and all(r["started"] and r["here"] == "yes" for r in rows), "the list has their 4 waiting calls", rows)
    back = w.swap(new, "terminate", root=OLDER, admin=0); said = [w.call(k, "wait", "50")[0] for k in keys]; check(said == [200] * 4, "the older server is back and answers", said, open(back.log).read()[-300:])
    want = ["before", "after"] * 4 + ["before", "before", "after", "after"]
    check(until(lambda: all(sorted(w.told(k)) == sorted(want) for k in keys)), "it finishes the newer server's calls, each once", [w.told(k) for k in keys])
    w.swap(back, "terminate"); said = [w.call(k, "wait", "50")[0] for k in keys]; check(said == [200] * 4 and all(w.told(k).count("after") == 7 for k in keys), "and the newer one again", said, [w.told(k) for k in keys])


def calls(w):
    s = w.server(FROZEN_CRASHED=5, FROZEN_SAVE_BYTES=40000); a = w.later("c1", "wait", "600000"); b = w.later("c1", "wait", "700000"); time.sleep(2)
    code, out = w.tool(ROOT + "/tools/saved.py", "list", "probe", "c1"); lines = re.findall(r"^(call:\S+)", out, re.M); check(code == 0 and len(lines) == 2, "the tool lists both waiting calls", out)
    t = time.time(); code, out = w.tool(ROOT + "/tools/saved.py", "end", lines[0], "probe", "c1"); check(code == 0, "it ends one", out)
    check(until(lambda: a or b, 10) and len(a) + len(b) == 1 and (a or b)[0][0] != 200, "its caller hears an error at once, the other still waits", a, b); print("      heard:", (a or b)[0], f"after {time.time() - t:.1f} s")
    code, out = w.tool(ROOT + "/tools/saved.py", "end", lines[0], "probe", "c1"); check(code == 1 and "no such call" in out, "a second time there is nothing to end", out)
    check(len(w.list("c1")) == 1 and w.told("c1") == ["before", "before"], "what it wrote stays, and one call is left", w.told("c1"))
    code, out = w.tool(ROOT + "/tools/saved.py", "list", "probe", "nobody"); made = w.http("GET", f"/actors?namespace={w.space}&name=probe&key=nobody")[1]; check(code == 1 and not made.get("actors"), "asking for an actor that is not there makes none", out, made)
    bad = dict(w.env, FROZEN_KEY="11" * 32); r = subprocess.run([sys.executable, ROOT + "/tools/saved.py", "list", "probe", "c1"], env=bad, capture_output=True, text=True); check(r.returncode == 1 and "call:" not in r.stdout, "another key gets nothing", r.stdout, r.stderr)
    said = w.call("c2", "says", "11"); check(said[0] != 200 and "secret" not in json.dumps(said[1] if isinstance(said[1], dict) else str(said[1])), "a crash: its caller does not hear the program's words", said)
    needs = saved.Actor(w.env, "probe", ["c2"]).ask("_programs", [1])["needs"]; check([(n["kind"], n["calls"]) for n in needs] == [("crashed", 1)], "its last row is kept", needs)
    said = w.call("c3", "grows", "10"); log = w.told("c3"); check(said[0] != 200 and "save_too_large" in str(said[1]), "a call that gets too large ends", said, open(s.log).read()[-400:])
    n = len(log); check(0 < n < 4 and log == [f"round {i + 1}" for i in range(n)], f"the write of that step is undone, the {n} before stay", log); print("      heard:", said)
    said = w.call("c3", "wait", "50"); check(said[0] == 200, "the actor goes on", said)


def count(w):
    A, B = (subprocess.run([sys.executable, "-c", f"import sys; sys.path[:0] = [{ROOT + '/tests/everypoint'!r}]; import programs as p; print(p.id_of({x!r}))"], capture_output=True, text=True).stdout.strip() for x in ("probe", "probe-b"))
    tool, f = ROOT + "/tools/programs.py", w.f + "/count"
    a = w.server(FROZEN_WAKE_MS=600000); keys = [f"k{i}" for i in range(ACTORS)]; waits = keys[::13]
    with ThreadPoolExecutor(16) as pool: said = list(pool.map(lambda k: w.quiet(k, "input", "x")[0], keys))
    check(said == [200] * ACTORS, f"{ACTORS} actors", [s for s in said if s != 200][:5])
    for k in waits: w.later(k, "wait", "75000")
    due = time.time() + 78; time.sleep(3)
    gone = next(x for x in w.http("GET", f"/actors?namespace={w.space}&name=probe&key={keys[1]}")[1]["actors"]); w.http("DELETE", f"/actors/{gone['actor_id']}?namespace={w.space}")
    b = w.swap(a, "terminate", image="probe-b", FROZEN_WAKE_MS=5000)
    more = []; stop = threading.Event()
    def makes():
        while not stop.is_set() and len(more) < 30: k = f"new{len(more)}"; more.append(k); w.quiet(k, "input", "x"); time.sleep(0.3)
    t = threading.Thread(target=makes); t.start(); began = time.time(); code, out = w.tool(tool, "count", f, "--pause", "20"); took = time.time() - began; stop.set(); t.join()
    c = programs.Count(f); truth = programs.Rivet(w.env).actors("probe"); need = c.needs().get(A, dict(calls=0, actors=()))
    print("      " + out.replace("\n", "\n      ").strip()); print(f"      {len(c.answers)} answers in {took:.0f} s, {len(more)} actors were made meanwhile")
    check(code == 0 and c.complete(), "the count is complete", out)
    check(need["calls"] == len(waits) and len(need["actors"]) == len(waits), f"it finds all {len(waits)} calls that need the old program", need)
    missing = [i for i, at in truth.items() if i not in c.answers]; check(all(truth[i] >= c.began for i in missing) and len(truth) - len(missing) >= ACTORS - 1, f"nobody from before the count is missing ({len(missing)} younger ones are)", missing[:4], len(truth))
    check(gone["actor_id"] not in truth, "a destroyed actor is in no list")
    code, out = w.tool(tool, "remove", A, f); check(code == 1 and os.path.exists(f"{w.store}/{A}.image") and "saved calls need it" in out, "the program is not removed while calls need it", out)
    code, out = w.tool(tool, "remove", B, f); check(code == 1 and "runs it" in out, "nor the one that runs", out)
    check(until(lambda: all(w.told(k) == ["before", "after"] for k in waits), max(5, due - time.time()) + 60), "all these calls end in their own program", {k: w.told(k) for k in waits})
    note = f"{w.store}/{A}.{w.space}.names"; check(os.path.exists(note), "the old server has left its note", os.listdir(w.store)); past = time.time() - 660
    code, out = w.tool(tool, "count", f + "-2", "--pause", "0"); check(code == 0 and "no saved call needs it" in out, "a new count: nobody needs it", out)
    code, out = w.tool(tool, "remove", A, f + "-2"); check(code == 1 and "ten minutes" in out, "it is too soon: the old server ran a minute ago", out); os.utime(note, (past, past))
    code, out = w.tool(tool, "remove", A, f + "-2"); check(code == 0 and not os.path.exists(f"{w.store}/{A}.image"), "ten minutes later it is moved aside", out)
    code, out = w.tool(tool, "delete", A, f + "-2"); check(code == 1 and "moved aside at" in out, "and not deleted before 30 days", out)
    code, out = w.tool(tool, "back", A); check(code == 0 and os.path.exists(f"{w.store}/{A}.image"), "it comes back", out)
    os.utime(note, (past, past)); w.tool(tool, "remove", A, f + "-2"); check(not os.path.exists(f"{w.store}/{A}.image"), "aside again"); a = w.server(); check(os.path.exists(f"{w.store}/{A}.image"), "a server of it that starts puts it back")
    w.later("miss", "wait", "15000"); time.sleep(2); rows = w.list("miss"); image = f"{w.store}/{A}.image"; os.rename(image, image + ".hidden"); w.stop(a); w.stop(b); b = w.server(image="probe-b", FROZEN_WAKE_MS=5000); time.sleep(14)
    owner = rows and rows[0]["build"]; seen = w.told("miss"); lost = w.list("miss")
    if owner == A:
        check(seen == ["before"] and [r["here"] for r in lost] == ["other_build"], "without its program a call waits and is not lost", seen, lost); os.rename(image + ".hidden", image)
        check(until(lambda: w.told("miss") == ["before", "after"], 40), "with it again, it ends", w.told("miss"), open(b.log).read()[-300:])
    else: check(False, "the call for the missing program began in the other one: the story was not told", rows)


PARTS = dict(upgrade=upgrade, calls=calls, count=count)
if __name__ == "__main__":
    for name in sys.argv[1:] or PARTS:
        print(f"== {name}", flush=True)
        with tempfile.TemporaryDirectory() as f, World(name, f) as w:
            try: PARTS[name](w)
            except Exception as e:
                import traceback; traceback.print_exc(); check(False, f"{name} ran to its end", repr(e))
            if wrong and os.environ.get("KEEP"): import shutil; shutil.copytree(f, os.environ["KEEP"] + "/" + name, dirs_exist_ok=True)
    print("FAILED: " + "; ".join(wrong) if wrong else "passed"); sys.exit(bool(wrong))
