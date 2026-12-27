#!/usr/bin/env python3
"""runner/seal.c against seal.py and the examples in docs/seal.md, and runner/walls/sha256.c against the published examples (sha.c): by the
processor's instructions, in plain C, and on a processor that does not have them. CC="gcc -fsanitize=address,undefined" for another compiler.
`planted`: the same with one mistake at a time in seal.c or sha256.c; each must be noticed."""
import hashlib, os, random, re, subprocess, sys, tempfile
import seal

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WHAT = ["row", "call", "message", "reply"]
MISTAKES = {
    "the use is not part of the key": ("names[what], strlen(names[what])", "names[0], strlen(names[0])"),
    "the namespace is not part of the key": ("{space, 16}}, 2, key", "{space, 0}}, 2, key"),
    "only half of the seal is compared": ("j < 32; j++) differ", "j < 16; j++) differ"),
    "only the first key is tried": ("i < k->n; i++)\n        if (!memcmp(k->key[i].id, seal", "i < 1; i++)\n        if (!memcmp(k->key[i].id, seal"),
    "an unknown key counts as damage": ("return SEAL_OTHER_KEY", "return SEAL_BAD"),
    "the first piece alone is sealed": ("i < n; i++) sha256_add(&s, p[i].p", "i < 1; i++) sha256_add(&s, p[i].p"),
    "a key twice is taken": ('"a key is there twice"', "(const char *)0"),
    "a key of zeros is taken": ("if (!any)", "if (0)"),
}
SHA_MISTAKES = {
    "the instructions are used without asking for them": ("sha256_fast = has_sha2()", "sha256_fast = 1"),
    "only the first of several blocks counts": ("{ fast(h, p, n); return; }", "{ fast(h, p, 1); return; }"),
    "four rounds have the constants of others": ("vld1q_u32(K + 4 * i)", "vld1q_u32(K + 4 * (i ^ i / 15))"),
    "the state is not added after a block": ("a = vaddq_u32(a, a0), ", ""),
    "the second half takes the new first half": ("vsha256h2q_u32(e, before, k)", "vsha256h2q_u32(e, a, k)"),
}


def build(folder, change=None):
    s = open(ROOT + "/runner/seal.c").read()
    if change:
        assert s.count(change[0]) == 1, change[0]
        s = s.replace(*change)
    open(folder + "/seal.c", "w").write(s.replace('"seal.h"', f'"{ROOT}/runner/seal.h"').replace('"walls/', f'"{ROOT}/runner/walls/'))
    subprocess.run([*os.environ.get("CC", "clang").split(), "-O1", *(["-w"] if change else ["-Wall", "-Wextra"]), f"{ROOT}/tests/seal/main.c", folder + "/seal.c", ROOT + "/runner/walls/sha256.c", "-o", folder + "/seal"], check=True)
    return folder + "/seal"


