#!/usr/bin/env python3
"""The keeper in front of the demo's server (demo/still-here): 48 actors with 64 waiting calls each on one server, `kill -9`, and the keeper's
next server. How long until all 48 actors are there? The demo's own checks judge the picture and the history; nothing in demo/ is changed.

usage: dots.py told|asked|silent...      after demo/still-here/build.sh and `sample.py > build/still/test.png`
  told     the engine is told, and nobody asks: the actors' own alarms, one every 5 s, bring them back
  asked    the engine is told, and somebody asks for all 48 at once
  silent   the keeper only starts the server again (KEEPER_TELL=0), and somebody asks: the engine's own wait
The engine has its default threshold (40 s) and the two settings of SETTINGS.md. Busy machine: times show the size.
"""
import argparse, asyncio, json, os, pathlib, signal, statistics, subprocess, sys, time, types
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ |= {"LAB_BIN": ROOT + "/build/still/server", "LAB_IMAGE": ROOT + "/build/still/dot.elf"}
sys.path[:0] = [ROOT + "/lab", ROOT + "/history", ROOT + "/demo/still-here"]
import lab, still

PORT = int(os.environ.get("LAB_PORT", 27420))
QUICK = dict(actor_stop_resend_ms=200, gateway_start_poll_after_ms=100, gateway_start_poll_interval_ms=100)


class Server:
    """What the demo takes for its first server and, later, for its second one: both are lives under one keeper."""
    keeper = how = None
    def __init__(self, l, name, **more):
        self.l, self.name = l, name
        if name == "A":
            first = f"{l.folder}/first"
            env = lab.settings(l, name, f"{l.folder}/go", **more) | ({"KEEPER_TELL": "0"} if self.how == "silent" else {})
            Server.log = f"{l.folder}/dots.keeper.log"
            Server.keeper = subprocess.Popen([sys.executable, ROOT + "/tools/keeper/keeper.py", "/bin/sh", "-c",
                f'if [ -e "{first}" ]; then export LAB_SERVER=B; else : > "{first}"; fi; exec "$0" "$1"', lab.SERVER, lab.IMAGE], env=env, cwd=l.folder, stdout=open(Server.log, "w"), stderr=subprocess.STDOUT)
            l.servers.append(types.SimpleNamespace(p=Server.keeper))
        self.p = types.SimpleNamespace(pid=None, returncode=None)

    async def ready(self):
        if not await self.l.h.until("registry", 40, server=self.name, what=2): raise RuntimeError(f"{self.name} did not become ready")
        self.p.pid = pids()[-1]
        return self

    def fault(self, what):
        assert what == "stop"
        Server.at = self.l.h.write("fault", fault="stop", server=self.name)["mono_ns"]
        os.kill(self.p.pid, signal.SIGKILL)
        while f"server {self.p.pid} ended with -9" not in open(Server.log).read(): time.sleep(0.002)
        self.p.returncode = -9
        if self.how != "told": Server.asking = [asyncio.create_task(self.l.visit(str(k), 90, 60)) for k in range(48)]


def pids(): return [int(x.split()[-1]) for x in open(Server.log) if x.startswith("keeper: started server ")]


async def run(how):
    Server.how, Server.asking = how, []
    engines = []
    def engine(folder, port, **_):
        engines.append(lab.Engine(folder, PORT, **QUICK)); return engines[-1]
    still.lab = types.SimpleNamespace(**{k: getattr(lab, k) for k in dir(lab) if k[:2] != "__"} | {"Server": Server, "Engine": engine})
    opt = argparse.Namespace(demo="still-here", image=ROOT + "/build/still/test.png", auto=True, control=False, rows=48, wait_ms=45000, saving="on", against=None)
    try: await still.main(opt)
    finally:
        for t in Server.asking: t.cancel()
        if Server.keeper:
            if Server.keeper.poll() is None: Server.keeper.kill(); Server.keeper.wait()
            for pid in pids():    # what the keeper leaves behind; only processes that are still our server
                if lab.out(["ps", "-o", "command=", "-p", str(pid)]).startswith(lab.SERVER): os.kill(pid, signal.SIGKILL)
        x = [json.loads(l) for l in open(engines[0].folder + "/dots.jsonl")]
        first = lambda e: sorted({k: (min(i["mono_ns"] for i in x if i["event"] == e and i.get("server") == "B" and i.get("key") == k) - Server.at) / 1e6
                                  for k in {i["key"] for i in x if i["event"] == e and i.get("server") == "B"}}.values())
        say = lambda t: dict(actors=len(t), first_ms=round(t[0]), middle_ms=round(statistics.median(t)), last_ms=round(t[-1])) if t else {}
        print(json.dumps(dict(how=how, result=json.load(open(engines[0].folder + "/result.json"))["status"], starting=say(first("starting")), loaded=say(first("loaded")),
                              keeper=[l[8:].strip() for l in open(Server.log) if l.startswith("keeper: ") and "tell" in l or "told" in l])), flush=True)


if __name__ == "__main__":
    if not sys.argv[1:] or set(sys.argv[1:]) - {"told", "asked", "silent"}: sys.exit(__doc__)
    failed = 0
    for how in sys.argv[1:]:
        try: asyncio.run(run(how))
        except Exception as e: failed = 1; print(how, "did not run to its end:", type(e).__name__, e, flush=True)
    sys.exit(failed)
