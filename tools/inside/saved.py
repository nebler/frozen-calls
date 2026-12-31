"""Saved calls as bytes: rows of the formats 5 and 6 (tools/row/ROW5.md, docs/seal.md, docs/frames.md, docs/effects.md) and lines of the
table of calls (calls/README.md). It is judged first and read after that. Nothing here knows what the memory means."""
import hashlib, hmac, os, re
from struct import iter_unpack, unpack_from
from program import Refused

MASK = (1 << 64) - 1; HEAD = 104; BOX = 65536 - 64; FRAME = BOX - 8; ASKED, EVENT = 1000, 1001; BROADCAST = 25


def keys():
    """The secrets of FROZEN_KEY, as runner/seal.c reads them. An error never shows the text."""
    text = os.environ.get("FROZEN_KEY", "")
    if not text: return []
    parts = text.split(",")
    if len(parts) > 4 or not all(re.fullmatch("[0-9a-f]{64}", p) and int(p, 16) for p in parts) or len(set(parts)) != len(parts): raise Refused("FROZEN_KEY is not one to four different keys of 64 digits 0-9 and a-f with commas between")
    return [bytes.fromhex(p) for p in parts]


def mac(key, *text): return hmac.digest(key, b"".join(text), "sha256")


def seal_verdict(secrets, use, space, text, seal):
    for s in secrets:
        if mac(s, b"frozen-calls key 1")[:8] == seal[:8]: return "good" if hmac.compare_digest(mac(mac(s, use, space), text), seal[8:]) else "wrong"
    return "other key"


def total(b):
    h = len(b)
    for w, in iter_unpack("<Q", b + bytes(8 - len(b) % 8)): h = (h ^ w) * 0x9E3779B97F4A7C15 & MASK; h ^= h >> 32
    return h


def sealed(what, use, space, text, seal, secrets, unverified, plain):
    """Refuses `text` unless its seal or its sum is right. Returns what to say about it: '' when nobody but a server can have made it."""
    if len(seal) == 40:
        verdict = seal_verdict(secrets, use, space, text, seal)
        if verdict == "wrong": raise Refused(f"the seal of {what} is wrong: it was changed or damaged after a server saved it")
        if verdict == "good": return ""
        if not unverified: raise Refused(f"{what} has a seal, and " + ("none of the keys in FROZEN_KEY made it" if secrets else "FROZEN_KEY is not set") + ": set the key of this namespace, or say --unverified to read it unchecked")
        return "UNVERIFIED"
    if seal != plain(text): raise Refused(f"the sum of {what} is wrong: it is damaged")
    if secrets and not unverified: raise Refused(f"{what} has no seal, only a sum that anybody can make, although FROZEN_KEY is set: say --unverified to read it all the same")
    return "UNVERIFIED" if secrets else "no seal, only a sum"


class Row:
    """One saved computer. `number`, `due`: what stands beside it in the database, and has to stand in it too. due None: no time stands there."""
    def __init__(self, b, number, due, secrets, unverified):
        if not isinstance(b, bytes): raise Refused("the saved call is not bytes: it is damaged")
        if len(b) < 8: raise Refused("the saved call is cut off: it is shorter than its first field")
        if b[:4] != b"FRZN": raise Refused("this is not a saved call: its first letters are not FRZN")
        form, kind = unpack_from("<HH", b, 4)
        if form not in (5, 6) or kind & ~3: raise Refused(f"the saved call has format {form}, kind {kind}, which this reader does not know: a newer server wrote it")
        end = 40 if form == 6 else 8
        if len(b) < HEAD + 8 + end: raise Refused("the saved call is cut off: it is shorter than its fixed fields")
        text, seal = b[:-end], b[-end:]
        self.space, self.actor = b[8:24], b[24:40]; self.framed, counted = bool(kind & 1), bool(kind & 2); self.bytes = len(b)
        self.image, self.number, self.due, stage, self.cpu, self.clock, self.clock_at, n = unpack_from("<8Q", b, 40)
        one = 1 if self.framed else 12; at = HEAD + n * one
        if n > (len(text) - HEAD - 8) // one or unpack_from("<Q", text, at)[0] != len(text) - at - 8: raise Refused("the saved call is damaged: its length is not the one that its own fields say")
        self.trust = sealed("the saved call", b"frozen-calls row 1", self.space, text, seal, secrets, unverified, lambda t: total(t).to_bytes(8, "little"))
        if self.number != number or due is not None and self.due != due: raise Refused("the saved call belongs to another line of the database: its own number and time are not those beside it")
        self.effects = stage >> 8 if counted else 0; self.stage = stage & 255 if counted else stage; self.answer = text[at + 8:]
        if self.stage > 1 + counted or counted and not self.effects: raise Refused(f"the saved call has stage {stage}, which this reader does not know: a newer server wrote it")
        if (self.clock | self.clock_at) >> 63: raise Refused("the saved call is damaged: its clock is no time")
        first = unpack_from("<Q", self.answer)[0] if len(self.answer) >= 8 else None
        if self.answer if not self.stage else first is None or len(self.answer) > BOX + 256 * (self.stage == 2) or (first > 1 if self.stage == 1 else first != BROADCAST): raise Refused("the saved call is damaged: what it gets next has a form that no server writes")
        if self.framed:
            if not 8 <= n <= FRAME + 8: raise Refused("the saved call is damaged: its frame has an impossible length")
            self.frame, self.changes = text[HEAD:at], None
        else:
            self.frame, self.changes = None, {}; last = 8191
            for i, v in iter_unpack("<IQ", text[HEAD:at]):
                if i <= last: raise Refused("the saved call is damaged: its changes are not in order")
                self.changes[i] = v; last = i


