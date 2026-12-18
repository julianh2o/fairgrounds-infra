"""t8 edge cases for report.py (self-authored, not plan-owned)."""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import report  # noqa: E402


def rec(i, ms, audio_s=1.0, words=3, text="hello there friend", asr="hello there friend", error=None):
    from lfm3bench import stats
    w = stats.wer(text, asr) if text is not None and asr is not None else None
    return {"id": "tts-%02d" % i, "source": "tts", "text": text, "first_audio_ms": ms,
            "reply_audio_s": audio_s, "reply_words": words, "reply_text": "ok",
            "asr_text": asr, "wer": w, "error": error}


class AggregateEdges(unittest.TestCase):
    def test_all_errors_yields_empty_summaries(self):
        a = report.aggregate([rec(1, 100.0, error="boom"), rec(2, None, error="boom")])
        self.assertEqual(a["clips"], 2)
        self.assertEqual(a["errors"], 2)
        self.assertEqual(a["first_audio_ms"], {"n": 0, "p50": None, "p95": None, "mean": None})
        self.assertIsNone(a["wer"])
        self.assertFalse(a["verdict"]["go"])

    def test_error_record_excluded_from_corpus_wer(self):
        rows = [rec(1, 100.0, text="a b c d", asr="a b c d"),
                rec(2, 100.0, text="a b c d", asr="x x x x", error="boom")]
        a = report.aggregate(rows)
        self.assertEqual(a["wer"], 0.0)


class MarkdownEdges(unittest.TestCase):
    def test_only_p95_fails(self):
        # p50 = 300 (ok), p95 = 705 (> 700 -> SCRAP on p95 only)
        rows = [rec(1, 100.0), rec(2, 300.0), rec(3, 750.0)]
        a = report.aggregate(rows)
        self.assertFalse(a["verdict"]["go"])
        failed = [c for c in a["verdict"]["checks"] if not c["ok"]]
        self.assertEqual([c["name"] for c in failed], ["p95 first audio"])
        md = report.render_markdown(a, None)
        last = md.strip().splitlines()[-1]
        self.assertEqual(last, "Verdict: SCRAP (p95 first audio 705 > 700 ms)")

    def test_good_latency_none_wer_scrap(self):
        a = report.aggregate([rec(1, 100.0, text=None, asr=None)])
        self.assertFalse(a["verdict"]["go"])
        md = report.render_markdown(a, None)
        self.assertEqual(md.strip().splitlines()[-1], "Verdict: SCRAP (ASR WER n/a > 10%)")

    def test_output_ends_with_newline_and_blank_line_before_values(self):
        md = report.render_markdown(report.aggregate([rec(1, 100.0)]), None)
        self.assertTrue(md.endswith("\n"))
        lines = md.splitlines()
        self.assertEqual(lines[5], "")
        self.assertTrue(lines[6].startswith("ASR WER:"))

    def test_probes_none_vram_rss_na_with_good_rows(self):
        md = report.render_markdown(report.aggregate([rec(1, 100.0)]), None)
        self.assertIn("VRAM: n/a", md.splitlines())
        self.assertIn("container RSS: n/a", md.splitlines())


class JsonEdges(unittest.TestCase):
    def test_roundtrip_with_none_probes(self):
        rows = [rec(1, 100.0)]
        s = report.aggregate(rows)
        doc = report.to_json(s, None, rows, {"limit": 1, "no_asr": True})
        back = json.loads(json.dumps(doc))
        self.assertIsNone(back["probes"])
        self.assertEqual(back["config"], {"limit": 1, "no_asr": True})
        self.assertEqual(back["clips"][0]["id"], "tts-01")


if __name__ == "__main__":
    unittest.main()
