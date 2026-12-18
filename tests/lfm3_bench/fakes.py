"""Scratch servers for the lfm3 bench tests. Plan-owned: do not edit.

FakeWS       a tiny RFC 6455 server on 127.0.0.1 that runs a handler(conn) per connection.
realtime()   a handler that speaks the llama.cpp /v1/realtime protocol the contract describes.
FakeHTTP     /tts and /v1/chat/completions (ASR) on 127.0.0.1.
"""
import base64
import hashlib
import http.server
import io
import json
import math
import os
import socket
import struct
import threading
import time
import wave

GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPTS = os.path.join(REPO, "scripts")


def make_wav(seconds=0.5, rate=24000, freq=440.0, channels=1, amp=0.3):
    """PCM16 WAV bytes of a sine (same value on every channel)."""
    n = int(round(seconds * rate))
    frames = bytearray()
    for i in range(n):
        v = int(round(amp * 32767 * math.sin(2 * math.pi * freq * i / rate)))
        frames += struct.pack("<h", v) * channels
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return out.getvalue()


# --------------------------------------------------------------------------- websocket server

class Conn:
    """Server side of one websocket connection."""

    def __init__(self, sock, server):
        self.sock = sock
        self.server = server
        self.buf = b""
        self.closed = False

    def _read(self, n):
        while len(self.buf) < n:
            data = self.sock.recv(65536)
            if not data:
                raise ConnectionError("client went away")
            self.buf += data
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv_frame(self):
        """-> (fin, opcode, payload). Records unmasked client frames as protocol errors."""
        b1, b2 = self._read(2)
        fin, opcode = bool(b1 & 0x80), b1 & 0x0F
        masked, n = bool(b2 & 0x80), b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._read(8))[0]
        if not masked:
            self.server.errors.append("client frame not masked")
            payload = self._read(n)
        else:
            key = self._read(4)
            raw = self._read(n)
            payload = bytes(c ^ key[i % 4] for i, c in enumerate(raw))
        return fin, opcode, payload

    def recv_json(self):
        """Next text message as a dict (logged in server.received), or None on close / disconnect."""
        parts = []
        while True:
            try:
                fin, op, payload = self.recv_frame()
            except (ConnectionError, OSError):
                return None
            if op == 8:
                self.server.client_closed += 1
                if not self.closed:
                    self.send_frame(8, payload[:2])
                    self.closed = True
                return None
            if op in (9, 10):
                if op == 10:
                    self.server.pongs.append(payload)
                continue
            parts.append(payload)
            if fin:
                msg = json.loads(b"".join(parts).decode())
                with self.server.lock:
                    self.server.received.append((time.perf_counter(), msg))
                return msg

    def send_frame(self, opcode, payload, fin=True):
        if isinstance(payload, str):
            payload = payload.encode()
        head = bytes([(0x80 if fin else 0) | opcode])
        n = len(payload)
        if n < 126:
            head += bytes([n])
        elif n < 65536:
            head += bytes([126]) + struct.pack(">H", n)
        else:
            head += bytes([127]) + struct.pack(">Q", n)
        try:
            self.sock.sendall(head + payload)
        except OSError:
            pass

    def send_json(self, obj):
        self.send_frame(1, json.dumps(obj))

    def close(self, code=1000):
        if not self.closed:
            self.send_frame(8, struct.pack(">H", code))
            self.closed = True


class FakeWS:
    """FakeWS(handler).start(); handler(conn) runs per connection in its own thread.

    status != 101 answers the handshake with that HTTP status; bad_accept sends a wrong accept key.
    first_bytes: raw bytes sent in the same packet right after the 101 response (a frame glued to it).
    """

    def __init__(self, handler, status=101, bad_accept=False, first_bytes=b""):
        self.handler = handler
        self.status = status
        self.bad_accept = bad_accept
        self.first_bytes = first_bytes
        self.requests = []      # handshake request text per connection
        self.received = []      # (perf_counter, json msg) from clients
        self.errors = []        # protocol violations seen
        self.pongs = []
        self.client_closed = 0
        self.connections = 0
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self.url = "ws://127.0.0.1:%d/v1/realtime" % self.port
        self._stop = False

    def start(self):
        threading.Thread(target=self._accept, daemon=True).start()
        return self

    def stop(self):
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass

    def msgs(self, type_=None):
        return [m for _, m in self.received if type_ is None or m.get("type") == type_]

    def _accept(self):
        while not self._stop:
            try:
                s, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(s,), daemon=True).start()

    def _serve(self, s):
        s.settimeout(30)
        try:
            data = b""
            while b"\r\n\r\n" not in data:
                chunk = s.recv(4096)
                if not chunk:
                    return
                data += chunk
            head, rest = data.split(b"\r\n\r\n", 1)
            text = head.decode("latin-1")
            with self.lock:
                self.requests.append(text)
                self.connections += 1
            headers = {}
            for line in text.split("\r\n")[1:]:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()
            if self.status != 101:
                s.sendall(b"HTTP/1.1 %d Nope\r\nContent-Length: 0\r\nConnection: close\r\n\r\n" % self.status)
                return
            key = headers.get("sec-websocket-key", "")
            accept = base64.b64encode(hashlib.sha1(key.encode() + GUID).digest()).decode()
            if self.bad_accept:
                accept = base64.b64encode(b"wrong" * 4).decode()
            s.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                       "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode() + self.first_bytes)
            conn = Conn(s, self)
            conn.buf = rest
            self.handler(conn)
        except Exception as e:  # noqa: BLE001 - surface handler crashes to the test
            self.errors.append("handler crashed: %r" % (e,))
        finally:
            try:
                s.close()
            except OSError:
                pass


