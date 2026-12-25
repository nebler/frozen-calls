"""The seal of docs/seal.md in Python, for tests and tools. Written from the document, not from runner/seal.c."""
import hashlib, hmac

NAMES = {w: f"frozen-calls {w} 1".encode() for w in ("row", "call", "message", "reply")}


def mac(key, text): return hmac.digest(key, text, "sha256")


def key_id(secret): return mac(secret, b"frozen-calls key 1")[:8]


def make(secret, what, space, text):
    assert len(secret) == 32 and len(space) == 16
    return key_id(secret) + mac(mac(secret, NAMES[what] + space), text)


def check(secrets, what, space, text, seal):
    for s in secrets:
        if key_id(s) == seal[:8]: return "good" if hmac.compare_digest(make(s, what, space, text), seal) else "seal"
    return "other_key"


def space(name): return hashlib.sha256(name.encode()).digest()[:16]