def wrong(program):
    def c(*a, text=b""):
        r = subprocess.run([program, *map(str, a)], input=text, capture_output=True)
        return r.stdout.decode().strip() if not r.returncode else "crashed " + r.stderr.decode()[-200:]
    bad, r = [], random.Random(7)
    def same(what, got, want):
        if got != want: bad.append(f"{what}: {got!r}, not {want!r}")
    ks = [r.randbytes(32) for _ in range(5)]; hexed = lambda *k: ",".join(x.hex() for x in k)
    for n in [0, 1, 31, 55, 56, 63, 64, 65, 119, 120, 128, 1000, 70000]:
        t, w, sp = r.randbytes(n), r.randrange(4), r.randbytes(16); want = seal.make(ks[0], WHAT[w], sp, t)
        for cut in (1, 7, 64, 100000) if n < 2000 else (4096, 100000): same(f"{n} bytes in pieces of {cut}", c(hexed(*ks[:2]), w, sp.hex(), cut, text=t), want.hex())
        for keys in (ks[:1], ks[1:3] + ks[:1], ks[1:3]): same("verdict", c(hexed(*keys), w, sp.hex(), 64, want.hex(), text=t), seal.check(keys, WHAT[w], sp, t, want))
        for i in (0, 8, 23, 24, 39):
            b = bytearray(want); b[i] ^= 1 << r.randrange(8); same(f"byte {i} of the seal changed", c(hexed(ks[0]), w, sp.hex(), 64, b.hex(), text=t), "seal" if i > 7 else "other_key")
        for o in range(4): same("another use", c(hexed(ks[0]), o, sp.hex(), 64, want.hex(), text=t), "good" if o == w else "seal")
        same("another namespace", c(hexed(ks[0]), w, r.randbytes(16).hex(), 64, want.hex(), text=t), "seal")
        same("another text", c(hexed(ks[0]), w, sp.hex(), 64, want.hex(), text=t + b"x"), "seal")
    a = ks[0].hex(); digits = "a key is not 64 digits of 0-9 and a-f"
    for text, want in {"": "0 keys", a: "1 keys", hexed(*ks[:4]): "4 keys", hexed(*ks): "more than 4 keys", a[:-1]: digits, a + "0": digits, a + ",": digits, "," + a: digits,
                       a.upper(): digits, " " + a: digits, a + "," + a: "a key is there twice", "0" * 64: "a key is all zeros"}.items(): same(f"keys {text[:6]}..{len(text)}", c(text), want)
    # The examples in the document, by both programs.
    doc = open(ROOT + "/docs/seal.md").read(); rows = re.findall(r"^\| (row|call|message|reply) \| `([^`]*)` \| `([0-9a-f]{80})` \|$", doc, re.M); secret = bytes(range(32))
    if len(rows) != 4: bad.append(f"{len(rows)} examples in docs/seal.md")
    for w, t, s in rows:
        same("example, Python", seal.make(secret, w, seal.space("default"), t.encode()).hex(), s)
        same("example, C", c(secret.hex(), WHAT.index(w), seal.space("default").hex(), 64, text=t.encode()), s)
    return bad


def sha(folder, change=None):
    """Returns what is wrong, and what the program says. The second build is for a processor without the instructions."""
    s = open(ROOT + "/runner/walls/sha256.c").read(); cc = os.environ.get("CC", "clang").split(); bad, said = [], []
    if change:
        assert s.count(change[0]) == 1, change[0]
        s = s.replace(*change)
    open(folder + "/sha256.c", "w").write(s)
    for more in ([], ["-DWITHOUT"]):
        use = [x for x in cc if not (more and x.startswith("-fsanitize"))]  # the address checker itself asks what the processor has
        subprocess.run([*use, "-O2", *(["-w"] if change else ["-Wall", "-Wextra"]), *more, "-I" + ROOT, "-I" + ROOT + "/runner", "-I" + ROOT + "/runner/walls", ROOT + "/tests/seal/sha.c", folder + "/sha256.c", "-o", folder + "/sha"], check=True)
        r = subprocess.run([folder + "/sha"], capture_output=True, text=True); said.append(r.stdout.strip())
        if r.returncode: bad.append(r.stdout.strip() or f"crashed {r.returncode}")
    return bad, said


with tempfile.TemporaryDirectory() as t:
    bad = wrong(build(t))
    print("\n".join(bad[:9]) or "ok   seal.c, seal.py and docs/seal.md agree")
    worse, said = sha(t); bad += worse; print("\n".join(said)); has = "by the processor's instructions" in said[0]
    if sys.argv[1:] == ["planted"]:
        for name, change in MISTAKES.items():
            found = wrong(build(t, change)); print("ok   noticed:" if found else "FAIL not noticed:", name); bad += [] if found else [name]
        for name, change in SHA_MISTAKES.items():
            if not has and "without asking" not in name: print("--   left out, this processor has no instructions for it:", name); continue
            found = sha(t, change)[0]; print("ok   noticed:" if found else "FAIL not noticed:", name); bad += [] if found else [name]
sys.exit(bool(bad))
