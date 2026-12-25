#!/usr/bin/env python3
"""Builds the providers for paused functions from a compiler's generated code and its description of their frames. See FRAMES.md.

  frame.py check CODE.ll LAYOUT.json          the two numbers of this program, if the code does what the layout says
  frame.py build CODE.ll LAYOUT.json FOLDER   FOLDER/frame (no wall), FOLDER/frame-wall and FOLDER/guest.elf (each step in a fresh wall)

CODE.ll defines start_sum(seed) and calls host_wait(request), and saves its frames through blood_rt_cont_scratch_reserve.
Anything that is not understood, or that could hold an address, stops the build: a wrong table would let wrong frames through.
"""
import hashlib, json, os, platform, re, subprocess, sys

HOST_RULES = 1  # raise it when frame-run.c changes what a frame, a request or an answer means
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def stop(text):
    sys.exit(f"frame.py: {text}")


def common(code):
    """The generated code without the lines that name a system or a processor model. Equal text = equal meaning of a frame."""
    out = []
    for l in code.splitlines():
        l = l.strip()
        if l.startswith("target datalayout"):
            # Little-endian and 64-bit pointers, else offsets and numbers would mean something else.
            if not re.search(r'"e-', l) or re.search(r"-p:", l):
                stop("this data layout is not supported: " + l)
        elif l and not l.startswith(("target triple", ";", "source_filename")):
            out.append(re.sub(r' "target-(cpu|features)"="[^"]*"', "", l) if l.startswith("attributes") else l)
    return "\n".join(out) + "\n"


def in_code(code):
    """What the code really saves and reads back: {function: {position: (size, alignment, [(offset, size)], next function)}}"""
    found = {}
    for m in re.finditer(r'^define [^\n]*?@("[^"\n]+"|[-\w$.]+)\([^\n]*\{\n(.*?)^\}', code, re.M | re.S):
        name, body = m[1].strip('"'), m[2]
        sw = re.search(r"switch i16 %ctp_sid_\d+, label %ctp_bad_\d+ \[(.*?)\]", body, re.S)
        saves = re.findall(r"@blood_rt_cont_scratch_reserve\(i64 %[\w.]+, i64 (\d+), i64 (\d+), i64 (\d+)\)", body)
        if not sw and not saves:
            continue
        blocks = dict(re.findall(r"^([\w.]+):[^\n]*\n(.*?)(?=^[\w.]+:[^\n]*\n|\Z)", body, re.M | re.S))
        labels = re.findall(r"i16 (\d+), label %([\w.]+)", sw[1]) if sw else []
        if sorted(p for p, _ in labels) != sorted(s for _, _, s in saves):
            stop(f"{name}: the positions it saves and the positions it continues are not the same")

        def fields(text, side, base):
            offs = dict(re.findall(rf"%({side}_\d+_\d+) = getelementptr inbounds i8, ptr %{base}_\d+, i64 (\d+)", text))
            moves = re.findall(r"@llvm\.memcpy\.p0\.p0\.i64\(ptr [^%]*%([\w.]+), ptr [^%]*%([\w.]+), i64 (\d+),", text)
            if len(moves) != len(offs) or text.count("@llvm.memcpy") != len(moves):
                stop(f"{name}: a field is saved or read in a way this reader does not know")
            ours = 0 if side == "cts_dst" else 1
            return sorted((int(offs[m[ours]]), int(m[2]), m[1 - ours]) for m in moves)

        for size, align, sid in saves:
            save = next((b for b in blocks.values() if re.search(rf"scratch_reserve\([^)]*, i64 {sid}\)", b)), "")
            k = re.search(r"%cts_fri_(\d+) =", save)
            cont = blocks[dict(labels)[sid]]
            step = re.search(r"%ctr_step_\d+ = add nuw i64 (\d+), %ctr_pad_", cont)
            callee = re.search(r'%ctr_v_\d+ = call [^@\n]*@("[^"\n]+"|[-\w$.]+)\(', cont)
            if not k or not callee or not step or step[1] != size:
                stop(f"{name}: position {sid} is saved and continued with different sizes")
            saved = fields(blocks.get("cts_cp_" + k[1], ""), "cts_dst", "cts_fr")
            if saved != fields(cont, "ctr_src", "ctr_cur"):
                stop(f"{name}: position {sid} is saved and continued with different fields")
            found.setdefault(name, {})[int(sid)] = (int(size), int(align), [f[:2] for f in saved], callee[1].strip('"'))
    return found


SIZES = {"bool": 1, **{t + str(8 * n): n for t in "ui" for n in (1, 2, 4, 8, 16)}, "f32": 4, "f64": 8}


