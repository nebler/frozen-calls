#!/usr/bin/env python3
"""End-to-end automated tests for Path A runtime usability features:
  1. Outbound HTTP requests (FROZEN_HTTP=1, FROZEN_HTTP_ALLOW, deterministic Idempotency-Key,
     freeze-while-waiting concurrency, mid-flight & every-moment crash durability, FROZEN_HTTP=0 refusal)
  2. Configurable per-call memory ceiling beyond 128 KB (build-time HEAP/STACK and runtime
     FROZEN_CALL_MEMORY_KB, both bump and GIVE_BACK=1 allocators, surviving freeze/resume)
  3. Sane durability preset (FROZEN_PROFILE=durable, default backwards-compat, individual overrides,
     and invalid profile rejection)

Runs real Blood actors (`fetcher*.elf`) and `probe.elf` against both `everypoint` and
`everypoint-checked` (AddressSanitizer).
"""
import collections
import http.server
import json
import os
import re
import signal
import socket
import socketserver
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BIN = os.path.join(ROOT, "build", "bin", "everypoint")
BIN_ASAN = os.path.join(ROOT, "build", "bin", "everypoint-checked")
IMG = lambda name: os.path.join(ROOT, "build", "images", f"{name}.elf")


# --- Minimal CBOR codec (zero external dependencies) ---

def _cbor_head(major, n):
    m = major << 5
    if n < 24:
        return bytes([m | n])
    if n < 256:
        return bytes([m | 24, n])
    if n < 65536:
        return bytes([m | 25]) + n.to_bytes(2, "big")
    if n < 2**32:
        return bytes([m | 26]) + n.to_bytes(4, "big")
    return bytes([m | 27]) + n.to_bytes(8, "big")


def cbor_encode(v):
    if v is None:
        return b"\xf6"
    if isinstance(v, bool):
        return b"\xf5" if v else b"\xf4"
    if isinstance(v, int):
        return _cbor_head(0, v) if v >= 0 else _cbor_head(1, -1 - v)
    if isinstance(v, str):
        b = v.encode("utf-8")
        return _cbor_head(3, len(b)) + b
    if isinstance(v, (bytes, bytearray)):
        return _cbor_head(2, len(v)) + bytes(v)
    if isinstance(v, list):
        return _cbor_head(4, len(v)) + b"".join(cbor_encode(x) for x in v)
    if isinstance(v, dict):
        return _cbor_head(5, len(v)) + b"".join(cbor_encode(k) + cbor_encode(val) for k, val in v.items())
    raise TypeError(type(v))


def _cbor_dec(buf, at):
    b = buf[at]
    major, info = b >> 5, b & 31
    at += 1
    if info < 24:
        val = info
    elif info == 24:
        val = buf[at]; at += 1
    elif info == 25:
        val = int.from_bytes(buf[at:at + 2], "big"); at += 2
    elif info == 26:
        val = int.from_bytes(buf[at:at + 4], "big"); at += 4
    elif info == 27:
        val = int.from_bytes(buf[at:at + 8], "big"); at += 8
    else:
        raise ValueError(f"unsupported cbor info {info}")
    if major == 0:
        return val, at
    if major == 1:
        return -1 - val, at
    if major == 2:
        return buf[at:at + val], at + val
    if major == 3:
        return buf[at:at + val].decode("utf-8"), at + val
    if major == 4:
        out = []
        for _ in range(val):
            item, at = _cbor_dec(buf, at)
            out.append(item)
        return out, at
    if major == 5:
        out = {}
        for _ in range(val):
            k, at = _cbor_dec(buf, at)
            v, at = _cbor_dec(buf, at)
            out[k] = v
        return out, at
    if major == 7:
        if info == 20: return False, at
        if info == 21: return True, at
        if info == 22: return None, at
    raise ValueError(f"unsupported cbor major {major} info {info}")


def cbor_decode(buf):
    val, _ = _cbor_dec(buf, 0)
    return val


def action_arg(name, obj):
    return f"{name}:0x{cbor_encode([obj]).hex()}"


# --- Local mock HTTP server ---

class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        # Expected ConnectionResetError when tests intentionally SIGKILL the server mid-HTTP.
        pass


