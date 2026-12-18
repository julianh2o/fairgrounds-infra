"""t1: stats helpers (percentile, summarize, WER, verdict). Plan-owned: do not edit."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import stats  # noqa: E402


class Percentile(unittest.TestCase):
    def test_linear_interpolation(self):
        self.assertAlmostEqual(stats.percentile([4, 1, 3, 2], 50), 2.5)
        self.assertAlmostEqual(stats.percentile([1, 2, 3, 4], 95), 3.85)
        self.assertAlmostEqual(stats.percentile([1, 2, 3, 4], 0), 1.0)
        self.assertAlmostEqual(stats.percentile([1, 2, 3, 4], 100), 4.0)

    def test_single_value(self):
        self.assertEqual(stats.percentile([7], 95), 7.0)

    def test_drops_none(self):
        self.assertAlmostEqual(stats.percentile([None, 10, None, 20], 50), 15.0)

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            stats.percentile([], 50)
        with self.assertRaises(ValueError):
            stats.percentile([None, None], 50)

    def test_bad_p(self):
        with self.assertRaises(ValueError):
            stats.percentile([1, 2], 101)
        with self.assertRaises(ValueError):
            stats.percentile([1, 2], -1)

    def test_does_not_mutate_input(self):
        v = [3, 1, 2]
        stats.percentile(v, 50)
        self.assertEqual(v, [3, 1, 2])


class Summarize(unittest.TestCase):
    def test_example(self):
        s = stats.summarize([100, 200, None, 300])
        self.assertEqual(set(s), {"n", "p50", "p95", "mean"})
        self.assertEqual(s["n"], 3)
        self.assertAlmostEqual(s["p50"], 200.0)
        self.assertAlmostEqual(s["p95"], 290.0)
        self.assertAlmostEqual(s["mean"], 200.0)

    def test_empty(self):
        self.assertEqual(stats.summarize([]), {"n": 0, "p50": None, "p95": None, "mean": None})
        self.assertEqual(stats.summarize([None]), {"n": 0, "p50": None, "p95": None, "mean": None})

    def test_accepts_generator(self):
        s = stats.summarize(x for x in [1, 2, 3])
        self.assertEqual(s["n"], 3)
        self.assertAlmostEqual(s["mean"], 2.0)


class Words(unittest.TestCase):
    def test_example(self):
        self.assertEqual(stats.normalize_words("Hey, Jules! It's 9:30."), ["hey", "jules", "it's", "9", "30"])

    def test_quotes_and_none(self):
        self.assertEqual(stats.normalize_words("'quoted' words''"), ["quoted", "words"])
        self.assertEqual(stats.normalize_words(None), [])
        self.assertEqual(stats.normalize_words("  ...  "), [])

    def test_hyphen_splits(self):
        self.assertEqual(stats.normalize_words("twenty-five"), ["twenty", "five"])


class Wer(unittest.TestCase):
    def test_identical_ignores_case_and_punct(self):
        self.assertEqual(stats.wer("Turn the lights on.", "turn the lights on"), 0.0)

    def test_insertion(self):
        self.assertAlmostEqual(stats.wer("the cat sat", "the cat sat down"), 1 / 3)

    def test_deletion_and_substitution(self):
        self.assertEqual(stats.wer("a b c", ""), 1.0)
        self.assertEqual(stats.wer("a b c", None), 1.0)
        self.assertAlmostEqual(stats.wer("a b c d", "a x c d"), 0.25)

    def test_can_exceed_one(self):
        self.assertAlmostEqual(stats.wer("hi there", "oh hi there my friend"), 1.5)

    def test_levenshtein_not_bag_of_words(self):
        # same words, wrong order: two substitutions
        self.assertAlmostEqual(stats.wer("one two three", "three two one"), 2 / 3)

    def test_empty_reference(self):
        with self.assertRaises(ValueError):
            stats.wer("", "anything")
        with self.assertRaises(ValueError):
            stats.wer("?!", "anything")

    def test_corpus(self):
        pairs = [("a b c d", "a b c d"), ("one two three four five six", "one two three four five"),
                 (None, "ignored"), ("skipped too", None), ("", "x")]
        # 1 edit over 10 reference words
        self.assertAlmostEqual(stats.corpus_wer(pairs), 0.1)

    def test_corpus_empty(self):
        self.assertIsNone(stats.corpus_wer([]))
        self.assertIsNone(stats.corpus_wer([(None, "x")]))


class Verdict(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(stats.P50_MAX_MS, 400.0)
        self.assertEqual(stats.P95_MAX_MS, 700.0)
        self.assertEqual(stats.WER_MAX, 0.10)

    def test_go(self):
        v = stats.verdict(312.0, 650.0, 0.042)
        self.assertTrue(v["go"])
        self.assertEqual([c["name"] for c in v["checks"]], ["p50 first audio", "p95 first audio", "ASR WER"])
        self.assertEqual([c["limit"] for c in v["checks"]], [400.0, 700.0, 0.1])
        self.assertEqual([c["value"] for c in v["checks"]], [312.0, 650.0, 0.042])
        self.assertTrue(all(c["ok"] for c in v["checks"]))
        for c in v["checks"]:
            self.assertEqual(set(c), {"name", "value", "limit", "ok"})

    def test_limits_inclusive(self):
        self.assertTrue(stats.verdict(400.0, 700.0, 0.10)["go"])

    def test_each_failure(self):
        v = stats.verdict(400.1, 650.0, 0.05)
        self.assertFalse(v["go"])
        self.assertEqual([c["ok"] for c in v["checks"]], [False, True, True])
        self.assertEqual([c["ok"] for c in stats.verdict(300, 701, 0.05)["checks"]], [True, False, True])
        self.assertEqual([c["ok"] for c in stats.verdict(300, 600, 0.1001)["checks"]], [True, True, False])

    def test_none_is_not_ok(self):
        v = stats.verdict(None, None, None)
        self.assertFalse(v["go"])
        self.assertEqual([c["ok"] for c in v["checks"]], [False, False, False])
        self.assertFalse(stats.verdict(300, 600, None)["go"])


if __name__ == "__main__":
    unittest.main()
