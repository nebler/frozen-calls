"""One program as its debug files describe it: its memory at the start, its functions, how to walk its stack, and where its variables lie.

A folder of build.sh with GUEST_SYMBOLS=1 is build/debug/<image number>/: full.elf, full.elf.map, start, loans, about, SHA256SUMS.
loans: for each function whose source was there, which parameters it may change (mut)
and which it took over (move), and which of its variables it changes after they are made (=)
or calls a function on whose source was not there (~), and the lines of each block that it gives to a function."""
import glob, hashlib, json, os, re, shutil, subprocess
from struct import unpack_from
from urllib.parse import unquote

MASK = (1 << 64) - 1
FILES = ("full.elf", "full.elf.map", "start", "loans", "about")


class Refused(Exception):
    """One sentence for the person who asked."""


def tool(name):
    """The llvm tools lie beside llvm-nm, which build.sh needs too."""
    found = shutil.which(name) or next(iter(sorted(glob.glob(f"/opt/homebrew/opt/llvm*/bin/{name}"))), None)
    if not found: raise Refused(f"{name} is not here: it comes with llvm, like the llvm-nm that build.sh needs")
    return found


def run(name, *args):
    p = subprocess.run([tool(name), *args], capture_output=True, text=True)
    if p.returncode: raise Refused(f"{name} cannot read the debug files: {p.stderr.strip()[:200]}")
    return p.stdout


def image_number(at, goes_on, ram):
    """The same sum as `warm` in runner/wall.c: where the program lies, where it goes on, and all of its memory after the start."""
    h = 14695981039346656037
    for w in (*at, goes_on, *(w for w, in __import__("struct").iter_unpack("<Q", ram))): h = (h ^ w) * 1099511628211 & MASK
    return h


