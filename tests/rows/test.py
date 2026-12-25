#!/usr/bin/env python3
"""Kept rows and two readers.

  test.py [COUNT [SEED]]     both readers must say about every kept row what MANIFEST says, and must say the same about
                             COUNT damaged rows (default 100000), most of them sealed again after the damage
  test.py add SET...         writes the MANIFEST lines of new sets; lines that exist are never changed

READER names another C reader to test instead of building this one."""
import collections, hashlib, os, random, struct, subprocess, sys, tempfile

here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(os.path.dirname(here))
sys.path.insert(0, root + "/tools/row")
sys.dont_write_bytecode = True
import row
sys.path.insert(1, root + "/tools"); import atmost; atmost.programs(60)    # a limit that refuses

VERDICTS = "ok not_a_row format length door_rules processor key seal other_stage stage changes registers".split()
U32 = [0, 1, 2, 7, 8, 16, 8191, 8192, 8193, 65472, 65473, 1 << 20, 8388608, 8388609, 0x7fffffff, 0x80000000, 0xfffffff8, 0xffffffff]


def reader(directory):
    if os.environ.get("READER"):
        return os.environ["READER"]
    path = directory + "/row"
    for cc in ("clang", "gcc"):  # with the address and undefined-behaviour checkers; not every compiler here has them
        if not subprocess.run([cc, "-std=gnu11", "-O2", "-g", "-fsanitize=address,undefined", "-fno-sanitize-recover=all", root + "/tools/row/row.c",
                               root + "/runner/walls/row.c", root + "/runner/walls/sha256.c", "-o", path], capture_output=True).returncode:
            return path
    sys.exit("FAIL: no compiler with the address checker; set READER to test an ordinary build")
    return path


def c_lines(path, rows):
    r = subprocess.run([path, "verdicts"], input=b"".join(struct.pack("<I", len(b)) + b for b in rows), stdout=subprocess.PIPE)
    lines = r.stdout.decode().splitlines()
    if r.returncode or len(lines) != len(rows):
        sys.exit(f"FAIL: the C reader stopped at row {len(lines)} of {len(rows)} ({r.returncode})")
    return lines


def runs(b):
    """Where the runs of a good row start."""
    at, end = 1008, 1008 + struct.unpack_from("<I", b, 180)[0]
    while at < end:
        yield at
        at += 8 + 8 * struct.unpack_from("<I", b, at + 4)[0]


def damage(r, good):
    b, places, kind = bytearray(good[0]), good[1], r.randrange(11)
    if kind == 0:
        b[r.randrange(len(b))] ^= 1 << r.randrange(8)
    elif kind == 1:                                   # any label
        b[r.randrange(16)] = r.choice((0, 1, 2, 3, 200, 255))
    elif kind == 2:                                   # stage, lengths, reserved
        at, v = r.randrange(176, 200, 4), r.choice(U32)
        struct.pack_into("<I", b, at, v if r.random() < .5 else (struct.unpack_from("<I", b, at)[0] + r.randrange(-9, 10)) & 0xffffffff)
    elif kind in (3, 4) and places:                   # the head of a run
        at = r.choice(places) + 4 * r.randrange(2)
        struct.pack_into("<I", b, at, r.choice(U32) if r.random() < .3 else (struct.unpack_from("<I", b, at)[0] + r.randrange(-3, 4)) & 0xffffffff)
    elif kind == 5:                                   # a register with a rule
        at = 200 + 8 * r.choice((31, 32, 33, 35, 36))
        struct.pack_into("<Q", b, at, struct.unpack_from("<Q", b, at)[0] ^ 1 << r.randrange(64))
    elif kind == 6:                                   # shorter or longer
        n = r.randrange(len(b) + 1) if r.random() < .5 else len(b) - r.randrange(12)
        b = b[:n] if r.random() < .7 else b + bytes(r.randrange(1, 12))
    elif kind == 7 and len(places) > 1:               # two runs change places
        i = r.randrange(len(places) - 1)
        x, y, z = places[i], places[i + 1], places[i + 2] if i + 2 < len(places) else 1008 + struct.unpack_from("<I", b, 180)[0]
        b[x:z] = b[y:z] + b[x:y]
    elif kind == 8:                                   # bytes move from one part to another
        x, y = r.sample((180, 184, 188), 2)
        k, v, w = r.choice((1, 4, 8, 16)), *struct.unpack_from("<I", b, x), *struct.unpack_from("<I", b, y)
        if v >= k:
            struct.pack_into("<I", b, x, v - k), struct.pack_into("<I", b, y, w + k)
            if r.random() < .5:
                struct.pack_into("<I", b, 176, 1)
    elif kind == 9:                                   # data memory just large enough, or not
        s, k = struct.unpack_from("<II", b, places[-1]) if places else (8192, 0)
        struct.pack_into("<I", b, 192, s + k + r.randrange(-1, 2))
    else:                                             # a value: stays a good row
        b[r.randrange(80, 176)] ^= 1 << r.randrange(8)
    if r.random() < .85 and len(b) >= 32:
        b[-32:] = hashlib.sha256(b[:-32]).digest()
    return bytes(b)


