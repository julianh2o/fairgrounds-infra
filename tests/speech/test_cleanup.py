"""t3: old speech files deleted, CI trigger paths updated. Plan-owned: do not edit."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speechlib as S  # noqa: E402


class CleanupTest(unittest.TestCase):
    def test_old_files_deleted(self):
        for rel in ("templates/speech-guard.py.j2", "scripts/speech_bench.py"):
            self.assertFalse(os.path.exists(os.path.join(S.REPO, rel)), f"{rel} still exists")

    def test_speech_trigger_paths(self):
        entries = [s for s in S.load_yaml(S.TRIGGERS)["services"] if s.get("name") == "speech"]
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e.get("playbook"), "playbooks/services/deploy_speech.yaml")
        self.assertEqual(
            sorted(e.get("paths") or []),
            ["playbooks/services/deploy_speech.yaml", "templates/speech-compose.yml.j2"],
        )
        for rel in e["paths"]:
            self.assertTrue(os.path.exists(os.path.join(S.REPO, rel)), rel)

    def test_triggers_have_no_old_names(self):
        raw = S.read(S.TRIGGERS).lower()
        for word in ("speech-guard", "speech_bench", "speaches", "chatterbox"):
            self.assertNotIn(word, raw)

    def test_all_services_still_imports_speech_once(self):
        imports = [p.get("import_playbook") for p in S.load_yaml(S.ALL_SERVICES)]
        self.assertEqual(imports.count("services/deploy_speech.yaml"), 1)

    def test_playbook_no_longer_ships_the_guard(self):
        self.assertNotIn("speech-guard.py.j2", S.read(S.PLAYBOOK))


if __name__ == "__main__":
    unittest.main()
