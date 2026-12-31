#!/usr/bin/env python3
"""Lists the saved calls of one actor, and ends one of them.

  saved.py list NAME [KEY-PART]...
  saved.py list --id ACTOR-ID
  saved.py end [--although WORD] CALL NAME [KEY-PART]...    CALL: the first line of a call in the list, all of it

The server has to run with FROZEN_ADMIN=1. FROZEN_KEY, RIVET_ENDPOINT, RIVET_NAMESPACE and RIVET_TOKEN are read from the environment, as the
server reads them. The key never leaves this program: it only seals the question and checks the answer (docs/seal.md).
A call is ended only if it still is as the list showed it. What it wrote before stays. Its caller hears an error, and the actor's database keeps a
record of it. --although other_build is needed for a call that this server cannot judge, with the word that the list shows in [ ]: another
server may still be able to finish it. Nothing brings an ended call back.
Asking starts the actor if it sleeps. It does not create one.
Everything that comes back is checked before it is printed: the seal first, then every length. Exits with 1 if the actor did not answer, or if the call was not ended."""
import argparse, datetime, os, re, sys, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/tests/seal")
import hashlib
import seal

MOST_REPLY, MOST_PAGES, PAGE = 1 << 20, 100000, 50
SENDER = hashlib.sha256(b"an operator").digest()[:16]
TABLES = ("call", "numbered")
HERE = {"yes": "yes", "stopped": "yes, but this server has let it go: the actor's next start tries again", "damaged": "no: damaged; it ends when the actor starts",
        "other_build": "no: its program is not here", "other_key": "no: sealed with a key that is not here", "no_seal": "no: it has no seal", "format": "no: a newer server wrote it",
        "other_stage": "no: a newer server wrote it", "other_request": "no: a newer server wrote it", "other_namespace": "no: it belongs to another namespace", "other_actor": "no: it belongs to another actor"}

SAID = {"ended": "ended", "not_there": "there is no such call any more", "changed": "not ended: it has gone on since the list was made. List it again",
        "busy": "not ended: it is at work, about to start, or the actor is just starting. List it again", "unknown": "not known whether it ended: the database did not answer. List it again",
        "not_ours": "not ended: it belongs to another actor, and nothing here waits for it"}


class Wrong(Exception): pass


# ---- the little of CBOR that is needed. Nothing is trusted: a length counts only if so many bytes are there
def head(kind, n):
    return bytes([kind << 5 | n]) if n < 24 else bytes([kind << 5 | 27]) + n.to_bytes(8, "big")


def write(v):
    if isinstance(v, int): return head(0, v)
    if isinstance(v, bytes): return head(2, len(v)) + v
    if isinstance(v, str): b = v.encode(); return head(3, len(b)) + b
    if isinstance(v, dict): return head(5, len(v)) + b"".join(write(k) + write(x) for k, x in v.items())
    return head(4, len(v)) + b"".join(map(write, v))


def read(b):
    v, at = value(b, 0, 0)
    if at != len(b): raise Wrong("something is left over")
    return v


def value(b, at, deep):
    if at >= len(b) or deep > 8: raise Wrong("it ends too early, or is too deep")
    kind, low = b[at] >> 5, b[at] & 31; at += 1
    if kind == 7 and low in (20, 21, 22): return (False, True, None)[low - 20], at
    if low > 27: raise Wrong("a form that is not known")
    n = low
    if low > 23: k = 1 << low - 24; n = int.from_bytes(b[at:at + k], "big"); at += k
    if kind == 0: return n, at
    if kind > 5 or kind == 1 or n > len(b) - at: raise Wrong("a length is wrong")
    if kind in (2, 3): return b[at:at + n] if kind == 2 else b[at:at + n].decode("utf-8", "replace"), at + n
    out = []
    for _ in range(n * (kind - 3)): v, at = value(b, at, deep + 1); out.append(v)
    if kind == 4: return out, at
    if not all(isinstance(k, str) for k in out[::2]): raise Wrong("a name is no text")
    return dict(zip(out[::2], out[1::2])), at


