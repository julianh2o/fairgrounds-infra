"""t3: minimal WebSocket client against a scratch RFC 6455 server. Plan-owned: do not edit."""
import os
import struct
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
import fakes  # noqa: E402
from lfm3bench import ws  # noqa: E402


def echo(conn):
    while True:
        msg = conn.recv_json()
        if msg is None:
            return
        conn.send_json({"echo": msg})


class WsTest(unittest.TestCase):
    def serve(self, handler, **kw):
        srv = fakes.FakeWS(handler, **kw).start()
        self.addCleanup(srv.stop)
        return srv

    def connect(self, url):
        c = ws.WebSocket.connect(url, timeout=5)
        self.addCleanup(c.close)
        return c


class Handshake(WsTest):
    def test_request_shape(self):
        srv = self.serve(echo)
        c = self.connect(srv.url + "?model=lfm3")
        c.send_json({"type": "ping"})
        self.assertEqual(c.recv_json(timeout=5), {"echo": {"type": "ping"}})
        req = srv.requests[0]
        lines = req.split("\r\n")
        self.assertEqual(lines[0], "GET /v1/realtime?model=lfm3 HTTP/1.1")
        low = req.lower()
        self.assertIn("upgrade: websocket", low)
        self.assertIn("sec-websocket-version: 13", low)
        self.assertIn("host: 127.0.0.1:%d" % srv.port, low)
        self.assertEqual(srv.errors, [])

    def test_http_error(self):
        srv = self.serve(echo, status=404)
        with self.assertRaisesRegex(ws.WebSocketError, "HTTP 404"):
            ws.WebSocket.connect(srv.url, timeout=5)

    def test_bad_accept(self):
        srv = self.serve(echo, bad_accept=True)
        with self.assertRaisesRegex(ws.WebSocketError, "(?i)accept"):
            ws.WebSocket.connect(srv.url, timeout=5)

    def test_wss_rejected(self):
        with self.assertRaisesRegex(ws.WebSocketError, "ws://"):
            ws.WebSocket.connect("wss://127.0.0.1:1/v1/realtime", timeout=1)
        with self.assertRaisesRegex(ws.WebSocketError, "ws://"):
            ws.WebSocket.connect("http://127.0.0.1:1/v1/realtime", timeout=1)

    def test_frame_glued_to_handshake(self):
        # the server's first frame arrives in the same packet as the 101 response
        first = b"\x81" + bytes([len(b'{"type":"session.created"}')]) + b'{"type":"session.created"}'
        srv = self.serve(echo, first_bytes=first)
        c = self.connect(srv.url)
        self.assertEqual(c.recv_json(timeout=5), {"type": "session.created"})


class Frames(WsTest):
    def test_client_frames_masked_all_lengths(self):
        srv = self.serve(echo)
        c = self.connect(srv.url)
        for n in (10, 200, 70000):
            payload = {"type": "x", "pad": "a" * n}
            c.send_json(payload)
            self.assertEqual(c.recv_json(timeout=5), {"echo": payload})
        c.send_text('{"raw": true}')
        self.assertEqual(c.recv_json(timeout=5), {"echo": {"raw": True}})
        self.assertEqual(srv.errors, [])

    def test_fragmented_ping_binary(self):
        def handler(conn):
            conn.send_frame(9, b"hb")                       # ping -> client must pong
            conn.send_frame(2, b"\x00\x01binary")            # binary -> ignored
            conn.send_frame(10, b"unsolicited")              # pong -> ignored
            conn.send_frame(1, b'{"type": "res', fin=False)  # fragmented text
            conn.send_frame(0, b'ponse.output_text', fin=False)
            conn.send_frame(0, b'.delta", "delta": "hi"}', fin=True)
            conn.recv_json()
        srv = self.serve(handler)
        c = self.connect(srv.url)
        self.assertEqual(c.recv_json(timeout=5), {"type": "response.output_text.delta", "delta": "hi"})
        c.send_json({"done": 1})
        deadline = time.time() + 3
        while not srv.pongs and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(srv.pongs, [b"hb"])

    def test_large_server_message(self):
        big = "z" * 100000
        srv = self.serve(lambda conn: (conn.send_json({"delta": big}), conn.recv_json()))
        c = self.connect(srv.url)
        self.assertEqual(c.recv_json(timeout=5), {"delta": big})


class Closing(WsTest):
    def test_server_close_returns_none(self):
        srv = self.serve(lambda conn: (conn.send_json({"a": 1}), conn.close(), conn.recv_json()))
        c = self.connect(srv.url)
        self.assertEqual(c.recv_json(timeout=5), {"a": 1})
        self.assertIsNone(c.recv_json(timeout=5))
        self.assertIsNone(c.recv_json(timeout=5))
        deadline = time.time() + 3
        while srv.client_closed == 0 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(srv.client_closed, 1, "client must answer the server's close frame")

    def test_timeout(self):
        srv = self.serve(lambda conn: conn.recv_json())
        c = self.connect(srv.url)
        t = time.perf_counter()
        with self.assertRaises(TimeoutError):
            c.recv_json(timeout=0.3)
        self.assertLess(time.perf_counter() - t, 3)

    def test_client_close_idempotent(self):
        srv = self.serve(lambda conn: conn.recv_json())
        c = ws.WebSocket.connect(srv.url, timeout=5)
        c.close()
        c.close()
        deadline = time.time() + 3
        while srv.client_closed == 0 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(srv.client_closed, 1)

    def test_close_code_1000(self):
        codes = []

        def handler(conn):
            fin, op, payload = conn.recv_frame()
            codes.append((op, payload[:2]))
        srv = self.serve(handler)
        c = ws.WebSocket.connect(srv.url, timeout=5)
        c.close()
        deadline = time.time() + 3
        while not codes and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(codes, [(8, struct.pack(">H", 1000))])


if __name__ == "__main__":
    unittest.main()
