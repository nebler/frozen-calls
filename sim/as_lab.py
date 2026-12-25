#!/usr/bin/env python3
"""28 scenarios of the real engine on the simulator, unchanged, judged by the judge that the lab had then.

  sim/as_lab.py [SCENARIO]... [--seeds 5] [--keep FOLDER] [--against FOLDER]

The scenarios and the judge (sim/lab28) are the files of the lab at commit f72e93b. The lab has more scenarios and another note
format since. Only the module `lab` is another one: this file. Time is
the simulator's. Servers decide like today's runner (today.py), the placement service behaves like Rivet (rivet.py).
--against compares, event by event, with the lab's histories of the same scenarios. Exit code 0: every verdict is the expected
one (and no history differs), 1: not."""
import argparse
import asyncio
import collections
import importlib.util
import json
import os
import re
import selectors
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import cluster as C  # noqa: E402
import rivet  # noqa: E402
import today  # noqa: E402



def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MS, S = C.MS, C.S
check = load("check", "sim", "lab28", "check.py")  # the judge of the lab; the simulator has one of the same name
ORDER = [{"kind": "saved", "compute": MS}, {"kind": "waiting", "compute": 0}, {"kind": "saved", "compute": MS}, {"kind": "ended", "compute": MS}]
VISIT = [{"kind": "saved", "compute": MS}, {"kind": "ended", "compute": 0}]
KEY = '["%s-%s"]'


