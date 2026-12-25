#!/usr/bin/env python3
"""Moves saved calls between machines, whatever a saved call is. See FORMAT.md.

  move.py export  PROVIDER PROGRAM COUNT FILE   start COUNT calls here and save them all in FILE
  move.py import  PROVIDER PROGRAM FILE         continue every call of FILE here and check its answer
  move.py info    PROVIDER PROGRAM              what this side can make and accept
  move.py inspect FILE                          print the labels in FILE; needs no provider

import ends with 0 only if every call was accepted, ended once and gave the right answer.
MOVE_KEY=FILE (32 bytes or more, the same on every machine): export seals with this key, import refuses every other seal.
"""
import hashlib, hmac, os, struct, subprocess, sys, tempfile

LABEL = struct.Struct("<4sHHHHBBHI32s32s32s32sQQ")  # 164 bytes, then the payload, then SHA-256 of both
FORMAT, SEAL, LIMIT = 1, 32, 1 << 28
KEYED = 1  # flag: the last 32 bytes are HMAC-SHA-256 with a key that the database does not hold
FAMILIES = {"arm64": 1, "x86-64": 2}
KINDS = {1: "wall", 2: "blood-frame", 3: "toy"}
FIELDS = ("magic format size kind payload_format family flags features spare program start binary maker number length").split()
# The order is part of the format: damage first, then what does not fit here.
REFUSALS = ("not_a_saved_call", "envelope_format", "length", "checksum", "seal", "payload_kind", "payload_format",
            "processor_family", "processor_features", "build", "start_state")


class Refused(Exception):
    def __init__(self, reason, text):
        super().__init__(f"{reason}: {text}")
        self.reason = reason


def key():
    if not os.environ.get("MOVE_KEY"):
        return None
    with open(os.environ["MOVE_KEY"], "rb") as f:
        k = f.read()
    if len(k) < 32:
        sys.exit("the key must have at least 32 bytes")
    return k


def closing(k, b):
    return hmac.digest(k, b, "sha256") if k else hashlib.sha256(b).digest()


def seal(side, number, payload):
    k = key()
    head = LABEL.pack(b"FRZX", FORMAT, LABEL.size, side["kind"], side["payload_format"], side["family"], KEYED if k else 0, side["features"], 0,
                      side["program"], side["start"], side["binary"], side["maker"], number, len(payload))
    return head + payload + closing(k, head + payload)


def read(b):
    """The labels and the payload of one saved call, or Refused. Needs no provider."""
    if len(b) < 8 or b[:4] != b"FRZX":
        raise Refused("not_a_saved_call", "it does not start with FRZX")
    form, size = struct.unpack_from("<HH", b, 4)
    if form != FORMAT or size != LABEL.size:
        raise Refused("envelope_format", f"it has format {form}, this side reads {FORMAT}")
    if len(b) < LABEL.size + SEAL:
        raise Refused("length", "it ends inside its labels")
    d = dict(zip(FIELDS, LABEL.unpack_from(b)))
    if len(b) != LABEL.size + d["length"] + SEAL:
        raise Refused("length", f"it says {d['length']} bytes and has {len(b) - LABEL.size - SEAL}")
    k = key()
    if d["flags"] == KEYED:
        if not k:
            raise Refused("seal", "it is sealed with a key and this side has none")
        if not hmac.compare_digest(closing(k, b[:-SEAL]), b[-SEAL:]):
            raise Refused("seal", "it was changed, or sealed with another key")
    elif closing(None, b[:-SEAL]) != b[-SEAL:]:
        raise Refused("checksum", "its bytes changed since it was saved")
    if d["flags"] & ~KEYED or d["spare"]:
        raise Refused("envelope_format", "it uses a flag this side does not know")
    if k and not d["flags"]:
        raise Refused("seal", "it has no keyed seal and this side asks for one")
    return d, b[LABEL.size:-SEAL]


def check(d, side, skip=None):
    """Refuses, by name, a saved call that does not belong to this side."""
    def differs(reason, field, show=str):
        if skip != reason and d[field] != side[field]:
            raise Refused(reason, f"it has {show(d[field])}, this side has {show(side[field])}")
    differs("payload_kind", "kind", lambda k: KINDS.get(k, str(k)))
    differs("payload_format", "payload_format")
    differs("processor_family", "family", lambda f: next((n for n, k in FAMILIES.items() if k == f), str(f)))
    missing = d["features"] & ~side["features"]
    if skip != "processor_features" and missing:
        raise Refused("processor_features", f"it needs {missing:#x}, which this processor lacks")
    differs("build", "program", bytes.hex)
    differs("start_state", "start", bytes.hex)


def ask(provider, *args):
    r = subprocess.run([provider, *map(str, args)], stdout=subprocess.PIPE, text=True)
    return r.returncode, r.stdout


def info(provider, program):
    code, out = ask(provider, "info", program)
    d = dict(l.split(" ", 1) for l in out.splitlines() if " " in l)
    if code:
        sys.exit(f"the provider failed at 'info' ({code})")
    try:
        with open(program, "rb") as f:
            binary = hashlib.sha256(f.read()).digest()
        side = {"kind": int(d["kind"]), "payload_format": int(d["payload_format"]), "family": FAMILIES[d["family"]],
                "features": int(d["features"], 0), "program": bytes.fromhex(d["program"]), "start": bytes.fromhex(d["start"]),
                "binary": binary, "maker": d["maker"].encode()[:32].ljust(32, b"\0")}
    except (KeyError, ValueError) as e:
        sys.exit(f"the provider's 'info' is not complete: {e!r}")
    if len(side["program"]) != 32 or len(side["start"]) != 32:
        sys.exit("the provider's numbers must have 64 digits")
    return side