def sets():
    return sorted(d for d in os.listdir(here) if d.startswith("f1-"))  # formats 4 and 5 have test5.py


def main(a):
    manifest = {}
    if os.path.exists(here + "/MANIFEST"):
        for l in open(here + "/MANIFEST"):
            name, digest, line = l.rstrip("\n").split(" ", 2)
            manifest[name] = (digest, line)
    files = {f"{s}/{f}": open(f"{here}/{s}/{f}", "rb").read() for s in sets() for f in sorted(os.listdir(f"{here}/{s}")) if f.endswith(".row")}
    with tempfile.TemporaryDirectory() as t:
        c = reader(t)
        said = dict(zip(files, c_lines(c, list(files.values()))))
        if a[1:2] == ["add"]:
            with open(here + "/MANIFEST", "a") as f:
                for n, b in files.items():
                    if n.split("/")[0] in a[2:] and n not in manifest:
                        f.write(f"{n} {hashlib.sha256(b).hexdigest()} {said[n]}\n")
            return 0
        bad = 0
        for n in sorted(files.keys() | manifest.keys()):
            b = files.get(n, b"")
            if n not in files or n not in manifest or manifest[n] != (hashlib.sha256(b).hexdigest(), said[n]) or row.line(b) != said[n]:
                bad += 1
                print(f"FAIL {n}: kept {manifest.get(n)}, C says {said.get(n)}, Python says {row.line(b)}")
        print(f"kept rows: {len(files)}, wrong: {bad}")
        count, seed = int(a[1]) if len(a) > 1 else 100000, int(a[2]) if len(a) > 2 else 1
        r, seen, differ = random.Random(seed), collections.Counter(), 0
        good = [(b, list(runs(b))) for n, b in files.items() if said[n].startswith("ok") and len(b) < 8000]
        for start in range(0, count, 10000):
            rows = [damage(r, r.choice(good)) for _ in range(min(10000, count - start))]
            for b, x in zip(rows, c_lines(c, rows)):
                y = row.line(b)
                seen[x.split()[0]] += 1
                if x != y:
                    differ += 1
                    if differ <= 5:
                        print(f"FAIL the readers differ: C {x!r}, Python {y!r}, sha256 {hashlib.sha256(b).hexdigest()}")
        missing = [v for v in VERDICTS if not seen[v]]
        print("damaged rows:", ", ".join(f"{k} {seen[k]}" for k in VERDICTS))
        if missing and count >= 10000:
            bad += 1
            print("FAIL no damaged row reached the rule", missing)
        print(f"ROWS damaged={count} seed={seed} differ={differ} kept_wrong={bad}")
        return bool(bad or differ)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
