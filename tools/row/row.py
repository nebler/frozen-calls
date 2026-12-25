#!/usr/bin/env python3
"""A strict reader of saved calls, row format 1, written from ROW.md alone.

    row.py verdicts        rows on stdin, each after its length in 4 bytes; a line per row
    row.py check FILE...   each file is one row; exit 1 if any is not ok
    row.py print FILE      everything in one row
"""
import sys
from hashlib import sha256
from operator import mul
from struct import Struct, unpack_from

LABELS = Struct("<4s3H2B2H32s32s16s16sQ16s5Q6I")
NAMES = ("magic", "format", "label_size", "door_rules", "processor_family", "flags",
         "feature_profile", "key", "program", "start", "namespace", "actor", "life",
         "call", "save_counter", "cpu_ns", "deadline", "last_clock", "saved_at",
         "stage", "changes_bytes", "request_bytes", "answer_bytes", "data_words",
         "reserved")
REGISTERS = Struct("<101Q")
RUN = Struct("<II")
WORDS = [Struct(f"<{n}Q").unpack_from for n in range(64)]     # ready for the short runs
LABEL_SIZE, REGISTER_SIZE, SEAL_SIZE = 200, 808, 32
CHANGES_AT = LABEL_SIZE + REGISTER_SIZE
BOX_WORDS = 8192                # also the smallest data memory
MAX_DATA_WORDS = 8388608
MAX_MESSAGE = 65472
SP, PC, FLAGS, THREAD, FPCR, FPSR, V0 = 31, 32, 33, 34, 35, 36, 37
WORD_BITS = (1 << 64) - 1
NOT_FLAGS = WORD_BITS ^ 0xF0000000
NOT_FPCR = WORD_BITS ^ 0x07C80000
NOT_FPSR = WORD_BITS ^ 0x0800009F
assert LABELS.size == LABEL_SIZE and REGISTERS.size == REGISTER_SIZE


def judge(b):
    """The verdict, the labels, and the runs as (place, count, offset of the words).

    Labels and runs are only meaningful when the verdict is 'ok'."""
    size = len(b)
    if size < 8 or b[:4] != b"FRZN":
        return "not_a_row", None, None
    if unpack_from("<HH", b, 4) != (1, LABEL_SIZE):
        return "format", None, None
    if size < LABEL_SIZE + SEAL_SIZE:
        return "length", None, None
    labels = LABELS.unpack_from(b)
    door, family, flags, profile, key = labels[3:8]
    stage, c, q, a, d, reserved = labels[19:]
    if door != 1:
        return "door_rules", None, None
    if family != 1 or profile != 1:
        return "processor", None, None
    if flags or key:
        return "key", None, None
    if (q > MAX_MESSAGE or a > MAX_MESSAGE
            or not BOX_WORDS <= d <= MAX_DATA_WORDS
            or size != CHANGES_AT + c + q + a + SEAL_SIZE):
        return "length", None, None
    if sha256(memoryview(b)[:-SEAL_SIZE]).digest() != b[-SEAL_SIZE:]:
        return "seal", None, None
    if reserved:            # rightly sealed: whoever wrote it knows more than this reader
        return "format", None, None
    if stage > 2:
        return "other_stage", None, None
    if stage != 1 and a:
        return "stage", None, None

    runs = []
    at, end = CHANGES_AT, CHANGES_AT + c
    lowest = BOX_WORDS          # the smallest place the next run may have
    head = RUN.unpack_from
    while at < end:
        if end - at < 8:
            return "changes", None, None
        place, count = head(b, at)
        at += 8
        stop = place + count
        if not count or place < lowest or stop > d or count * 8 > end - at:
            return "changes", None, None
        runs.append((place, count, at))
        at += count * 8
        lowest = stop + 1

    r = REGISTERS.unpack_from(b, LABEL_SIZE)
    if (r[SP] & 15 or r[PC] & 3 or r[FLAGS] & NOT_FLAGS
            or r[FPCR] & NOT_FPCR or r[FPSR] & NOT_FPSR):
        return "registers", None, None
    return "ok", labels, runs


