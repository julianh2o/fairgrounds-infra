"""My own edge tests for lfm3bench.remote (t5)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import remote  # noqa: E402


class JoinTest(unittest.TestCase):
    def test_tolerates_trailing_slashes(self):
        self.assertEqual(remote._url("http://h:1/", "/tts"), "http://h:1/tts")
        self.assertEqual(remote._url("http://h:1//", "/tts"), "http://h:1/tts")
        self.assertEqual(remote._url("http://h:1", "/tts"), "http://h:1/tts")


class ExtractContentTest(unittest.TestCase):
    GOOD = {"choices": [{"message": {"content": " hi "}}]}

    def test_returns_raw_string(self):
        self.assertEqual(remote._extract_content(self.GOOD), " hi ")

    def test_bad_shapes_return_none(self):
        for bad in (
            None,
            [],
            {},
            {"choices": []},
            {"choices": "x"},
            {"choices": [None]},
            {"choices": [{}]},
            {"choices": [{"message": "x"}]},
            {"choices": [{"message": {}}]},
            {"choices": [{"message": {"content": 5}}]},
        ):
            with self.subTest(bad=bad):
                self.assertIsNone(remote._extract_content(bad))


class NonJsonReplyTest(unittest.TestCase):
    def test_plain_text_reply_is_remote_error(self):
        def fake_post(url, payload, timeout):
            return b"not json at all"
        orig = remote._post
        remote._post = fake_post
        try:
            with self.assertRaisesRegex(remote.RemoteError, "not JSON"):
                remote.asr("http://h:1", b"RIFF")
        finally:
            remote._post = orig


class TtsBodyCheckTest(unittest.TestCase):
    def test_short_body_without_riff(self):
        def fake_post(url, payload, timeout):
            return b"RK"
        orig = remote._post
        remote._post = fake_post
        try:
            with self.assertRaisesRegex(remote.RemoteError, "not a WAV"):
                remote.tts("http://h:1", "hi")
        finally:
            remote._post = orig


if __name__ == "__main__":
    unittest.main()
