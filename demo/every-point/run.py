#!/usr/bin/env python3
"""A picture in which every point is one call in a computer of its own. Build with demo/every-point/build.sh first.

usage: run.py                     opens the page and begins when it is there
       run.py --no-page           the same run, told here only
       run.py --replay FILE       shows a run that was recorded, with its own times. Every run with a page leaves its recording
  --side N        N times N points: 200, 400, 500, 600, 800 or 1000 (the usual)
  --processes N   server processes, 1 to 8 (4)
  --limit MS      computing time of a call, after which the server stops it (5)
"""
import argparse, glob, gzip, http.server, json, os, platform, re, shutil, signal, struct, subprocess, sys, tempfile, threading, time, webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import picture
from picture import BUILD, HERE, POINT, START

PORT = int(os.environ.get("POINT_PORT", 7940))


def machine():
    """What this ran on, for the recording: the processor, and on a Mac where the power comes from and its power mode."""
    def said(*a):
        try: return subprocess.run(a, capture_output=True, text=True).stdout
        except OSError: return ""
    if platform.system() != "Darwin": return platform.system() + " " + platform.machine(), ""
    mode = re.search(r"^ *(?:low)?powermode +(\d)", said("pmset", "-g"), re.M)
    source = "mains power" if "AC Power" in said("pmset", "-g", "batt") else "battery"
    return said("sysctl", "-n", "machdep.cpu.brand_string").strip(), source + (", low power mode " + ("on" if mode[1] == "1" else "off") if mode else "")


class Run:
    """The server at work. `more` gives what was answered since the last time."""
    def __init__(self, side, processes, limit):
        self.side, self.processes, self.limit = side, processes, limit
        self.folder = tempfile.mkdtemp(prefix="every-point-")
        self.planned = picture.mistakes(side)
        open(self.folder + "/points", "wb").write(self.planned)
        self.control = picture.control(side)
        self.server, self.seen, self.result, self.right, self.wrong = None, [0] * processes, None, 0, 0

    def begin(self):
        f = self.folder
        env = {k: v for k, v in os.environ.items() if not k.startswith("FROZEN_") and k != "DURABLE" or k == "FROZEN_LOCK_PAGES"}
        self.locked = os.environ.get("FROZEN_LOCK_PAGES", "0") != "0"
        env.update(POINTS=f + "/points", SIDE=str(self.side), TOLD=f + "/told", LOG=f + "/log", DB=":memory:", ACTOR="point", LOOP="1", LOOP_CALL="shade:0x",
                   LOOP_AT=str(int(time.time() * 1000) + 700), HOURS="1000", FROZEN_PROCESSES=str(self.processes), FROZEN_CPU_MS=str(self.limit), FROZEN_TURN_US="500")
        self.load = os.getloadavg()[0]
        self.date = time.strftime("%Y-%m-%d %H:%M:%S")
        self.server = subprocess.Popen([BUILD + "/server", BUILD + "/point.elf"], env=env, stdout=subprocess.DEVNULL, stderr=open(f + "/said", "w"))

    def boards(self):
        """The files of the processes that have begun."""
        for i in range(self.processes):
            try: b = open(f"{self.folder}/told.{i}", "rb")
            except FileNotFoundError: continue
            with b: yield i, b

    def more(self):
        """[(process, the reasons so far, the new points)], and since when it runs"""
        out, began, last = [], [], []
        for i, b in self.boards():
            top = b.read(START)
            if len(top) < START: continue
            n, why = picture.head(top)
            if n["began"]: began.append(n["began"])
            last.append(n["ended"])
            if n["done"] > self.seen[i]:
                b.seek(START + self.seen[i] * POINT.size)
                points = b.read((n["done"] - self.seen[i]) * POINT.size)
                out.append((i, why, points))
                for place, how, _, steps in POINT.iter_unpack(points):
                    if how: self.wrong += not self.planned[place]
                    elif self.planned[place] or steps != self.control[place]: self.wrong += 1
                    else: self.right += 1
                self.seen[i] = n["done"]
        until = max(last) if len(last) == self.processes and all(last) else time.clock_gettime_ns(time.CLOCK_MONOTONIC)
        return out, max(0, until - min(began)) / 1e9 if began else 0.0

    def over(self):
        ended = self.server.poll() is not None
        if all(os.path.exists(f"{self.folder}/told.{i}.end") for i in range(self.processes)): return True
        if ended: raise SystemExit("the server ended: " + open(self.folder + "/said").read()[-800:])
        return False

    def prove(self):
        files = [open(f"{self.folder}/told.{i}", "rb").read() for i in range(self.processes)]
        rows = [open(f"{self.folder}/told.{i}.rows", "rb").read() for i in range(self.processes)]
        wrong, r = picture.prove(self.side, self.planned, self.control, files, rows)
        self.result = dict(r, faults=wrong, side=self.side, limit_ms=self.limit, load=round(self.load, 1), date=self.date, pages_locked=self.locked)
        return self.result

    def end(self):
        if self.server and self.server.poll() is None:
            self.server.send_signal(signal.SIGTERM)
            try: self.server.wait(20)
            except subprocess.TimeoutExpired: self.server.kill()
        shutil.rmtree(self.folder, ignore_errors=True)