def load(path):
    with open(path, "rb") as f:
        b = f.read()
    if len(b) < 8 or b[:4] != b"FRXS":
        sys.exit(f"{path} is not a file of saved calls")
    at, calls = 8, []
    for _ in range(struct.unpack_from("<I", b, 4)[0]):
        if len(b) - at < 4:
            sys.exit(f"{path} ends early, at call {len(calls)}")
        n = struct.unpack_from("<I", b, at)[0]
        if n > LIMIT or n > len(b) - at - 4:
            sys.exit(f"{path} ends early, at call {len(calls)}")
        calls.append(b[at + 4:at + 4 + n])
        at += 4 + n
    if at != len(b):
        sys.exit(f"{path} has {len(b) - at} bytes left over")
    return calls


def store(path, calls):
    with open(path, "wb") as f:
        f.write(b"FRXS" + struct.pack("<I", len(calls)))
        for c in calls:
            f.write(struct.pack("<I", len(c)) + c)


def show(d):
    text = d["maker"].rstrip(b"\0").decode(errors="replace")
    return (f"made by {text!r}, {KINDS.get(d['kind'], d['kind'])} format {d['payload_format']}, family {d['family']}, "
            f"features {d['features']:#x}\n  build {d['program'].hex()}\n  start {d['start'].hex()}\n  binary {d['binary'].hex()}")


def do_export(provider, program, count, path):
    side, count = info(provider, program), int(count)
    with tempfile.TemporaryDirectory() as t:
        code, out = ask(provider, "freeze", program, 0, count, t)
        if code or len(os.listdir(t)) != count:
            sys.exit(f"the provider failed at 'freeze' ({code}), {len(os.listdir(t))} of {count} calls saved\n{out}")
        calls = []
        for i in range(count):
            with open(f"{t}/{i}", "rb") as f:
                calls.append(seal(side, i, f.read()))
    store(path, calls)
    print(show(side))
    print(f"MOVE export saved={count} bytes={sum(map(len, calls))} file={hashlib.sha256(open(path, 'rb').read()).hexdigest()}")


def do_import(provider, program, path):
    side, calls = info(provider, program), load(path)
    skip = os.environ.get("MOVE_PLANTED_FAULT")  # tests only: leaves out one check, to see that a test notices
    refused, right, wrong, given, first = {}, 0, 0, set(), None
    with tempfile.TemporaryDirectory() as t:
        for i, b in enumerate(calls):
            try:
                d, payload = read(b)
                check(d, side, skip)
                if d["number"] in given:
                    raise Refused("length", f"call number {d['number']} is there twice")
            except Refused as e:
                refused[e.reason] = refused.get(e.reason, 0) + 1
                if sum(refused.values()) <= 3:
                    print(f"call {i} refused, {e}")
                continue
            first = first or d
            given.add(d["number"])
            with open(f"{t}/{d['number']}", "wb") as f:
                f.write(payload)
        if first:
            print("from here" if first["binary"] == side["binary"] else "from another binary", show(first))
        code, out = ask(provider, "resume", program, t) if given else (0, "")
    ended = {}
    for l in out.splitlines():
        w = l.split(" ", 2)
        if len(w) < 2 or not w[0].isdigit():
            continue
        n = int(w[0])
        if w[1] == "refused" and n in given and n not in ended:  # the provider's own checks of the payload
            name = w[2].split(" ", 1)[0] if len(w) > 2 and w[2] else "payload"
            refused[name] = refused.get(name, 0) + 1
            given.discard(n)
            print(f"call {n} refused by the provider, {name}")
            continue
        good = w[1] == "ok" and n in given and n not in ended
        ended[n] = ended.get(n, True) and good
        if not good and sum(not g for g in ended.values()) <= 3:
            print(f"call {l}")
    right = sum(ended.get(n, False) for n in given)
    lost = len(given - set(ended))
    wrong = len(given) - right - lost
    names = ",".join(f"{k}:{v}" for k, v in sorted(refused.items())) or "0"
    print(f"MOVE import calls={len(calls)} right={right} wrong={wrong} lost={lost} refused={names} provider_exit={code}")
    return 0 if right == len(calls) and calls and not code else 1


def main(a):
    if a[1:2] == ["export"] and len(a) == 6:
        return do_export(*a[2:])
    if a[1:2] == ["import"] and len(a) == 5:
        return do_import(*a[2:])
    if a[1:2] == ["info"] and len(a) == 4:
        return print(show(info(*a[2:])))
    if a[1:2] == ["inspect"] and len(a) == 3:
        last = None
        for i, b in enumerate(load(a[2])):
            try:
                d, p = read(b)
                text = show(d)
                print((text + "\n" if text != last else "") + f"  call {d['number']}: {len(p)} bytes, sha256 {hashlib.sha256(p).hexdigest()[:16]}")
                last = text
            except Refused as e:
                print(f"  call at place {i}: {e}")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