def plain(s, most=200):  # for a terminal: a text from a database can hold control characters
    s = s if isinstance(s, str) else "?"
    return "".join(c if " " <= c <= "~" else "?" for c in s[:most]) + ("..." if len(s) > most else "")


# ---- whom, and the message (docs/seal.md, "In a message")
def named(name, parts):
    w = lambda s: len(s.encode()).to_bytes(8, "little") + s.encode()
    return hashlib.sha256(w(name) + len(parts).to_bytes(8, "little") + b"".join(map(w, parts))).digest()[:16]


def by_id(i): return hashlib.sha256(i.encode()).digest()[:16]


def letter(secrets, space, to, action, body, random=None):
    """The arguments of the action, and what the reply's seal depends on."""
    random = random or os.urandom(16); first = b"\x01" + SENDER + random; a = action.encode()
    mark = seal.make(secrets[0], "message", seal.space(space), first + to + len(a).to_bytes(8, "little") + a + body)
    return write([body, first + mark]), random


def opened(secrets, space, to, random, reply):
    if not isinstance(reply, bytes) or len(reply) < 40: raise Wrong("the reply has no seal")
    if seal.check(secrets, "reply", seal.space(space), random + SENDER + to + reply[40:], reply[:40]) != "good": raise Wrong("the seal of the reply is not right: wrong key, wrong namespace, or not from a server of ours")
    return read(reply[40:])


def keys(text):
    if not re.fullmatch(r"[0-9a-f]{64}(,[0-9a-f]{64}){0,3}", text or ""): raise Wrong("FROZEN_KEY is not set, or is not one to four times 64 digits 0-9 and a-f")
    return [bytes.fromhex(k) for k in text.split(",")]


class Actor:
    """Sends to one actor through Rivet's gateway, as calls/post.c does."""
    def __init__(self, env, name=None, parts=(), id=None):
        self.secrets = keys(env.get("FROZEN_KEY")); u = urllib.parse.urlsplit(env.get("RIVET_ENDPOINT") or "http://127.0.0.1:6420")
        if u.scheme not in ("http", "https") or not u.hostname: raise Wrong("RIVET_ENDPOINT is no http or https address")
        self.space = urllib.parse.unquote(u.username or "") or env.get("RIVET_NAMESPACE") or "default"
        local = u.hostname in ("localhost", "::1") or u.hostname.startswith("127.")
        self.token = urllib.parse.unquote(u.password or "") or env.get("RIVET_TOKEN") or ("default" if local else "")
        self.base = f"{u.scheme}://{u.netloc.rpartition('@')[2]}{u.path.rstrip('/')}"; self.to = by_id(id) if id else named(name, parts); q = {"rvt-namespace": self.space}
        if not id:
            q["rvt-method"] = "get"  # never getOrCreate: a wrong key must not make an actor
            if parts: q["rvt-key"] = ",".join(re.sub(r"([\\,])", r"\\\1", p) or "\\0" for p in parts)
        self.who, self.query = urllib.parse.quote(id or name, safe=""), urllib.parse.urlencode(q, quote_via=urllib.parse.quote)

    def post(self, action, args):
        class Stay(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *_): return None  # the token goes to the endpoint only
        r = urllib.request.Request(f"{self.base}/gateway/{self.who}/action/{action}?{self.query}", data=b"\xa1" + write("args") + args, method="POST", headers={"x-rivet-encoding": "cbor", "content-type": "application/cbor", **({"x-rivet-token": self.token} if self.token else {})})
        try:
            with urllib.request.build_opener(Stay).open(r, timeout=60) as f: b = f.read(MOST_REPLY + 1)
        except urllib.error.HTTPError as e:
            try: said = read(e.read(MOST_REPLY)); said = f"{plain(said.get('group'))}.{plain(said.get('code'))}: {plain(said.get('message'))}"
            except (Wrong, AttributeError): said = f"status {e.code}"
            raise Wrong(f"the actor did not answer: {said}")
        except (urllib.error.URLError, OSError) as e: raise Wrong(f"Rivet did not answer: {plain(str(getattr(e, 'reason', e)))}")
        if len(b) > MOST_REPLY: raise Wrong("the reply is too long")
        return b

    def ask(self, action, body):
        args, random = letter(self.secrets, self.space, self.to, action, write(body)); reply = read(self.post(action, args))
        out = opened(self.secrets, self.space, self.to, random, reply.get("output") if isinstance(reply, dict) else None)
        if not isinstance(out, dict): raise Wrong("the reply is no answer to this")
        return out

    def rows(self, table):
        after = 0
        for _ in range(MOST_PAGES):
            page = self.ask("_saved", [table, after, PAGE]); rows, then = page.get("rows"), page.get("after")
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows): raise Wrong("the reply is no list")
            yield from rows
            if then is None: return
            if not isinstance(then, int) or then <= after: raise Wrong("the pages do not go on")
            after = then

    def end(self, call, word=""):
        """What became of it, in one word, and with `needs_word` why it cannot go on here."""
        m = re.fullmatch(r"(call|numbered):([0-9]{1,19}):([0-9a-f]{32})(?::([0-9a-f]{64}))?", call)
        if not m or (m[1] == "numbered") != bool(m[4]) or int(m[2]) >= 2**63: raise Wrong("CALL has to be the first line of a call in the list, all of it")
        out = self.ask("_end_saved", [TABLES.index(m[1]), int(m[2]), m[3], m[4] or "", word])
        return out.get("end"), out.get("here")


