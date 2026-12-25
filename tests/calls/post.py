#!/usr/bin/env python3
"""calls/post.c, the real way to other actors, against a small gateway in this program, on this machine only.

usage: post.py [planted]    planted: takes checks out one at a time; each must turn a test red"""
from concurrent.futures import ThreadPoolExecutor
import http.server, os, re, subprocess, sys, tempfile, threading, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); TOKEN = "tok&c0ffee"


def build(out, change=None):
    src = open(ROOT + "/calls/post.c").read()
    if change: assert src.count(change[0]) == 1, change; src = src.replace(*change)
    with tempfile.NamedTemporaryFile("w", suffix=".c", dir=ROOT + "/calls") as f:
        f.write(src); f.flush()
        flags = [] if sys.platform == "darwin" else ["-D_GNU_SOURCE", "-ldl"]
        subprocess.run(["clang" if sys.platform == "darwin" else "gcc", "-O1", "-g", "-fsanitize=address,undefined", "-w", "-std=gnu11", "-I" + ROOT + "/runner", "-I" + ROOT + "/build/include", ROOT + "/tests/calls/post.c", f.name] + [ROOT + "/" + x for x in ("calls/cbor.c", "calls/seal.c", "runner/codec.c", "runner/walls/sha256.c")] + ["-o", out] + flags, check=True)


class Gateway(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"])); self.server.seen.append((self.path, dict(self.headers), body))
        act = urllib.parse.urlparse(self.path).path.rsplit("/", 1)[1]; status, out = 200, b"\xa1\x66output\x82\x01\x02"
        if act == "wrong": status = 500
        if act == "nobody": status = 404
        if act == "half": out = out[:-1]
        if act == "none": out = b"\xa1\x65other\x01"
        if act == "huge": out = b"\xa1\x66output\x5a\x00\x20\x00\x00" + b"x" * (1 << 21)
        if act == "big": out = b"\xa1\x66output\x59\xff\x00" + b"x" * 0xff00
        if act == "away": self.close_connection = True; self.connection.close(); return
        if act == "hang": self.server.stop.wait(15); return
        if act == "move": self.send_response(307); self.send_header("location", f"http://127.0.0.1:{self.server.server_port}/gateway/thief/action/steal"); self.send_header("content-length", "0"); self.end_headers(); return
        try: self.send_response(status); self.send_header("content-length", str(len(out))); self.end_headers(); self.wfile.write(out)
        except OSError: pass


def ask(program, letters, **env):
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Gateway); s.handle_error = lambda *a: None; s.seen, s.stop, s.daemon_threads = [], threading.Event(), True; threading.Thread(target=s.serve_forever, daemon=True).start()
    e = {k: v for k, v in os.environ.items() if not k.startswith("RIVET_")}; e.update(RIVET_ENDPOINT=f"http://127.0.0.1:{s.server_port}/", RIVET_NAMESPACE="my space", RIVET_TOKEN=TOKEN, RIVET_POOL="p,1"); e.update({k: v.replace("PORT", str(s.server_port)) for k, v in env.items()})
    e = dict({k: v for k, v in e.items() if v != "-"}, ASAN_OPTIONS="detect_leaks=0")
    p = subprocess.run([program] + letters, env=e, capture_output=True, text=True, timeout=40); s.stop.set(); s.shutdown(); s.server_close()
    return dict(l.split(" ", 1) for l in p.stdout.splitlines() if " " in l), s.seen, p


