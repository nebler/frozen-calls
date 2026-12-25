#!/usr/bin/env python3
"""Reads what a frame may look like out of a compiler's generated code, and builds the providers for it. See FRAMES.md.

  frame.py layout CODE.ll          the layout as JSON
  frame.py build  CODE.ll FOLDER   FOLDER/frame (no wall), FOLDER/frame-wall and FOLDER/guest.elf (each step in a fresh wall)

CODE.ll defines start_sum(seed) and calls host_wait(request), and saves its frames through blood_rt_cont_scratch_reserve.
Anything in it that this reader does not understand stops the build: a wrong table would let wrong frames through.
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


def layout(code):
    places = []
    for m in re.finditer(r'^define [^\n]*?@("[^"\n]+"|[-\w$.]+)\([^\n]*\{\n(.*?)^\}', code, re.M | re.S):
        name, body = m[1].strip('"'), m[2]
        sw = re.search(r"switch i16 %ctp_sid_\d+, label %ctp_bad_\d+ \[(.*?)\]", body, re.S)
        saves = re.findall(r"@blood_rt_cont_scratch_reserve\(i64 %[\w.]+, i64 (\d+), i64 (\d+), i64 (\d+)\)", body)
        if not sw and not saves:
            continue
        slots = dict(re.findall(r"^\s*(%slot_\d+) = alloca ([^,\n]+)", body, re.M))
        blocks = dict(re.findall(r"^([\w.]+):\n(.*?)(?=^[\w.]+:\n|\Z)", body, re.M | re.S))
        labels = re.findall(r"i16 (\d+), label %([\w.]+)", sw[1]) if sw else []
        if sorted(p for p, _ in labels) != sorted(s for _, _, s in saves):
            stop(f"{name}: the positions it saves and the positions it continues are not the same")

        def fields(text, side, base):
            offs = dict(re.findall(rf"%({side}_\d+_\d+) = getelementptr inbounds i8, ptr %{base}_\d+, i64 (\d+)", text))
            moves = re.findall(r"@llvm\.memcpy\.p0\.p0\.i64\(ptr [^%]*%([\w.]+), ptr [^%]*%([\w.]+), i64 (\d+),", text)
            if len(moves) != len(offs) or text.count("@llvm.memcpy") != len(moves):
                stop(f"{name}: a field is saved or read in a way this reader does not know")
            pick = (lambda to, frm: (to, frm)) if side == "cts_dst" else (lambda to, frm: (frm, to))
            return sorted((int(offs[pick(a, b)[0]]), int(n), "%" + pick(a, b)[1]) for a, b, n in moves)

        for size, align, sid in saves:
            save = next((b for b in blocks.values() if re.search(rf"scratch_reserve\([^)]*, i64 {sid}\)", b)), "")
            k = re.search(r"%cts_fri_(\d+) =", save)
            cont = blocks[dict(labels)[sid]]
            step = re.search(r"%ctr_step_\d+ = add nuw i64 (\d+), %ctr_pad_", cont)
            if not k or not step or step[1] != size:
                stop(f"{name}: position {sid} is saved and continued with different sizes")
            saved = fields(blocks.get("cts_cp_" + k[1], ""), "cts_dst", "cts_fr")
            if saved != fields(cont, "ctr_src", "ctr_cur"):
                stop(f"{name}: position {sid} is saved and continued with different fields")
            end, list_ = 4, []
            for at, n, slot in saved:
                kind = slots.get(slot, "?")
                if not re.fullmatch(r"i\d+", kind):
                    stop(f"{name}: position {sid} keeps {slot} of type {kind}. Only whole numbers can move")
                if at < end or (int(kind[1:]) + 7) // 8 != n:
                    stop(f"{name}: position {sid}: the fields overlap or have odd sizes")
                end = at + n
                list_.append({"at": at, "bytes": n, "type": kind})
            if end > int(size):
                stop(f"{name}: position {sid}: a field lies outside its frame")
            places.append({"function": hashlib.sha256(name.encode()).hexdigest()[:16], "name": name, "position": int(sid),
                           "bytes": int(size), "align": int(align), "fields": list_})
    if not places:
        stop("no function in this code can be saved")
    if len({p["position"] for p in places}) != len(places):
        # The runtime is told a position when a frame is saved, and not the function.
        stop("two functions use the same position number: a saved frame could not say whose it is")
    build = hashlib.sha256(b"frame host rules %d\n" % HOST_RULES + common(code).encode()).hexdigest()
    return {"build": build, "host_rules": HOST_RULES, "places": places}


def table(d):
    out = ["// Made by frame.py", f'#define FRAME_BUILD "{d["build"]}"']
    for i, p in enumerate(d["places"]):
        used = [1] * 4 + [0] * (p["bytes"] - 4)
        for f in p["fields"]:
            used[f["at"]:f["at"] + f["bytes"]] = [1] * f["bytes"]
        out.append(f"static const unsigned char used_{i}[] = {{{','.join(map(str, used))}}};")
    out.append("static const struct place { unsigned long long function; unsigned position, bytes; const unsigned char *used; } places[] = {")
    out += [f"    {{0x{p['function']}ull, {p['position']}, {p['bytes']}, used_{i}}}," for i, p in enumerate(d["places"])]
    return "\n".join(out + ["};", ""])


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
    if len(sys.argv) < 3 or sys.argv[1] not in ("layout", "build") or len(sys.argv) != {"layout": 3, "build": 4}[sys.argv[1]]:
        print(__doc__)
        sys.exit(2)
    with open(sys.argv[2]) as f:
        found = layout(f.read())
    if sys.argv[1] == "layout":
        print(json.dumps(found, indent=1))
    else:
        build(sys.argv[2], found, sys.argv[3])
        print("build", found["build"])