# ---- for a person
def when(ns):
    if not isinstance(ns, int) or ns <= 0: return "unknown"
    try: return datetime.datetime.fromtimestamp(ns // 10**9, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError): return "unknown"


def handle(table, r):
    """What names this call in the state that is shown."""
    number, state, i = r.get("number", ""), r.get("state"), r.get("id")
    if not isinstance(i, int) or not re.fullmatch("[0-9a-f]{32}", str(state)) or not re.fullmatch("[0-9a-f]{64}" if table else "", str(number)): raise Wrong("a row of the list is not complete")
    return f"{TABLES[table]}:{i}:{state}" + (f":{number}" if table else "")


def show(table, r):
    word, size = r.get("here"), r.get("size")
    return "\n".join([handle(table, r),
                      f"    can go on here  {HERE.get(word, 'no: ' + plain(word))}" + ("" if word in ("yes", "stopped", "damaged") else f"  [{plain(word, 40)}]"),
                      f"    started {when(r.get('started'))}   last saved {when(r.get('saved'))}   {'planned for' if r.get('planned') is True else 'due'} {when(r.get('due')) if r.get('due') else 'now'}",
                      f"    program {plain(r.get('build'), 16) or 'unknown'}   {size if isinstance(size, int) else '?'} bytes"])


def main(argv, env=os.environ):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter); s = p.add_subparsers(dest="what", required=True)
    for what in ("list", "end"):
        c = s.add_parser(what)
        if what == "end": c.add_argument("--although", default="", metavar="WORD"); c.add_argument("call")
        c.add_argument("--id", action="store_true", help="NAME is the ID of the actor")
        c.add_argument("name"); c.add_argument("key", nargs="*")
    o = p.parse_args(argv)
    try:
        a = Actor(env, id=o.name) if o.id else Actor(env, o.name, o.key)
        if o.what == "end":
            end, here = a.end(o.call, o.although)
            if end == "needs_word": print(f"not ended: this server cannot judge it ({HERE.get(here, plain(here))}). Another one may still finish it. To end it all the same: --although {plain(here, 40)}")
            else: print(SAID.get(end) or plain(end))
            return end != "ended"
        n = 0
        for table in (0, 1):
            for r in a.rows(table): print(show(table, r)); n += 1
        print(f"{n} saved call{'' if n == 1 else 's'}. Times are UTC.")
        return 0
    except Wrong as e:
        print(f"saved.py: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
