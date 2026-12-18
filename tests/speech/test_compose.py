"""t1: templates/speech-compose.yml.j2 is one llama.cpp `lfm3` service. Plan-owned: do not edit."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speechlib as S  # noqa: E402


class ComposeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text, cls.doc = S.render_compose()
        cls.svc = (cls.doc.get("services") or {}).get("lfm3") or {}
        cls.argv = S.tokens(cls.svc.get("command"))

    def test_image_var_pinned_in_playbook(self):
        self.assertEqual(S.play_vars().get("speech_llama_image"), S.PINNED_IMAGE)

    def test_template_uses_the_var(self):
        self.assertIn("speech_llama_image", S.read(S.COMPOSE))

    def test_project_name_kept(self):
        self.assertEqual(self.doc.get("name"), "speech")

    def test_exactly_one_service_lfm3(self):
        self.assertEqual(list(self.doc["services"].keys()), ["lfm3"])

    def test_image_pinned_build(self):
        image = self.svc.get("image", "")
        self.assertEqual(image, S.PINNED_IMAGE)
        m = re.fullmatch(r"ghcr\.io/ggml-org/llama\.cpp:server-cuda-b(\d+)", image)
        self.assertIsNotNone(m, image)
        self.assertGreaterEqual(int(m.group(1)), 11960)
        self.assertNotIn("latest", image)

    def test_container_basics(self):
        self.assertEqual(self.svc.get("container_name"), "lfm3")
        self.assertEqual(self.svc.get("restart"), "unless-stopped")
        self.assertEqual(self.svc.get("ports"), ["8000:8080"])
        self.assertEqual(str(self.svc.get("mem_limit")), "3g")

    def test_cache_env_and_volume(self):
        env = self.svc.get("environment")
        if isinstance(env, dict):
            self.assertEqual(env.get("LLAMA_CACHE"), "/models")
        else:
            self.assertIn("LLAMA_CACHE=/models", env or [])
        self.assertEqual(self.svc.get("volumes"), ["/opt/speech/models:/models"])

    def test_command_flags(self):
        a = self.argv
        self.assertEqual(S.flag_value(a, "-hf", "-hfr", "--hf-repo"), "LiquidAI/LFM3-Audio-2B-GGUF:Q8_0")
        self.assertEqual(S.flag_value(a, "--host"), "0.0.0.0")
        self.assertEqual(S.flag_value(a, "--port"), "8080")
        self.assertEqual(S.flag_value(a, "-ngl", "--gpu-layers", "--n-gpu-layers"), "99")
        self.assertEqual(S.flag_value(a, "-c", "--ctx-size"), "8192")
        self.assertEqual(S.flag_value(a, "--temp", "--temperature"), "0")
        self.assertEqual(S.flag_value(a, "-fa", "--flash-attn"), "on")
        self.assertNotIn("--no-mmproj", a)

    def test_every_flag_exists_in_server_help(self):
        help_text = S.read(S.HELP)
        flags = [t for t in self.argv if t.startswith("-") and not re.fullmatch(r"-?\d+(\.\d+)?", t)]
        self.assertTrue(flags, "command has no flags")
        for flag in flags:
            pat = r"(^|[\s,])" + re.escape(flag) + r"([\s,=\[]|$)"
            self.assertRegex(help_text, re.compile(pat, re.M), f"{flag} is not in llama-server --help (b12033)")

    def test_gpu_reservation(self):
        devices = self.svc["deploy"]["resources"]["reservations"]["devices"]
        self.assertEqual(devices, [{"driver": "nvidia", "count": "all", "capabilities": ["gpu"]}])

    def test_healthcheck(self):
        hc = self.svc.get("healthcheck") or {}
        test = hc.get("test")
        joined = " ".join(test) if isinstance(test, list) else str(test)
        self.assertIn("http://localhost:8080/health", joined)
        self.assertEqual(hc.get("start_period"), "900s")

    def test_no_old_stack(self):
        for raw in (self.text.lower(), S.read(S.COMPOSE).lower()):
            for word in ("speaches", "chatterbox", "guard", "hostvars"):
                self.assertNotIn(word, raw)


if __name__ == "__main__":
    unittest.main()
