#!/usr/bin/env python3
"""The bytes of requests between actors (calls/other.c) and of sealed messages (calls/letter.c, docs/seal.md): what a program may ask
for, what counts as a reply, what a saved request looks like, whom a message is for, and which seals are good. Also every one of them cut off at every place, with a sanitizer that sees whoever reads too far.

usage: other.py [planted [NAME]...]    planted: takes checks out one at a time; each must turn a test red"""
import hashlib, hmac, json, os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))); MOST = 65472  # WALL_BOX


def build(out, change=None):
    src = {x: open(f"{ROOT}/calls/{x}.c").read() for x in ("other", "letter")}
    if change: assert sum(t.count(change[0]) for t in src.values()) == 1, change; src = {x: t.replace(*change) for x, t in src.items()}
    with tempfile.NamedTemporaryFile("w", suffix=".c", dir=ROOT + "/calls") as f, tempfile.NamedTemporaryFile("w", suffix=".c", dir=ROOT + "/calls") as g:
        f.write(src["other"]); f.flush(); g.write(src["letter"]); g.flush(); mac = sys.platform == "darwin"
        subprocess.run(["clang" if mac else "gcc", "-O1", "-g", "-fsanitize=address,undefined", "-fno-sanitize=alignment", "-w", "-std=gnu11"] + ([] if mac else ["-D_GNU_SOURCE"]) + ["-I" + ROOT + "/runner", "-I" + ROOT + "/build/include", ROOT + "/tests/calls/other.c", f.name, g.name]
                       + [ROOT + "/" + x for x in ("runner/seal.c", "calls/cbor.c", "runner/codec.c", "runner/walls/sha256.c")] + ["-o", out], check=True)


def n(x): return x.to_bytes(8, "little")
def t(x): x = x.encode() if isinstance(x, str) else x; return n(len(x)) + x
def c(x): return bytes([0x78, len(x)]) + x.encode() if len(x) < 256 else b"\x7a" + len(x).to_bytes(4, "big") + x.encode()
def m(**k): return bytes([0xa0 | len(k)]) + b"".join(c(a) + (b if isinstance(b, bytes) else c(b)) for a, b in k.items())
def request(name="shop", key=("a",), id="", may=1, action="buy", args=b"\x01", heads=()): return t(name) + n(len(key)) + b"".join(map(t, key)) + t(id) + n(may) + t(action) + t(args) + n(len(heads)) + b"".join(t(a) + t(b) for a, b in heads)
HEX = "ab" * 32 + "," + "cd" * 32; SPACE, ACTOR = b"space space spac", b"actor actor acto"
def seal(use, text, key=0, space=SPACE):  # from docs/seal.md
    k = bytes.fromhex(HEX.split(",")[key]) if key < 2 else b"x" * 32; mac = lambda a, b: hmac.digest(a, b, "sha256"); return mac(k, b"frozen-calls key 1")[:8] + mac(mac(k, f"frozen-calls {use} 1".encode() + space), text)
def blob(b): return b"\x5a" + len(b).to_bytes(4, "big") + b
def half(b): return hashlib.sha256(b).digest()[:16]
def named(*key, name="shop"): return half(t(name) + n(len(key)) + b"".join(map(t, key)))
def letter(to=named("a"), action="buy", body=b"hello", version=1, **k): head = bytes([version]) + b"s" * 16 + b"r" * 16; return b"\x82" + blob(body) + blob(head + seal("message", head + to + t(action) + body, **k))
def answer(body=b"yes", use="reply", text=bytes(48), **k): return blob(seal(use, text + body, **k) + body)
def dead(v): return request(heads=[("frozen-deadline-ms", v)])


