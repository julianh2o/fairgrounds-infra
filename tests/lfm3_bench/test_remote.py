"""t5: HTTP helpers: /tts render and ASR via chat completions. Plan-owned: do not edit."""
import base64
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
import fakes  # noqa: E402
from lfm3bench import remote  # noqa: E402


class RemoteTest(unittest.TestCase):
    def setUp(self):
        self.srv = fakes.FakeHTTP().start()
        self.addCleanup(self.srv.stop)


class Tts(RemoteTest):
    def test_constants(self):
        self.assertEqual(remote.TTS_PATH, "/tts")
        self.assertEqual(remote.ASR_PROMPT, "Perform ASR in English.")

    def test_renders_wav(self):
        wav = remote.tts(self.srv.url, "Turn the porch light on.")
        self.assertEqual(wav[:4], b"RIFF")
        path, body, ctype = self.srv.requests[0]
        self.assertEqual(path, "/tts")
        self.assertEqual(body, {"input": "Turn the porch light on.", "response_format": "wav"})
        self.assertIn("application/json", ctype)

    def test_trailing_slash_and_custom_path(self):
        remote.tts(self.srv.url + "/", "hi")
        self.assertEqual(self.srv.paths(), ["/tts"])
        with self.assertRaisesRegex(remote.RemoteError, "HTTP 404"):
            remote.tts(self.srv.url, "hi", path="/v1/audio/speech")

    def test_http_error(self):
        self.srv.tts_status = 500
        with self.assertRaisesRegex(remote.RemoteError, "HTTP 500"):
            remote.tts(self.srv.url, "hi")

    def test_not_wav(self):
        self.srv.tts_body = b'{"audio": "nope"}'
        with self.assertRaisesRegex(remote.RemoteError, "not a WAV"):
            remote.tts(self.srv.url, "hi")

    def test_unreachable(self):
        with self.assertRaises(remote.RemoteError):
            remote.tts("http://127.0.0.1:1", "hi", timeout=2)


class Asr(RemoteTest):
    def test_round_trip(self):
        wav = remote.tts(self.srv.url, "Remind me to water the basil.")
        self.assertEqual(remote.asr(self.srv.url, wav), "Remind me to water the basil.")

    def test_body_shape(self):
        wav = fakes.make_wav(0.1, 16000)
        remote.asr(self.srv.url, wav)
        path, body, ctype = self.srv.requests[-1]
        self.assertEqual(path, "/v1/chat/completions")
        self.assertIn("application/json", ctype)
        self.assertEqual(body, {
            "messages": [
                {"role": "system", "content": "Perform ASR in English."},
                {"role": "user", "content": [{"type": "input_audio", "input_audio": {
                    "data": base64.b64encode(wav).decode(), "format": "wav"}}]},
            ],
            "temperature": 0,
            "stream": False,
        })

    def test_strips(self):
        self.srv.asr_reply = "hello world"     # fake wraps it in spaces + newline
        self.assertEqual(remote.asr(self.srv.url, b"RIFFxxxx"), "hello world")

    def test_http_error(self):
        self.srv.asr_status = 503
        with self.assertRaisesRegex(remote.RemoteError, "HTTP 503"):
            remote.asr(self.srv.url, b"RIFF")

    def test_missing_content(self):
        self.srv.asr_reply = {"choices": []}
        with self.assertRaises(remote.RemoteError):
            remote.asr(self.srv.url, b"RIFF")
        self.srv.asr_reply = {"error": "x"}
        with self.assertRaises(remote.RemoteError):
            remote.asr(self.srv.url, b"RIFF")

    def test_unreachable(self):
        with self.assertRaises(remote.RemoteError):
            remote.asr("http://127.0.0.1:1", b"RIFF", timeout=2)


if __name__ == "__main__":
    unittest.main()
