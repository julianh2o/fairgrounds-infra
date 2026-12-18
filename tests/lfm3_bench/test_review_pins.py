"""Review round 1 pins (plan-owned: do not edit). Each test names the finding id it pins."""
import json
import os
import subprocess
import sys
import tempfile
import shutil
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import fakes  # noqa: E402

SCRIPT = os.path.join(REPO, "scripts", "lfm3_bench.py")


class Pins(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.http = fakes.FakeHTTP().start()
        self.addCleanup(self.http.stop)
        self.ws = fakes.FakeWS(fakes.realtime(text="Okay, done.")).start()
        self.addCleanup(self.ws.stop)

    def run_cli(self, *args, env=None):
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=self.tmp, capture_output=True, text=True,
                              timeout=90, env=env or dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def bench(self, *extra):
        return self.run_cli("--base", self.http.url, "--ws", self.ws.url, "--out", os.path.join(self.tmp, "out"),
                            "--limit", "2", "--no-pace", "--no-probe", *extra)

    def test_asr_failure_keeps_latency(self):
        """asr-failure-drops-latency: an ASR error must not throw away the clip's realtime measurements."""
        self.http.asr_status = 500
        jpath = os.path.join(self.tmp, "r.json")
        r = self.bench("--json", jpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(jpath) as f:
            doc = json.load(f)
        self.assertEqual(doc["summary"]["first_audio_ms"]["n"], 2, r.stdout)
        for c in doc["clips"]:
            self.assertIsNotNone(c["first_audio_ms"])
            self.assertIsNone(c["asr_text"])
            self.assertIsNone(c["wer"])
        self.assertIn("HTTP 500", r.stderr)

    def test_empty_asr_scores_per_clip(self):
        """per-clip-wer-empty-asr: an empty transcript is a 100% miss per clip, like corpus_wer counts it."""
        self.http.asr_reply = ""
        jpath = os.path.join(self.tmp, "r.json")
        r = self.bench("--json", jpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(jpath) as f:
            doc = json.load(f)
        self.assertEqual(doc["summary"]["wer"], 1.0)
        self.assertEqual([c["wer"] for c in doc["clips"]], [1.0, 1.0])

    def test_json_parent_dir_created(self):
        """json-out-dir: --json into a not-yet-existing directory writes the file instead of crashing."""
        jpath = os.path.join(self.tmp, "results", "nested", "r.json")
        r = self.bench("--json", jpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(jpath))

    def test_dry_run_writes_no_bytecode(self):
        """dry-run-pycache: a plain `--dry-run` (no PYTHONDONTWRITEBYTECODE) leaves no __pycache__ in scripts/."""
        cache = os.path.join(REPO, "scripts", "lfm3bench", "__pycache__")
        if os.path.exists(cache):
            self.skipTest("a __pycache__ already exists; remove it to run this check")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        r = self.run_cli("--dry-run", "--no-probe", env=env)
        try:
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertFalse(os.path.exists(cache), "dry run created scripts/lfm3bench/__pycache__")
        finally:
            shutil.rmtree(cache, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
