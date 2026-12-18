"""My own edge tests for the per-clip WER guard (per-clip-wer-empty-asr, round 2)."""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(REPO, "scripts")]
import lfm3_bench as bench  # noqa: E402


def _args(no_asr=False):
    return types.SimpleNamespace(no_asr=no_asr, base="http://127.0.0.1:1", ws="ws://127.0.0.1:1/x",
                                 no_pace=True)


class WerGuard(unittest.TestCase):
    def setUp(self):
        # Patch out I/O: run_turn and read_wav are stubbed, only the WER guard runs.
        self._asr = bench.remote.asr
        self._turn = bench.realtime.run_turn
        self._read = bench.audio.read_wav
        self.addCleanup(lambda: setattr(bench.remote, "asr", self._asr))
        self.addCleanup(lambda: setattr(bench.realtime, "run_turn", self._turn))
        self.addCleanup(lambda: setattr(bench.audio, "read_wav", self._read))
        bench.realtime.run_turn = lambda *a, **k: {"first_audio_ms": 1.0, "reply_audio_s": 0.1,
                                                   "reply_words": 1, "reply_text": "ok"}
        bench.audio.read_wav = lambda b: ([0.0] * 16, 16000)

    def _run(self, text, asr_reply, no_asr=False):
        bench.remote.asr = lambda base, wav, **k: asr_reply
        clip = {"id": "tts-01", "source": "tts", "text": text, "wav": __file__, "cached": True}
        return bench.run_one_clip(_args(no_asr), clip)

    def test_empty_asr_scores_1_0(self):
        rec = self._run("turn the porch light on", "")
        self.assertIsNone(rec["error"])
        self.assertEqual(rec["asr_text"], "")
        self.assertEqual(rec["wer"], 1.0)

    def test_punctuation_only_reference_stays_none(self):
        rec = self._run("...!!!", "some words")
        self.assertIsNone(rec["error"])
        self.assertIsNone(rec["wer"])

    def test_normal_wer_still_computed(self):
        rec = self._run("the cat sat", "the cat sat down")
        self.assertAlmostEqual(rec["wer"], 1.0 / 3.0)

    def test_no_asr_leaves_wer_none(self):
        rec = self._run("the cat sat", "", no_asr=True)
        self.assertIsNone(rec["asr_text"])
        self.assertIsNone(rec["wer"])


if __name__ == "__main__":
    unittest.main()
