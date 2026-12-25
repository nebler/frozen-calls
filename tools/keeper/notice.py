"""Tells Rivet's engine that a server process is dead, with nothing but the messages every server uses.

The engine waits out `node_lost_threshold` and 5 s more before it gives a silent server's actors away, because silence proves nothing.
Whoever started the process knows more: the system tells a parent when its child has ended. This connects under the dead server's
name (its envoy key), says "I hold no actor" and "I am stopping", and hangs up. The engine then marks the server as drained
(pegboard-envoy/src/connection.rs, `drained_at`), and the next request for one of its actors moves it at once.
It announces no actor names, so that the engine never places an actor on it.

ONLY for a process that has certainly ended. Said of a living one, its actors start elsewhere while it still runs. (The engine refuses its
commits then, but what it sends to others is not stopped.)
"""
import asyncio, struct, urllib.parse
import ws

PROTOCOL = 14    # engine/sdks/rust/envoy-protocol/schemas/v14.bare; a union is a number, then the content
HOLD_NOTHING, STOPPING = b"\0" + b"\0\0" + struct.pack("<I", 0), b"\3"
ASK = b"\5" + b"\x1e" + b"1" + b"0" * 29 + struct.pack("<I", 1) + b"\0" + b"\0"    # a read for an actor that does not exist; the refusal shows that the engine has dealt with everything before
INIT, REFUSED = 0, 3


async def gone(port, key, pool, version=1, namespace="default", token="default", host="127.0.0.1", limit=5, tls=None):
    """Raises if the engine did not take the notice; the old wait then still applies."""
    async def go():
        q = urllib.parse.urlencode(dict(protocol_version=PROTOCOL, namespace=namespace, envoy_key=key, version=version, pool_name=pool))
        s = await ws.Socket().open(port, f"/envoys/connect?{q}", ["rivet", f"rivet_token.{token}"], host, tls)
        async def until(tag):
            while (await s.next())[0] != tag: pass
        try:
            s.send(HOLD_NOTHING); await until(INIT)
            s.send(STOPPING); s.send(ASK); await until(REFUSED)
            s.send(struct.pack(">H", 1000), 8); await s.w.drain()
            await s.r.read()    # until the engine has closed, too
        finally: s.w.close()
    async def again():    # the engine may still be writing down that the dead server's own connection has closed; then it answers depot.conflict
        while True:
            try: return await go()
            except (OSError, EOFError): await asyncio.sleep(0.02)
    await asyncio.wait_for(again(), limit)