CHILD = "ask:" + "5a" * 32; ROW = bytes.fromhex("46525A4EE8030000") + t(CHILD) + t(request()) + b"place"
def mark(number="5" * 68): return b"\xa1" + b"\x6afrozen_ask" + b"\x78\x44" + number.encode()
def made(head, items): return (t("ev") + t(head + items + mark())).hex() + "\n"
def sent(number=CHILD, name="ev", args=None, place=b"place", form=1001): return b"FRZN" + form.to_bytes(4, "little") + t(number) + t(name) + t(b"\x82\x01" + mark(number) if args is None else args) + place
EVENTS = [("an event without arguments", "event", b"\x80", made(b"\x81", b"")), ("an event with one", "event", b"\x81\x01", made(b"\x82", b"\x01")), ("with 22", "event", b"\x96" + b"\x01" * 22, made(b"\x97", b"\x01" * 22)), ("with 23", "event", b"\x97" + b"\x01" * 23, made(b"\x9a\0\0\0\x18", b"\x01" * 23)),
    ("a count in one byte", "event", b"\x98\x18" + b"\x01" * 24, made(b"\x9a\0\0\0\x19", b"\x01" * 24)), ("a count in two", "event", b"\x99\x01\x00" + b"\x01" * 256, made(b"\x9a\0\0\x01\x01", b"\x01" * 256)), ("a count in four", "event", b"\x9a\0\0\0\x01\x01", made(b"\x82", b"\x01")), ("a count in eight", "event", b"\x9b" + bytes(7) + b"\x01\x01", "no"),
    ("an array without a count", "event", b"\x9f\x01\xff", "no"), ("a map", "event", b"\xa1\x01\x01", "no"), ("a number for arguments", "event", b"\x05", "no"), ("no arguments at all", "event", b"", "no"), ("something behind the arguments", "event", b"\x81\x01\x01", "no"),
    ("a saved event", "sent", sent(), "good ev 84 5"), ("a saved event in the format of a request", "sent", sent(form=1000), "bad"), ("a saved event without a name", "sent", sent(name=""), "bad"), ("a saved event whose number is too short", "sent", sent(CHILD[:-1]), "bad"), ("a saved event whose number is too long", "sent", sent(CHILD + "5", args=b"\x82\x01" + mark(CHILD)), "bad"), ("a saved event that is only its mark", "sent", sent(args=mark(CHILD)), "bad"), ("a saved event without a place", "sent", sent(place=b""), "bad"),
    ("a saved event with another number in it", "sent", sent(args=b"\x82\x01" + mark()), "bad"), ("a saved event without its mark", "sent", sent(args=b"\x82\x01" + mark(CHILD).replace(b"frozen_ask", b"frozen_asc")), "bad"), ("a saved event that is no value", "sent", sent(args=b"\x83\x01" + mark(CHILD)), "bad"),
    ("the number in the README", "count", n(3) + b"n-1", "ask:45939e684fb495d328aa1f5d4ba0dd7547b189eea7cd19b2dab73c9fe5678a0c")]
