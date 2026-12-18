"""t6 extra edge cases for probes.py (my own tests, not plan-owned)."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import probes  # noqa: E402


class ParseEdges(unittest.TestCase):
    def test_nvidia_smi_negative_and_signed(self):
        self.assertEqual(probes.parse_nvidia_smi("+7\n"), 7)
        self.assertEqual(probes.parse_nvidia_smi("-3\n10\n"), 7)

    def test_nvidia_smi_hex_and_spaces_rejected(self):
        for bad in ("0x10", "1 2", "1e3"):
            with self.assertRaises(ValueError, msg=bad):
                probes.parse_nvidia_smi(bad + "\n")

    def test_docker_mem_tb_unit(self):
        self.assertAlmostEqual(probes.parse_docker_mem("2TB / 4TB"), 2e12 / 1048576)

    def test_docker_mem_unknown_unit(self):
        for bad in ("5 PB / 9 PB", "3GiBx / 9GiB", "MiB / 3GiB", " / 3GiB"):
            with self.assertRaises(ValueError, msg=bad):
                probes.parse_docker_mem(bad)

    def test_docker_mem_no_separator_takes_whole_string(self):
        # no " / " present: the head is the whole string, still parseable
        self.assertAlmostEqual(probes.parse_docker_mem("256MiB"), 256.0)


class SshCmdEdges(unittest.TestCase):
    def test_no_ssh_config_has_no_dash_F(self):
        cmd = probes.ssh_cmd("h", "true")
        self.assertNotIn("-F", cmd)
        self.assertEqual(cmd[0], "ssh")
        self.assertEqual(cmd[-2:], ["h", "true"])


class ProbeEdges(unittest.TestCase):
    def test_parse_failure_after_successful_run(self):
        def run(cmd):
            return "N/A\n" if "nvidia" in cmd[-1] else "8MiB / 9MiB"
        out = probes.probe("h", run=run)
        self.assertIsNone(out["vram_mib"])
        self.assertEqual(out["rss_mib"], 8.0)
        self.assertEqual(len(out["errors"]), 1)

    def test_default_run_is_used_when_none(self):
        # a probe with run=None must not raise even though ssh surely fails here
        # (BatchMode + ConnectTimeout keeps it fast only if a host exists; to stay
        # offline we monkeypatch subprocess.run).
        import subprocess as sp
        orig = sp.run
        try:
            def fake_run(cmd, **kw):
                raise FileNotFoundError("ssh not available")
            sp.run = fake_run
            out = probes.probe("h")
        finally:
            sp.run = orig
        self.assertIsNone(out["vram_mib"])
        self.assertEqual(len(out["errors"]), 2)


if __name__ == "__main__":
    unittest.main()
