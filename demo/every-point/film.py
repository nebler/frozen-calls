#!/usr/bin/env python3
"""Makes a moving picture (GIF) from the recording of a run. It draws from the recording's own points, times and counters.

usage: film.py RECORDING.run.gz [FILM.gif]      (film.gif beside this script)

Only on a Mac, whose own fonts it uses; nothing has to be installed. Four points of the run make one dot of the picture: their mean
colour, and a point without an answer counts as the empty ground. A run of up to 8 seconds is shown at its own speed, a longer one
faster, and the line at the bottom says so.
"""
import ctypes, gzip, json, math, os, struct, sys
from ctypes import c_double, c_long, c_uint32, c_void_p

FPS, MOST_SECONDS, HOLD = 10, 8, 4  # pictures a second; the longest run at its own speed; how long the end stays
WIDTH, HEIGHT, SHOWN, EDGE = 960, 568, 500, 20  # of the film; the side of the picture in it, and its distance from the edges
GROUND, PAPER, INK, DIM, LINE = (11, 13, 17), (20, 23, 29), (242, 239, 230), (154, 161, 173), (43, 48, 58)  # as in index.html
FAILED = [None, (255, 77, 61), (255, 210, 63), (70, 180, 255), (255, 92, 240)]
STOPS = [(0, 13, 20, 38), (.16, 22, 45, 84), (.34, 30, 108, 125), (.52, 122, 176, 142), (.7, 240, 219, 160), (.86, 226, 122, 66), (1, 122, 32, 48)]
SAME = 255  # the place in the palette that means: as in the picture before


def mix(a, b, f): return tuple(round(x + (y - x) * f) for x, y in zip(a, b))


def shade(steps):
    if steps >= 500: return 4, 5, 8
    t = min(1, math.log(1 + steps) / math.log(160))
    j = max(1, next(i for i, s in enumerate(STOPS) if s[0] >= t))
    a, b = STOPS[j - 1], STOPS[j]
    return mix(a[1:], b[1:], (t - a[0]) / (b[0] - a[0]))


# ---- letters, from the Mac's own font
class Letters:
    def __init__(self):
        cg, ct, cf = (ctypes.CDLL(f"/System/Library/Frameworks/{n}.framework/{n}") for n in ("CoreGraphics", "CoreText", "CoreFoundation"))
        def f(lib, name, gives, *takes):
            g = getattr(lib, name)
            g.restype, g.argtypes = gives, takes
            return g
        self.string = f(cf, "CFStringCreateWithCString", c_void_p, c_void_p, ctypes.c_char_p, c_uint32)
        self.table = f(cf, "CFDictionaryCreate", c_void_p, c_void_p, c_void_p, c_void_p, c_long, c_void_p, c_void_p)
        self.with_font = f(cf, "CFAttributedStringCreate", c_void_p, c_void_p, c_void_p, c_void_p)
        self.font = f(ct, "CTFontCreateUIFontForLanguage", c_void_p, c_uint32, c_double, c_void_p)
        self.line = f(ct, "CTLineCreateWithAttributedString", c_void_p, c_void_p)
        self.bounds = f(ct, "CTLineGetTypographicBounds", c_double, c_void_p, c_void_p, c_void_p, c_void_p)
        self.draw = f(ct, "CTLineDraw", None, c_void_p, c_void_p)
        self.place = f(cg, "CGContextSetTextPosition", None, c_void_p, c_double, c_double)
        self.white = f(cg, "CGContextSetGrayFillColor", None, c_void_p, c_double, c_double)
        self.context = f(cg, "CGBitmapContextCreate", c_void_p, c_void_p, c_long, c_long, c_long, c_long, c_void_p, c_uint32)
        self.gray = f(cg, "CGColorSpaceCreateDeviceGray", c_void_p)()
        self.names = (c_void_p * 2)(c_void_p.in_dll(ct, "kCTFontAttributeName"), c_void_p.in_dll(ct, "kCTForegroundColorFromContextAttributeName"))
        self.yes = c_void_p.in_dll(cf, "kCFBooleanTrue").value
        self.keys, self.values = (ctypes.addressof(ctypes.c_char.in_dll(cf, n)) for n in ("kCFTypeDictionaryKeyCallBacks", "kCFTypeDictionaryValueCallBacks"))
        self.known = {}

    def __call__(self, text, size, bold):
        """(how wide, the width of the box, its height, how much of each dot is covered: 0 to 255). The baseline is `size` below the top."""
        if (text, size, bold) not in self.known:
            fonts = (c_void_p * 2)(self.font(3 if bold else 2, size, None), self.yes)
            line = self.line(self.with_font(None, self.string(None, text.encode(), 0x08000100), self.table(None, self.names, fonts, 2, self.keys, self.values)))
            wide = self.bounds(line, None, None, None)
            w, h = math.ceil(wide) + 4, math.ceil(size * 1.4)
            box = ctypes.create_string_buffer(w * h)
            c = self.context(box, w, h, 8, w, self.gray, 0)
            self.white(c, 1, 1), self.place(c, 1, h - size), self.draw(line, c)
            self.known[text, size, bold] = wide, w, h, box.raw
        return self.known[text, size, bold]


