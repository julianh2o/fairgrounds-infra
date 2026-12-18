"""t7: the 20 TTS lines, clip cache and --clips-dir loading. Plan-owned: do not edit."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import clips  # noqa: E402

KEYS = {"id", "text", "wav", "source", "cached"}


class Lines(unittest.TestCase):
    def test_twenty_short_distinct(self):
        self.assertEqual(len(clips.LINES), 20)
        self.assertEqual(len(set(clips.LINES)), 20)
        for line in clips.LINES:
            self.assertIsInstance(line, str)
            self.assertEqual(line, line.strip())
            self.assertTrue(3 <= len(line.split()) <= 20, line)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.out = os.path.join(self.tmp, "out")
        self.calls = []

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def tts(self, text):
        self.calls.append(text)
        return b"RIFF" + text.encode()

    def user_dir(self):
        d = os.path.join(self.tmp, "mine")
        os.makedirs(os.path.join(d, "nested"))
        for name, data in [("b.wav", b"RIFFb"), ("a.WAV", b"RIFFa"), ("c.wav", b"RIFFc"), ("notes.txt", b"x"),
                           ("song.mp3", b"ID3"), ("nested/d.wav", b"RIFFd")]:
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("  Hey Iris, what's the weather?\n")
        with open(os.path.join(d, "c.txt"), "w") as f:
            f.write("   \n")
        return d


class Plan(Base):
    def test_plan_touches_nothing(self):
        p = clips.plan_clips(self.out)
        self.assertEqual(len(p), 20)
        self.assertFalse(os.path.exists(self.out))
        first = p[0]
        self.assertEqual(set(first), KEYS)
        self.assertEqual(first, {"id": "tts-01", "text": clips.LINES[0], "source": "tts", "cached": False,
                                 "wav": os.path.join(self.out, "clips", "tts-01.wav")})
        self.assertEqual(p[19]["id"], "tts-20")

    def test_limit(self):
        self.assertEqual([c["id"] for c in clips.plan_clips(self.out, limit=3)], ["tts-01", "tts-02", "tts-03"])
        self.assertEqual(clips.plan_clips(self.out, limit=0), [])

    def test_cached_flag(self):
        os.makedirs(os.path.join(self.out, "clips"))
        with open(os.path.join(self.out, "clips", "tts-02.wav"), "wb") as f:
            f.write(b"RIFF")
        open(os.path.join(self.out, "clips", "tts-03.wav"), "wb").close()   # empty: not cached
        p = clips.plan_clips(self.out, limit=3)
        self.assertEqual([c["cached"] for c in p], [False, True, False])

    def test_user_clips(self):
        d = self.user_dir()
        p = clips.plan_clips(self.out, clips_dir=d, limit=2)
        self.assertEqual([c["id"] for c in p], ["tts-01", "tts-02", "user-a", "user-b", "user-c"])
        a, b, c = p[2:]
        self.assertEqual(a, {"id": "user-a", "text": "Hey Iris, what's the weather?", "source": "user",
                             "cached": True, "wav": os.path.join(d, "a.WAV")})
        self.assertIsNone(b["text"])     # no sidecar
        self.assertIsNone(c["text"])     # blank sidecar
        self.assertEqual(b["wav"], os.path.join(d, "b.wav"))

    def test_missing_clips_dir(self):
        with self.assertRaises(FileNotFoundError):
            clips.plan_clips(self.out, clips_dir=os.path.join(self.tmp, "nope"))


class Prepare(Base):
    def test_renders_and_caches(self):
        p = clips.prepare_clips(self.out, self.tts, limit=3)
        self.assertEqual(self.calls, clips.LINES[:3])
        self.assertEqual([c["cached"] for c in p], [False, False, False])
        for c in p:
            with open(c["wav"], "rb") as f:
                self.assertEqual(f.read(), b"RIFF" + c["text"].encode())
            with open(c["wav"][:-4] + ".txt") as f:
                self.assertEqual(f.read().strip(), c["text"])
        again = clips.prepare_clips(self.out, self.tts, limit=3)
        self.assertEqual(self.calls, clips.LINES[:3], "cached clips must not call tts again")
        self.assertEqual([c["cached"] for c in again], [True, True, True])

    def test_only_missing_rendered(self):
        clips.prepare_clips(self.out, self.tts, limit=1)
        self.calls.clear()
        clips.prepare_clips(self.out, self.tts, limit=3)
        self.assertEqual(self.calls, clips.LINES[1:3])

    def test_user_clips_never_rendered(self):
        d = self.user_dir()
        p = clips.prepare_clips(self.out, self.tts, clips_dir=d, limit=0)
        self.assertEqual(self.calls, [])
        self.assertEqual([c["id"] for c in p], ["user-a", "user-b", "user-c"])

    def test_tts_failure_propagates(self):
        def boom(text):
            raise RuntimeError("tts down")
        with self.assertRaisesRegex(RuntimeError, "tts down"):
            clips.prepare_clips(self.out, boom, limit=1)


if __name__ == "__main__":
    unittest.main()