class Program:
    def __init__(self, folder, image):
        name = f"{image:016x}"; self.path = path = os.path.join(folder, name); data = {}
        if not os.path.isdir(path): raise Refused(f"there are no debug files of its program, image {name}, in {folder}")
        for f in ("SHA256SUMS", *FILES):
            try: data[f] = open(os.path.join(path, f), "rb").read()
            except OSError: raise Refused(f"the debug files of image {name} are not complete: {f} is missing")
        sums = {f: s for s, f in re.findall(r"^([0-9a-f]{64})  (\S+)$", data["SHA256SUMS"].decode("latin1"), re.M)}
        for f in FILES:
            if sums.get(f) != hashlib.sha256(data[f]).hexdigest(): raise Refused(f"the debug files of image {name} are changed or damaged: {f} does not have the SHA-256 of the list")
        self.elf, self.start = data["full.elf"], data["start"]; self.file = os.path.join(path, "full.elf")
        self.about = dict(re.findall(r"^(\w+) (.*)$", data["about"].decode("utf8", "replace"), re.M))
        self.low, self.rw, self.end = (int(x, 16) for x in data["full.elf.map"].split())
        self.sections(); self.code = self.loaded()
        if len(self.start) != self.end - self.rw or image_number((self.low, self.rw, self.end), self.sym["wall_resume"], self.code + self.start) != image:
            raise Refused(f"the debug files in {path} are those of another program: they do not give the number of its folder")
        self.loans, self.blocks = {}, {}
        for line in data["loans"].decode().splitlines():
            name, at, file, *words = line.split(); one = name, int(at), unquote(file); self.loans[one] = {w[1:]: {"=": "changed", "~": "called"}[w[0]] for w in words if w[0] in "=~"} | dict(w.split(":") for w in words if ":" in w)
            self.blocks[one] = [(*map(int, w.split(",")[0].split("-")), w.split(",")[1:]) for w in words if w[0].isdigit()]
        self.unwinding(); self._lines = {}; self._dies()

    # --- the ELF file ---

    def sections(self):
        e = self.elf; at, = unpack_from("<Q", e, 40); size, n, names = unpack_from("<HHH", e, 58)
        heads = [unpack_from("<IIQQQQIIQQ", e, at + i * size) for i in range(n)]
        def text(table, i): return e[table[4] + i:e.index(b"\0", table[4] + i)].decode()
        self.sec = {text(heads[names], h[0]): h for h in heads}; self.sym = {}
        table = self.sec.get(".symtab")
        if not table: raise Refused("full.elf has no names: it is not a build with symbols")
        for i in range(table[4], table[4] + table[5], 24):
            name, info, _, section, value, _ = unpack_from("<IBBHQQ", e, i)
            if section and info & 15 != 3: self.sym[text(self.sec[".strtab"], name)] = value
        if ".debug_info" not in self.sec: raise Refused("full.elf says nothing about lines and values: it is not a build with symbols")

    def loaded(self):
        ram = bytearray(self.rw - self.low); at, = unpack_from("<Q", self.elf, 32); size, n = unpack_from("<HH", self.elf, 54)
        for i in range(n):
            kind, _, off, addr, _, filled = unpack_from("<IIQQQQ", self.elf, at + i * size)
            if kind == 1 and addr < self.rw: ram[addr - self.low:addr - self.low + filled] = self.elf[off:off + filled]
        if len(ram) != self.rw - self.low: raise Refused("full.elf does not fit its map")
        return bytes(ram)

    # --- the stack: the rules of .eh_frame, which the link script puts into .rodata ---

    def unwinding(self):
        ro = self.code; mark = b"\0\0\0\0\x01zR\0"; first = ro.find(mark)
        if first < 4 or ro.find(mark, first + 1) >= 0: raise Refused("the program has no table for its stack that this reader knows")
        at = first - 4; self.fdes = []; common = {}
        while (n := unpack_from("<I", ro, at)[0]):
            body, end = at + 4, at + 4 + n; cie, = unpack_from("<I", ro, body)
            if not cie:
                p = body + 5 + len(b"zR\0"); code, p = leb(ro, p); data, p = sleb(ro, p); back, p = leb(ro, p); extra, p = leb(ro, p)
                if (code, back, extra) != (1, 30, 1) or ro[p] != 0x1b: raise Refused("the program's table for its stack has a form that this reader does not know")
                common[at] = data, ro[p + 1:end]
            else:
                begin = self.low + body + 4 + unpack_from("<i", ro, body + 4)[0]; size, = unpack_from("<I", ro, body + 8); extra, p = leb(ro, body + 12)
                self.fdes.append((begin, begin + size, *common[body - cie], ro[p + extra:end]))
            at = end

    def rule(self, pc):
        """(register and offset of the caller's stack pointer, {saved register: offset from there}) at this instruction, or 0."""
        for begin, end, data, first, then in self.fdes:
            if begin <= pc < end: return cfa(first, then, data, pc - begin)
        return 0

    # --- names and lines ---

    def lines(self, pcs):
        """{pc: [(function, file, line), innermost first]}"""
        new = [p for p in pcs if p not in self._lines]
        if new:
            for one in json.loads(run("llvm-symbolizer", "--output-style=JSON", "--obj=" + self.file, *map(hex, new))):
                self._lines[int(one["Address"], 16)] = [(s["FunctionName"], s["FileName"], s["Line"]) for s in one.get("Symbol", [])]
        return {p: self._lines.get(p, []) for p in pcs}

    # --- variables and types, from llvm-dwarfdump ---

    def _dies(self):
        self.text = t = run("llvm-dwarfdump", "--debug-info", self.file); self.dies = {}; self.top = []; above = []
        found = list(re.finditer(r"^(0x[0-9a-f]+):( +)(?:DW_TAG_(\w+)|NULL)", t, re.M))
        for i, m in enumerate(found):
            if not m[3]: continue
            deep = len(m[2]) // 2; del above[deep:]
            d = Die(self, int(m[1], 16), m[3], m.end(), found[i + 1].start() if i + 1 < len(found) else len(t), above[-1] if above else None)
            above.append(d); self.dies[d.at] = d
            if d.up: d.up.below.append(d)
            if m[3] == "subprogram" and deep == 1: self.top.append(d)

    def function(self, pc): return next((d for d in self.top if d.covers(pc)), None)


