"""The memory of a saved call, its call stack, and the values of its variables.

A value is shown only if this file can say why it is right. For everything else there is an Unknown with the reason."""
import re
from struct import iter_unpack, pack, unpack
from program import Refused
from uses import still_needed

BOX_END = 65536; PARKED = 176; MOST_FRAMES = 200; MOST_ITEMS = 50
GONE = "not kept while it waits"


class Unknown:
    def __init__(self, why): self.why = why


class Memory:
    """What the call's computer holds: its memory after the start, and over it what the call changed. The box and the unused stack are not saved."""
    def __init__(self, program, changes):
        self.p, self.rw, self.end = program, program.rw, program.end; words = len(program.start) // 8
        if changes and max(changes) >= words or min(changes, default=BOX_END) < BOX_END // 8: raise Refused("the saved call is damaged: it changes memory that its program does not have")
        m = bytearray(program.start)
        for i, v in changes.items(): m[8 * i:8 * i + 8] = v.to_bytes(8, "little")
        self.m = bytes(m); self.low, self.top = program.sym["__stack_low"], program.sym["__stack_top"]; self.sp = self.low
        sp = self.word(program.sym["wall_parked"])
        if sp is None or sp % 16 or not self.low <= sp <= self.top - PARKED: raise Refused("the saved call is damaged: it does not say where its stack is")
        self.sp = sp; self.known = {}

    def read(self, at, n):
        """n bytes, or None if any of them is not known."""
        if at is None or n < 0: return None
        if self.rw + BOX_END <= at and at + n <= self.end and not (at < self.sp and at + n > self.low): return self.m[at - self.rw:at - self.rw + n]
        if self.p.low <= at and at + n <= self.rw: return self.p.code[at - self.p.low:at - self.p.low + n]
        return None

    def word(self, at): b = self.read(at, 8); return None if b is None else unpack("<Q", b)[0]

    def addresses(self, sp):
        """The words of the stack from here up that hold an address from here up."""
        if sp not in self.known: self.known[sp] = {at: w for i, (w,) in enumerate(iter_unpack("<Q", self.m[sp - self.rw:self.top - self.rw])) if sp <= w < self.top and (at := sp + 8 * i)}
        return self.known[sp]


class Frame:
    """One function that has not ended. pc: the instruction that waits or calls. regs: what it will find in its registers, as far as somebody kept it."""
    def __init__(self, pc, regs): self.pc, self.regs = pc, regs


def walk(program, memory):
    """All frames, the one that waits first. By the rules of the program alone; a register that no rule brings back is not known."""
    s = memory.sp; at = lambda k: memory.word(s + 8 * k); regs = {19 + k: at(k) for k in range(12)}; regs.update({72 + k: at(12 + k) for k in range(8)}); regs[31] = s + PARKED
    frames = [Frame(program.sym["wall_resume"] - 4, dict(regs))]; pc = regs[30]
    while True:
        if pc is None or not program.low <= pc - 4 < program.rw or pc % 4: raise Refused("the saved call is damaged: its stack leads out of its program")
        frames.append(Frame(pc - 4, regs)); f = program.function(pc - 4)
        if f and f.name == "kmain": return frames
        rule = program.rule(pc - 4)
        if not rule: raise Refused(f"the stack cannot be followed at {pc - 4:#x}: the program has no rule for that place")
        reg, off, saved = rule; base = regs.get(reg)
        if base is None or not regs[31] <= base + off <= memory.top or len(frames) > MOST_FRAMES: raise Refused("the saved call is damaged: its stack has no end")
        up = {r: v for r, v in regs.items() if 19 <= r <= 29 or 72 <= r <= 79}
        for r, o in saved.items(): up[r] = memory.word(base + off + o)
        if 30 not in saved: raise Refused(f"the stack cannot be followed at {pc - 4:#x}: the way back is not kept")
        pc = up[30]; up[31] = base + off; regs = up


class Scope:
    """A function in the source at one place of the stack; several of them can share one frame, when the compiler put one into the other."""
    def __init__(self, frame, die, name, file, line): self.frame, self.die, self.name, self.file, self.line, self.values = frame, die, name, file, line, []


def scopes(program, frames):
    out, lines = [], program.lines([f.pc for f in frames])
    for f in frames:
        chain, d = [], program.function(f.pc)
        while d:
            if d.tag in ("subprogram", "inlined_subroutine"): chain.append(d)
            d = next((x for x in d.below if x.tag in ("lexical_block", "inlined_subroutine") and x.covers(f.pc)), None)
        chain.reverse(); said = lines[f.pc]
        if len(said) != len(chain): chain = [None] * len(said)  # the two do not agree on what is inside what: names and lines, but no values
        for die, (name, file, line) in zip(chain, said): out.append(Scope(f, die, name, file, line))
    return out