def told(r):
    good = "EVERY POINT IS RIGHT" if not r["faults"] else "NOT RIGHT: " + "; ".join(r["faults"])
    return (f"{r['points']:,} points in {r['seconds']:.2f} s, {r['per_second']:,.0f} calls a second, load {r['load']}{', FROZEN_LOCK_PAGES=1' * r['pages_locked']}\n"
            f"  equal to the control: {r['right']:,}   wrong: {r['wrong']:,}\n"
            f"  divided by zero: {r['divided']:,}   stopped after {r['limit_ms']} ms: {r['stopped']:,}   out of memory: {r['no_memory']:,}\n"
            f"  fresh computers: {r['computers']:,} in {r['machines']} virtual machines of {r['processes']} server processes\n"
            f"  memory compared with a fresh computer's: {r['looked']:,} times, not the same: {r['dirty']:,}\n{good}")


# The page gets frames: a JSON text (its length in 4 bytes, then the text), then the points it names, 8 bytes each.
def frame(what, points=b""):
    text = json.dumps(dict(what, bytes=len(points))).encode()
    return struct.pack("<II", len(text), len(points)) + text + points


def live(run, keep):
    """Frames of a run while it happens, and the same into its recording."""
    def out(*a):
        f = frame(*a)
        keep.write(f)
        return f
    on, power = machine()
    run.begin()
    yield out({"kind": "begin", "side": run.side, "processes": run.processes, "limit_ms": run.limit, "date": run.date, "machine": on, "power": power, "load": round(run.load, 1), "says": picture.SAYS})
    over = False
    while not over:
        over = run.over()  # asked first, so that what comes after it is complete
        new, seconds = run.more()
        for i, why, points in new or [(0, [], b"")]:
            yield out({"kind": "points", "seconds": seconds, "process": i, "why": why, "right": run.right, "wrong": run.wrong}, points)
        time.sleep(0.03)
    yield out({"kind": "proving"})
    yield out(dict(run.prove(), kind="end"))


def again(data, name):
    """The frames of a recording, each at the time it had."""
    at, start = 0, time.time()
    while at < len(data):
        n, m = struct.unpack_from("<II", data, at)
        what = json.loads(data[at + 8:at + 8 + n])
        points = data[at + 8 + n:at + 8 + n + m]
        at += 8 + n + m
        if what["kind"] == "begin": what["replay"] = name
        if what["kind"] == "points": time.sleep(max(0, start + what["seconds"] - time.time()))
        yield frame(what, points)


def serve(source, done):
    """One page, which gets the frames once. Only this machine can reach it."""
    page = open(HERE + "/index.html", "rb").read()
    taken = threading.Lock()

    class Page(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host", "").split(":")[0] not in ("127.0.0.1", "localhost"): return self.send_error(403)
            if self.path == "/":
                self.send_response(200), self.send_header("Content-Type", "text/html; charset=utf-8"), self.send_header("Content-Length", str(len(page))), self.end_headers(), self.wfile.write(page)
            elif self.path == "/run":
                if not taken.acquire(blocking=False): return self.send_error(409, "this run was shown already: start run.py again")
                self.send_response(200), self.send_header("Content-Type", "application/octet-stream"), self.send_header("Cache-Control", "no-store"), self.end_headers()
                try:
                    for f in source: self.wfile.write(f), self.wfile.flush()
                except BaseException as e: done.append(e)
                else: done.append(None)
            else: self.send_error(404)

        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Page)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"http://127.0.0.1:{PORT}/", flush=True)
    if not os.environ.get("NO_BROWSER"): webbrowser.open(f"http://127.0.0.1:{PORT}/")
    while not done: time.sleep(0.1)
    if done[0]: raise done[0]


def main():
    a = argparse.ArgumentParser(usage=__doc__)
    a.add_argument("--no-page", action="store_true"), a.add_argument("--replay")
    a.add_argument("--side", type=int, default=1000, choices=(200, 400, 500, 600, 800, 1000))
    a.add_argument("--processes", type=int, default=4, choices=range(1, 9)), a.add_argument("--limit", type=int, default=5)
    a = a.parse_args()
    if a.replay:
        return serve(again(gzip.open(a.replay, "rb").read(), os.path.basename(a.replay)), [])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so that the server ends too
    run = Run(a.side, a.processes, a.limit)
    try:
        if a.no_page:
            run.begin()
            while not run.over(): time.sleep(0.05)
            run.prove()
        else:
            os.makedirs(BUILD + "/runs", exist_ok=True)
            name = BUILD + "/runs/" + time.strftime("%Y%m%d-%H%M%S") + ".run"
            with open(name, "wb") as keep: serve(live(run, keep), [])
            with open(name, "rb") as f, gzip.open(name + ".gz", "wb", 6) as z: shutil.copyfileobj(f, z)
            os.remove(name)
            print("recorded:", os.path.relpath(name + ".gz"))
        print(told(run.result))
        print(json.dumps(run.result), file=open(BUILD + "/last.json", "w"))
        return bool(run.result["faults"])
    finally: run.end()


if __name__ == "__main__": sys.exit(main())