class MockAPI:
    def __init__(self):
        self.lock = threading.Lock()
        self.requests = []
        self.charges = {}  # Idempotency-Key -> response dict
        self.charge_executions = 0
        self.kill_pid_on_first_charge = None
        self.kill_after_reply = False
        self.killed_once = False
        self.slow_delay_s = 0.35
        self.events_timeline = []

        api = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):
                pass

            def _record_and_handle(self, method):
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length).decode("utf-8") if length > 0 else ""
                idem = self.headers.get("Idempotency-Key")
                hdrs = {k.lower(): v for k, v in self.headers.items()}
                now_t = time.monotonic()
                with api.lock:
                    api.requests.append({
                        "method": method,
                        "path": self.path,
                        "body": body,
                        "idempotency_key": idem,
                        "headers": hdrs,
                        "at": now_t,
                    })

                if self.path == "/get":
                    resp = json.dumps({
                        "ok": True,
                        "method": method,
                        "got_header": hdrs.get("x-custom", ""),
                        "idem": idem or "",
                    }).encode("utf-8")
                    self._send(200, resp, {"Content-Type": "application/json", "X-Reply": "from-mock-get"})
                    return

                if self.path == "/post":
                    resp = json.dumps({
                        "ok": True,
                        "method": method,
                        "echo": body,
                        "content_type": hdrs.get("content-type", ""),
                        "got_header": hdrs.get("x-custom", ""),
                        "idem": idem or "",
                    }).encode("utf-8")
                    self._send(201, resp, {"Content-Type": "application/json", "X-Reply": "from-mock-post"})
                    return

                if self.path == "/slow":
                    with api.lock:
                        api.events_timeline.append(("slow_start", time.monotonic()))
                    time.sleep(api.slow_delay_s)
                    with api.lock:
                        api.events_timeline.append(("slow_end", time.monotonic()))
                    self._send(200, b"slow-ok", {"Content-Type": "text/plain"})
                    return

                if self.path == "/charge":
                    kill_pid = None
                    kill_after = False
                    with api.lock:
                        if api.kill_pid_on_first_charge and not api.killed_once:
                            api.killed_once = True
                            kill_pid = api.kill_pid_on_first_charge
                            kill_after = api.kill_after_reply
                        if idem and idem in api.charges:
                            result = api.charges[idem]
                        else:
                            api.charge_executions += 1
                            result = {
                                "charge_id": f"ch_{api.charge_executions}",
                                "idem": idem or "",
                                "payload": body,
                            }
                            if idem:
                                api.charges[idem] = result
                    if kill_pid and not kill_after:
                        # Simulate server crash while HTTP request is in flight after hitting external API
                        try:
                            os.kill(kill_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        return
                    self._send(200, json.dumps(result).encode("utf-8"), {"Content-Type": "application/json"})
                    if kill_pid and kill_after:
                        try:
                            os.kill(kill_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    return

                if self.path.startswith("/seq/"):
                    resp = json.dumps({"seq": self.path, "idem": idem or "", "body": body}).encode("utf-8")
                    self._send(200, resp, {"Content-Type": "application/json"})
                    return

                self._send(404, b"not found", {"Content-Type": "text/plain"})

            def _send(self, code, data, extra_headers):
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                for k, v in extra_headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._record_and_handle("GET")

            def do_POST(self):
                self._record_and_handle("POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def reset(self):
        with self.lock:
            self.requests.clear()
            self.charges.clear()
            self.charge_executions = 0
            self.kill_pid_on_first_charge = None
            self.kill_after_reply = False
            self.killed_once = False
            self.events_timeline.clear()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def run_server(folder, image, calls="", actor="fetcher", binary=BIN, env_extra=None, timeout=30):
    env = {
        "PATH": os.environ.get("PATH", ""),
        "DB": os.path.join(folder, "db"),
        "LOG": os.path.join(folder, "log"),
        "ACTOR": actor,
        "CALLS": calls,
        "SEED": "7",
    }
    if env_extra:
        for k, v in env_extra.items():
            if v is None:
                env.pop(k, None)
            else:
                env[k] = str(v)
    return subprocess.run(
        [binary, IMG(image)],
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def read_log(folder):
    p = os.path.join(folder, "log")
    return open(p).read().splitlines() if os.path.exists(p) else []


def read_reply(folder, idx):
    p = os.path.join(folder, f"log.{idx}")
    return cbor_decode(open(p, "rb").read())


def unused_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --- Test cases ---

passed = 0
failed = 0


def run_test(name, fn):
    global passed, failed
    t0 = time.monotonic()
    try:
        fn()
        passed += 1
        print(f"  PASS  {name} ({time.monotonic() - t0:.2f}s)")
    except Exception as e:
        failed += 1
        print(f"  FAIL  {name}: {e}")


def test_http_get_post_and_headers(api):
    api.reset()
    with tempfile.TemporaryDirectory() as f:
        calls = ",".join([
            action_arg("getUrl", {
                "url": f"{api.base}/get",
                "header_name": "X-Custom",
                "header_value": "hello-get",
                "want_header": "x-reply",
            }),
            action_arg("postJson", {
                "url": f"{api.base}/post",
                "body": '{"amount":42}',
                "header_name": "X-Custom",
                "header_value": "hello-post",
                "spoof_key": "guest-tried-to-spoof",
                "want_header": "X-Reply",
            }),
        ])
        p = run_server(f, "fetcher", calls, binary=BIN_ASAN, env_extra={"DURABLE": "1", "FROZEN_HTTP": "1"})
        assert p.returncode == 0, f"rc={p.returncode}\n{p.stderr}"
        r0 = read_reply(f, 0)
        r1 = read_reply(f, 1)
        assert r0["status"] == 200, r0
        assert r0["header_value"] == "from-mock-get", r0
        b0 = json.loads(r0["body"])
        assert b0["method"] == "GET" and b0["got_header"] == "hello-get", b0
        assert re.fullmatch(r"http:[0-9a-f]{64}", b0["idem"]), f"bad idempotency key: {b0['idem']}"

        assert r1["status"] == 201, r1
        assert r1["header_value"] == "from-mock-post", r1
        b1 = json.loads(r1["body"])
        assert b1["method"] == "POST" and b1["echo"] == '{"amount":42}' and b1["got_header"] == "hello-post", b1
        assert b1["content_type"] == "application/json", b1
        # Host must override guest-supplied Idempotency-Key with deterministic host key
        assert re.fullmatch(r"http:[0-9a-f]{64}", b1["idem"]), f"bad idempotency key: {b1['idem']}"
        assert b1["idem"] != "guest-tried-to-spoof"
        assert b0["idem"] != b1["idem"]


def test_http_disabled_returns_not_offered(api):
    api.reset()
    with tempfile.TemporaryDirectory() as f:
        calls = ",".join([
            action_arg("getUrl", {
                "url": f"{api.base}/get",
                "header_name": "",
                "header_value": "",
                "want_header": "",
            }),
            action_arg("ping", {"label": "still-alive"}),
        ])
        p = run_server(f, "fetcher", calls, binary=BIN_ASAN, env_extra={"DURABLE": "1", "FROZEN_HTTP": "0"})
        assert p.returncode == 0, f"rc={p.returncode}\n{p.stderr}"
        log = read_log(f)
        assert any("error arg0 wall.not_offered" in l for l in log), f"expected wall.not_offered in {log}"
        assert any("ok arg1" in l for l in log), f"second call should succeed: {log}"
        assert len(api.requests) == 0, "no HTTP request should be sent when FROZEN_HTTP=0"


def test_http_allowlist(api):
    api.reset()
    with tempfile.TemporaryDirectory() as f:
        # 1. Blocked when FROZEN_HTTP_ALLOW excludes 127.0.0.1
        c1 = action_arg("getUrl", {"url": f"{api.base}/get", "header_name": "", "header_value": "", "want_header": ""})
        p = run_server(f, "fetcher", c1, binary=BIN_ASAN,
                       env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "FROZEN_HTTP_ALLOW": "example.com,*.trusted.io"})
        assert p.returncode == 0, p.stderr
        assert any("error arg0 wall.http_denied" in l for l in read_log(f)), read_log(f)
        assert len(api.requests) == 0

    with tempfile.TemporaryDirectory() as f:
        # 2. Allowed when FROZEN_HTTP_ALLOW includes 127.0.0.1
        c1 = action_arg("getUrl", {"url": f"{api.base}/get", "header_name": "", "header_value": "", "want_header": ""})
        p = run_server(f, "fetcher", c1, binary=BIN_ASAN,
                       env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "FROZEN_HTTP_ALLOW": "localhost, 127.0.0.1"})
        assert p.returncode == 0, p.stderr
        assert read_reply(f, 0)["status"] == 200
        assert len(api.requests) == 1

    with tempfile.TemporaryDirectory() as f:
        # 3. Userinfo bypass attempt (http://127.0.0.1@blocked.invalid/x) must be denied!
        c1 = action_arg("getUrl", {"url": "http://127.0.0.1@blocked.invalid/x", "header_name": "", "header_value": "", "want_header": ""})
        p = run_server(f, "fetcher", c1, binary=BIN_ASAN,
                       env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "FROZEN_HTTP_ALLOW": "127.0.0.1"})
        assert p.returncode == 0, p.stderr
        assert any("error arg0 wall.http_denied" in l for l in read_log(f)), read_log(f)


def test_http_slow_freezes_without_blocking_other_calls(api):
    api.reset()
    api.slow_delay_s = 0.35
    with tempfile.TemporaryDirectory() as f:
        calls = ",".join([
            action_arg("getUrl", {"url": f"{api.base}/slow", "header_name": "", "header_value": "", "want_header": ""}),
            action_arg("ping", {"label": "fast-1"}),
            action_arg("ping", {"label": "fast-2"}),
        ])
        t0 = time.monotonic()
        p = run_server(f, "fetcher", calls, binary=BIN, env_extra={"DURABLE": "1", "FROZEN_HTTP": "1"})
        elapsed = time.monotonic() - t0
        assert p.returncode == 0, f"rc={p.returncode}\n{p.stderr}"
        log = read_log(f)
        ok_order = [l.split()[1] for l in log if l.startswith("ok ")]
        # Fast calls (arg1, arg2) MUST complete BEFORE slow HTTP call (arg0) finishes!
        assert ok_order.index("arg1") < ok_order.index("arg0"), f"fast call blocked behind slow HTTP: {ok_order}"
        assert ok_order.index("arg2") < ok_order.index("arg0"), f"fast call blocked behind slow HTTP: {ok_order}"
        assert read_reply(f, 0)["body"] == "slow-ok"
        assert read_reply(f, 1)["label"] == "fast-1"
        assert read_reply(f, 2)["label"] == "fast-2"
        # Check simulated timestamps in LOG: fast calls completed much earlier than slow call
        heard = {}
        for i, l in enumerate(log):
            if l.startswith("ok ") and i + 1 < len(log) and log[i + 1].startswith("heard_at "):
                heard[l.split()[1]] = int(log[i + 1].split()[1])
        assert heard["arg1"] < heard["arg0"], f"timestamps: {heard}"
        assert elapsed >= 0.30, f"slow endpoint didn't actually delay: {elapsed:.2f}s"


def test_http_crash_mid_flight_preserves_idempotency_key(api):
    for kill_after in (False, True):
        api.reset()
        api.kill_after_reply = kill_after
        with tempfile.TemporaryDirectory() as f:
            call = action_arg("charge", {
                "label": "order-1",
                "url": f"{api.base}/charge",
                "body": '{"item":"widget","cents":999}',
            })
            env = {
                "PATH": os.environ.get("PATH", ""),
                "DB": os.path.join(f, "db"),
                "LOG": os.path.join(f, "log"),
                "ACTOR": "fetcher",
                "CALLS": call,
                "SEED": "11",
                "DURABLE": "1",
                "FROZEN_HTTP": "1",
            }
            proc = subprocess.Popen([BIN, IMG("fetcher")], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            api.kill_pid_on_first_charge = proc.pid
            _, err = proc.communicate(timeout=15)
            assert proc.returncode == -signal.SIGKILL, f"expected SIGKILL (kill_after={kill_after}), got {proc.returncode}: {err}"
            assert len(api.requests) == 1, f"expected 1 request before kill, got {len(api.requests)}"
            first_key = api.requests[0]["idempotency_key"]
            assert re.fullmatch(r"http:[0-9a-f]{64}", first_key), first_key

            # Restart server with NO new CALLS: must resume from _frozen and resend exact same Idempotency-Key!
            p2 = run_server(f, "fetcher", calls="", binary=BIN_ASAN,
                            env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "SEED": "12"})
            assert p2.returncode == 0, f"restart failed: {p2.stderr}"
            assert len(api.requests) == 2, f"expected retry after crash, got {len(api.requests)}"
            second_key = api.requests[1]["idempotency_key"]
            assert second_key == first_key, f"Idempotency-Key changed across crash! {first_key} != {second_key}"
            assert api.charge_executions == 1, f"external API executed charge {api.charge_executions} times!"

            db = sqlite3.connect(os.path.join(f, "db"))
            try:
                started = db.execute("SELECT label FROM started").fetchall()
                receipts = db.execute("SELECT label, status, body FROM receipts").fetchall()
                frozen = db.execute("SELECT id FROM _frozen").fetchall()
            finally:
                db.close()
            assert started == [("order-1",)], f"duplicate/missing started rows: {started}"
            assert len(receipts) == 1 and receipts[0][0] == "order-1" and receipts[0][1] == 200, f"receipts: {receipts}"
            assert json.loads(receipts[0][2])["charge_id"] == "ch_1", receipts
            assert frozen == [], f"frozen rows left behind: {frozen}"


def test_http_every_moment_kill_preserves_idempotency_key(api):
    api.reset()
    call = action_arg("charge", {
        "label": "order-ev",
        "url": f"{api.base}/charge",
        "body": '{"item":"every-moment"}',
    })
    with tempfile.TemporaryDirectory() as f:
        p0 = run_server(f, "fetcher", call, env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "SEED": "20"})
        assert p0.returncode == 0, p0.stderr
        total_moments = int([l for l in read_log(f) if l.startswith("moments ")][-1].split()[1])
        assert total_moments >= 6, f"too few moments: {total_moments}"

    for kill_at in range(1, total_moments + 1):
        api.reset()
        with tempfile.TemporaryDirectory() as f:
            p1 = run_server(f, "fetcher", call,
                            env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "SEED": str(100 + kill_at), "KILL": str(kill_at)})
            assert p1.returncode in (0, 137), f"kill={kill_at} rc={p1.returncode} {p1.stderr}"
            p2 = run_server(f, "fetcher", calls="",
                            env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "SEED": str(200 + kill_at)})
            assert p2.returncode == 0, f"kill={kill_at} restart rc={p2.returncode} {p2.stderr}"
            keys = [r["idempotency_key"] for r in api.requests]
            assert len(set(keys)) <= 1, f"kill={kill_at} saw multiple Idempotency-Keys: {keys}"
            assert api.charge_executions <= 1, f"kill={kill_at} duplicated charge: {api.charge_executions}"
            db = sqlite3.connect(os.path.join(f, "db"))
            try:
                has_tables = db.execute("SELECT 1 FROM sqlite_master WHERE name='started'").fetchall()
                if has_tables:
                    started = db.execute("SELECT label FROM started").fetchall()
                    receipts = db.execute("SELECT label, status FROM receipts").fetchall()
                    frozen = db.execute("SELECT id FROM _frozen").fetchall()
                    assert len(started) <= 1, f"kill={kill_at} started={started}"
                    assert len(receipts) == len(started), f"kill={kill_at} started={started} receipts={receipts}"
                    assert frozen == [], f"kill={kill_at} leftover frozen={frozen}"
            finally:
                db.close()