# --- where a variable is ---

def places(frame, memory, expression, size, base, exact=True):
    """For each byte of a variable: ("at", address), ("is", byte) or None. exact: a place in memory counts. DWARF's little language, as far as it is clear."""
    out, stack, whole = [], [], None
    def flush(n):
        nonlocal stack, whole
        if whole is not None: got = list(whole[:n]) + [None] * (n - len(whole))
        elif stack: got = [("at", stack[-1] + i) if exact and stack[-1] is not None else None for i in range(n)]
        else: got = [None] * n
        stack, whole = [], None; return got
    value = lambda v: [None] * 8 if v is None else [("is", b) for b in pack("<Q", v & (1 << 64) - 1)]
    if expression.startswith("const "): return [("is", b) for b in pack("<Q", int(expression[6:].split()[0], 0) & (1 << 64) - 1)][:size] if size <= 8 else [None] * size
    for op in expression.split(", "):
        name, *args = op.split()
        if name == "DW_OP_piece": out += flush(int(args[0], 0)); continue
        if whole is not None: return [None] * size
        if m := re.fullmatch(r"DW_OP_reg(\d+)", name): whole = value(frame.regs.get(int(m[1])))
        elif name == "DW_OP_regx" and (m := re.fullmatch(r"[BHSDQV](\d+)", args[0])): whole = value(frame.regs.get(64 + int(m[1])))
        elif m := re.fullmatch(r"DW_OP_breg(\d+)", name): b = frame.regs.get(int(m[1])); stack.append(None if b is None else b + int(re.search(r"[+-]\d+$", args[-1])[0]))
        elif name == "DW_OP_fbreg":
            r = re.fullmatch(r"DW_OP_reg(\d+) \w+", base or ""); b = frame.regs.get(int(r[1])) if r else None; stack.append(None if b is None else b + int(args[0]))
        elif name == "DW_OP_addr": stack.append(int(args[0], 16))
        elif name == "DW_OP_deref" and stack: stack.append(memory.word(stack.pop()))
        elif m := re.fullmatch(r"DW_OP_lit(\d+)", name): stack.append(int(m[1]))
        elif name in ("DW_OP_constu", "DW_OP_consts"): stack.append(int(args[0], 0))
        elif name == "DW_OP_plus_uconst" and stack: a = stack.pop(); stack.append(None if a is None else a + int(args[0], 0))
        elif name in SUMS and len(stack) > 1: b, a = stack.pop(), stack.pop(); stack.append(None if a is None or b is None else SUMS[name](a, b) & (1 << 64) - 1)
        elif name == "DW_OP_stack_value" and stack: whole = value(stack.pop())
        else: return [None] * size
    if not out: return flush(size)
    return out if len(out) == size and whole is None and not stack else [None] * size


SUMS = {"DW_OP_plus": lambda a, b: a + b, "DW_OP_minus": lambda a, b: a - b, "DW_OP_and": lambda a, b: a & b, "DW_OP_or": lambda a, b: a | b, "DW_OP_xor": lambda a, b: a ^ b, "DW_OP_mul": lambda a, b: a * b}


# --- what it means ---

class Text(str): pass
class Struct(dict): pass
class Enum:
    def __init__(self, name, value=None): self.name, self.value = name, value
class List(list):
    """The first items, and how many there are."""
    def __init__(self, items, n): super().__init__(items); self.n = n


