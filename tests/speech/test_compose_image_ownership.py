"""t1 unit test: the image tag lives ONLY in the playbook var; the template only references it."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speechlib as S  # noqa: E402


class ImageOwnershipTest(unittest.TestCase):
    def test_pinned_tag_only_in_playbook(self):
        self.assertIn(S.PINNED_IMAGE, S.read(S.PLAYBOOK))
        self.assertNotIn(S.PINNED_IMAGE, S.read(S.COMPOSE))

    def test_template_references_the_var(self):
        raw = S.read(S.COMPOSE)
        self.assertIn("{{ speech_llama_image }}", raw)

    def test_rendered_image_matches_var(self):
        _, doc = S.render_compose()
        self.assertEqual(doc["services"]["lfm3"]["image"], S.play_vars()["speech_llama_image"])


if __name__ == "__main__":
    unittest.main()