class LabStorage(C.Storage):
    """Adds the journal and the tables of the lab. The end of a call deletes its row, whatever stands in it."""
    def __init__(self, world):
        super().__init__(world)
        self.tables = collections.defaultdict(lambda: {"journal": [], "started": [], "finished": [], "steps": []})

    def commit(self, name, life, c, server, wall):
        a, t = self.actor(name), self.tables[name]
        if life != a["life"]:
            return "fenced"
        if c["kind"] == "ended":
            a["rows"].pop(c["call"], None)
            return "committed"
        if c["kind"] == "waiting" and c["call"] not in a["rows"]:
            return "committed"
        done = super().commit(name, life, c, server, wall)
        if done == "committed" and c["kind"] == "saved":
            self.note(name, self.w.row(c["call"]), self.w.number(c["call"]), wall)
            text = "#%s#" % c["call"]
            if self.w.number(c["call"]) != "visit":
                if c["step"] == 1:
                    t["started"].append([len(t["started"]) + 1, text])
                else:
                    t["finished"].append([len(t["finished"]) + 1, text, next(i for i, n in t["started"] if n == text)])
        return done

    def note(self, name, row, number, wall, step=None):
        t, a = self.tables[name], self.actor(name)
        steps = sum(j[1] == row for j in t["journal"]) + 1 if step is None else step
        t["journal"].append([len(t["journal"]) + 1, row, number, steps, a["life"], a["text"], wall // MS])

    def probe(self, name, life, write, wall):
        if life != self.actor(name)["life"]:
            return "fenced"
        if write:
            self.note(name, -1, "probe", wall, 0)
        return "committed"


class LabServer(C.Server):
    """A server with the shim of the lab around it: its lines, its holds, its wake-ups, its probes."""
    def __init__(self, world, name, build, settings):
        self.standing, self.backlog, self.starts, self.settings = None, [], 0, settings
        point, count, how = (settings.get("LAB_HOLD") or "none:0:none").split(":")
        self.point, self.left, self.how = point, int(count), how
        how, ms = (settings.get("LAB_WAKE") or "none:0").split(":")
        self.wakes, self.wake_ms = how, int(ms)
        super().__init__(world, name, build)
        self.say("registry", what=2)

    def say(self, event, actor=None, call=None, **f):
        slot = self.actors.get(actor) or {}
        self.w.lab.h.write(event, "server", server=self.name, actor=actor and "id-" + actor, key=actor and KEY % (self.w.lab.name, actor),
                           life=slot.get("text", ""), row=str(self.w.row(call)) if call else "0", call=self.w.number(call) if call else "", **f)

    def line(self, event, actor, **f):
        pass  # the simulator's own history is not written here

    # Holding the process, or only its own thread, at an exact point.
    def wake(self, fn, args):
        if self.alive and self.standing and not (self.standing == "stuck" and fn == self.beat):
            self.backlog.append((fn, args))
        else:
            super().wake(fn, args)

    def stand(self, how):
        self.standing = how

    def go(self):
        self.standing, backlog, self.backlog = None, self.backlog, []
        for fn, args in backlog:
            self.wake(fn, args)

    def reach(self, point, actor, call, then):
        hit = self.left and point == self.point and (call is None or self.w.number(call) != "visit")
        self.left -= bool(hit)
        if not hit or self.left:
            return then()
        self.say("fault", actor, call, fault=self.how, point=point)
        if self.how == "kill":
            return self.w.stop(self.name)
        self.stand(self.how)
        self.backlog.insert(0, (self.released, (point, actor, call, then)))

    def released(self, point, actor, call, then):
        self.say("released", actor, call, point=point)
        then()

    # Starting and ending an actor.
    def opened(self, result, actor, id, only_if):
        slot = self.slot(actor, id)
        if slot and not slot["mind"] and result:
            self.starts += 1
            slot["text"] = self.w.storage.actor(actor)["text"] = "%s/1/%d" % (self.name, self.starts)
            slot["life"], slot["probing"] = result[0], 0
            self.say("woke", actor, new=result[0] == 1)
            if self.wakes == "cronfirst":
                self.arm(actor, slot)
            self.say("loaded", actor, rows=len(result[1]), status=0)
        super().opened(result, actor, id, only_if)
        if slot and slot["mind"]:
            self.next_schedule(actor, slot)

    def forget(self, actor):
        if self.actors[actor]["mind"]:
            self.say("actor_ended", actor, reason="sleep")
        return super().forget(actor)

    def on_stopped(self, actor, gen):
        slot = self.actors.get(actor)
        if slot and slot["gen"] == gen:
            if slot["commits"]:  # the server still hears what became of them
                self.after(10 * MS, self.on_stopped, actor, gen)
            else:
                self.forget(actor)

    # Calls.
    def on_ask(self, conn, actor, call, input, parent):
        self.say("accepting", actor, call, action="check" if self.w.number(call) == "visit" else "order")
        super().on_ask(conn, actor, call, input, parent)

    def do_commit(self, actor, slot, ticket, c):
        send = lambda: C.Server.do_commit(self, actor, slot, ticket, c)  # noqa: E731
        if c["kind"] == "saved":
            self.say("saving", actor, c["call"])
            return self.reach("before_commit", actor, c["call"], send)
        if c["kind"] == "ended":
            self.say("ended", actor, c["call"])
        send()

    def committed(self, result, actor, slot, ticket):
        c = slot["commits"].get(ticket)
        if not c or self.actors.get(actor) is not slot:
            return
        done = lambda: C.Server.committed(self, result, actor, slot, ticket)  # noqa: E731
        if c["kind"] == "ended":
            return done()
        if result != "committed":
            self.say("save_unknown" if c["kind"] == "saved" else "refused", actor, c["call"], status=1, code=result,
                     during="commit" if c["kind"] == "saved" else "wait")
            self.trouble(actor, slot)
            return done()

        def saved():
            self.say(c["kind"], actor, c["call"])
            if self.wakes != "cronfirst":
                self.arm(actor, slot)
            done()
        self.reach("after_commit", actor, c["call"], saved) if c["kind"] == "saved" else saved()

    def do_reply(self, actor, slot, conn, call, value, fault):
        self.say("replied", actor, call, ok=not fault)
        self.w.answer(self.name, "heard", conn, call, value, fault)

    # After the first error the shim goes on trying, twelve times.
    def trouble(self, actor, slot):
        if self.settings.get("LAB_PROBE") and not slot["probing"]:
            slot["probing"] = 12
            self.after(0, self.probe, actor, slot)

    def probe(self, actor, slot):
        slot["probing"] -= 1
        for write in (False, True):
            self.w.transaction(self, lambda write=write: self.w.storage.probe(actor, slot["life"], write, self.wall()), self.probed, actor, write)
        if slot["probing"]:
            self.after(S, self.probe, actor, slot)

    def probed(self, result, actor, write):
        self.say("probe_write" if write else "probe_read", actor, status=int(result != "committed"), code=result)

    # Wake-ups. The database of the actor holds the schedules; the engine holds one alarm.
    def arm(self, actor, slot):
        if not self.wake_ms or self.wakes == "none" or (self.wakes[:4] == "cron" and slot.get("cron")):
            return
        due, a = self.w.now + self.wake_ms * MS, self.w.storage.actor(actor)
        self.say("armed", actor, how=self.wakes, ms=self.wake_ms, status=0)
        if self.wakes in ("raw", "clobber"):
            self.engine_alarm(actor, due)
        if self.wakes != "raw":
            slot["cron"] = True
            job = {"due": due + (3600 * S if self.wakes == "clobber" else 0), "every": self.wake_ms * MS if self.wakes[:4] == "cron" else None}
            self.w.transaction(self, lambda: self.add_job(a, slot["life"], job), self.armed, actor, slot)

    def add_job(self, a, life, job):
        if a["life"] != life:
            return "fenced"
        a.setdefault("jobs", []).append(job)
        return "committed"

    def armed(self, result, actor, slot):
        if self.actors.get(actor) is not slot:
            return
        # Confirmed means: in the actor's database. Is the message to the engine on its way by then? Not always.
        late = self.w.rng.random() < 0.3
        if not late:
            self.next_schedule(actor, slot)
        else:
            self.after(self.w.rng.randrange(2 * MS), self.next_schedule, actor, slot)
        self.say("arm_confirmed" if result == "committed" else "arm_failed", actor, status=int(result != "committed"))
        self.reach("armed", actor, None, lambda: None)

    def next_schedule(self, actor, slot):
        jobs = self.w.storage.actor(actor).get("jobs")
        if jobs and self.actors.get(actor) is slot and slot["life"] == self.w.storage.actor(actor)["life"]:
            due = min(j["due"] for j in jobs)
            self.engine_alarm(actor, due)
            self.after(max(0, due - self.w.now), self.run_jobs, actor, slot)

    def engine_alarm(self, actor, due):
        self.w.send(self.name, "placement", "engine_alarm", actor, due, None)

    def run_jobs(self, actor, slot):
        a = self.w.storage.actor(actor)
        if self.actors.get(actor) is not slot or a["life"] != slot["life"]:
            return
        ripe = [j for j in a["jobs"] if j["due"] <= self.w.now]
        for j in ripe:
            self.say("due", actor)
            if j["every"]:
                j["due"] = self.w.now + j["every"]
            else:
                a["jobs"].remove(j)
        if ripe:
            self.engine_alarm(actor, min([j["due"] for j in a["jobs"]], default=None))
            self.next_schedule(actor, slot)

    def on_ring(self, actor, token):
        pass  # not answered: the library runs its schedules by its own clock; an alarm set by hand means nothing to it


class LabWorld(C.World):
    def __init__(self, seed, lab, settings):
        self.lab, self.rows, self.futures = lab, {}, {}
        limits = dict(rivet.TIMES, skew=1)
        for name, there in (("threshold", "node_lost_threshold"), ("ack", "alarm_ack_timeout_ms"), ("move", "actor_stop_threshold")):
            if there in settings:
                limits[name] = settings[there] * MS
        super().__init__(seed, today, 0, limits, vague=True, placement=rivet.Rivet)
        self.storage = LabStorage(self)

    def row(self, call):
        return self.rows.setdefault(call, len(self.rows) + 1)

    def number(self, call):
        return "visit" if call.startswith("visit-") else call

    def journal(self, *a, **f):
        pass

    def driver(self, *a, **f):
        pass

    def stop(self, name):
        super().stop(name)
        for call, (actor, future) in self.futures.items():  # whoever waits for an answer from there hears an error at once
            if not future.done() and self.placement.at.get(actor, {}).get("server") == name:
                self.at(MS, self.on_unknown, None, call)

    def ask_once(self, actor, call, ops):
        self.programs[call] = ops
        f = asyncio.get_running_loop().create_future()
        self.futures[call] = (actor, f)
        self.send("callers", "placement", "ask", ("lab", len(self.futures)), actor, call, None)
        return f

    def on_heard(self, conn, call, value, fault):
        if not self.futures[call][1].done():
            self.futures[call][1].set_result((True, call) if not fault else (False, fault))

    def on_unknown(self, conn, call):
        if not self.futures[call][1].done():
            self.futures[call][1].set_result((False, "ask again"))


# ---- the module `lab`, as the scenarios know it
class History:
    def __init__(self, world_of, path, name):
        self.world_of, self.path, self.run, self.seq, self.all = world_of, path, name, collections.Counter(), []

    def write(self, event, /, writer="driver", **more):
        self.seq[more.get("server") if writer == "server" else writer] += 1
        now = self.world_of().now
        line = dict(run=self.run, writer=writer, seq=self.seq[more.get("server") if writer == "server" else writer], mono_ns=now,
                    wall_ns=C.WALL + now, event=event, **more)
        self.all.append(line)
        return line

    async def until(self, what, limit, /, **match):
        end = self.world_of().now + limit * S
        while True:
            for x in self.all:
                if x["event"] == what and all(x.get(k) == v for k, v in match.items()):
                    return x
            if self.world_of().now > end:
                return None
            await asyncio.sleep(0.05)


class Process:
    def __init__(self, server):
        self.s, self.pid = server, 1

    async def wait(self, limit):
        end = self.s.w.now + limit * S
        while self.s.alive:
            if self.s.w.now > end:
                raise RuntimeError("the server did not stop")
            await asyncio.sleep(0.05)


class Server:
    def __init__(self, lab, name, port=0, **more):
        self.lab, self.name = lab, name
        lab.h.write("started", server=name, pid=1, settings=more)
        self.s = lab.world.servers[name] = LabServer(lab.world, name, "b1", more)
        self.p = Process(self.s)

    async def ready(self):
        await asyncio.sleep(0.1)
        return self

    def fault(self, what):
        self.lab.h.write("fault", fault=what, server=self.name)
        if what == "stop":
            self.lab.world.stop(self.name)
        elif what == "pause":
            self.s.stand("stop")
        elif self.s.alive:
            self.s.go()


class Wire:
    port = 0

    async def start(self, lab, to):
        self.lab = lab
        return self

    def cut(self):
        self.lab.h.write("fault", fault="split")
        self.lab.world.split("A", ["placement", "storage", "callers"], None, True)

    def heal(self):
        self.lab.h.write("fault", fault="heal", held_messages=len(self.lab.world.kept))
        self.lab.world.unsplit(set(self.lab.world.splits))


class Engine:
    labs = {}

    def __init__(self, settings, port):
        self.pegboard, self.port = settings, port


async def http(port, method, path, body=None, limit=20):
    """The only request of this kind in the scenarios: move an actor by hand."""
    actor = re.fullmatch(r"/actors/id-(\w+)/reschedule\?namespace=default", path).group(1)
    Engine.labs[port].world.placement.move(actor)
    return 200, {}


class Lab:
    seed = 1

    def __init__(self, folder, name, engine):
        self.name, self.engine, self.visits = name, engine, 0
        self.h = History(lambda: self.world, "%s/%s.jsonl" % (folder, name), name)
        self.world = types.SimpleNamespace(now=0)
        self.world = LabWorld("%s %d" % (name, Lab.seed), self, engine.pegboard)
        Engine.labs[engine.port] = self
        self.h.write("run", versions={"simulator": 7, "seed": Lab.seed})
        self.h.write("engine", settings=engine.pegboard)

    async def order(self, key, number, wait_ms, action="order", limit=30):
        self.h.write("sent", key=key, call=number, action=action)
        ops = [dict(o) for o in ORDER]
        ops[1]["wait"] = wait_ms * MS
        try:
            ok, text = await asyncio.wait_for(self.world.ask_once(key, number, ops), limit)
            asked = next((i for i, n, _ in self.world.storage.tables[key]["finished"] if n == "#%s#" % number), None)
            self.h.write("heard", key=key, call=number, ok=ok, http=200 if ok else 500, value={"text": text, "asked": asked} if ok else text)
        except asyncio.TimeoutError:
            self.h.write("gave_up", key=key, call=number, why="TimeoutError")

    async def visit(self, key, limit=60, each=5):
        self.h.write("visit", key=key)
        end = self.world.now + limit * S
        while self.world.now < end:
            self.visits += 1
            try:
                ok, last = await asyncio.wait_for(self.world.ask_once(key, "visit-%d" % self.visits, VISIT), each)
                if ok:
                    return self.h.write("visit_answered", key=key, value=None)["mono_ns"]
            except asyncio.TimeoutError:
                last = "TimeoutError"
            await asyncio.sleep(0.2)
        self.h.write("visit_failed", key=key, last=last)

    async def collect(self, keys):
        for key in keys:
            t = self.world.storage.tables[key]
            for r in t["journal"]:
                self.h.write("commit", "journal", key=key, pos=r[0], row=str(r[1]), call=r[2], step=r[3], life=r[4], server=r[5], at_ms=r[6])
            left = [[self.world.row(c), r["due"]] for c, r in self.world.storage.actor(key)["rows"].items()]
            self.h.write("final", key=key, tables=dict(t, frozen=left))


class Clock(selectors.SelectSelector):
    """When asyncio would sleep, the simulator goes on to its next event or to the end of the sleep."""
    world = None

    def select(self, timeout=None):
        w = self.world
        if timeout is None or timeout > 0:
            nxt = w.heap[0][0]
            w.run(nxt if timeout is None else min(nxt, w.now + max(1, int(timeout * S))))
        return []


def scenarios():
    here = types.ModuleType("lab")
    here.__dict__.update(ROOT=ROOT, Engine=Engine, Lab=Lab, Server=Server, Wire=Wire, http=http)
    sys.modules["lab"] = here
    real = load("real_run", "sim", "lab28", "run.py")

    async def to_thread(fn, *args):  # only used to wait for a process
        return await fn(*args)
    real.asyncio = types.SimpleNamespace(**dict(vars(asyncio), to_thread=to_thread))
    return real.SCENARIOS


def play(name, scenario, seed, folder=None):
    Lab.seed = seed
    settings, story, _ = scenario
    lab = Lab(folder or "", name, Engine(settings, 1))
    clock = Clock()
    clock.world = lab.world
    loop = asyncio.SelectorEventLoop(clock)
    loop.time = lambda: lab.world.now / S
    try:
        loop.run_until_complete(asyncio.wait_for(story(lab), 170))
    except (RuntimeError, asyncio.TimeoutError) as e:
        lab.h.write("broken_run", why="%s: %s" % (type(e).__name__, e))
    finally:
        loop.close()
    if folder:
        os.makedirs(folder, exist_ok=True)
        with open(lab.h.path, "w") as f:
            f.writelines(json.dumps(x) + "\n" for x in lab.h.all)
    return lab.h.all


def starts(lines):
    """Seconds from the first fault to the first start of each actor on another server."""
    fault, first = next((x for x in lines if x["event"] == "fault"), None), {}
    for x in lines:
        if fault and x["event"] == "woke" and x["server"] != "A" and "other" not in x["key"]:
            first.setdefault(x["key"], (x["mono_ns"] - fault["mono_ns"]) / S)
    return sorted(first.values())


def paths(lines):
    """What each server did for each call and each actor, in order. Times, bytes and the turns of different calls are left out,
    and so are the order and the number of wake-up lines that follow each other: they are milliseconds apart."""
    out, wakeups = collections.defaultdict(list), ("armed", "arm_confirmed", "due")
    numbers = {(x["key"], x["row"]): x["call"] for x in lines if x.get("row", "0") != "0" and x.get("call")}  # a second life knows only the row
    for x in sorted((x for x in lines if x["writer"] == "server"), key=lambda x: x["mono_ns"]):
        e = x["event"]
        if e == "registry":
            continue
        key = re.sub(r'\W', "", x.get("key") or "").replace(re.sub(r"\W", "", x["run"]), "")
        failed = " failed" if x.get("status") or x.get("ok") is False else ""
        call = x.get("call") or numbers.get((x.get("key"), x.get("row")))
        if call and call != "visit":
            out[x["server"], key, call].append(e + failed)
        elif e in ("woke", "loaded", "actor_ended", "armed", "arm_confirmed", "due"):
            if e == "loaded":
                failed += " %s" % ("rows" if x.get("rows") else "nothing")
            path = out[x["server"], key, "(actor)"]
            if e in wakeups:
                before = path.pop() if path and path[-1].startswith("wake-up:") else "wake-up:"
                path.append("wake-up:" + ",".join(sorted(set(before[8:].split(",")) - {""} | {e + failed})))
            else:
                path.append(e + failed)
        elif e.startswith("probe") and out[x["server"], key, "(probes)"][-2:].count(e + failed) == 0:
            out[x["server"], key, "(probes)"].append(e + failed)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("names", nargs="*")
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--keep")
    p.add_argument("--against")
    a = p.parse_args()
    fine = True
    for name, scenario in scenarios().items():
        if a.names and name not in a.names:
            continue
        want, words, why, times, differs = scenario[2], [], [], [], []
        there = os.path.join(a.against, name + ".jsonl") if a.against else None
        real = [json.loads(x) for x in open(there)] if there and os.path.exists(there) else None
        for seed in range(1, a.seeds + 1):
            lines = play(name, scenario, seed, a.keep and os.path.join(a.keep, str(seed)))
            bad, void = check.judge(lines)
            rules = sorted({b.split()[0].strip(":") for b in bad})
            words.append("does not count" if void else "+".join(rules) or "pass")
            why += (void + bad)[:2]
            times += starts(lines)
            if real:
                mine, theirs = paths(lines), paths(real)
                differs.append([(k, mine.get(k, []), theirs.get(k, [])) for k in sorted(set(mine) | set(theirs)) if mine.get(k) != theirs.get(k)])
        ok = all(w == want or (want == "any" and w in ("pass", "A1")) for w in words)
        fine &= ok
        said = ", ".join("%s %dx" % x for x in collections.Counter(words).most_common())
        print("%s %-24s %-28s expected %-5s%s" % ("ok " if ok else "BAD", name, said, want,
              "  starts elsewhere after %.1f to %.1f s" % (min(times), max(times)) if times else ""))
        if not ok:
            print("      " + "\n      ".join(sorted(set(why))[:4]))
        if real:
            least = min(differs, key=len)
            fine &= not least
            print("      events: " + ("the same" if not least else "%d paths differ" % len(least)))
            for k, m, t in least[:3]:
                print("        %s\n          simulator: %s\n          engine:    %s" % (" ".join(k), " ".join(m), " ".join(t)))
        elif a.against:
            print("      events: no history of the engine")
    return 0 if fine else 1


if __name__ == "__main__":
    sys.exit(main())