def test_http_two_sequential_requests_distinct_keys_and_network_error(api):
    api.reset()
    with tempfile.TemporaryDirectory() as f:
        c = action_arg("twoPosts", {
            "url1": f"{api.base}/seq/1",
            "body1": "one",
            "url2": f"{api.base}/seq/2",
            "body2": "two",
        })
        p = run_server(f, "fetcher", c, binary=BIN_ASAN, env_extra={"DURABLE": "1", "FROZEN_HTTP": "1"})
        assert p.returncode == 0, p.stderr
        r = read_reply(f, 0)
        assert r["status1"] == 200 and r["status2"] == 200, r
        k1 = json.loads(r["body1"])["idem"]
        k2 = json.loads(r["body2"])["idem"]
        assert re.fullmatch(r"http:[0-9a-f]{64}", k1) and re.fullmatch(r"http:[0-9a-f]{64}", k2)
        assert k1 != k2, "sequential HTTP calls in one call must have distinct Idempotency-Keys"

    with tempfile.TemporaryDirectory() as f:
        dead_port = unused_port()
        c = action_arg("getUrl", {
            "url": f"http://127.0.0.1:{dead_port}/nope",
            "header_name": "",
            "header_value": "",
            "want_header": "",
        })
        p = run_server(f, "fetcher", c, binary=BIN_ASAN,
                       env_extra={"DURABLE": "1", "FROZEN_HTTP": "1", "FROZEN_HTTP_TIMEOUT_MS": "2000"})
        assert p.returncode == 0, p.stderr
        log = read_log(f)
        assert any("error arg0 wall.http_failed" in l for l in log), log


