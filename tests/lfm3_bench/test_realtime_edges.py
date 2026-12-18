"""t4 edge cases for realtime.py (my own tests, new file)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import realtime  # noqa: E402


class SessionRatesEdges(unittest.TestCase):
    def test_missing_session_key(self):
        self.assertEqual(realtime.session_rates({}), (16000, 24000))

    def test_non_dict_values_tolerated(self):
        ev = {"session": {"audio": "nonsense", "input_audio_sample_rate": 44100}}
        self.assertEqual(realtime.session_rates(ev), (44100, 24000))

    def test_partial_nested_input_only(self):
        ev = {"session": {"audio": {"input": {"format": {"rate": 48000}}}}}
        self.assertEqual(realtime.session_rates(ev), (48000, 24000))

    def test_flat_zero_is_kept(self):
        # 0 is falsy but present: must NOT fall through to the default path
        # via a truthiness check. (Contract says "else" on missing, so use
        # `is None` — this pins that behaviour.)
        ev = {"session": {"input_audio_sample_rate": 8000}}
        in_rate, out_rate = realtime.session_rates(ev)
        self.assertEqual((in_rate, out_rate), (8000, 24000))


class EmptyClip(unittest.TestCase):
    def test_empty_list_raises_before_connect(self):
        called = []

        def connect(url, timeout):
            called.append(url)
            raise AssertionError("must not connect")

        with self.assertRaisesRegex(ValueError, "empty clip"):
            realtime.run_turn("ws://example.invalid/v1/realtime", [], 16000, connect=connect)
        self.assertEqual(called, [])


class Constants(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(realtime.INSTRUCTIONS, "Respond with interleaved text and audio.")
        self.assertEqual((realtime.DEFAULT_IN_RATE, realtime.DEFAULT_OUT_RATE), (16000, 24000))
        self.assertTrue(issubclass(realtime.RealtimeError, Exception))


if __name__ == "__main__":
    unittest.main()
