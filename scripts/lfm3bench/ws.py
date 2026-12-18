"""Minimal RFC 6455 WebSocket client (ws:// only), stdlib only. t3."""
import base64
import hashlib
import json
import os
import socket
import struct
from urllib.parse import urlsplit

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


class WebSocketError(Exception):
    pass


class WebSocket:
    def __init__(self, sock, buf=b""):
        self._sock = sock
        self._buf = buf
        self._closed = False        # no further reads (server closed / socket gone)
        self._close_sent = False    # we already sent a close frame

    # ------------------------------------------------------------------ connect
    @classmethod
    def connect(cls, url, timeout=10.0):
        parts = urlsplit(url)
        if parts.scheme != "ws":
            raise WebSocketError("only ws:// urls are supported")
        host = parts.hostname or ""
        port = parts.port or 80
        target = parts.path or "/"
        if parts.query:
            target += "?" + parts.query
        sock = socket.create_connection((host, port), timeout=timeout)
        try:
            return cls._handshake(sock, host, port, target, timeout)
        except Exception:
            try:
                sock.close()
            except OSError:
                pass
            raise

    @classmethod
    def _handshake(cls, sock, host, port, target, timeout):
        key = base64.b64encode(os.urandom(16)).decode()
        request = (
            "GET %s HTTP/1.1\r\n"
            "Host: %s:%d\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            "Sec-WebSocket-Key: %s\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n" % (target, host, port, key)
        ).encode("ascii")
        sock.sendall(request)
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise WebSocketError("connection closed during handshake")
            buf += chunk
        head, rest = buf.split(b"\r\n\r\n", 1)
        lines = head.decode("latin-1").split("\r\n")
        try:
            status = int(lines[0].split()[1])
        except (IndexError, ValueError):
            raise WebSocketError("bad handshake status line")
        if status != 101:
            raise WebSocketError("expected HTTP 101, got HTTP %d" % status)
        headers = {}
        for line in lines[1:]:
            k, _, v = line.partition(":")
            headers[k.strip().lower()] = v.strip()
        expect = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
        if headers.get("sec-websocket-accept") != expect:
            raise WebSocketError("bad Sec-WebSocket-Accept in handshake")
        return cls(sock, rest)

    # ------------------------------------------------------------------ send
    def _send_frame(self, opcode, payload):
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        head = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(head + mask + masked)

    def send_text(self, text):
        self._send_frame(OP_TEXT, text.encode("utf-8"))

    def send_json(self, obj):
        self.send_text(json.dumps(obj))

    # ------------------------------------------------------------------ receive
    def _read(self, n):
        while len(self._buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise ConnectionError("connection closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def _read_frame(self):
        b1, b2 = self._read(2)
        fin, opcode = bool(b1 & 0x80), b1 & 0x0F
        masked, n = bool(b2 & 0x80), b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        key = self._read(4) if masked else None
        raw = self._read(n)
        if key is not None:
            raw = bytes(b ^ key[i % 4] for i, b in enumerate(raw))
        return fin, opcode, raw

    def recv_json(self, timeout=None):
        if self._closed:
            return None
        if timeout is not None:
            self._sock.settimeout(timeout)
        parts = []
        while True:
            try:
                fin, op, payload = self._read_frame()
            except TimeoutError:
                raise
            except (ConnectionError, OSError):
                self._closed = True
                return None
            if op == OP_TEXT or op == OP_CONT:
                parts.append(payload)
                if fin:
                    return json.loads(b"".join(parts).decode("utf-8"))
            elif op == OP_PING:
                try:
                    self._send_frame(OP_PONG, payload)
                except OSError:
                    pass
            elif op in (OP_PONG, OP_BINARY):
                continue
            elif op == OP_CLOSE:
                self._closed = True
                self.close()
                return None

    # ------------------------------------------------------------------ close
    def close(self):
        if self._close_sent:
            return
        self._close_sent = True
        try:
            self._send_frame(OP_CLOSE, struct.pack(">H", 1000))
        except OSError:
            pass
        try:
            self._sock.close()
        except OSError:
            pass