def expected_big_checksum(n, seed):
    s = 0
    for i in range(n):
        v = ((i * 131 + seed) % 251) + 1
        s = (s * 33 + v) % 1_000_000_007
    return s


def test_memory_ceiling_default_fails_and_larger_succeeds_across_freeze():
    nbytes = 200_000  # > 128 KB (131,072 bytes)
    seed = 17
    want_sum = expected_big_checksum(nbytes, seed)

    # 1. Default 128 KB heap fails cleanly with wall.out_of_memory and server stays healthy
    with tempfile.TemporaryDirectory() as f:
        calls = ",".join([
            action_arg("bigAlloc", {"label": "too-big", "bytes": nbytes, "seed": seed, "wait_ms": 150}),
            action_arg("ping", {"label": "after-oom"}),
        ])
        p = run_server(f, "fetcher", calls, binary=BIN_ASAN, env_extra={"DURABLE": "1"})
        assert p.returncode == 0, p.stderr
        log = read_log(f)
        assert any("error arg0 wall.out_of_memory" in l for l in log), log
        assert any("ok arg1" in l for l in log), log

    # 2. Same default 128 KB image run with runtime FROZEN_CALL_MEMORY_KB=1024 succeeds & survives freeze/resume + crash!
    for img_name, label in (("fetcher", "rt-1mb"), ("fetcher-back", "rt-1mb-giveback")):
        with tempfile.TemporaryDirectory() as f:
            call = action_arg("bigAlloc", {"label": label, "bytes": nbytes, "seed": seed, "wait_ms": 200})
            p0 = run_server(f, img_name, call, binary=BIN,
                            env_extra={"DURABLE": "1", "FROZEN_CALL_MEMORY_KB": "1024", "SEED": "31"})
            assert p0.returncode == 0, f"{img_name}: {p0.stderr}"
            assert "1024 KB private memory per computer" in p0.stderr, p0.stderr
            r = read_reply(f, 0)
            assert r["bytes"] == nbytes and r["checksum"] == want_sum, r
            total_m = int([l for l in read_log(f) if l.startswith("moments ")][-1].split()[1])

        # Find a kill moment where the >128KB call is actually frozen in _frozen on disk, then restart & verify!
        with tempfile.TemporaryDirectory() as f:
            call = action_arg("bigAlloc", {"label": label + "-crash", "bytes": nbytes, "seed": seed, "wait_ms": 200})
            kill_at = total_m - 6
            p1 = run_server(f, img_name, call, binary=BIN,
                            env_extra={"DURABLE": "1", "FROZEN_CALL_MEMORY_KB": "1024", "SEED": "32", "KILL": str(kill_at)})
            assert p1.returncode == 137, f"expected kill at moment {kill_at}, got {p1.returncode}: {p1.stderr}"
            db = sqlite3.connect(os.path.join(f, "db"))
            try:
                frozen_mid = db.execute("SELECT length(computer) FROM _frozen").fetchall()
            finally:
                db.close()
            assert len(frozen_mid) == 1 and frozen_mid[0][0] > 128 * 1024, f"{img_name}: expected >128KB frozen row, got {frozen_mid}"
            p2 = run_server(f, img_name, calls="", binary=BIN_ASAN,
                            env_extra={"DURABLE": "1", "FROZEN_CALL_MEMORY_KB": "1024", "SEED": "33"})
            assert p2.returncode == 0, f"restart failed ({img_name}): {p2.stderr}"
            db = sqlite3.connect(os.path.join(f, "db"))
            try:
                rows = db.execute("SELECT label, bytes, checksum FROM big_done").fetchall()
                frozen = db.execute("SELECT id FROM _frozen").fetchall()
            finally:
                db.close()
            assert rows == [(label + "-crash", nbytes, want_sum)], f"{img_name}: rows={rows}"
            assert frozen == [], f"{img_name}: frozen={frozen}"

    # 3. Build-time larger image (fetcher-512k.elf: HEAP=512K, STACK=128K) succeeds WITHOUT runtime override!
    nbytes_big = 300_000
    want_sum_big = expected_big_checksum(nbytes_big, 23)
    with tempfile.TemporaryDirectory() as f:
        call = action_arg("bigAlloc", {"label": "build-512k", "bytes": nbytes_big, "seed": 23, "wait_ms": 200})
        p = run_server(f, "fetcher-512k", call, binary=BIN_ASAN, env_extra={"DURABLE": "1"})
        assert p.returncode == 0, p.stderr
        r = read_reply(f, 0)
        assert r["bytes"] == nbytes_big and r["checksum"] == want_sum_big, r


