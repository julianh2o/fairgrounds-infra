"""t8: aggregate, markdown table and JSON document. Plan-owned: do not edit."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import report  # noqa: E402


def rec(i, ms, audio_s=2.0, words=6, text="turn the porch light on", asr="turn the porch light on", error=None,
        source="tts"):
    from lfm3bench import stats
    w = stats.wer(text, asr) if text is not None and asr is not None else None
    return {"id": "tts-%02d" % i, "source": source, "text": text, "first_audio_ms": ms, "reply_audio_s": audio_s,
            "reply_words": words, "reply_text": "ok", "asr_text": asr, "wer": w, "error": error}


GOOD = [rec(1, 100.0), rec(2, 200.0), rec(3, 300.0, audio_s=4.0, words=12)]
PROBES = {"vram_mib": 2345, "rss_mib": 1536.0, "errors": []}


class Aggregate(unittest.TestCase):
    def test_keys_and_values(self):
        a = report.aggregate(GOOD)
        self.assertEqual(set(a), {"clips", "errors", "first_audio_ms", "reply_audio_s", "reply_words", "wer",
                                  "verdict"})
        self.assertEqual(a["clips"], 3)
        self.assertEqual(a["errors"], 0)
        self.assertEqual(a["first_audio_ms"]["n"], 3)
        self.assertAlmostEqual(a["first_audio_ms"]["p50"], 200.0)
        self.assertAlmostEqual(a["first_audio_ms"]["p95"], 290.0)
        self.assertAlmostEqual(a["reply_audio_s"]["mean"], 8 / 3)
        self.assertAlmostEqual(a["reply_words"]["p50"], 6.0)
        self.assertEqual(a["wer"], 0.0)
        self.assertTrue(a["verdict"]["go"])

    def test_errors_excluded_from_summaries(self):
        rows = GOOD + [rec(4, 9999.0, error="RealtimeError: model is busy")]
        a = report.aggregate(rows)
        self.assertEqual(a["clips"], 4)
        self.assertEqual(a["errors"], 1)
        self.assertEqual(a["first_audio_ms"]["n"], 3)
        self.assertAlmostEqual(a["first_audio_ms"]["p95"], 290.0)

    def test_corpus_wer_skips_missing_text(self):
        rows = [rec(1, 100.0, text="a b c d", asr="a b c x"),
                rec(2, 100.0, text=None, asr="whatever", source="user"),
                rec(3, 100.0, text="one two three four five six", asr="one two three four five six")]
        a = report.aggregate(rows)
        self.assertAlmostEqual(a["wer"], 0.1)

    def test_scrap_on_latency(self):
        a = report.aggregate([rec(1, 500.0), rec(2, 520.0)])
        self.assertFalse(a["verdict"]["go"])

    def test_empty(self):
        a = report.aggregate([])
        self.assertEqual(a["clips"], 0)
        self.assertEqual(a["first_audio_ms"], {"n": 0, "p50": None, "p95": None, "mean": None})
        self.assertIsNone(a["wer"])
        self.assertFalse(a["verdict"]["go"])

    def test_none_first_audio(self):
        a = report.aggregate([rec(1, None), rec(2, 100.0)])
        self.assertEqual(a["first_audio_ms"]["n"], 1)


class Markdown(unittest.TestCase):
    def test_go_layout(self):
        md = report.render_markdown(report.aggregate(GOOD), PROBES)
        lines = md.strip().splitlines()
        self.assertEqual(lines[0], "| metric | n | p50 | p95 | mean |")
        self.assertEqual(lines[1], "|---|---|---|---|---|")
        self.assertEqual(lines[2], "| first audio (ms) | 3 | 200 | 290 | 200 |")
        self.assertEqual(lines[3], "| reply audio (s) | 3 | 2.00 | 3.80 | 2.67 |")
        self.assertEqual(lines[4], "| reply words | 3 | 6.0 | 11.4 | 8.0 |")
        self.assertIn("ASR WER: 0.0%", lines)
        self.assertIn("VRAM: 2345 MiB", lines)
        self.assertIn("container RSS: 1536 MiB", lines)
        self.assertIn("clips: 3 (0 errors)", lines)
        self.assertEqual(lines[-1], "Verdict: GO (p50 first audio 200 <= 400 ms, p95 first audio 290 <= 700 ms, "
                                    "ASR WER 0.0% <= 10%)")

    def test_scrap_lists_failures_only(self):
        rows = [rec(1, 500.0, text="a b c d", asr="a b c d"), rec(2, 520.0, text="a b c d", asr="a b c d")]
        md = report.render_markdown(report.aggregate(rows), PROBES)
        self.assertEqual(md.strip().splitlines()[-1], "Verdict: SCRAP (p50 first audio 510 > 400 ms)")

    def test_scrap_wer(self):
        rows = [rec(1, 100.0, text="a b c d", asr="a b x d")]
        md = report.render_markdown(report.aggregate(rows), PROBES)
        self.assertEqual(md.strip().splitlines()[-1], "Verdict: SCRAP (ASR WER 25.0% > 10%)")
        self.assertIn("ASR WER: 25.0%", md.splitlines())

    def test_missing_values(self):
        md = report.render_markdown(report.aggregate([]), None)
        lines = md.strip().splitlines()
        self.assertEqual(lines[2], "| first audio (ms) | 0 | - | - | - |")
        self.assertIn("ASR WER: n/a", lines)
        self.assertIn("VRAM: n/a", lines)
        self.assertIn("container RSS: n/a", lines)
        self.assertEqual(lines[-1], "Verdict: SCRAP (p50 first audio n/a > 400 ms, p95 first audio n/a > 700 ms, "
                                    "ASR WER n/a > 10%)")

    def test_partial_probes(self):
        md = report.render_markdown(report.aggregate(GOOD), {"vram_mib": None, "rss_mib": 800.4, "errors": ["x"]})
        self.assertIn("VRAM: n/a", md.splitlines())
        self.assertIn("container RSS: 800 MiB", md.splitlines())

    def test_error_count_line(self):
        md = report.render_markdown(report.aggregate(GOOD + [rec(9, None, error="boom")]), PROBES)
        self.assertIn("clips: 4 (1 errors)", md.splitlines())


class Json(unittest.TestCase):
    def test_document(self):
        s = report.aggregate(GOOD)
        doc = report.to_json(s, PROBES, GOOD, {"base": "http://x:8000"})
        self.assertEqual(set(doc), {"config", "summary", "probes", "clips"})
        self.assertEqual(doc["config"], {"base": "http://x:8000"})
        self.assertIs(doc["clips"], GOOD)
        back = json.loads(json.dumps(doc))
        self.assertEqual(back["summary"]["clips"], 3)
        self.assertEqual(back["summary"]["verdict"]["go"], True)


if __name__ == "__main__":
    unittest.main()