def leb(b, p):
    v = s = 0
    while True:
        v |= (b[p] & 127) << s; s += 7; p += 1
        if b[p - 1] < 128: return v, p


def sleb(b, p):
    q = p; v, p = leb(b, p)
    return v - (1 << 7 * (p - q)) if b[p - 1] & 64 else v, p


def cfa(first, then, data, want):
    """Runs the instructions of one entry up to the place `want`. 0 if one is not known."""
    reg, off, saved, at, kept = 31, 0, {}, 0, []; start = None
    for code in (first, then):
        p = 0
        while p < len(code):
            op = code[p]; p += 1; low = op & 63
            if op >> 6 == 1: at += low
            elif op >> 6 == 2: v, p = leb(code, p); saved[low] = v * data; continue
            elif op >> 6 == 3: saved.pop(low, 0); continue
            elif op == 0: continue
            elif op in (2, 3, 4): n = 1 << op - 2; at += int.from_bytes(code[p:p + n], "little"); p += n
            elif op == 5: r, p = leb(code, p); v, p = leb(code, p); saved[r] = v * data; continue
            elif op == 6: r, p = leb(code, p); saved.pop(r, 0); continue
            elif op == 8: r, p = leb(code, p); saved.pop(r, 0); continue
            elif op == 10: kept.append((reg, off, dict(saved))); continue
            elif op == 11: reg, off, saved = kept.pop(); continue
            elif op == 12: reg, p = leb(code, p); off, p = leb(code, p); continue
            elif op == 13: reg, p = leb(code, p); continue
            elif op == 14: off, p = leb(code, p); continue
            else: return 0
            if at > want: return reg, off, saved
    return reg, off, saved


class Die:
    """One entry of the debug information. What it says is read when somebody asks."""
    __slots__ = ("of", "at", "tag", "a", "z", "up", "below", "_said", "_ranges")
    def __init__(self, of, at, tag, a, z, up): self.of, self.at, self.tag, self.a, self.z, self.up, self.below, self._said, self._ranges = of, at, tag, a, z, up, [], None, None

    @property
    def said(self):
        if self._said is None: self._said = dict(re.findall(r"(?ms)^ +DW_AT_(\w+)\s+\((.*?)\)(?=\n +DW_AT_|\s*\Z)", self.of.text[self.a:self.z]))
        return self._said

    def get(self, key):
        """What it says, or what the entry says of which it is a copy."""
        d = self
        for _ in range(4):
            if key in d.said: return d.said[key]
            d = d.ref("abstract_origin") or d.ref("specification")
            if not d: return None

    def ref(self, key): return self.of.dies.get(int(self.said[key].split()[0], 16)) if key in self.said else None
    @property
    def name(self): return (self.get("name") or "").strip('"')
    @property
    def size(self): return int(self.get("byte_size") or "0", 16)

    def type(self):
        t = self.get("type"); t = t and self.of.dies.get(int(t.split()[0], 16))
        while t and t.tag in ("typedef", "const_type", "volatile_type"): t = t.type()
        return t

    def covers(self, pc):
        if self._ranges is None:
            s = self.said; self._ranges = spans(s.get("ranges", ""))
            if "low_pc" in s and "high_pc" in s: self._ranges.append((int(s["low_pc"], 16), int(s["high_pc"], 16)))
        return any(a <= pc < b for a, b in self._ranges)

    def place(self, pc):
        """The expression for where it is at this instruction, or None."""
        s = self.said.get("location")
        if s is None: return "const " + self.said["const_value"] if "const_value" in self.said else None
        if "[" not in s: return s
        for line in s.splitlines():
            if any(a <= pc < b for a, b in spans(line)): return line.split("): ", 1)[1]
        return None


def spans(s): return [(int(a, 16), int(b, 16)) for a, b in re.findall(r"\[(0x\w+), (0x\w+)\)", s)]
