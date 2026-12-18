"""t6: VRAM / container RSS probes (parsers and ssh commands; no real ssh). Plan-owned: do not edit."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import probes  # noqa: E402


class Commands(unittest.TestCase):
    def test_remote_strings(self):
        self.assertEqual(probes.VRAM_REMOTE, "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits")
        self.assertEqual(probes.rss_remote(), "sudo -n docker stats --no-stream --format '{{.MemUsage}}' lfm3")
        self.assertEqual(probes.rss_remote("other"), "sudo -n docker stats --no-stream --format '{{.MemUsage}}' other")

    def test_ssh_cmd(self):
        self.assertEqual(probes.ssh_cmd("ansible@10.10.0.10", probes.VRAM_REMOTE, "/r/ssh.config"),
                         ["ssh", "-F", "/r/ssh.config", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                          "ansible@10.10.0.10", probes.VRAM_REMOTE])
        self.assertEqual(probes.ssh_cmd("ceto", "true"),
                         ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "ceto", "true"])


class Parsers(unittest.TestCase):
    def test_nvidia_smi(self):
        self.assertEqual(probes.parse_nvidia_smi("2345\n"), 2345)
        self.assertEqual(probes.parse_nvidia_smi("2345\n100\n"), 2445)
        self.assertEqual(probes.parse_nvidia_smi("  7 \n\n"), 7)

    def test_nvidia_smi_bad(self):
        for bad in ("", "\n", "N/A\n", "12.5\n", "NVIDIA-SMI has failed"):
            with self.assertRaises(ValueError, msg=bad):
                probes.parse_nvidia_smi(bad)

    def test_docker_mem(self):
        self.assertAlmostEqual(probes.parse_docker_mem("1.5GiB / 3GiB"), 1536.0)
        self.assertAlmostEqual(probes.parse_docker_mem("512MiB / 3GiB"), 512.0)
        self.assertAlmostEqual(probes.parse_docker_mem("2048KiB / 3GiB"), 2.0)
        self.assertAlmostEqual(probes.parse_docker_mem("1048576B / 3GiB"), 1.0)
        self.assertAlmostEqual(probes.parse_docker_mem("1.5GB / 3GB"), 1.5e9 / 1048576)
        self.assertAlmostEqual(probes.parse_docker_mem("100MB / 3GB"), 1e8 / 1048576)
        self.assertAlmostEqual(probes.parse_docker_mem("1000kB / 3GB"), 1e6 / 1048576)
        self.assertAlmostEqual(probes.parse_docker_mem("1TiB / 2TiB"), 1048576.0)
        self.assertAlmostEqual(probes.parse_docker_mem("  812.3MiB / 3GiB\n"), 812.3)

    def test_docker_mem_bad(self):
        for bad in ("", "--", "lots / 3GiB", "12 parsecs / 3GiB"):
            with self.assertRaises(ValueError, msg=bad):
                probes.parse_docker_mem(bad)


class Probe(unittest.TestCase):
    def test_both(self):
        calls = []

        def run(cmd):
            calls.append(cmd)
            return "2345\n" if "nvidia-smi" in cmd[-1] else "1.5GiB / 3GiB\n"
        out = probes.probe("ansible@10.10.0.10", ssh_config="/r/ssh.config", run=run)
        self.assertEqual(out, {"vram_mib": 2345, "rss_mib": 1536.0, "errors": []})
        self.assertEqual(calls, [probes.ssh_cmd("ansible@10.10.0.10", probes.VRAM_REMOTE, "/r/ssh.config"),
                                 probes.ssh_cmd("ansible@10.10.0.10", probes.rss_remote("lfm3"), "/r/ssh.config")])

    def test_container_name(self):
        calls = []

        def run(cmd):
            calls.append(cmd)
            return "1\n" if "nvidia" in cmd[-1] else "1MiB / 2MiB"
        out = probes.probe("h", container="speechy", run=run)
        self.assertEqual(out, {"vram_mib": 1, "rss_mib": 1.0, "errors": []})
        self.assertEqual(calls[1][-1], probes.rss_remote("speechy"))

    def test_failures_recorded_not_raised(self):
        def run(cmd):
            if "nvidia-smi" in cmd[-1]:
                raise RuntimeError("ssh: connect to host 10.10.0.10 port 22: No route to host")
            return "garbage"
        out = probes.probe("h", run=run)
        self.assertIsNone(out["vram_mib"])
        self.assertIsNone(out["rss_mib"])
        self.assertEqual(len(out["errors"]), 2)
        self.assertTrue(all(isinstance(e, str) and e for e in out["errors"]))
        self.assertIn("No route to host", out["errors"][0])

    def test_partial(self):
        out = probes.probe("h", run=lambda c: "100\n" if "nvidia" in c[-1] else "")
        self.assertEqual(out["vram_mib"], 100)
        self.assertIsNone(out["rss_mib"])
        self.assertEqual(len(out["errors"]), 1)


if __name__ == "__main__":
    unittest.main()