class Reader:
    """Turns bytes into values by the types of the debug information. What DWARF does not say about Blood's own types (str, Option) is
    known for the versions in KNOWN only."""
    KNOWN = ("0.0.23",)
    def __init__(self, memory, version): self.memory, self.blood = memory, version in self.KNOWN; self.owned = lambda at: False; self.taken = False

    def value(self, t, cells, deep=0):
        n = t.size if t else 0; name = t.name if t else ""
        if not t or not n: return Unknown("its type is not described")
        cells = cells[:n]
        if deep > 6: return Unknown("too deep inside")
        if t.tag == "base_type":
            b = self.bytes(cells)
            if b is None: return Unknown(GONE)
            kind = t.get("encoding")
            if kind == "DW_ATE_boolean": return Unknown("it is neither true nor false") if b[0] > 1 else bool(b[0])
            if kind == "DW_ATE_float" and n in (4, 8): return unpack("<f" if n == 4 else "<d", b)[0]
            if kind in ("DW_ATE_signed", "DW_ATE_unsigned", "DW_ATE_unsigned_char", "DW_ATE_signed_char"): return int.from_bytes(b, "little", signed="_signed" in kind)
            return Unknown("a kind of number that is not known")
        if t.tag != "structure_type": return Unknown("an address" if t.tag == "pointer_type" else "a kind of value that is not known")
        members = [m for m in t.below if m.tag == "member"]
        if self.blood and not members and (m := re.fullmatch(r"Option_(bool|[uif]\d+)", name)): return self.option(m[1], self.bytes(cells))
        if name == "str" and n == 24 and not members: return self.text(cells)
        if name.startswith("Vec_") and [m.name for m in members] == ["items"]: return self.list(members[0].type(), cells, deep)
        if not members: return Unknown("the debug files do not say how this kind is stored")
        if any(m.type() and (m.type().tag == "pointer_type" or m.type().name == "buf") for m in members): return Unknown("a kind that this reader does not take apart")
        out = Struct()
        for m in members: at = int(m.get("data_member_location"), 0); out[m.name] = self.value(m.type(), cells[at:], deep + 1)
        return out

    def option(self, kind, b):
        """An optional number is a byte 0 or 1 and then the number, at its own size; an optional boolean is one byte, 2 for none."""
        if b is None: return Unknown(GONE)
        if kind == "bool": return {0: Enum("Some", False), 1: Enum("Some", True), 2: Enum("None")}.get(b[0], Unknown("its bytes are no optional")) if len(b) == 1 else Unknown("its size is not the usual one")
        n = int(kind[1:]) // 8; tag = b[0]
        if len(b) != 2 * n or n not in ((4, 8) if kind[0] == "f" else (1, 2, 4, 8)): return Unknown("its size is not the usual one")
        if tag > 1: return Unknown("its bytes are no optional")
        if not tag: return Enum("None")
        return Enum("Some", unpack("<f" if n == 4 else "<d", b[n:])[0] if kind[0] == "f" else int.from_bytes(b[n:], "little", signed=kind[0] == "i"))

    def bytes(self, cells):
        out = bytearray()
        for c in cells:
            if c is None: return None
            if c[0] == "is": out.append(c[1]); continue
            b = self.memory.read(c[1], 1)
            if b is None: return None
            out += b
        return bytes(out)

    def text(self, cells):
        if not self.blood: return Unknown("how this version of Blood stores a text is not known")
        b = self.bytes(cells)
        if b is None: return Unknown(GONE)
        at, n, cap = unpack("<QQQ", b); tag = b[23]
        if self.taken and not any(b): return Unknown("it is empty, or what it held was moved away")
        if 0x80 <= tag < 0xa0:
            n = tag & 31
            if n > 23 or any(b[n:23]): return Unknown("its bytes are no text")
            return self.decoded(b[:n])
        if cap >> 48 and cap != 0xB000000000000000: return Unknown("its bytes are no text")
        if not n: return Text("") if not cap else Unknown("its bytes are no text")
        if not cap and not self.memory.p.low <= at < self.memory.rw: return Unknown("its bytes are no text")
        got = self.heap(at, n, cap if not cap >> 48 else n, cells)
        return got if isinstance(got, Unknown) else self.decoded(got)

    def decoded(self, b):
        try: return Text(b.decode("utf8"))
        except UnicodeDecodeError: return Unknown("its bytes are no text")

    def heap(self, at, n, cap, cells):
        """The block of a text or a list, if it still belongs to it."""
        b = self.memory.read(at, n)
        if (cap or not self.memory.p.low <= at < self.memory.rw) and not (cells[0][0] == "at" and self.owned(cells[0][1])): return Unknown("the program does not need it any more, so its memory may hold something else")
        return Unknown("it lies where nothing is saved") if b is None or n > cap and cap else b

    def list(self, buf, cells, deep):
        b = self.bytes(cells); item = buf and next((m.type() for m in buf.below if m.name == "ptr"), None); item = item and item.tag == "pointer_type" and item.type()
        if b is None: return Unknown(GONE)
        if not item or not item.size: return Unknown("its type is not described")
        at, n, cap = unpack("<QQQ", b)
        if self.taken and not any(b): return Unknown("it is empty, or what it held was moved away")
        if n > cap or cap >> 48: return Unknown("its bytes are no list")
        if not n: return List([], 0)
        got = self.heap(at, n * item.size, cap * item.size, cells)
        if isinstance(got, Unknown): return got
        asked, self.owned = self.owned, lambda at: True  # what is in a list that is needed is needed too
        try: return List([self.value(item, [("at", at + i * item.size + k) for k in range(item.size)], deep + 1) for i in range(min(n, MOST_ITEMS))], n)
        finally: self.owned = asked


