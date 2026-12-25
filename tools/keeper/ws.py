"""As much of a WebSocket client as the keeper and the lab need."""
import asyncio, base64, os


class Socket:
    async def open(self, port, path, protocols, host="127.0.0.1", tls=None):
        self.r, self.w = await asyncio.open_connection(host, port, ssl=tls)
        self.w.write(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
                     f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Protocol: {', '.join(protocols)}\r\n\r\n".encode())
        try: head = await self.r.readuntil(b"\r\n\r\n")
        except EOFError: self.w.close(); raise ConnectionError("no answer")
        if b" 101 " not in head.split(b"\r\n")[0]:
            self.w.close()
            raise ConnectionError(head.split(b"\r\n")[0].decode())
        return self

    def send(self, b, op=2):    # a client's frames carry a mask; zero is one
        n = len(b)
        self.w.write(bytes([128 | op]) + (bytes([128 | n]) if n < 126 else bytes([254]) + n.to_bytes(2, "big")) + b"\0\0\0\0" + b)

    async def next(self):
        """The next message. Raises when the other side hangs up."""
        while True:
            a, b = await self.r.readexactly(2)
            n = b & 127
            if n > 125: n = int.from_bytes(await self.r.readexactly(2 if n == 126 else 8), "big")
            b = await self.r.readexactly(n)
            if a & 15 == 8: raise ConnectionError(f"hung up: {b[2:].decode(errors='replace')}")
            if a & 15 == 9: self.send(b, 10)
            elif a & 15 != 10: return b