SAID = [  # (what it is, kind, bytes, how the answer begins)
    ("a request", "request", request(), "buy 1 -1"), ("a long key", "request", request(key=["k"] * 128), "buy 1 -1"), ("a key that is too long", "request", request(key=["k"] * 129), "no: a key"), ("a count of parts from nowhere", "request", t("s") + n(1 << 62), "no: a key"),
    ("no name", "request", request(name=""), "no: the request names"), ("no action", "request", request(action=""), "no: the request names"), ("a name that is too long", "request", request(name="n" * 201), "no: the request names"), ("an ID that is too long", "request", request(id="n" * 201), "no: the request names"),
    ("an action that is too long", "request", request(action="n" * 201), "no: the request names"), ("an action of the servers", "request", request(action="_remove"), "no: an action whose"), ("no input", "request", request(args=b""), "no: the input"), ("half an input", "request", request(args=b"\x82\x01"), "no: the input"), ("two inputs", "request", request(args=b"\x01\x02"), "no: the input"),
    ("a deadline", "request", dead("5000"), "buy 1 5000"), ("another header", "request", request(heads=[("x-other", "1")]), "no: only the header"), ("a deadline of 0", "request", dead("0"), "no: frozen-deadline-ms has to be a number above"), ("no deadline", "request", dead(""), "no: frozen-deadline-ms has to be a number above"),
    ("a deadline before now", "request", dead("-5"), "no: frozen-deadline-ms has to be a number"), ("a deadline that is no number", "request", dead("5s"), "no: frozen-deadline-ms has to be a number"), ("a deadline that no clock has", "request", dead("9" * 13), "no: frozen-deadline-ms has to be a number"), ("something behind it", "request", request() + b"x", "no: the request is cut"),
    ("an answer", "reply", m(frozen_call="answered", value=b"\x05"), "1 " + (n(0) + t(b"\x05")).hex()), ("no value", "reply", m(frozen_call="answered"), "0"), ("nothing", "reply", b"", "0"), ("something behind the answer", "reply", m(frozen_call="answered", value=b"\x05") + b"\x01", "0"),
    ("the largest answer", "reply", m(frozen_call="answered", value=b"\x59" + (MOST - 19).to_bytes(2, "big") + b"x" * (MOST - 19)), "1 "), ("an answer one byte too large", "reply", m(frozen_call="answered", value=b"\x59" + (MOST - 18).to_bytes(2, "big") + b"x" * (MOST - 18)), "2 " + (n(1) + t("wall") + t("too_large")).hex()),
    ("an error that is too large", "reply", m(frozen_call="failed", group="g", code="c", message="x" * MOST), "2 " + (n(1) + t("wall") + t("too_large")).hex()), ("an error without a reason", "reply", m(frozen_call="failed", group="g", code="c"), "0"),
    ("an old server", "reply", b"\x05", "0"), ("not known", "reply", m(frozen_call="unknown", group="call", code="unknown", message="?"), "0"), ("still running", "reply", m(frozen_call="running", group="call", code="running", message="?"), "0"), ("a word from later", "reply", m(frozen_call="other", group="g", code="c", message="m"), "0")
] + [("the word " + w, "reply", m(frozen_call=w, group="g", code="c", message="m"), "2 " + (n(1) + t("g") + t("c") + t("m")).hex()) for w in ("failed", "damaged", "conflict", "gone", "refused", "too_large", "cancelled")] + [
    ("a saved request", "row", ROW, "good"), ("another format", "row", b"X" + ROW[1:], "bad"), ("a number that is too short", "row", ROW[:8] + t(CHILD[:-1]) + t(request()) + b"place", "bad"), ("no place", "row", ROW[:-5], "bad"), ("a saved request that is none", "row", ROW[:8] + t(CHILD) + t(request(action="_x")) + b"place", "bad")] + [
    (f"the key {j}", "key", j.encode(), named(*k).hex()) for j, k in [("[]", ()), ('["a"]', ("a",)), ('["a","b c",""]', ("a", "b c", "")), ('[12, "x", -3.5]', ("12", "x", "-3.5")), (r'["\"q\\ \/ \n\t"]', ('"q\\ / \n\t',)), (r'["\u00e4\u20ac\ud83d\ude00"]', ("\u00e4\u20ac\U0001f600",)), (json.dumps(["],[", ",", "\x01"]), ("],[", ",", "\x01")), ('["\u00e4"]', ("\u00e4",))]] + [
    ("a letter to the name", "letter", letter(), "good hello"), ("a letter to the ID", "letter", letter(to=ACTOR), "good hello"), ("a letter under the second key", "letter", letter(key=1), "good hello"), ("under a key that is not here", "letter", letter(key=2), "bad"), ("to somebody else", "letter", letter(to=named("b")), "bad"), ("of another action", "letter", letter(action="bu"), "bad"),
    ("from another namespace", "letter", letter(space=b"x" * 16), "bad"), ("an empty body", "letter", letter(body=b""), "good \n"), ("a letter of another version", "letter", letter(version=2), "none"), ("no letter", "letter", b"\x82\x01\x02", "none"), ("one argument", "letter", b"\x81\x01", "none"), ("a letter whose body ends elsewhere", "letter", letter(body=b"hello", action="xbuy"), "bad"),
    ("an answer to it", "answer", answer(), "good yes"), ("an answer under the second key", "answer", answer(key=1), "good yes"), ("an answer to another letter", "answer", answer(text=b"r" * 16 + bytes(32)), "none"), ("an answer to another sender", "answer", answer(text=bytes(16) + b"s" * 16 + bytes(16)), "none"), ("an answer from somebody else", "answer", answer(text=bytes(32) + b"s" * 16), "none"), ("an answer with the seal of a message", "answer", answer(use="message"), "none"), ("an answer under a key that is not here", "answer", answer(key=2), "none"), ("an answer without a seal", "answer", b"\x05", "none"), ("an answer shorter than a seal", "answer", blob(b"yes"), "none"), ("something behind the seal", "answer", answer() + b"\x01", "none")] + EVENTS


