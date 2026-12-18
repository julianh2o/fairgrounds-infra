"""t3 own unit tests: ws client edge cases. Not plan-owned."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
import fakes  # noqa: E402
from lfm3bench import ws  # noqa: E402


class UrlTests(unittest.TestCase):
    def test_non_ws_schemes_rejected(self):
        for bad in ("wss://example.invalid/", "http://example.invalid/", "ftp://x/"):
            with self.assertRaises(ws.WebSocketError) as cm:
                ws.WebSocket.connect(bad, timeout=0.2)
            self.assertIn("ws://", str(cm.exception))

    def test_connection_refused_raises_socket_error(self):
        # nothing listens on port 1
        with self.assertRaises(OSError):
            ws.WebSocket.connect("ws://127.0.0.1:1/x", timeout=0.2)


class FrameEncoding(unittest.TestCase):
    def test_three_length_encodings(self):
        got = {}
        srv = fakes.FakeWS(lambda conn: [got.update({i: conn.recv_frame()}) for i in range(3)]).start()
        self.addCleanup(srv.stop)
        c = ws.WebSocket.connect(srv.url, timeout=5)
        self.addCleanup(c.close)
        c.send_text("a" * 5)        # 7-bit
        c.send_text("b" * 300)      # 16-bit
        c.send_text("c" * 70000)    # 64-bit
        import time
        deadline = time.time() + 3
        while len(got) < 3 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(got[0], (True, 1, b"a" * 5))
        self.assertEqual(got[1], (True, 1, b"b" * 300))
        self.assertEqual(got[2], (True, 1, b"c" * 70000))
        self.assertEqual(srv.errors, [])

    def test_close_is_sent_once(self):
        seen = []

        def handler(conn):
            seen.append(conn.recv_frame())
        srv = fakes.FakeWS(handler).start()
        self.addCleanup(srv.stop)
        c = ws.WebSocket.connect(srv.url, timeout=5)
        c.close()
        c.close()
        import time
        deadline = time.time() + 3
        while not seen and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(seen, [(True, 8, struct.pack(">H", 1000))])


class CloseSemantics(unittest.TestCase):
    def test_none_after_close_forever(self):
        srv = fakes.FakeWS(lambda conn: (conn.send_json({"x": 1}), conn.close(), conn.recv_json())).start()
        self.addCleanup(srv.stop)
        c = ws.WebSocket.connect(srv.url, timeout=5)
        self.addCleanup(c.close)
        self.assertEqual(c.recv_json(timeout=5), {"x": 1})
        for _ in range(3):
            self.assertIsNone(c.recv_json(timeout=0.5))


if __name__ == "__main__":
    unittest.main()
