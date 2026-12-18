"""t1 author's own unit tests for stats.py edge cases (not plan-owned)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import stats  # noqa: E402


class StatsEdges(unittest.TestCase):
    def test_percentile_bounds_of_p_allowed(self):
        self.assertAlmostEqual(stats.percentile([5], 0), 5.0)
        self.assertAlmostEqual(stats.percentile([5], 100), 5.0)

    def test_summarize_single_value(self):
        s = stats.summarize([42])
        self.assertEqual(s, {"n": 1, "p50": 42.0, "p95": 42.0, "mean": 42.0})

    def test_normalize_words_keeps_digits_and_apostrophes(self):
        self.assertEqual(stats.normalize_words("IT'S 42'"), ["it's", "42"])

    def test_wer_all_substitutions(self):
        self.assertAlmostEqual(stats.wer("a b", "x y"), 1.0)

    def test_corpus_wer_counts_all_pairs(self):
        self.assertAlmostEqual(stats.corpus_wer([("a", "b"), ("c", "d")]), 1.0)

    def test_verdict_key_order_is_stable(self):
        v = stats.verdict(1, 1, 0.01)
        self.assertEqual(list(v), ["go", "checks"])


if __name__ == "__main__":
    unittest.main()
