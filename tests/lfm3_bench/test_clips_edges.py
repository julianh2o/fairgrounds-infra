"""t7 edge cases for clips.py (my own tests, not plan-owned)."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import clips  # noqa: E402


class Lines(unittest.TestCase):
    def test_lines_are_plain_sentences(self):
        for line in clips.LINES:
            self.assertTrue(line, "empty line")
            self.assertNotIn("\n", line)
            self.assertNotIn("  ", line)
            self.assertEqual(line, line.strip())


class PlanEdges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def test_limit_larger_than_lines(self):
        self.assertEqual(len(clips.plan_clips(self.out, limit=999)), 20)

    def test_limit_follows_slice_semantics(self):
        # contract: LINES[:limit], so negative limits follow Python slicing
        self.assertEqual([c["id"] for c in clips.plan_clips(self.out, limit=-1)],
                         [f"tts-{i:02d}" for i in range(1, 20)])

    def test_clips_dir_is_a_file(self):
        path = os.path.join(self.tmp, "plain.txt")
        with open(path, "w") as f:
            f.write("not a dir")
        with self.assertRaises(FileNotFoundError):
            clips.plan_clips(self.out, clips_dir=path)

    def test_empty_clips_dir_ok(self):
        d = os.path.join(self.tmp, "empty")
        os.makedirs(d)
        self.assertEqual(clips.plan_clips(self.out, clips_dir=d, limit=0), [])

    def test_directories_named_wav_are_skipped(self):
        d = os.path.join(self.tmp, "mine")
        os.makedirs(os.path.join(d, "fake.WAV"))
        p = clips.plan_clips(self.out, clips_dir=d, limit=0)
        self.assertEqual(p, [])

    def test_plan_does_not_create_out_dir(self):
        clips.plan_clips(self.out, limit=5)
        self.assertFalse(os.path.exists(self.out))


class PrepareEdges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "out")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def test_nothing_rendered_for_limit_zero(self):
        def boom(text):
            raise AssertionError("tts_fn must not be called")
        p = clips.prepare_clips(self.out, boom, limit=0)
        self.assertEqual(p, [])
        self.assertFalse(os.path.exists(self.out))

    def test_second_run_after_partial_write_is_consistent(self):
        calls = []
        clips.prepare_clips(self.out, lambda t: calls.append(t) or b"RIFFx", limit=2)
        self.assertEqual(calls, clips.LINES[:2])
        p = clips.prepare_clips(self.out, lambda t: calls.append(t) or b"RIFFx", limit=2)
        self.assertEqual(calls, clips.LINES[:2])
        self.assertEqual([c["cached"] for c in p], [True, True])
        # sidecar round-trips the exact line
        with open(os.path.join(self.out, "clips", "tts-01.txt")) as f:
            self.assertEqual(f.read(), clips.LINES[0])


if __name__ == "__main__":
    unittest.main()
