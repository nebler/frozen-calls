#!/usr/bin/env python3
"""tests/chaos.py must fail if an actor gives no answer in the end. A small stand-in for the engine; no server is started. About 35 s."""
import http.server, json, os, re, subprocess, sys, threading

os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.makedirs("build/logs", exist_ok=True)


def engine(silent):
    class Gateway(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            check, actor = "/action/check?" in self.path, int(re.search(r"rvt-key=[^&]*-(\d+)&", self.path)[1])
            said = {"error": "unavailable"} if check and actor in silent else {"output": {"started": 2, "finished": 2, "twice": 0}}
            body = json.dumps(said).encode()
            self.send_response(200), self.send_header("Content-Length", str(len(body))), self.end_headers(), self.wfile.write(body)

        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server.server_port


def chaos(silent):
    env = dict(os.environ, ENGINE_PORT=str(engine(silent)), SERVER="/usr/bin/true")
    return subprocess.Popen([sys.executable, "tests/chaos.py", f"test{len(silent)}", "6", "3", "0"], env=env, stdout=subprocess.PIPE, text=True)


good = 1
for silent, p in [(s, chaos(s)) for s in (set(), {1}, {0, 1, 2})]:
    said = p.communicate(timeout=120)[0].splitlines()[-1]
    want = f"NOT COMPLETE: {len(silent)} of 3 actors gave no answer" if silent else "all 3 actors counted"
    right = want in said and p.returncode == bool(silent) and f"started {2 * (3 - len(silent))}," in said
    print("ok " if right else "WRONG", f"{len(silent)} silent, exit {p.returncode}: {said}")
    good &= right
sys.exit(not good)
