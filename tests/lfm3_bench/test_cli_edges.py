"""My own edge tests for the t9 CLI (derive_ws, exit codes). Not plan-owned."""
import contextlib
import io
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, "scripts")]
import lfm3_bench  # noqa: E402


class DeriveWs(unittest.TestCase):
    def test_http_to_ws(self):
        self.assertEqual(lfm3_bench.derive_ws("http://h:8000"), "ws://h:8000/v1/realtime")

    def test_https_to_wss(self):
        self.assertEqual(lfm3_bench.derive_ws("https://h"), "wss://h/v1/realtime")

    def test_trailing_slash_stripped(self):
        self.assertEqual(lfm3_bench.derive_ws("http://h:8000/"), "ws://h:8000/v1/realtime")

    def test_other_scheme_untouched(self):
        self.assertEqual(lfm3_bench.derive_ws("grpc://h:1"), "grpc://h:1/v1/realtime")


class ExitCodes(unittest.TestCase):
    def test_missing_clips_dir_exit_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = lfm3_bench.main(["--dry-run", "--clips-dir", "/no/such/dir-xyz"])
        self.assertEqual(code, 2)
        self.assertIn("clips dir not found: /no/such/dir-xyz", err.getvalue())

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "out")
            err, stdout = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(stdout):
                code = lfm3_bench.main(["--dry-run", "--out", out])
            self.assertEqual(code, 0)
            self.assertFalse(os.path.exists(out))
            self.assertEqual(stdout.getvalue().splitlines()[0], "DRY RUN: nothing will be sent")

    def test_explicit_ws_beats_derivation(self):
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(stdout):
                code = lfm3_bench.main(["--dry-run", "--base", "http://a:1", "--ws", "ws://b:2/x",
                                        "--out", os.path.join(tmp, "o")])
        self.assertEqual(code, 0)
        self.assertIn("ws: ws://b:2/x", stdout.getvalue())
        self.assertNotIn("ws://a:1", stdout.getvalue())

    def test_no_probe_line(self):
        stdout = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(stdout):
                lfm3_bench.main(["--dry-run", "--no-probe", "--out", os.path.join(tmp, "o")])
        self.assertIn("probes: skipped", stdout.getvalue().splitlines())


if __name__ == "__main__":
    unittest.main()