def tests(program):
    cuts = [(f"{what}, cut at {k}", kind, b[:k], None) for what, kind, b, good in SAID if kind not in ("key", "count") and len(b) < 400 and "behind" not in what for k in range(len(b))]; every = SAID + cuts
    try: p = subprocess.run([program], timeout=10, input="".join(f"{kind} {b.hex()}\n" for _, kind, b, _ in every), capture_output=True, text=True, env=dict(os.environ, FROZEN_KEY=HEX, ASAN_OPTIONS="detect_leaks=0"))
    except subprocess.TimeoutExpired: return ["it does not end"]
    said = p.stdout.splitlines()
    if p.returncode or len(said) != len(every): return [f"it broke off at {every[min(len(said), len(every) - 1)][0]}: " + next((l for l in p.stderr.splitlines() if "ERROR" in l or "runtime error" in l), p.stderr[:100])[:150]]
    bad = [f"{what}: {got[:100]}" for (what, _, _, want), got in zip(every, said) if want is not None and not (got + "\n").startswith(want)]
    flips = [b for w, _, b, _ in SAID if w == "a letter to the name"][0]; flips = [flips[:i] + bytes([flips[i] ^ 1 << j]) + flips[i + 1:] for i in range(len(flips)) for j in range(8)]
    p = subprocess.run([program], timeout=20, input="".join(f"letter {b.hex()}\n" for b in flips), capture_output=True, text=True, env=dict(os.environ, FROZEN_KEY=HEX, ASAN_OPTIONS="detect_leaks=0"))
    if any(l.startswith("good") for l in p.stdout.splitlines()) or len(p.stdout.splitlines()) != len(flips): bad.append("a letter with one changed bit is good")
    bad += [f"{what}: {got[:100]}" for (what, kind, b, want), got in zip(every, said) if want is None and got[:1] not in (("n",) if kind in ("request", "letter", "answer") else ("0",) if kind == "reply" else ("8", "n") if kind == "event" else ("b", "g") if kind == "sent" and len(b) > len(sent()) - 5 else ("b",) if kind == "sent" else ("b", "g") if b.startswith(ROW[:-5]) and len(b) > len(ROW) - 5 else ("b",))]
    return bad + (["a sanitizer: " + p.stderr[:150]] if p.stderr else [])


