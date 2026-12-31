#!/usr/bin/env python3
"""Fills the folder of one program for inside.py. usage: keep.py FULL.elf FOLDER START [WORD VALUE]...

FULL.elf is the program with its symbols, with its .map beside it; START is build/bin/start (start.c), which runs it up to where every
call begins and keeps its memory from there. The words and values go into `about`. Prints the name of the new folder: the image number."""
import hashlib, os, re, shutil, subprocess, sys
from program import FILES, Program, Refused, run


def loans(elf):
    """"name line parameter:how ... =variable ... ~variable ..." for each function whose source file is on this computer. how: read, mut or
    move. =variable: the function changes it after it was made, or lends it to somebody who may. ~variable: a function whose source is not
    here is called on it, which may change it if it is no number."""
    said = run("llvm-dwarfdump", "--debug-info", elf); found = []; files = {}
    for one in re.findall(r"DW_TAG_subprogram\n(.*?)\n\n", said, re.S):
        get = lambda k: (re.findall(rf'DW_AT_{k}\s+\("?(.*?)"?\)$', one, re.M) or [""])[0]
        name, file, line = get("name"), get("decl_file"), get("decl_line"); name = re.sub(r"<.*", "", name).split(".")[-1]
        if not file.endswith(".blood") or not os.path.isabs(file) or not line: continue
        if file not in files: files[file] = open(file, encoding="utf8").read().split("\n") if os.path.exists(file) else []
        text = "\n".join(files[file][int(line) - 1:int(line) + 60]); m = re.match(rf"(?:[ \t]*(?:@[^\n]*|//[^\n]*)?\n)*[^\n{{]*?\bfn\s+(?:\w+\.)*{re.escape(name)}\b\s*(<[^(]*>)?\s*\(", text)
        if not m: continue
        deep, end = 1, m.end()
        while end < len(text) and deep: deep += {"(": 1, ")": -1}.get(text[end], 0); end += 1
        if deep: continue
        words = [f"{p}:{how or 'read'}" for how, p in re.findall(r"(?:^|,)\s*(?:view\s+)?(?:(mut|move)\s+)?(\w+)\s*(?=[:,]|$)", flat(text[m.end():end - 1]))]
        first = text[:m.end()].count("\n") + int(line) - 1; indent = re.match(r"\s*", files[file][first])[0]; body = files[file][first:]
        last = 0 if body[0].rstrip().endswith("}") else next((i for i, l in enumerate(body) if i and l.startswith(indent + "}")), None)  # as Blood's own formatter leaves it
        found.append((name, line, words, None if last is None else "\n".join(body[:last + 1])))
    changing = {n for n, _, w, _ in found if w and w[0].endswith(":mut")}  # called as x.name(...), these change x
    return "".join(sorted({" ".join([n, line, *w, *(["=*"] if body is None else changed(body, changing, {n for n, *_ in found}))]) + "\n" for n, line, w, body in found}))


def changed(body, changing, known):
    """The names that a function changes: by an assignment to them or into them, with `mut`, or by a function that changes what it is called on."""
    body = re.sub(r"//[^\n]*", "", body); body = re.sub(r"\blet\s+\w+\s*(:[^=\n]*)?=(?!=)", "", body)
    called = re.findall(r"(?<![\w.])([a-z_]\w*)(?:\.\w+|\[[^\]\n]*\])*\.(\w+)\(", body)
    out = {*re.findall(r"(?<![\w.])([a-z_]\w*)(?:\.\w+|\[[^\]\n]*\])*\s*(?:[-+*/%&|^]|<<|>>)?=(?![=>])", body), *re.findall(r"\b(?:mut|move)\s+(\w+)", body),
           *(x for x, f in called if f in changing)}
    return sorted("=" + x for x in out) + sorted({"~" + x for x, f in called if x not in out and f not in known})


def flat(text):
    """The parameters without comments and without what stands in brackets."""
    text = re.sub(r"//[^\n]*", "", text)
    while True:
        short = re.sub(r"\([^()]*\)|<[^<>]*>|\[[^][]*\]|\{[^{}]*\}", "", text)
        if short == text: return text.strip()
        text = short


def main(elf, folder, start, *about):
    os.makedirs(folder, exist_ok=True); new = os.path.join(folder, f".new-{os.getpid()}"); shutil.rmtree(new, ignore_errors=True); os.mkdir(new)
    try:
        p = subprocess.run([start, elf, new], capture_output=True, text=True)
        if p.returncode: raise Refused(f"{elf} does not start: {p.stderr.strip()[-300:]}")
        image = p.stdout.strip(); at = os.path.join(new, image)
        shutil.copyfile(elf, os.path.join(at, "full.elf")); shutil.copyfile(elf + ".map", os.path.join(at, "full.elf.map"))
        with open(os.path.join(at, "loans"), "w") as f: f.write(loans(elf))
        with open(os.path.join(at, "about"), "w") as f: f.writelines(f"{k} {v}\n" for k, v in zip(about[::2], about[1::2]))
        with open(os.path.join(at, "SHA256SUMS"), "w") as f:
            f.writelines(f"{hashlib.sha256(open(os.path.join(at, n), 'rb').read()).hexdigest()}  {n}\n" for n in FILES)
        Program(new, int(image, 16))  # refuses what the reader would refuse
        shutil.rmtree(os.path.join(folder, image), ignore_errors=True); os.rename(at, os.path.join(folder, image)); print(image)
    finally: shutil.rmtree(new, ignore_errors=True)


if __name__ == "__main__":
    try: main(*sys.argv[1:])
    except Refused as e: sys.exit(f"keep.py: {e}")
