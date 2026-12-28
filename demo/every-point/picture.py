"""Which points misbehave, and the proof at the end. No server is needed for either."""
import collections, os, struct, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "..", "..", "build", "every-point")
DIVIDES, LOOPS, HOARDS = 1, 2, 3
# What the server says to the caller of each, word for word. The proof compares with this; the page shows what the server said.
SAYS = {
    DIVIDES: "user.actor_crashed: the actor crashed in its own computer",
    LOOPS: "user.actor_crashed: the call used up its computing time",
    HOARDS: "wall.out_of_memory: the actor needed more memory than its computer has",
}
LETTERS = {  # 5 by 7
    "A": "01110 10001 10001 11111 10001 10001 10001", "B": "11110 10001 10001 11110 10001 10001 11110", "D": "11110 10001 10001 10001 10001 10001 11110",
    "E": "11111 10000 10000 11110 10000 10000 11111", "F": "11111 10000 10000 11110 10000 10000 10000", "I": "11111 00100 00100 00100 00100 00100 11111",
    "L": "10000 10000 10000 10000 10000 10000 11111", "M": "10001 11011 10101 10101 10001 10001 10001", "O": "01110 10001 10001 10001 10001 10001 01110",
    "P": "11110 10001 10001 11110 10000 10000 10000", "R": "11110 10001 10001 11110 10100 10010 10001", "T": "11111 00100 00100 00100 00100 00100 00100",
    "U": "10001 10001 10001 10001 10001 10001 01110", "V": "10001 10001 10001 10001 10001 01010 00100", "Y": "10001 10001 01010 00100 00100 00100 00100",
    "Z": "11111 00001 00010 00100 01000 10000 11111", " ": "00000 " * 7,
}
WORDS = [(DIVIDES, "DIVIDED BY ZERO", 55, 45, 10), (HOARDS, "OUT OF MEMORY", 132, 900, 7), (LOOPS, "LOOP", 748, 914, 5)]  # left, top, size of a dot


def mistakes(side):
    """One byte for each point. The words are made of the points that misbehave."""
    points = bytearray(side * side)
    for kind, word, left, top, dot in WORDS:
        size = max(1, dot * side // 1000)
        for i, letter in enumerate(word):
            for y, line in enumerate(LETTERS[letter].split()):
                for x, on in enumerate(line):
                    if on == "1":
                        at = left * side // 1000 + (i * 6 + x) * size
                        for row in range(top * side // 1000 + y * size, top * side // 1000 + (y + 1) * size):
                            points[row * side + at:row * side + at + size] = bytes([kind]) * size
    return bytes(points)


def control(side):
    """The steps of every point, computed by an ordinary program."""
    said = subprocess.run([BUILD + "/control", str(side)], stdout=subprocess.PIPE, check=True).stdout
    return struct.unpack(f"<{side * side}H", said)


WHY, POINT = 120, struct.Struct("<IBBH")
START = 10 * 8 + 16 * WHY  # where the points begin


def head(b):
    """(the numbers, the reasons) of one process's file; feed.c writes it."""
    n = dict(zip("done began ended calls machines processors computers looked dirty rows".split(), struct.unpack_from("<10Q", b)))
    why = [bytes(b[80 + i * WHY:80 + (i + 1) * WHY]).split(b"\0")[0].decode() for i in range(16)]
    return n, [w for w in why if w]


def prove(side, planned, right, files, rows):
    """Everything that is wrong, as sentences; and what was counted. files: one for each process, rows: what lies in their databases."""
    wrong, told, counts, unmarked = [], {}, collections.Counter(), collections.Counter()
    heads = [head(b) for b in files]
    for b, (n, why) in zip(files, heads):
        if n["done"] != n["calls"]:
            wrong.append(f"a process answered {n['done']} of {n['calls']} calls")
        for place, how, looked, steps in POINT.iter_unpack(bytes(b[START:START + n["done"] * POINT.size])):
            if place in told:
                counts["answered twice"] += 1
            told[place] = why[how - 1] if how else steps
    total = side * side
    if len(told) != total:
        wrong.append(f"{total - len(told)} points have no answer")
    for place, said in told.items():
        kind = planned[place] if place < total else 0
        if kind:
            counts["ok among the marked" if isinstance(said, int) else SAYS[kind] if said == SAYS[kind] else "marked, other reason"] += 1
        elif isinstance(said, str):
            counts["failed without a mark"] += 1
            unmarked[said] += 1
        else:
            counts["right" if place < total and said == right[place] else "wrong steps"] += 1
    bads = "answered twice", "ok among the marked", "marked, other reason", "failed without a mark", "wrong steps"
    for bad in bads:
        if counts[bad]:
            wrong.append(f"{counts[bad]} points: {bad}")
    wrong += [f"{n} points without a mark heard: {why}" for why, n in unmarked.items()]
    kept, same = {}, 0
    for r in rows:
        for place, steps in struct.iter_unpack("<II", r):
            same += place in kept
            kept[place] = steps
    good = {p: s for p, s in told.items() if isinstance(s, int)}
    if same or kept != good:
        wrong.append("the databases do not hold exactly the points that ended well")
    added = {k: sum(n[k] for n, _ in heads) for k in ("machines", "processors", "computers", "looked", "dirty")}
    if added["machines"] != len(files) or added["processors"] != len(files):
        wrong.append(f"{added['machines']} virtual machines and {added['processors']} processors for {len(files)} server processes")
    if added["computers"] != total:
        wrong.append(f"{added['computers']} fresh computers for {total} points")
    if added["dirty"]:
        wrong.append(f"{added['dirty']} times something was left in the memory")
    failed = sum(1 for p in planned if p)
    if added["looked"] < failed:
        wrong.append(f"the memory was looked at {added['looked']} times for {failed} failed points")
    seconds = (max(n["ended"] for n, _ in heads) - min(n["began"] for n, _ in heads)) / 1e9
    return wrong, dict(added, points=total, answered=len(told), right=counts["right"], wrong=sum(counts[b] for b in bads), processes=len(files), seconds=seconds, per_second=total / seconds if seconds > 0 else 0,
                       divided=counts[SAYS[DIVIDES]], stopped=counts[SAYS[LOOPS]], no_memory=counts[SAYS[HOARDS]], rows=len(kept))