def verdict(b: bytes) -> str:
    return judge(b)[0]


def good_line(b, labels, runs):
    words = total = 0
    word = WORDS[1]
    for place, count, at in runs:
        words += count
        if count == 1:          # a row can hold hundreds of these
            total += place * word(b, at)[0]
        elif count == 2:
            first, second = WORDS[2](b, at)
            total += place * (first + second) + second
        elif count < 64:
            total += sum(map(mul, range(place, place + count), WORDS[count](b, at)))
        else:
            total += sum(map(mul, range(place, place + count),
                             unpack_from(f"<{count}Q", b, at)))
    field = dict(zip(NAMES, labels))
    return (f"ok runs={len(runs)} words={words} request={field['request_bytes']}"
            f" answer={field['answer_bytes']} stage={field['stage']} cpu={field['cpu_ns']}"
            f" call={field['call'].hex()} sum={total & WORD_BITS:016x}")


def line(b: bytes) -> str:
    name, labels, runs = judge(b)
    return good_line(b, labels, runs) if name == "ok" else name


def read_up_to(stream, size):
    """Up to size bytes, without reserving memory for a size that is a lie."""
    parts = []
    while size:
        part = stream.read(min(size, 1 << 20))
        if not part:
            break
        parts.append(part)
        size -= len(part)
    return parts[0] if len(parts) == 1 else b"".join(parts)


def verdicts():
    stream, number = sys.stdin.buffer, 0
    while True:
        head = stream.read(4)
        if not head:
            return 0
        size = int.from_bytes(head, "little")
        row = read_up_to(stream, size) if len(head) == 4 else b""
        if len(head) < 4 or len(row) < size:
            sys.stdout.flush()
            print(f"row.py: the stream ends inside row {number} (counted from 0)",
                  file=sys.stderr)
            return 1
        sys.stdout.write(line(row) + "\n")
        number += 1


def read_file(path):
    with open(path, "rb") as f:
        return f.read()


def check(paths):
    bad = 0
    for path in paths:
        try:
            text = line(read_file(path))
        except OSError as error:
            sys.stdout.flush()
            print(f"row.py: {path}: {error.strerror}", file=sys.stderr)
            bad = 1
            continue
        print(f"{path}: {text}")
        if not text.startswith("ok "):
            bad = 1
    return bad


def printable(b):
    return "".join(chr(x) if 32 <= x < 127 else "." for x in b)


def show(path):
    try:
        b = read_file(path)
    except OSError as error:
        print(f"row.py: {path}: {error.strerror}", file=sys.stderr)
        return 1
    name, labels, runs = judge(b)
    if name != "ok":
        print(name)
        return 1
    print(good_line(b, labels, runs))
    for label, value in zip(NAMES, labels):
        if label == "magic":
            value = value.decode("ascii")
        elif isinstance(value, bytes):
            value = value.hex()
        print(f"{label:<16} {value}")
    r = REGISTERS.unpack_from(b, LABEL_SIZE)
    names = [f"x{i}" for i in range(31)] + ["sp", "pc", "flags", "thread", "fpcr", "fpsr"]
    for register, value in zip(names, r):
        print(f"{register:<16} {value:016x}")
    for i in range(32):
        low, high = r[V0 + 2 * i:V0 + 2 * i + 2]
        print(f"{f'v{i}':<16} {high:016x}{low:016x}")
    for place, count, _ in runs:
        print(f"{'run':<16} {place}+{count}")
    field = dict(zip(NAMES, labels))
    request_at = CHANGES_AT + field["changes_bytes"]
    answer_at = request_at + field["request_bytes"]
    print(f"{'request':<16} {printable(b[request_at:answer_at])}")
    print(f"{'answer':<16} {printable(b[answer_at:-SEAL_SIZE])}")
    return 0


def main(args):
    if args == ["verdicts"]:
        return verdicts()
    if len(args) >= 2 and args[0] == "check":
        return check(args[1:])
    if len(args) == 2 and args[0] == "print":
        return show(args[1])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
