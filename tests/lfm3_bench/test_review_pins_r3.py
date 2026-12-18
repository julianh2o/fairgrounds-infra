"""Review round 3 pins (plan-owned: do not edit). Each test names the finding id it pins."""
import itertools
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import fakes  # noqa: E402

SCRIPT = os.path.join(REPO, "scripts", "lfm3_bench.py")


def first_then(first, rest):
    """Handler: the first connection gets `first`, every later one gets `rest`."""
    count = itertools.count()

    def handler(conn):
        return (first if next(count) == 0 else rest)(conn)
    return handler


class PartialDataGo(unittest.TestCase):
    """partial-data-go: GO must not be printed when only some clips actually produced audio."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.http = fakes.FakeHTTP().start()
        self.addCleanup(self.http.stop)

    def bench(self, handler):
        ws = fakes.FakeWS(handler).start()
        self.addCleanup(ws.stop)
        return subprocess.run(
            [sys.executable, SCRIPT, "--base", self.http.url, "--ws", ws.url,
             "--out", os.path.join(self.tmp, "out"), "--limit", "4", "--no-pace", "--no-probe"],
            cwd=self.tmp, capture_output=True, text=True, timeout=90,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def verdict_line(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith("Verdict:")]
        self.assertEqual(len(lines), 1, r.stdout)
        return lines[0]

    def test_errored_clips_block_go(self):
        """1 clip answers fast, 3 clips fail the turn: the bench measured 1/4 clips, so no GO."""
        good = fakes.realtime(text="Okay, done.")
        bad = fakes.realtime(error_on_create="boom")
        line = self.verdict_line(self.bench(first_then(good, bad)))
        self.assertTrue(line.startswith("Verdict: SCRAP"), line)

    def test_silent_replies_block_go(self):
        """1 clip answers with audio, 3 reply text-only (no audio bytes): no GO, and not '0 errors' silently."""
        good = fakes.realtime(text="Okay, done.")
        silent = fakes.realtime(text="Okay, done.", no_audio=True)
        line = self.verdict_line(self.bench(first_then(good, silent)))
        self.assertTrue(line.startswith("Verdict: SCRAP"), line)


if __name__ == "__main__":
    unittest.main()