# ---- the recording
def recording(name):
    data, at = gzip.open(name, "rb").read(), 0
    while at < len(data):
        n, m = struct.unpack_from("<II", data, at)
        yield json.loads(data[at + 8:at + 8 + n]), data[at + 8 + n:at + 8 + n + m]
        at += 8 + n + m


# ---- colours: some are fixed, the others are chosen from what the picture holds
def palette(fixed, counted, most):
    boxes = [list(counted.items())]
    def spread(b): return max((max(c[k] for c, _ in b) - min(c[k] for c, _ in b), k) for k in range(3))
    sized = [(spread(b)[0] * sum(n for _, n in b) ** .5, i, b) for i, b in enumerate(boxes)]
    while len(sized) < most - len(fixed):
        sized.sort(key=lambda x: x[0])
        value, _, b = sized.pop()
        if not value:
            sized.append((value, 0, b))
            break
        k = spread(b)[1]
        b.sort(key=lambda x: x[0][k])
        half, so_far, cut = sum(n for _, n in b) / 2, 0, 1
        for i, (_, n) in enumerate(b[:-1]):
            so_far, cut = so_far + n, i + 1
            if so_far >= half: break
        for part in (b[:cut], b[cut:]): sized.append((spread(part)[0] * sum(n for _, n in part) ** .5, 0, part))
    return fixed + [tuple(round(sum(c[k] * n for c, n in b) / sum(n for _, n in b)) for k in range(3)) for _, _, b in sized]