def texts(b, at, n):
    out = []
    for _ in range(n):
        if at + 8 > len(b): raise Refused("the saved call is cut off inside its request")
        k, = unpack_from("<Q", b, at); at += 8 + k
        if at > len(b): raise Refused("the saved call is cut off inside its request")
        out.append(b[at - k:at])
    return out, at


COLUMNS = "number input owner state step due place answer fault_group fault_code fault_message life build accepted saved ended seal".split()
STATES = {0: "open", 1: "answered", 2: "failed", 3: "forgotten", 4: "planned for later"}


class Line:
    """One line of `_calls`. `row` is its saved computer, or None with `why`."""
    def __init__(self, values, secrets, unverified):
        v = dict(zip(COLUMNS, values)); self.v = v; self.row, self.asks, self.why = None, "", ""
        raw = {c: x.encode("utf8", "surrogateescape") if isinstance(x, str) else x for c, x in v.items()}
        if v["state"] not in STATES: raise Refused(f"its state is {v['state']!r}, which this reader does not know: a newer server wrote it, or it is damaged")
        seal = raw["seal"] or b""
        if len(seal) > 40: raise Refused("it has a seal of a kind that this reader does not know: a newer server wrote it")
        if not isinstance(v["number"], str) or len(raw["owner"] or b"") != 32 or len(raw["build"] or b"") != 16 or len(seal) not in (32, 40): raise Refused("its line in _calls is damaged: a column with a fixed length has another one")
        text = b""
        for c in COLUMNS[:-1]:
            if c in ("state", "step", "due", "life", "accepted", "saved", "ended"): text += (v[c] if isinstance(v[c], int) else 0).to_bytes(8, "little", signed=True)
            else: x = raw[c] if isinstance(raw[c], bytes) else b""; text += len(x).to_bytes(8, "little") + x
        self.trust = sealed("its line in _calls", b"frozen-calls call 1", raw["owner"][:16], text, seal, secrets, unverified, lambda t: hashlib.sha256(t).digest())
        place = raw["place"]
        if not place: self.why = "it has no saved computer"; return
        if place[:4] == b"FRZN" and len(place) >= 8:
            form, = unpack_from("<I", place, 4)
            if form == ASKED: (child, request), at = texts(place, 8, 2); (whom,), _ = texts(request, 0, 1); self.asks = f"it waits for the answer of another actor, {whom.decode('utf8', 'replace')!r}"; place = place[at:]
            elif form == EVENT: (_, event, _), at = texts(place, 8, 3); self.asks = f"it is about to send the event {event.decode('utf8', 'replace')!r}"; place = place[at:]
            self.row = Row(place, v["step"], v["due"], secrets, unverified)
            if raw["owner"] != self.row.space + self.row.actor: raise Refused("its saved computer belongs to another actor than its line")
            if raw["build"].decode("latin1") != f"{self.row.image:016x}": raise Refused("its line and its saved computer name different programs: the line was written by hand, or it is damaged")
        else: self.why = "it has not begun: only its input is saved"