def named(t, deep=0):
    """The names of a type and of all that lies inside it."""
    if not t or deep > 6: return set()
    return {t.name}.union(*(named(m.type(), deep + 1) for m in t.below if m.tag == "member"))


def loan(die):
    """What the notes of keep.py call this function."""
    return re.sub(r"<.*", "", die.name).split(".")[-1], int(die.get("decl_line") or 0), (die.get("decl_file") or "").strip('"')


def lent(program, inner):
    """The types of what the functions above may change for the one below them, and whether that is all: of a function whose source was not
    there, it is every parameter, and a block in the middle of another function can change anything there."""
    out, sure = set(), True
    for s in inner:
        if s.file.endswith((".S", ".c")): continue  # the way out of the computer (runner/kernel.c): it writes only what `ask` gives it
        if not s.die: sure = False; continue
        known = program.loans.get(loan(s.die))
        if known is None and not (s.die.get("decl_file") or "").strip('"').startswith("std/"): sure = False
        for x in s.die.below:
            if x.tag == "formal_parameter" and x.type() and (known is None or known.get(x.name) != "read"): out.add(x.type().name)
    return out, sure


def slot(frame, memory, e, whole):
    """Where the address of a view is kept: the three words that still_needed looks at end with it."""
    cells = places(frame, memory, e.split(", DW_OP_deref")[0], 8, whole.said.get("frame_base")); at = cells[0][1] if cells[0] else 0
    return at - 16, at, at + 8


def variables(program, memory, scopes, i, reader):
    """[(name, type, line, value)] of one scope at its place. scopes: all of the stack, the one that waits first."""
    scope = scopes[i]; out = []; frame, pc = scope.frame, scope.frame.pc; whole = program.function(pc); plain = program.about.get("opt") == "0"
    changed, sure = lent(program, scopes[:i])
    def one(x):
        t, e = x.type(), x.place(pc); size = t.size if t else 0
        if not e or not size: return Unknown(GONE)
        me = loan(scope.die); known = program.loans.get(me); how = "?" if known is None else known.get(x.name, "own") if x.tag != "formal_parameter" else known.get(x.name, "?")
        # Optimised code moves a variable from its place in memory into registers and back, and the debug files do not follow all of it: they
        # name old memory, or the value from before it was changed through its address. What is in a register and never changes is right.
        if how == "called" and t.tag == "base_type": how = "own"
        if not plain and (how not in ("own", "read") or "*" in known): return Unknown("optimised code, and the function changes it or lends it" if known else "optimised code of a function whose source was not there")
        out = not sure or named(t) & changed
        if any(a <= scope.line <= b and x.name in names for a, b, names in program.blocks.get(me, [])): out = True
        # What a function was lent by its caller is whole in memory before the call, and nobody may change it until the function ends. Its
        # address is in a register that a wait keeps. A function that was put into its caller has no such border.
        lent_here = how == "read" and scope.die.tag == "subprogram" and "[" in x.said.get("location", "") and re.fullmatch(r"DW_OP_breg(19|2[0-8]) \w+\+0", e)
        cells = places(frame, memory, e, size, whole.said.get("frame_base"), plain or lent_here); begin = cells[0][1] if cells[0] and cells[0][0] == "at" else None
        if x.tag != "formal_parameter": how = "own"
        if not any(cells) and any(places(frame, memory, e, size, whole.said.get("frame_base"))): return Unknown("optimised code: its memory may hold an older value")
        away = lent_here or "DW_OP_deref" in e  # the variable holds an address only: it was lent to this function, or it is a view of something else
        if how == "own" and away and not (plain and still_needed(program, memory, frame, *slot(frame, memory, e, whole))): return Unknown("a view that is over: what it showed may have changed")
        reader.taken = how != "read"
        if how == "read" and away and (plain or lent_here): reader.owned = lambda at: True  # lent for as long as the function runs, and nobody may change it
        elif not plain or out or away and how != "own": reader.owned = lambda at: False
        else: reader.owned = lambda at: begin is not None and (away or still_needed(program, memory, frame, at, begin, begin + size))
        return reader.value(t, cells)
    def look(block):
        for x in block.below:
            if x.tag in ("variable", "formal_parameter"): out.append((x.name, x.type().name if x.type() else "", int(x.get("decl_line") or 0), one(x)))
            elif x.tag == "lexical_block" and x.covers(pc): look(x)
    if scope.die: look(scope.die)
    return out