def test_profile_durable_and_defaults():
    # 1. Default (unset FROZEN_PROFILE): backwards-compatible (DURABLE=0, FROZEN_PLANS=0, FROZEN_EFFECTS=0, no profile log)
    with tempfile.TemporaryDirectory() as f:
        p = run_server(f, "probe", "plan:1000,tells:1", actor="probe", binary=BIN_ASAN, env_extra={})
        assert p.returncode == 0, p.stderr
        assert "profile durable" not in p.stderr, p.stderr
        db = sqlite3.connect(os.path.join(f, "db"))
        try:
            wrote = [w for w, in db.execute("SELECT what FROM log ORDER BY id")]
        finally:
            db.close()
        # With DURABLE=0 and FROZEN_PLANS=0, `plan` is refused with wall.no_plans
        assert any("wall.no_plans" in w for w in wrote), wrote
        # With FROZEN_EFFECTS=0, events have no frozen_ask
        sent = open(os.path.join(f, "db.sent")).read()
        assert "66726f7a656e5f61736b" not in sent, "default profile should not attach frozen_ask"

    # 2. FROZEN_PROFILE=durable: logs active settings, enables DURABLE, EFFECTS, PLANS, JOIN_END, JOIN_WAIT, SKIP_READS, FRAMES, EXAMPLES
    with tempfile.TemporaryDirectory() as f0:
        p0 = run_server(f0, "probe", "tells:1,plan:5000", actor="probe", binary=BIN,
                        env_extra={"FROZEN_PROFILE": "durable", "SEED": "49"})
        assert p0.returncode == 0, p0.stderr
        durable_moments = int([l for l in read_log(f0) if l.startswith("moments ")][-1].split()[1])

    with tempfile.TemporaryDirectory() as f:
        kill_at = durable_moments - 10
        p1 = run_server(f, "probe", "tells:1,plan:5000", actor="probe", binary=BIN,
                        env_extra={"FROZEN_PROFILE": "durable", "KILL": str(kill_at), "SEED": "50"})
        assert p1.returncode == 137, f"expected kill at {kill_at}: {p1.returncode}\n{p1.stderr}"
        assert "one: profile durable: DURABLE=1 FROZEN_EFFECTS=1 FROZEN_PLANS=1 FROZEN_JOIN_END=1 FROZEN_JOIN_WAIT=1 FROZEN_SKIP_READS=1 FROZEN_FRAMES=1 FROZEN_EXAMPLES=16" in p1.stderr, p1.stderr
        p2 = run_server(f, "probe", "", actor="probe", binary=BIN_ASAN,
                        env_extra={"FROZEN_PROFILE": "durable", "SEED": "51"})
        assert p2.returncode == 0, p2.stderr
        # Event must have frozen_ask attached (hex for "frozen_ask")
        sent = open(os.path.join(f, "db.sent")).read()
        assert "66726f7a656e5f61736b" in sent, f"expected frozen_ask in {sent}"
        # Both T0 and T1 must be written in SQLite (proving DURABLE=1 resumed the killed call!)
        db = sqlite3.connect(os.path.join(f, "db"))
        try:
            wrote = [w for w, in db.execute("SELECT what FROM log ORDER BY id")]
            frozen = db.execute("SELECT id FROM _frozen").fetchall()
        finally:
            db.close()
        assert "T0" in wrote and "T1" in wrote, f"tells did not finish after restart: {wrote}"
        assert frozen == [], frozen
        # FROZEN_HTTP must still be opt-in (0) under FROZEN_PROFILE=durable!
        with tempfile.TemporaryDirectory() as f2:
            c = action_arg("getUrl", {"url": "http://127.0.0.1:1/x", "header_name": "", "header_value": "", "want_header": ""})
            p3 = run_server(f2, "fetcher", c, binary=BIN_ASAN, env_extra={"FROZEN_PROFILE": "durable"})
            assert p3.returncode == 0, p3.stderr
            assert any("error arg0 wall.not_offered" in l for l in read_log(f2)), read_log(f2)

    # 3. Individual overrides take precedence over FROZEN_PROFILE=durable
    with tempfile.TemporaryDirectory() as f:
        p = run_server(f, "probe", "plan:1000", actor="probe", binary=BIN_ASAN,
                       env_extra={"FROZEN_PROFILE": "durable", "FROZEN_PLANS": "0", "FROZEN_EFFECTS": "0", "FROZEN_EXAMPLES": "0"})
        assert p.returncode == 0, f"override failed: {p.stderr}"
        assert "DURABLE=1 FROZEN_EFFECTS=0 FROZEN_PLANS=0 FROZEN_JOIN_END=1 FROZEN_JOIN_WAIT=1 FROZEN_SKIP_READS=0 FROZEN_FRAMES=1 FROZEN_EXAMPLES=0" in p.stderr, p.stderr
        db = sqlite3.connect(os.path.join(f, "db"))
        try:
            wrote = [w for w, in db.execute("SELECT what FROM log ORDER BY id")]
        finally:
            db.close()
        assert any("wall.no_plans" in w for w in wrote), wrote

    # 4. Invalid FROZEN_PROFILE fails cleanly at startup
    with tempfile.TemporaryDirectory() as f:
        p = run_server(f, "probe", "", actor="probe", binary=BIN, env_extra={"FROZEN_PROFILE": "bogus"})
        assert p.returncode == 1 and "FROZEN_PROFILE has to be default or durable" in p.stderr, (p.returncode, p.stderr)