def realtime(session=None, text="Sure, the porch light is on now.", audio_s=0.5, out_rate=24000,
             audio_deltas=2, transcript_only=False, error_on_create=None, close_before_done=False,
             no_audio=False, reply_delay=0.0, extra_events=()):
    """Handler speaking the contract's /v1/realtime flow. Returns the handler function."""
    if session is None:
        session = {"audio": {"input": {"format": {"type": "audio/pcm", "rate": 16000}},
                             "output": {"format": {"type": "audio/pcm", "rate": out_rate}}}}

    def handler(conn):
        conn.send_json({"type": "session.created", "event_id": "e0", "session": session})
        while True:
            msg = conn.recv_json()
            if msg is None:
                return
            t = msg.get("type")
            if t == "session.update":
                conn.send_json({"type": "session.updated", "session": session})
            elif t == "input_audio_buffer.commit":
                conn.send_json({"type": "input_audio_buffer.committed", "item_id": "item1"})
            elif t == "response.create":
                if error_on_create:
                    conn.send_json({"type": "error", "error": {"type": "invalid_request_error",
                                                               "message": error_on_create}})
                    continue
                if reply_delay:
                    time.sleep(reply_delay)
                conn.send_json({"type": "response.created", "response": {"id": "r1"}})
                for ev in extra_events:
                    conn.send_json(ev)
                words = text.split(" ")
                half = max(1, len(words) // 2)
                pieces = [" ".join(words[:half]) + " ", " ".join(words[half:])]
                kind = "response.output_audio_transcript.delta" if transcript_only else "response.output_text.delta"
                conn.send_json({"type": kind, "delta": pieces[0]})
                if not no_audio:
                    total = int(round(audio_s * out_rate)) * 2
                    step = total // audio_deltas
                    for i in range(audio_deltas):
                        n = step if i < audio_deltas - 1 else total - step * (audio_deltas - 1)
                        conn.send_json({"type": "response.output_audio.delta",
                                        "delta": base64.b64encode(b"\x01\x00" * (n // 2)).decode()})
                else:
                    conn.send_json({"type": "response.output_audio.delta", "delta": ""})
                conn.send_json({"type": kind, "delta": pieces[1]})
                if close_before_done:
                    conn.close()
                    return
                conn.send_json({"type": "response.done", "response": {"id": "r1", "status": "completed"}})
    return handler


# --------------------------------------------------------------------------- http server

class FakeHTTP:
    """/tts renders a distinct WAV per text; /v1/chat/completions (ASR) maps a known WAV back to its text.

    tts_status / tts_body override the /tts reply; asr_status / asr_reply override the ASR reply
    (asr_reply may be a dict for the raw JSON body). requests = [(path, json body)].
    """

    def __init__(self):
        self.requests = []
        self.texts = {}           # sha1(wav) -> text
        self.tts_status = 200
        self.tts_body = None
        self.asr_status = 200
        self.asr_reply = None
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def _reply(self, status, body, ctype):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                try:
                    body = json.loads(raw or b"null")
                except ValueError:
                    body = {"_raw": raw.decode("latin-1"), "_ctype": self.headers.get("Content-Type")}
                fake.requests.append((self.path, body, self.headers.get("Content-Type")))
                if self.path == "/tts":
                    if fake.tts_status != 200 or fake.tts_body is not None:
                        return self._reply(fake.tts_status, fake.tts_body or b"{}", "application/json")
                    text = body.get("input", "")
                    wav = make_wav(0.3, 24000, 200 + 10 * len(fake.texts))
                    fake.texts[hashlib.sha1(wav).hexdigest()] = text
                    return self._reply(200, wav, "audio/wav")
                if self.path == "/v1/chat/completions":
                    if fake.asr_status != 200:
                        return self._reply(fake.asr_status, b'{"error":"boom"}', "application/json")
                    if isinstance(fake.asr_reply, dict):
                        return self._reply(200, json.dumps(fake.asr_reply).encode(), "application/json")
                    text = fake.asr_reply
                    if text is None:
                        try:
                            data = body["messages"][1]["content"][0]["input_audio"]["data"]
                            text = fake.texts.get(hashlib.sha1(base64.b64decode(data)).hexdigest(), "")
                        except (KeyError, IndexError, TypeError, ValueError):
                            text = ""
                    reply = {"choices": [{"index": 0, "message": {"role": "assistant", "content": " %s \n" % text}}]}
                    return self._reply(200, json.dumps(reply).encode(), "application/json")
                return self._reply(404, b"not found", "text/plain")

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.url = "http://127.0.0.1:%d" % self.port

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def paths(self):
        return [p for p, _, _ in self.requests]
