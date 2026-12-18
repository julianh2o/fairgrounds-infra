"""t4: config/services.yaml has one "Speech (LFM3)" entry; repo-wide sweep for the old stack. Plan-owned."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speechlib as S  # noqa: E402

EXPECTED = {
    "name": "Speech (LFM3)",
    "description": "LFM3-Audio-2B on ceto's GPU (llama.cpp: chat, /v1/realtime, /tts)",
    "url": "stt.julianverse.net",
    "type": "api",
    "group": "ai",
    "machine": "10.10.0.10",
    "port": 8000,
    "health_path": "/health",
}
OLD_WORDS = ("speaches", "chatterbox", "speech-guard", "speech_guard", "speech_bench", "tts.julianverse.net")


class ServicesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.services = S.load_yaml(S.SERVICES)["services"]

    def test_one_lfm3_entry_exact(self):
        hits = [s for s in self.services if s.get("name") == "Speech (LFM3)"]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0], EXPECTED)

    def test_old_entries_gone(self):
        names = [s.get("name") for s in self.services]
        self.assertNotIn("Speech to text", names)
        self.assertNotIn("Text to speech", names)
        self.assertEqual([s for s in self.services if s.get("url") == "tts.julianverse.net"], [])
        self.assertEqual([s for s in self.services if s.get("machine") == "10.10.0.10" and s.get("port") == 8004], [])
        self.assertEqual(len([s for s in self.services if s.get("url") == "stt.julianverse.net"]), 1)

    def test_services_yaml_has_no_old_words(self):
        raw = S.read(S.SERVICES).lower()
        for word in OLD_WORDS:
            self.assertNotIn(word, raw)


class SweepTest(unittest.TestCase):
    """No file in templates/, playbooks/, scripts/, config/ or the triggers names the old stack.

    The one exception is deploy_speech.yaml, whose removal task must name the old containers
    (tests/speech/test_playbook.py checks nothing else in it does).
    """

    ALLOWED = {os.path.join("playbooks", "services", "deploy_speech.yaml")}

    def test_sweep(self):
        files = [os.path.join(S.REPO, "playbook_triggers.yml")]
        for top in ("templates", "playbooks", "scripts", "config"):
            for root, _, names in os.walk(os.path.join(S.REPO, top)):
                files.extend(os.path.join(root, n) for n in names)
        offenders = []
        for path in files:
            rel = os.path.relpath(path, S.REPO)
            if rel in self.ALLOWED:
                continue
            try:
                raw = S.read(path).lower()
            except (UnicodeDecodeError, OSError):
                continue
            offenders.extend(f"{rel}: {w}" for w in OLD_WORDS if w in raw)
        self.assertEqual(offenders, [])


if __name__ == "__main__":
    unittest.main()