def tests(program):
    bad = []
    def want(what, x, y): bad.extend([] if x == y else [f"{what}: {x!r}"[:200]])
    said, seen, p = ask(program, ["shop/a b/c,d//e\\f?buy it", "=shop/x?get", "shop?bare", "id=ac/tor?_visit", "watcher?_store"]); want("messages", p.stderr, "")
    q = "?rvt-namespace=my%20space"; new = q + "&rvt-method=getOrCreate&rvt-pool=p%2C1&rvt-crash-policy=sleep"
    want("the addresses", sorted(x[0] for x in seen), sorted(["/gateway/shop/action/buy%20it" + new + "&rvt-key=a%20b%2Cc%5C%2Cd%2C%5C0%2Ce%5C%5Cf", "/gateway/shop/action/get" + q + "&rvt-method=get&rvt-key=x", "/gateway/shop/action/bare" + new, "/gateway/ac%2Ftor/action/_visit" + q, "/gateway/_frozen_watcher/action/_store" + new + "&rvt-key=p%5C%2C1"]))
    want("the bodies", {x[2] for x in seen}, {b"\xa1\x7a\0\0\0\x04args\x81\x01"})
    want("the token", {x[1].get("x-rivet-token") for x in seen}, {TOKEN}); want("the encoding", {x[1].get("x-rivet-encoding") for x in seen}, {"cbor"}); want("the answers", all(l.endswith("ok 820102") for l in p.stdout.splitlines()), True)
    want("how many answers", len(p.stdout.splitlines()), 5)
    said, seen, p = ask(program, [f"s/k?{a}" for a in ("wrong", "nobody", "half", "none", "huge", "big", "away", "move", "fine")])
    want("what counts as an answer", {k.split("?")[1]: v.split(" ")[0] for k, v in said.items()}, dict(wrong="no", nobody="nobody", half="no", none="no", huge="no", big="ok", away="no", move="no", fine="ok"))
    want("a redirect", [x for x in seen if "thief" in x[0]], []); want("a big answer", said.get("s/k?big"), "ok 65283 bytes")
    if TOKEN in p.stderr or "127.0.0.1" in p.stderr or not p.stderr: bad.append("messages: " + p.stderr[:200])
    said, seen, p = ask(program, ["drop:s/k?hang", "s/k?fine"]); want("a request that nobody waits for", (said, p.returncode), ({"s/k?fine": "ok 820102"}, 0))
    said, _, p = ask(program, ["s/k?fine"], RIVET_ENDPOINT="http://127.0.0.1:1"); want("nobody there", said, {"s/k?fine": "no "})
    _, seen, _ = ask(program, ["s/k?fine"], RIVET_ENDPOINT="http://n%20s:t%26k@127.0.0.1:PORT", RIVET_NAMESPACE="-", RIVET_TOKEN="-"); want("an endpoint with everything in it", [(x[0].split("&")[0], x[1].get("x-rivet-token")) for x in seen], [("/gateway/s/action/fine?rvt-namespace=n%20s", "t&k")])
    for env in (dict(RIVET_ENDPOINT="ftp://x:secret@y"), dict(RIVET_ENDPOINT="http://n:secret@127.0.0.1:1"), dict(RIVET_ENDPOINT="http://"), dict(RIVET_ENDPOINT="http://n:%zzsecret@h", RIVET_NAMESPACE="-", RIVET_TOKEN="-"), dict(RIVET_TOKEN="secret\r\nx: y")):
        _, seen, p = ask(program, ["s/k?fine"], **env)
        if not p.stdout.startswith("off: ") or seen or "secret" in p.stdout + p.stderr: bad.append(f"a wrong setting: {env} {p.stdout}"[:200])
    return bad


PLANTED = {
    "any status counts": ("status == 404 ? -1 : status == 200", "1"), "that there is no such actor is not said": ("status == 404 ? -1 : ", ""), "silence says that there is no such actor": ("bad ? 0 : status", "bad ? -1 : status"), "a broken answer counts": ("ok = ok != 1 ? ok : cbor_skip(p, l->answer.n, 0) == l->answer.n && cbor_field(p, l->answer.n, \"output\", &out)", "ok = ok != 1 ? ok : (out = (rk_str){p, l->answer.n}, 1)"),
    "no limit for an answer": ("if (l->answer.n + n > MOST_ANSWER) return 0;", ""), "the comma in a key is not marked": (" || s.ptr[i] == ','", ""), "an empty part of a key vanishes": ('if (!s.len) put(b, "\\\\0");', ""),
    "an address is not escaped": ('else snprintf(x, 4, "%%%02X", (uint8_t)p[i]), raw(b, x, 3);', "else raw(b, p + i, 1);"), "the message names the address": ('curl.easy_strerror(bad))', 'l->url.p)'),
    "the token is not sent": ("if (*token) {", "if (0) {"), "a line break in the token passes": ('if (strpbrk(token, "\\r\\n"))', "if (0)"), "an actor that must exist is made": ("create = rn(&r) != 0;", "create = 1;"), "a dropped request is still heard": ("(*e)->then = 0, finish(e, 0)", "finish(e, 0)")}
with tempfile.TemporaryDirectory() as t:
    build(t + "/post"); bad = tests(t + "/post"); print("post:", "RED" if bad else "green", *bad, sep="\n    " if bad else " "); fail = bool(bad)
    if "planted" in sys.argv:
        def one(x):
            out = f"{t}/p{x[0]}"; build(out, x[1][1])
            try: return x[1][0], tests(out)
            except subprocess.TimeoutExpired: return x[1][0], ["it never ends"]
        with ThreadPoolExecutor(int(os.environ.get("JOBS", 4))) as pool: found = list(pool.map(one, enumerate(PLANTED.items())))
        for name, got in found:
            print("red   " if got else "MISSED", name, " (" + (got or [""])[0][:110] + ")"); fail |= not got
sys.exit(fail)
