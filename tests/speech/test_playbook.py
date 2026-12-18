"""t2: playbooks/services/deploy_speech.yaml deploys lfm3 and smoke-tests it. Plan-owned: do not edit."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import speechlib as S  # noqa: E402

ORIGINAL_PRE_TASKS = [
    "Check nvidia-container-toolkit is installed",
    "Read daemon.json before",
    "Register the nvidia runtime with Docker",
    "Read daemon.json after",
    "Restart Docker because daemon.json changed (Immich and NOMAD bounce)",
    "Check a container can see the GPU",
]
DOCKER_CONTAINER = ("community.docker.docker_container", "docker_container")
URI = ("ansible.builtin.uri", "uri")


def removal_tasks(tasks):
    return [t for t in tasks if S.module_of(t)[0] in DOCKER_CONTAINER]


def removed_names(task):
    """Container names a docker_container task removes (literal name or loop items)."""
    _, args = S.module_of(task)
    name = str(args.get("name", ""))
    items = task.get("loop", task.get("with_items"))
    if items is not None and "item" in name:
        return [str(i) for i in items]
    return [name]


class PlaybookTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.play = S.play()
        cls.pre = cls.play.get("pre_tasks") or []
        cls.post = cls.play.get("post_tasks") or []

    def test_host_and_vars(self):
        self.assertEqual(self.play.get("hosts"), "ceto")
        v = self.play.get("vars") or {}
        self.assertEqual(v.get("speech_llama_image"), S.PINNED_IMAGE)
        self.assertNotIn("speech_stt_model", v)
        self.assertIn("speech_cuda_smoke_image", v)

    def test_original_pre_tasks_kept_in_order(self):
        names = [t.get("name") for t in self.pre]
        self.assertEqual(names[: len(ORIGINAL_PRE_TASKS)], ORIGINAL_PRE_TASKS)

    def test_old_containers_removed_before_role(self):
        tasks = removal_tasks(self.pre)
        self.assertTrue(tasks, "no community.docker.docker_container task in pre_tasks")
        names = []
        for t in tasks:
            _, args = S.module_of(t)
            self.assertEqual(args.get("state"), "absent", t)
            names.extend(removed_names(t))
        self.assertEqual(sorted(names), sorted(S.OLD_NAMES))
        for section in ("tasks", "post_tasks"):
            self.assertFalse(removal_tasks(self.play.get(section) or []), f"removal belongs in pre_tasks, not {section}")

    def test_role_vars(self):
        roles = self.play.get("roles") or []
        self.assertEqual(len(roles), 1)
        role = roles[0]
        self.assertEqual(role.get("role"), "docker_service")
        v = role.get("vars") or {}
        self.assertEqual(v.get("service_name"), "speech")
        self.assertEqual(v.get("compose_template"), "speech-compose.yml.j2")
        dirs = [d.get("path") if isinstance(d, dict) else d for d in v.get("service_directories") or []]
        self.assertEqual(dirs, ["models"])
        self.assertNotIn("config_files", v)
        self.assertEqual(v.get("docker_compose_state"), "present")

    def _uri_tasks(self):
        return [(i, t) for i, t in enumerate(self.post) if S.module_of(t)[0] in URI]

    def _health(self):
        for i, t in self._uri_tasks():
            if S.module_of(t)[1].get("url") == "http://127.0.0.1:8000/health":
                return i, t
        self.fail("no uri post_task for http://127.0.0.1:8000/health")

    def _chat(self):
        for i, t in self._uri_tasks():
            if S.module_of(t)[1].get("url") == "http://127.0.0.1:8000/v1/chat/completions":
                return i, t
        self.fail("no uri post_task for http://127.0.0.1:8000/v1/chat/completions")

    def test_health_wait(self):
        _, t = self._health()
        args = S.module_of(t)[1]
        self.assertIn(args.get("status_code", 200), (200, [200], "200"))
        self.assertIn("until", t)
        self.assertIn("register", t)
        retries, delay = int(t.get("retries", 0)), int(t.get("delay", 5))
        self.assertGreaterEqual(retries * delay, 900, "must keep trying for at least 15 minutes")

    def test_chat_smoke(self):
        hi, _ = self._health()
        ci, t = self._chat()
        self.assertGreater(ci, hi, "chat smoke must run after the health wait")
        args = S.module_of(t)[1]
        self.assertEqual(str(args.get("method", "")).upper(), "POST")
        self.assertEqual(args.get("body_format"), "json")
        self.assertIn("Say hello in five words.", json.dumps(args.get("body")))
        reg = t.get("register")
        self.assertTrue(reg, "chat smoke must register its result")
        checks = [str(t.get("failed_when", ""))]
        for later in self.post[ci + 1:]:
            mod, margs = S.module_of(later)
            if mod in ("ansible.builtin.assert", "assert"):
                checks.append(json.dumps(margs.get("that")))
        self.assertTrue(
            any(reg in c and "content" in c for c in checks),
            "non-empty content must be checked (failed_when on the task, or an assert after it)",
        )

    def test_no_old_stack_outside_removal(self):
        play = dict(self.play)
        play["pre_tasks"] = [t for t in self.pre if t not in removal_tasks(self.pre)]
        blob = json.dumps(play).lower()
        for word in ("speaches", "chatterbox", "guard", "speech_stt_model"):
            self.assertNotIn(word, blob)


if __name__ == "__main__":
    unittest.main()