# ---- GIF
def squeezed(dots):
    """The dots as GIF's LZW, 8 bits each."""
    out, codes, now = bytearray(), {}, -1
    bits, held, wide, following = 256, 9, 9, 258  # it begins with "forget all codes"
    for d in dots:
        if now < 0:
            now = d
            continue
        found = codes.get(now << 8 | d)
        if found is not None:
            now = found
            continue
        bits |= now << held
        held += wide
        codes[now << 8 | d] = following
        following += 1
        if following > 1 << wide and wide < 12: wide += 1
        elif following == 4096:
            bits |= 256 << held
            held += wide
            codes, following, wide = {}, 258, 9
        while held >= 8:
            out.append(bits & 255)
            bits >>= 8
            held -= 8
        now = d
    bits |= now << held
    held += wide
    bits |= 257 << held
    held += wide
    out += bits.to_bytes((held + 7) // 8, "little")
    return b"\x08" + b"".join(bytes([len(out[i:i + 255])]) + out[i:i + 255] for i in range(0, len(out), 255)) + b"\0"


def gif(name, colours, films):
    with open(name, "wb") as f:
        f.write(b"GIF89a" + struct.pack("<HHBBB", WIDTH, HEIGHT, 0xf7, 0, 0) + b"".join(bytes(c) for c in colours).ljust(768, b"\0"))
        f.write(b"\x21\xff\x0bNETSCAPE2.0\x03\x01\0\0\0")  # again and again
        before = None
        for dots, hundredths in films:
            left, top, right, bottom = 0, 0, WIDTH, HEIGHT
            if before is not None:
                rows = [y for y in range(HEIGHT) if dots[y * WIDTH:(y + 1) * WIDTH] != before[y * WIDTH:(y + 1) * WIDTH]] or [0]
                top, bottom = rows[0], rows[-1] + 1
                new = bytes(SAME if a == b else a for a, b in zip(dots, before))
            else: new = bytes(dots)
            f.write(b"\x21\xf9\x04" + struct.pack("<BHB", 4 | (before is not None), hundredths, SAME) + b"\0")
            f.write(b"\x2c" + struct.pack("<HHHHB", left, top, right - left, bottom - top, 0) + squeezed(new[top * WIDTH:bottom * WIDTH]))
            before = bytes(dots)
        f.write(b"\x3b")


def main(source, target):
    frames = list(recording(source))
    begin, end = frames[0][0], frames[-1][0]
    if begin["kind"] != "begin" or end["kind"] != "end" or end["faults"]: raise SystemExit("this is not the recording of a whole run in which every point was right")
    side, step = begin["side"], begin["side"] // SHOWN
    if side % SHOWN: raise SystemExit(f"the picture has to be a multiple of {SHOWN} points wide")
    faster = max(1, end["seconds"] / MOST_SECONDS)
    says = {text: int(k) for k, text in begin["says"].items()}

    # The picture's dots, for each picture of the film: {place: colour}
    colour = [shade(s) for s in range(501)]
    sums, moments, used, count, counted = {}, [], 0, [0] * 5, {}  # counted: how often a colour is drawn
    todo = [f for f in frames if f[0]["kind"] == "points"]
    last, now, at = math.ceil(end["seconds"] / faster * FPS), todo[0][0], 0
    empty = [v * step * step for v in PAPER]
    for i in range(1, last + 1):
        touched = set()
        while at < len(todo) and (todo[at][0]["seconds"] <= i / FPS * faster or i == last):
            now, points = todo[at]
            for n, how, _, steps in struct.iter_unpack("<IBBH", points):
                kind = says.get(now["why"][how - 1], 4) if how else 0
                place = n // side // step * SHOWN + n % side // step
                s, c = sums.setdefault(place, empty[:]), FAILED[kind] if how else colour[min(500, steps)]
                for k in 0, 1, 2: s[k] += c[k] - PAPER[k]
                touched.add(place)
                count[kind] += 1
            used, at = used + len(points) // 8, at + 1
        new = {p: tuple(round(v / step / step) for v in sums[p]) for p in touched}
        for c in new.values(): counted[c] = counted.get(c, 0) + 1
        moments.append((new, used, count[:], min(i / FPS * faster, end["seconds"]), now["right"], now["wrong"]))

    ramps = {ink: [mix(GROUND, ink, i / 8) for i in range(1, 9)] for ink in (INK, DIM)}
    fixed = [GROUND, PAPER, LINE] + ramps[INK] + ramps[DIM] + FAILED[1:4]
    colours = palette(fixed, counted, 255)
    nearest = {c: min(range(len(colours)), key=lambda i: sum((a - b) ** 2 for a, b in zip(c, colours[i]))) for c in counted}
    letters, dots = Letters(), bytearray(WIDTH * HEIGHT)

    def box(x, y, w, h, c):
        for row in range(y, y + h): dots[row * WIDTH + x:row * WIDTH + x + w] = bytes([c]) * w

    def write(text, x, base, size, ink=INK, bold=False):
        """x: where it begins, or if negative, where it ends"""
        wide, w, h, cover = letters(text, size, bold)
        x = round(x if x >= 0 else -x - wide)
        for row in range(h):
            for col in range(w):
                v = (cover[row * w + col] * 8 + 127) // 255
                if v: dots[(base - size + row) * WIDTH + x + col] = 2 + v + (8 if ink is DIM else 0)
        return x + wide

    def number(text, x, base, size, **how):
        """Digits of the same width, so that a running number stands still."""
        wide = max(letters(d, size, how.get("bold", False))[0] for d in "0123456789")
        widths = [wide if c.isdigit() else letters(c, size, how.get("bold", False))[0] for c in text]
        x = x if x >= 0 else -x - sum(widths)
        for c, w in zip(text, widths): write(c, x + (w - letters(c, size, how.get("bold", False))[0]) / 2, base, size, **how), (x := x + w)

    left, right = EDGE + SHOWN + 34, WIDTH - EDGE
    box(EDGE, EDGE, SHOWN, SHOWN, 1)
    write("Every point is one call", left, 44, 27, bold=True), write("in a computer of its own", left, 77, 27, bold=True)
    write("computers used", left, 177, 16, DIM)
    ways = [("divided by zero, crashed", 1), (f"looped for ever, stopped after {begin['limit_ms']} ms", 2), ("out of memory", 3), ("equal to the control", 0), ("wrong points", 0), ("seconds", 0), ("calls a second", 0)]
    rows = [218 + 33 * i for i in range(len(ways))]
    box(left, rows[0] - 23, right - left, 1, 2)
    for (text, kind), y in zip(ways, rows):
        if kind: box(left, y - 11, 11, 11, len(fixed) - 4 + kind)
        write(text, left + (20 if kind else 0), y, 16, DIM), box(left, y + 10, right - left, 1, 2)
    speed = "at its own speed" if faster == 1 else f"{faster:.1f} times as fast as it was"
    where = ", ".join(x for x in (begin.get("machine"), begin.get("power")) if x)
    line = f"Recording of a real run, {speed}: {begin['date'][:10]}, {end['seconds']:.2f} s, {end['per_second']:,.0f} calls a second" + f". {where}" * bool(where)
    if write(line, EDGE, HEIGHT - 18, 15, DIM) > WIDTH - EDGE: raise SystemExit("the line at the bottom is too long")

    def films():
        for i, (new, used, count, seconds, good, bad) in enumerate(moments):
            for place, c in new.items(): dots[(EDGE + place // SHOWN) * WIDTH + EDGE + place % SHOWN] = nearest[c]
            over = i == len(moments) - 1
            box(left - 3, 96, right - left + 3, 67, 0), number(f"{used:,}", left - 2, 148, 58, bold=True)
            values = [count[1], count[2], count[3], good, bad, f"{seconds:.2f}" if over else f"{seconds:.1f}", round(end["per_second"] if over else used / seconds)]
            for y, v in zip(rows, values): box(right - 90, y - 16, 94, 22, 0), number(v if isinstance(v, str) else f"{v:,}", -right, y, 16, bold=True)
            if over:
                write(f"{end['right']:,} points are right,", left, 466, 19, bold=True), write("and only the marked ones failed", left, 490, 19, bold=True)
                write(f"{end['computers']:,} fresh computers from {end['machines']} virtual machines", left, 515, 15, DIM)
            yield bytes(dots), HOLD * 100 if over else 100 // FPS
    gif(target, colours, films())
    print(f"{target}: {os.path.getsize(target):,} bytes, {len(moments)} pictures of {WIDTH} x {HEIGHT}, {len(moments) / FPS + HOLD:.1f} s\n{line}")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3) or sys.argv[1].startswith("-"): raise SystemExit(__doc__)
    main(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "film.gif"))
