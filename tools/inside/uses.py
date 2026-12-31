"""Whether a waiting function still needs a text or a list of its own.

A value is freed after its last use, not at the end of its block. Its variable stays as it was, but the block that it points to belongs to
something else then. So for code that is not optimised this follows the instructions from where the function goes on, on every way to its
end: if each of them reads the variable's third word (its capacity, which is what freeing looks at) or lends the variable to a function
before anything writes there, the program still counts on it, and its block is its own. One way without that, and the answer is no."""
import re
from program import run

MOST = 60000; LOST = -1
SIZES = {"b": 1, "h": 2, "s": 4, "w": 4, "d": 8, "x": 8, "q": 16}
WRITES_FIRST = ("memcpy", "memmove", "memset")
ENDS = ("brk", "udf", "hlt", "br", "eret")


def decode(program):
    """{address: (name, operands)} of the whole program, once."""
    if not hasattr(program, "decoded"):
        program.decoded = d = {}
        for at, text in re.findall(r"^ *([0-9a-f]+):[ \t]+(.*)$", run("llvm-objdump", "-d", "--no-show-raw-insn", program.file), re.M):
            name, _, rest = re.sub(r"\s*(//|<).*$", "", text).strip().partition("\t"); d[int(at, 16)] = name, re.findall(r"\[[^\]]*\]!?|\{[^}]*\}|[^,\s][^,]*", rest)
    return program.decoded


def still_needed(program, memory, frame, at, begin, end):
    """The answer of `follow`, once for each place in the code: the addresses that the frame holds are all that it depends on."""
    sp = frame.regs[31]
    if not sp <= begin < end <= memory.top: return False
    addresses = memory.addresses(sp); key = frame.pc, sp, frame.regs.get(29), at, begin, end, tuple(addresses.items()); known = program.__dict__.setdefault("needed", {})
    if key not in known: known[key] = follow(program, addresses, memory.top, frame, at, begin, end)
    return known[key]


def follow(program, addresses, top, frame, at, begin, end):
    """at: where the three words of the text or the list lie in this frame. begin, end: the whole variable, of which they may be a part.
    A function that gets an address outside of the variable does not write into it."""
    code = decode(program); low, high = next(((a, b) for a, b, *_ in program.fdes if a <= frame.pc < b), (0, 0)); sp = frame.regs[31]
    mem = {program.sym[n] for n in WRITES_FIRST if n in program.sym}; known = {}; steps = 0; mine = lambda v: v == LOST or v is not None and begin <= v < end
    # What is followed: which registers and which words of the frame hold an address of the frame. None: written since, with something else.
    ways = []
    def go(to, regs, words):
        """Where two ways meet, only what both say stays. An address of the variable itself that only one of them has is LOST: whoever uses it ends this."""
        regs = {r: v for r, v in regs.items() if r == "x29" or mine(v)}
        if to not in known: known[to] = regs, dict(words); ways.append(to); return
        changed = False
        for old, new, first in ((known[to][0], regs, lambda k: None), (known[to][1], words, addresses.get)):
            for k in {*old, *new}:
                x = old[k] if k in old else first(k); y = new[k] if k in new else first(k); v = x if x == y else LOST if mine(x) or mine(y) else None
                if k not in old or old[k] != v: changed = changed or v != x; old[k] = v
        if changed: ways.append(to)
    go(frame.pc + 4, {"x29": frame.regs.get(29)}, {})
    while ways:
        pc = ways.pop(); regs, words = (dict(x) for x in known[pc])
        while True:
            steps += 1
            if steps > MOST or not low <= pc < high or pc not in code: return False
            name, a = code[pc]
            get = lambda r: sp if r == "sp" else regs.get(r)
            if name in ENDS: break
            if name == "ret": return False
            if name == "b" or name.startswith("b."):
                if name != "b": go(pc + 4, regs, words)
                if not low <= int(a[0], 16) < high: return False
                go(int(a[0], 16), regs, words); break
            if name in ("cbz", "cbnz", "tbz", "tbnz"): go(int(a[-1], 16), regs, words); go(pc + 4, regs, words); break
            elif name in ("bl", "blr"):
                given = [regs.get(f"x{i}") for i in range(9)]; copies = name == "bl" and int(a[0], 16) in mem
                if mine(given[8]) or copies and mine(given[0]) or LOST in given: return False  # the place for an answer
                if at in given[copies:8]: break  # lent: only a value that is there can be lent
                for i in range(19): regs.pop(f"x{i}", 0)
            elif any(x.startswith("[") for x in a):
                i = next(i for i, x in enumerate(a) if x.startswith("[")); inner = [x.strip() for x in a[i].strip("[]!").split(",")]; base = get(inner[0]); moved = None
                if base == LOST: return False
                if base is not None and len(inner) > 1: moved = base + int(inner[1][1:], 0) if inner[1].startswith("#") else None
                where = base if len(inner) == 1 else moved; n = SIZES.get(a[0][0], 16)
                if name[-1] == "b": n = 1
                elif name[-1] == "h": n = 2
                many = a[:i] if name not in ("stxr", "stlxr") else a[1:i]
                if where is None and base is not None and not name.startswith("ld"): return False  # somewhere in the frame, not known where
                if name.startswith("ld"):
                    if where is not None and where <= at + 16 and at + 24 <= where + n * len(many): break
                    for k, r in enumerate(many):
                        w = where + k * n if where is not None and n == 8 else None
                        v = None if w is None else words[w] if w in words else addresses.get(w)
                        if v == LOST or v is not None: regs[r] = v
                        else: regs.pop(r.replace("w", "x"), 0)
                elif where is not None:
                    if where < max(end, at + 24) and at < where + n * len(many): return False
                    for k, r in enumerate(many):
                        w = where + k * n
                        for old in range(w - w % 8, w + n, 8):
                            if old in addresses or old in words: words[old] = None
                        if n == 8 and get(r) is not None: words[w] = get(r)
                if a[i].endswith("!"): regs[inner[0]] = moved
                elif len(a) > i + 1: regs.pop(inner[0], 0)
            elif a and a[0][0] in "xw":
                v = get(a[1]) if len(a) > 1 else None
                if v == LOST and name != "mov": return False
                if name in ("add", "sub") and v is not None:
                    v = v + (1 if name == "add" else -1) * (int(a[2][1:], 0) << (12 if len(a) > 3 and "12" in a[3] else 0)) if a[2].startswith("#") else None
                elif name != "mov": v = None
                regs.pop(a[0].replace("w", "x"), 0)
                if v is not None and a[0][0] == "x": regs[a[0]] = v
            elif a and a[0] == "sp": return False
            pc += 4
    return True

