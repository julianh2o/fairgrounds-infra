"""t9: the CLI, scripts/lfm3_bench.py (dry run + a full run against scratch servers). Plan-owned: do not edit."""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import fakes  # noqa: E402

SCRIPT = os.path.join(REPO, "scripts", "lfm3_bench.py")
RECORD_KEYS = {"id", "source", "text", "first_audio_ms", "reply_audio_s", "reply_words", "reply_text", "asr_text",
               "wer", "error"}

SHIM = """#!/bin/sh
echo "$(basename "$0") $*" >> "{log}"
case "$*" in
  *nvidia-smi*) echo 2345 ;;
  *"docker stats"*) echo "1.5GiB / 3GiB" ;;
esac
"""


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "out")
        self.log = os.path.join(self.tmp, "shim.log")
        shims = os.path.join(self.tmp, "bin")
        os.makedirs(shims)
        for name in ("ssh", "docker", "nvidia-smi", "curl", "ansible-playbook"):
            p = os.path.join(shims, name)
            with open(p, "w") as f:
                f.write(SHIM.format(log=self.log))
            os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        self.env = dict(os.environ, PATH=shims + os.pathsep + os.environ.get("PATH", ""), PYTHONDONTWRITEBYTECODE="1")

    def run_cli(self, *args, timeout=90):
        return subprocess.run([sys.executable, SCRIPT, *args], cwd=self.tmp, env=self.env, capture_output=True,
                              text=True, timeout=timeout)

    def shim_calls(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().splitlines()


class DryRun(CliTest):
    def test_default_plan(self):
        r = self.run_cli("--dry-run", "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "DRY RUN: nothing will be sent")
        self.assertIn("clips: 20 (0 cached)", lines)
        for i in range(1, 21):
            self.assertIn("tts-%02d" % i, r.stdout)
        self.assertIn("http://10.10.0.10:8000", r.stdout)
        self.assertIn("ws://10.10.0.10:8000/v1/realtime", r.stdout)
        self.assertIn(self.out, r.stdout)
        self.assertIn("nvidia-smi", r.stdout)
        self.assertIn("docker stats", r.stdout)
        self.assertIn("ansible@10.10.0.10", r.stdout)
        self.assertFalse(os.path.exists(self.out), "dry run must not create the out dir")
        self.assertEqual(self.shim_calls(), [], "dry run must not run ssh/docker")
        self.assertEqual(sorted(os.listdir(self.tmp)), ["bin"], "dry run must not write files")

    def test_default_out_untouched(self):
        r = self.run_cli("--dry-run")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("tmp/lfm3-bench", r.stdout)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["bin"])

    def test_ws_derived_from_base(self):
        r = self.run_cli("--dry-run", "--base", "http://example.lan:9000", "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ws://example.lan:9000/v1/realtime", r.stdout)
        r = self.run_cli("--dry-run", "--base", "http://example.lan:9000", "--ws", "ws://other:1/rt",
                         "--out", self.out)
        self.assertIn("ws://other:1/rt", r.stdout)
        self.assertNotIn("ws://example.lan:9000/v1/realtime", r.stdout)

    def test_limit_cached_and_user_clips(self):
        os.makedirs(os.path.join(self.out, "clips"))
        with open(os.path.join(self.out, "clips", "tts-01.wav"), "wb") as f:
            f.write(fakes.make_wav(0.1))
        mine = os.path.join(self.tmp, "mine")
        os.makedirs(mine)
        for n in ("hello.wav", "bye.wav"):
            with open(os.path.join(mine, n), "wb") as f:
                f.write(fakes.make_wav(0.1))
        with open(os.path.join(mine, "hello.txt"), "w") as f:
            f.write("hello there")
        r = self.run_cli("--dry-run", "--out", self.out, "--limit", "3", "--clips-dir", mine)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("clips: 5 (3 cached)", r.stdout.splitlines())   # tts-01 cached + 2 user clips
        self.assertIn("user-hello", r.stdout)
        self.assertIn("user-bye", r.stdout)
        self.assertNotIn("tts-04", r.stdout)
        self.assertEqual(os.listdir(os.path.join(self.out, "clips")), ["tts-01.wav"])

    def test_no_probe(self):
        r = self.run_cli("--dry-run", "--out", self.out, "--no-probe")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("probes: skipped", r.stdout.splitlines())

    def test_missing_clips_dir(self):
        r = self.run_cli("--dry-run", "--out", self.out, "--clips-dir", os.path.join(self.tmp, "nope"))
        self.assertEqual(r.returncode, 2)
        self.assertIn("clips dir not found", r.stderr)
        self.assertFalse(os.path.exists(self.out))


class LiveRun(CliTest):
    def setUp(self):
        super().setUp()
        self.http = fakes.FakeHTTP().start()
        self.addCleanup(self.http.stop)

    def serve_ws(self, **kw):
        srv = fakes.FakeWS(fakes.realtime(**kw)).start()
        self.addCleanup(srv.stop)
        return srv

    def bench(self, ws_url, *extra):
        return self.run_cli("--base", self.http.url, "--ws", ws_url, "--out", self.out, "--limit", "2",
                            "--no-pace", "--ssh", "fake@ceto", *extra)

    def test_full_run_go(self):
        ws = self.serve_ws(text="Okay, done.")
        jpath = os.path.join(self.tmp, "r.json")
        r = self.bench(ws.url, "--json", jpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.strip().splitlines()
        self.assertIn("| metric | n | p50 | p95 | mean |", lines)
        self.assertIn("VRAM: 2345 MiB", lines)
        self.assertIn("container RSS: 1536 MiB", lines)
        self.assertIn("ASR WER: 0.0%", lines)
        self.assertTrue(lines[-1].startswith("Verdict: GO"), r.stdout)
        with open(jpath) as f:
            doc = json.load(f)
        self.assertEqual(set(doc), {"config", "summary", "probes", "clips"})
        self.assertEqual(doc["summary"]["clips"], 2)
        self.assertEqual(doc["summary"]["errors"], 0)
        self.assertEqual(doc["probes"]["vram_mib"], 2345)
        self.assertEqual([c["id"] for c in doc["clips"]], ["tts-01", "tts-02"])
        for c in doc["clips"]:
            self.assertEqual(set(c), RECORD_KEYS)
            self.assertEqual(c["wer"], 0.0)
            self.assertEqual(c["reply_words"], 2)
            self.assertIsNone(c["error"])
            self.assertEqual(c["asr_text"], c["text"])
        # two turns over the websocket, two TTS renders, two ASR calls
        self.assertEqual(len(ws.msgs("response.create")), 2)
        self.assertEqual(self.http.paths().count("/tts"), 2)
        self.assertEqual(self.http.paths().count("/v1/chat/completions"), 2)
        ssh = [c for c in self.shim_calls() if c.startswith("ssh ")]
        self.assertEqual(len(ssh), 2)
        self.assertTrue(all("-F %s" % os.path.join(REPO, "ssh.config") in c for c in ssh), ssh)
        self.assertTrue(all("fake@ceto" in c for c in ssh))
        self.assertTrue(os.path.exists(os.path.join(self.out, "clips", "tts-01.wav")))

        again = self.bench(ws.url)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.http.paths().count("/tts"), 2, "clips are cached in --out")

    def test_no_asr_no_probe(self):
        ws = self.serve_ws()
        r = self.bench(ws.url, "--no-asr", "--no-probe")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("/v1/chat/completions", self.http.paths())
        self.assertEqual(self.shim_calls(), [])
        lines = r.stdout.strip().splitlines()
        self.assertIn("ASR WER: n/a", lines)
        self.assertIn("VRAM: n/a", lines)
        self.assertTrue(lines[-1].startswith("Verdict: SCRAP"))

    def test_failing_turns_are_recorded(self):
        ws = self.serve_ws(error_on_create="model is busy")
        jpath = os.path.join(self.tmp, "r.json")
        r = self.bench(ws.url, "--no-probe", "--json", jpath)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("clips: 2 (2 errors)", r.stdout.splitlines())
        with open(jpath) as f:
            doc = json.load(f)
        self.assertTrue(all("model is busy" in c["error"] for c in doc["clips"]))

    def test_tts_failure_exits_1(self):
        self.http.tts_status = 500
        ws = self.serve_ws()
        r = self.bench(ws.url, "--no-probe")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(ws.msgs()), 0)


if __name__ == "__main__":
    unittest.main()