FAULTS = {
    "any number of parts": ('    if (parts > 128) return "a key can have at most 128 parts";\n', ""), "no name is needed": ("if (!name.len || !q->", "if (!q->"), "no action is needed": ("!q->action.len || ", ""), "a name of any length": ("name.len > 200 || ", ""), "an ID of any length": ("id.len > 200 || ", ""), "an action of any length": (" || q->action.len > 200)", ")"),
    "actions of the servers": ("if (*q->action.ptr == '_')", "if (0)"), "any bytes are an input": ("if (!q->args.len || cbor_skip(B(q->args), q->args.len, 0) != q->args.len)", "if (0)"), "any header": ('if (!cbor_is(head, "frozen-deadline-ms"))', "if (0)"), "a deadline of any length": (" || value.len > 12)", ")"), "a deadline of any letters": ("value.ptr[i] < '0' || value.ptr[i] > '9' || ", ""),
    "a deadline of 0": ("if (!q->deadline_ms)", "if (0)"), "more than was read": ('return r.at != b.len ? "the request is cut off" : 0;', "return 0;"), "a count that is missing is 0": ("if (r.at + 8 > b.len)", "if (0)"), "a broken reply counts": ("if (!n || cbor_skip(p, n, 0) != n) return 0;", ""), "an answer without a value": ('if (!cbor_field(p, n, "value", &value)) return 0;', 'cbor_field(p, n, "value", &value);'),
    "an answer of any size": ("if (value.len + 16 > WALL_BOX)", "if (0)"), "an answer that just fits is refused": ("value.len + 16 > WALL_BOX", "value.len + 16 >= WALL_BOX"), "an error of any size": ("if (out->n > WALL_BOX)", "if (0)"), "any word is final": ("if (cbor_is(word, final[i]))", "if (1)"),
    "a row of any format": ("    if (!asked_is(row)) return false;\n", ""), "a number of any length": ("x->child.len != CHILD || ", ""), "a request without a place": ("if (x->child.len != CHILD || r.at >= row->n)", "if (x->child.len != CHILD)"), "an ID is no receiver": ("for (int i = 0; i < 2; i++) {\n        memcpy(l->to", "for (int i = 1; i < 2; i++) {\n        memcpy(l->to"), "a name is no receiver": ("for (int i = 0; i < 2; i++) {\n        memcpy(l->to", "for (int i = 0; i < 1; i++) {\n        memcpy(l->to"), "the seal does not cover the action": ("{&n, 8}, {action.ptr, n}, {body->ptr", "{&n, 0}, {action.ptr, 0}, {body->ptr"),
    "the seal does not cover its head": ("(struct piece[]){{e.ptr, HEAD}, {l->to, 16}, {&n, 8}, {action.ptr", "(struct piece[]){{e.ptr, 0}, {l->to, 16}, {&n, 8}, {action.ptr"), "an envelope of any length": (" || e.len != ENVELOPE", ""), "any version": (" || e.ptr[0] != 1", ""), "a bad seal is no letter": ("return BAD_LETTER;", "return NO_LETTER;"), "a reply that is too short": (" || b.len < SEAL_BYTES", ""), "something behind a reply": (" || cbor_skip((const uint8_t *)reply.ptr, reply.len, 0) != reply.len", ""),
    "a reply does not say to which message": ("(struct piece[]){{l->random, 16}, {l->from, 16}, {l->to, 16}, {body->ptr", "(struct piece[]){{l->random, 0}, {l->from, 0}, {l->to, 16}, {body->ptr"), "a reply with the seal of a message": ("seal_check(&keys, SEAL_REPLY", "seal_check(&keys, SEAL_MESSAGE"), "numbers in a key are left out": ("one.n = 0, n++;\n        if (c != '\"') {", "one.n = 0, n++;\n        if (c != '\"') { n--; while (i < j.len && !strchr(\",] \", j.ptr[i])) i++; continue;"),
    "a pair of surrogates is two letters": ("if (x >> 10 == 0x36 &&", "if (0 &&"), "the key's escapes stay": ("raw(&one, e ? e + 1 : j.ptr + i, 1);", "raw(&one, j.ptr + i, 1);"), "arguments of any kind": ("p[0] >> 5 != 4 || ", ""), "arguments that are cut off": (" || cbor_skip(p, args.len, 0) != args.len ||", " ||"), "a count of any form": (" || (p[0] & 31) > 26)", ")"), "24 fits into the first byte": ("if (n > 23)", "if (n > 24)"), "the count is not raised": ("0x80 | ++n", "0x80 | n"),
    "an event of any format": ("    if (!event_is(row)) return false;\n", ""), "an event without a name": ("x->number.len != CHILD || !x->name.len ||", "x->number.len != CHILD ||"), "an event under a number of any length": ("x->number.len != CHILD || !x->name.len", "!x->name.len"), "an event without a place": ("x->args.len < MARK + CHILD + 1 || r.at >= row->n", "x->args.len < MARK + CHILD + 1"),
    "an event with another number in it": ("!memcmp(end, x->number.ptr, CHILD) && ", ""), "an event without its mark": ("!memcmp(end - MARK, mark, MARK) && ", ""), "an event that is no value": (" && cbor_skip(B(x->args), x->args.len, 0) == x->args.len;", ";"), "an event shorter than its mark": (" || x->args.len < MARK + CHILD + 1", ""),
    "the length of the call's number is left out": ("txt(&b, call, strlen(call))", "raw(&b, call, strlen(call))"),
    "a saved request is not read": ("return !request_read(x->request, &q);", "return true;")}


def planted(name):
    with tempfile.TemporaryDirectory() as d: build(d + "/p", FAULTS[name]); return name, tests(d + "/p")


if __name__ == "__main__":
    s = time.time()
    with tempfile.TemporaryDirectory() as d: build(d + "/p"); bad = tests(d + "/p")
    print(f"other: {'RED' if bad else 'green'}, {len(SAID)} cases and their cuts, {len(bad)} went wrong"); [print("   ", b) for b in bad[:9]]
    if sys.argv[1:2] == ["planted"] and not bad:
        names = [f for f in FAULTS if not sys.argv[2:] or any(a in f for a in sys.argv[2:])]
        with ThreadPoolExecutor(int(os.environ.get("JOBS", 2))) as pool:
            for name, b in pool.map(planted, names): print("red   " if b else "MISSED", f"{name}  ({b[0] if b else ''})"[:200]); bad += [] if b else [name]
        print(f"{len(names)} faults, {time.time() - s:.0f} s")
    sys.exit(bool(bad))