def read_layout(raw):
    """The compiler's description as it stands: its hash counts, so there is only one way to write it."""
    try:
        d = json.loads(raw)
        if json.dumps(d, sort_keys=True, separators=(",", ":")).encode() + b"\n" != raw:
            stop("the layout is not written in its one form: sorted, without spaces, one new line at the end")
        if d["format"] != 1 or d["byte_order"] != "little" or [(h["name"], h["offset"], h["size"]) for h in d["header"]] != [("position", 0, 2), ("inner_pad", 2, 2)]:
            stop("a layout of another kind")
        name = lambda s: s.removeprefix("@")
        out = {}
        for f, sites in d["functions"].items():
            for s in sites:
                end, spots = 4, []
                where = f"{name(f)}, position {s['position']}"
                for x in s["fields"]:
                    parts = x.get("members") or [{"offset": 0, "size": x["size"], "type": x["type"]}]
                    if x["ownership"] != "copy" or any(p["type"] not in SIZES for p in parts):
                        stop(f"{where}: a field of type {x['type']} ({', '.join(p['type'] for p in parts)}, {x['ownership']}). Only plain numbers can move")
                    if x["offset"] < end or any(SIZES[p["type"]] != p["size"] or p["offset"] < 0 or p["offset"] + p["size"] > x["size"] for p in parts):
                        stop(f"{where}: fields that overlap or have odd sizes")
                    end = x["offset"] + x["size"]
                    spots += [(x["offset"] + p["offset"], p["size"]) for p in parts]
                if end > s["size"] or s["alignment"] not in (1, 2, 4, 8, 16):
                    stop(f"{where}: a field outside its frame, or an odd alignment")
                if s["position"] in out.setdefault(name(f), {}):
                    stop(f"{where} is there twice")
                out[name(f)][s["position"]] = dict(size=s["size"], align=s["alignment"], fields=[(x["offset"], x["size"]) for x in s["fields"]], spots=spots, callee=name(s["resume_callee"]))
        if name(d["root"]) not in out:
            stop("the root is not among the functions")
        return name(d["root"]), out
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        stop(f"the layout is not complete: {e!r}")


def program(ll, layout):
    with open(ll) as f:
        code = f.read()
    with open(layout, "rb") as f:
        raw = f.read()
    root, sites = read_layout(raw)
    says = {f: {p: (s["size"], s["align"], sorted(s["fields"]), s["callee"]) for p, s in ps.items()} for f, ps in sites.items()}
    does = in_code(code)
    if says != does:
        stop(f"the code does not do what the layout says:\n  layout {says}\n  code   {does}")
    return {"layout": hashlib.sha256(raw).hexdigest(), "code": hashlib.sha256(b"frame host rules %d\n" % HOST_RULES + common(code).encode()).hexdigest(),
            "root": root, "sites": sites}


def table(d):
    number = lambda f: "0x" + hashlib.sha256(f.encode()).hexdigest()[:16] + "ull"
    out = ["// Made by frame.py", f'#define FRAME_LAYOUT "{d["layout"]}"', f'#define FRAME_CODE "{d["code"]}"', f"#define FRAME_ROOT {number(d['root'])}"]
    rows = []
    for f, ps in d["sites"].items():
        for p, s in ps.items():
            used = [1] * 4 + [0] * (s["size"] - 4)
            for at, n in s["spots"]:
                used[at:at + n] = [1] * n
            out.append(f"static const unsigned char used_{len(rows)}[] = {{{','.join(map(str, used))}}};")
            inner = number(s["callee"]) if s["callee"] in d["sites"] else "0"  # 0: the wait itself
            rows.append(f"    {{{number(f)}, {inner}, {p}, {s['size']}, {s['align']}, used_{len(rows)}}},")
    out.append("static const struct place { unsigned long long function, inner; unsigned position, bytes, align; const unsigned char *used; } places[] = {")
    return "\n".join(out + rows + ["};", ""])


def build(ll, d, out):
    os.makedirs(out, exist_ok=True)
    with open(out + "/frame-table.h", "w") as f:
        f.write(table(d))

    def cc(*a):
        r = subprocess.run(a, capture_output=True, text=True)
        if r.returncode:
            stop(" ".join(a) + "\n" + r.stderr)

    W, R = ROOT + "/runner/walls/", ROOT + "/runner/"
    c = ["clang", "-O2", "-Wall", "-Wextra", "-Wno-override-module", "-D_GNU_SOURCE", "-I" + out]
    cc(*c, HERE + "/provider-frame.c", HERE + "/frame-run.c", ll, "-o", out + "/frame")
    free = ["clang", "--target=aarch64-none-elf", "-O2", "-ffreestanding", "-fno-stack-protector", "-w", "-DGUEST", "-I" + out, "-c"]
    objects = []
    for s in (R + "boot.S", R + "kernel.c", HERE + "/frame-run.c", ll):
        objects.append(f"{out}/{os.path.basename(s)}.o")
        cc(*free, s, "-o", objects[-1])
    cc("ld.lld", "--build-id=none", "-T", R + "link.ld", "--defsym=BASE=0x40200000", "--defsym=HEAP=0x40000", *objects, "-o", out + "/guest.elf")
    mac = platform.system() == "Darwin"
    wall = [W + "apple.c", "-framework", "Hypervisor"] if mac else [W + "process.c", "-pthread"]
    cc(*c, "-DWALL", HERE + "/provider-frame.c", *(W + x for x in ("core.c", "image.c", "row.c", "sha256.c")), *wall, "-o", out + "/frame-wall")
    if mac:
        cc("codesign", "-s", "-", "--entitlements", R + "ent.plist", "-f", out + "/frame-wall")


if __name__ == "__main__":
    if len(sys.argv) != {"check": 4, "build": 5}.get(sys.argv[1] if len(sys.argv) > 1 else "", 0):
        print(__doc__)
        sys.exit(2)
    found = program(*sys.argv[2:4])
    if sys.argv[1] == "build":
        build(sys.argv[2], found, sys.argv[4])
    print("layout", found["layout"])
    print("code  ", found["code"])
