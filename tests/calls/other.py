#!/usr/bin/env python3
"""The bytes of requests between actors (calls/other.c): what a program may ask for, what counts as a reply, and what a saved request
looks like. Also every one of them cut off at every place, with a sanitizer that sees whoever reads too far.

usage: other.py [planted]    planted: takes checks out one at a time; each must turn a test red"""
import os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); MOST = 65472  # WALL_BOX


def build(out, change=None):
    src = open(ROOT + "/calls/other.c").read()
    if change: assert src.count(change[0]) == 1, change; src = src.replace(*change)
    with tempfile.NamedTemporaryFile("w", suffix=".c", dir=ROOT + "/calls") as f:
        f.write(src); f.flush(); mac = sys.platform == "darwin"
        subprocess.run(["clang" if mac else "gcc", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize=alignment", "-w", "-std=gnu11"] + ([] if mac else ["-D_GNU_SOURCE"]) + ["-I" + ROOT + "/runner", "-I" + ROOT + "/build/include", ROOT + "/tests/calls/other.c", f.name]
                       + [ROOT + "/" + x for x in ("calls/seal.c", "calls/cbor.c", "runner/codec.c", "runner/walls/sha256.c")] + ["-o", out], check=True)


def n(x): return x.to_bytes(8, "little")
def t(x): x = x.encode() if isinstance(x, str) else x; return n(len(x)) + x
def c(x): return bytes([0x78, len(x)]) + x.encode() if len(x) < 256 else b"\x7a" + len(x).to_bytes(4, "big") + x.encode()
def m(**k): return bytes([0xa0 | len(k)]) + b"".join(c(a) + (b if isinstance(b, bytes) else c(b)) for a, b in k.items())
def request(name="shop", key=("a",), id="", may=1, action="buy", args=b"\x01", heads=()): return t(name) + n(len(key)) + b"".join(map(t, key)) + t(id) + n(may) + t(action) + t(args) + n(len(heads)) + b"".join(t(a) + t(b) for a, b in heads)
def dead(v): return request(heads=[("frozen-deadline-ms", v)])


CHILD = "ask:" + "5a" * 32; ROW = bytes.fromhex("46525A4EE8030000") + t(CHILD) + t(request()) + b"place"
SAID = [  # (what it is, kind, bytes, how the answer begins)
    ("a request", "request", request(), "buy 1 -1"), ("a long key", "request", request(key=["k"] * 128), "buy 1 -1"), ("a key that is too long", "request", request(key=["k"] * 129), "no: a key"), ("a count of parts from nowhere", "request", t("s") + n(1 << 62), "no: a key"),
    ("no name", "request", request(name=""), "no: the request names"), ("no action", "request", request(action=""), "no: the request names"), ("a name that is too long", "request", request(name="n" * 201), "no: the request names"), ("an ID that is too long", "request", request(id="n" * 201), "no: the request names"),
    ("an action that is too long", "request", request(action="n" * 201), "no: the request names"), ("an action of the servers", "request", request(action="_remove"), "no: an action whose"), ("no input", "request", request(args=b""), "no: the input"), ("half an input", "request", request(args=b"\x82\x01"), "no: the input"), ("two inputs", "request", request(args=b"\x01\x02"), "no: the input"),
    ("a deadline", "request", dead("5000"), "buy 1 5000"), ("another header", "request", request(heads=[("x-other", "1")]), "no: only the header"), ("a deadline of 0", "request", dead("0"), "no: frozen-deadline-ms has to be a number above"), ("no deadline", "request", dead(""), "no: frozen-deadline-ms has to be a number above"),
    ("a deadline before now", "request", dead("-5"), "no: frozen-deadline-ms has to be a number"), ("a deadline that is no number", "request", dead("5s"), "no: frozen-deadline-ms has to be a number"), ("a deadline that no clock has", "request", dead("9" * 13), "no: frozen-deadline-ms has to be a number"), ("something behind it", "request", request() + b"x", "no: the request is cut"),
    ("an answer", "reply", m(frozen_call="answered", value=b"\x05"), "1 " + (n(0) + t(b"\x05")).hex()), ("no value", "reply", m(frozen_call="answered"), "0"), ("nothing", "reply", b"", "0"), ("something behind the answer", "reply", m(frozen_call="answered", value=b"\x05") + b"\x01", "0"),
    ("the largest answer", "reply", m(frozen_call="answered", value=b"\x59" + (MOST - 19).to_bytes(2, "big") + b"x" * (MOST - 19)), "1 "), ("an answer one byte too large", "reply", m(frozen_call="answered", value=b"\x59" + (MOST - 18).to_bytes(2, "big") + b"x" * (MOST - 18)), "2 " + (n(1) + t("wall") + t("too_large")).hex()),
    ("an error that is too large", "reply", m(frozen_call="failed", group="g", code="c", message="x" * MOST), "2 " + (n(1) + t("wall") + t("too_large")).hex()), ("an error without a reason", "reply", m(frozen_call="failed", group="g", code="c"), "0"),
    ("an old server", "reply", b"\x05", "2 " + (n(1) + t("call") + t("not_kept")).hex()), ("not known", "reply", m(frozen_call="unknown", group="call", code="unknown", message="?"), "0"), ("still running", "reply", m(frozen_call="running", group="call", code="running", message="?"), "0"), ("a word from later", "reply", m(frozen_call="other", group="g", code="c", message="m"), "0")
] + [("the word " + w, "reply", m(frozen_call=w, group="g", code="c", message="m"), "2 " + (n(1) + t("g") + t("c") + t("m")).hex()) for w in ("failed", "damaged", "conflict", "gone", "refused", "too_large", "cancelled")] + [
    ("a saved request", "row", ROW, "good"), ("another format", "row", b"X" + ROW[1:], "bad"), ("a number that is too short", "row", ROW[:8] + t(CHILD[:-1]) + t(request()) + b"place", "bad"), ("no place", "row", ROW[:-5], "bad"), ("a saved request that is none", "row", ROW[:8] + t(CHILD) + t(request(action="_x")) + b"place", "bad")]


def tests(program):
    cuts = [(f"{what}, cut at {k}", kind, b[:k], None) for what, kind, b, good in SAID if len(b) < 400 and "behind" not in what for k in range(len(b))]; every = SAID + cuts
    try: p = subprocess.run([program], timeout=10, input="".join(f"{kind} {b.hex()}\n" for _, kind, b, _ in every), capture_output=True, text=True, env=dict(os.environ, FROZEN_KEY="1:" + "ab" * 32, ASAN_OPTIONS="detect_leaks=0"))
    except subprocess.TimeoutExpired: return ["it does not end"]
    said = p.stdout.splitlines()
    if p.returncode or len(said) != len(every): return [f"it broke off at {every[min(len(said), len(every) - 1)][0]}: " + next((l for l in p.stderr.splitlines() if "ERROR" in l or "runtime error" in l), p.stderr[:100])[:150]]
    bad = [f"{what}: {got[:100]}" for (what, _, _, want), got in zip(every, said) if want is not None and not got.startswith(want)]
    bad += [f"{what}: {got[:100]}" for (what, kind, b, want), got in zip(every, said) if want is None and got[:1] not in (("n",) if kind == "request" else ("0",) if kind == "reply" else ("b", "g") if b.startswith(ROW[:-5]) and len(b) > len(ROW) - 5 else ("b",))]
    return bad + (["a sanitizer: " + p.stderr[:150]] if p.stderr else [])


FAULTS = {
    "any number of parts": ('    if (parts > 128) return "a key can have at most 128 parts";\n', ""), "no name is needed": ("if (!name.len || ", "if ("), "no action is needed": ("!q->action.len || ", ""), "a name of any length": ("name.len > 200 || ", ""), "an ID of any length": ("id.len > 200 || ", ""), "an action of any length": (" || q->action.len > 200)", ")"),
    "actions of the servers": ("if (*q->action.ptr == '_')", "if (0)"), "any bytes are an input": ("if (!q->args.len || cbor_skip(B(q->args), q->args.len, 0) != q->args.len)", "if (0)"), "any header": ('if (!cbor_is(head, "frozen-deadline-ms"))', "if (0)"), "a deadline of any length": (" || value.len > 12)", ")"), "a deadline of any letters": ("value.ptr[i] < '0' || value.ptr[i] > '9' || ", ""),
    "a deadline of 0": ("if (!q->deadline_ms)", "if (0)"), "more than was read": ('return r.at != b.len ? "the request is cut off" : 0;', "return 0;"), "a count that is missing is 0": ("if (r.at + 8 > b.len)", "if (0)"), "a broken reply counts": ("if (!n || cbor_skip(p, n, 0) != n) return 0;", ""), "an answer without a value": ('if (!cbor_field(p, n, "value", &value)) return 0;', 'cbor_field(p, n, "value", &value);'),
    "an answer of any size": ("if (value.len + 16 > WALL_BOX)", "if (0)"), "an answer that just fits is refused": ("value.len + 16 > WALL_BOX", "value.len + 16 >= WALL_BOX"), "an error of any size": ("if (out->n > WALL_BOX)", "if (0)"), "any word is final": ("if (cbor_is(word, final[i]))", "if (1)"),
    "a row of any format": ("    if (!asked_is(row)) return false;\n", ""), "a number of any length": ("x->child.len != CHILD || ", ""), "a request without a place": (" || r.at >= row->n)", ")"), "a saved request is not read": ("return !request_read(x->request, &q);", "return true;")}


def planted(name):
    with tempfile.TemporaryDirectory() as d: build(d + "/p", FAULTS[name]); return name, tests(d + "/p")


if __name__ == "__main__":
    s = time.time()
    with tempfile.TemporaryDirectory() as d: build(d + "/p"); bad = tests(d + "/p")
    print(f"other: {'RED' if bad else 'green'}, {len(SAID)} cases and their cuts, {len(bad)} went wrong"); [print("   ", b) for b in bad[:9]]
    if sys.argv[1:] == ["planted"] and not bad:
        with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool:
            for name, b in pool.map(planted, FAULTS): print("red   " if b else "MISSED", f"{name}  ({b[0] if b else ''})"[:200]); bad += [] if b else [name]
        print(f"{len(FAULTS)} faults, {time.time() - s:.0f} s")
    sys.exit(bool(bad))
