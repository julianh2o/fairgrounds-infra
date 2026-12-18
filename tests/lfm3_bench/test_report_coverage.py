"""Edge tests for the 'clips ok' coverage check in report.aggregate (partial-data-go)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts"))
from lfm3bench import report  # noqa: E402


def rec(i, ms, text="a b c d", asr="a b c d", error=None):
    return {"id": "tts-%02d" % i, "source": "tts", "text": text, "first_audio_ms": ms,
            "reply_audio_s": 1.0, "reply_words": 3, "reply_text": "ok", "asr_text": asr,
            "wer": None, "error": error}


def last_line(summary):
    return report.render_markdown(summary, None).strip().splitlines()[-1]


class Coverage(unittest.TestCase):
    def test_all_ok_go_has_three_checks(self):
        a = report.aggregate([rec(1, 100.0), rec(2, 120.0)])
        self.assertTrue(a["verdict"]["go"])
        self.assertEqual(len(a["verdict"]["checks"]), 3)

    def test_one_error_forces_scrap(self):
        a = report.aggregate([rec(1, 100.0), rec(2, None, error="RealtimeError: boom")])
        self.assertFalse(a["verdict"]["go"])
        self.assertEqual(last_line(a), "Verdict: SCRAP (clips ok 1/2 < all)")

    def test_silent_turn_without_error_forces_scrap(self):
        a = report.aggregate([rec(1, 100.0), rec(2, None)])
        self.assertFalse(a["verdict"]["go"])
        self.assertIn("clips ok 1/2 < all", last_line(a))

    def test_missing_asr_on_one_clip_forces_scrap(self):
        a = report.aggregate([rec(1, 100.0), rec(2, 100.0, asr=None)])
        self.assertEqual(a["wer"], 0.0)
        self.assertEqual(last_line(a), "Verdict: SCRAP (clips ok 1/2 < all)")

    def test_user_clip_without_text_and_asr_is_ok(self):
        a = report.aggregate([rec(1, 100.0), rec(2, 100.0, text=None, asr=None)])
        self.assertTrue(a["verdict"]["go"])

    def test_coverage_listed_after_other_failures(self):
        a = report.aggregate([rec(1, 600.0), rec(2, None, error="x")])
        self.assertEqual(last_line(a), "Verdict: SCRAP (p50 first audio 600 > 400 ms, clips ok 1/2 < all)")


if __name__ == "__main__":
    unittest.main()