def main():
    api = MockAPI()
    try:
        print("Running Path A runtime feature tests...")
        run_test("HTTP GET/POST with JSON, headers, and deterministic Idempotency-Key (ASan)", lambda: test_http_get_post_and_headers(api))
        run_test("HTTP disabled (FROZEN_HTTP=0) fails cleanly with wall.not_offered (ASan)", lambda: test_http_disabled_returns_not_offered(api))
        run_test("HTTP host allowlist (FROZEN_HTTP_ALLOW + userinfo bypass defense) (ASan)", lambda: test_http_allowlist(api))
        run_test("HTTP slow response freezes call without blocking concurrent calls", lambda: test_http_slow_freezes_without_blocking_other_calls(api))
        run_test("HTTP crash mid-flight & post-reply preserves exact Idempotency-Key (ASan)", lambda: test_http_crash_mid_flight_preserves_idempotency_key(api))
        run_test("HTTP every-moment kill/restart preserves Idempotency-Key & zero duplicate SQLite writes", lambda: test_http_every_moment_kill_preserves_idempotency_key(api))
        run_test("HTTP sequential calls distinct keys & network failure wall.http_failed (ASan)", lambda: test_http_two_sequential_requests_distinct_keys_and_network_error(api))
        run_test("Memory ceiling >128 KB (default OOM, runtime FROZEN_CALL_MEMORY_KB + crash, GIVE_BACK=1, build-time 512K) (ASan)", test_memory_ceiling_default_fails_and_larger_succeeds_across_freeze)
        run_test("Durability preset FROZEN_PROFILE=durable, default compat, overrides, invalid value (ASan)", test_profile_durable_and_defaults)
    finally:
        api.close()
    print(f"\nruntime_features: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
