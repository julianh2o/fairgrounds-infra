#!/usr/bin/env python3
"""Tests for files/kvasir-profile against the real profiles in config/kvasir-profiles/.

Runs anywhere with python3 + PyYAML: kvasir's files are faked under a temp root (KVASIR_ROOT), the
STRATA_SERVE_FLAGS table is the v0.2.28 snapshot next to this file. No services, no ssh.
  python3 tests/kvasir-profiles/test_kvasir_profile.py
"""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True  # files/kvasir-profile has no .py suffix; keep its pyc out of the repo
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
PROFILES = os.path.join(REPO, "config", "kvasir-profiles")
FLAGS = os.path.join(HERE, "serve-flags-v0.2.28.json")
BAD = os.path.join(HERE, "bad-qwen4.yaml")


def load_kp():
    loader = importlib.machinery.SourceFileLoader("kvasir_profile", os.path.join(REPO, "files", "kvasir-profile"))
    spec = importlib.util.spec_from_loader("kvasir_profile", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


kp = load_kp()
REAL = sorted(os.path.join(PROFILES, f) for f in os.listdir(PROFILES) if f.endswith(".yaml"))


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = kp.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


class FakeKvasir(unittest.TestCase):
    """A temp root holding every file the real profiles point at."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        kp.ROOT = self.root
        kp.PROFILE_DIR = PROFILES
        wanted = []
        for path in REAL:
            p = kp.load_file(path)
            s = p.get("strata")
            if s:
                files = [s["model"], s["tokenizer"]] + [x for x in (kp.path_of(a) for a in s["args"]) if x] + list(kp.walk_paths(s["extra"]))
                wanted.extend(files)
                if s["exe"].startswith("/"):
                    self.touch(s["exe"], exe=True)
            for m in (p.get("ollama") or {}).get("models", []):
                name, _, tag = m.partition(":")
                self.touch(os.path.join(kp.OLLAMA_MODELS, "manifests", "registry.ollama.ai", "library", name, tag))
        for f in sorted(set(wanted), key=len, reverse=True):  # deepest first: a dir arg (--pack) holds other profiles' paths
            self.touch(f)
        os.makedirs(self.root + os.path.join(kp.STRATA_COMPONENTS, "shapes", "q4_lite"), exist_ok=True)
        os.makedirs(self.root + os.path.join(kp.STRATA_COMPONENTS, "shapes", "hy4"), exist_ok=True)

    def tearDown(self):
        kp.ROOT = ""
        self.tmp.cleanup()

    def touch(self, path, exe=False):
        full = self.root + path
        os.makedirs(os.path.dirname(full), exist_ok=True)
        if not os.path.exists(full):
            open(full, "w").close()
        if exe:
            os.chmod(full, os.stat(full).st_mode | stat.S_IXUSR)


class TestRealProfiles(FakeKvasir):
    def test_the_premade_profiles_validate(self):
        self.assertEqual(sorted(os.path.basename(p)[:-5] for p in REAL), ["chat-flash", "chat-hy4", "chat-hy4-gguf", "chat-hy4-gguf-rp", "chat-hy4-rp", "chat-qwen4", "chat-qwen4-rp", "render", "vision"])
        rc, out, _ = run("validate", "--flags-json", FLAGS, *REAL)
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("ok   "), 9, out)

    def test_the_bad_profile_fails_loudly(self):
        rc, out, _ = run("validate", "--flags-json", FLAGS, BAD)
        self.assertEqual(rc, 1)
        self.assertIn("--vram-reserve-mib isn't a strata-q4-lite --serve flag", out)
        self.assertIn("missing file: /opt/strata/data/models/qwen4-35b-a3b/Qwen4-35B-A3B-PLE-Q6_K.gguf", out)

    def test_one_bad_file_fails_the_whole_set(self):
        rc, out, _ = run("validate", "--flags-json", FLAGS, *REAL, BAD)
        self.assertEqual(rc, 1)
        self.assertIn("1 of 10 profile(s) failed", out)

    def test_missing_files_and_engine(self):
        os.remove(self.root + "/opt/strata/data/packs/qwen4-35b-a3b-balanced/tokenizer")
        os.rmdir(self.root + os.path.join(kp.STRATA_COMPONENTS, "shapes", "q4_lite"))
        rc, out, _ = run("validate", "--flags-json", FLAGS, os.path.join(PROFILES, "chat-qwen4.yaml"))
        self.assertEqual(rc, 1)
        self.assertIn("component not installed", out)
        self.assertIn("missing file: /opt/strata/data/packs/qwen4-35b-a3b-balanced/tokenizer", out)

    def test_unpulled_ollama_model(self):
        os.remove(self.root + os.path.join(kp.OLLAMA_MODELS, "manifests/registry.ollama.ai/library/qwen3-vl/8b-instruct"))
        rc, out, _ = run("validate", "--flags-json", FLAGS, os.path.join(PROFILES, "vision.yaml"))
        self.assertEqual(rc, 1)
        self.assertIn("ollama model qwen3-vl:8b-instruct isn't pulled", out)

    def test_render_qwen4_matches_setups_run_config(self):
        cfg = kp.render(kp.load("chat-qwen4"))
        self.assertEqual(cfg["exe"], "component:strata-q4-lite/strata-q4-lite")
        self.assertEqual(cfg["args"], ["--model", "/opt/strata/data/models/qwen4-35b-a3b/Qwen4-35B-A3B-Balanced.strata",
                                       "--ple-gguf", "/opt/strata/data/models/qwen4-35b-a3b/Qwen4-35B-A3B-PLE-Q8_0.gguf",
                                       "--max-ctx", "196608", "--kv", "int8"])
        self.assertEqual(cfg["model_name"], "qwen4-35b-a3b-balanced")
        self.assertEqual(cfg["arch"], "qwen4exp_q4_lite")
        self.assertEqual(cfg["port"], 8080)
        for k, v in {"qwen4_mtp": "/opt/strata/data/models/qwen4-35b-a3b/Qwen4-35B-A3B-MTP.strata", "qwen4_mtp_mode": "on",
                     "thinking": "on", "effort": "high", "drafting": "off", "cwd": "/opt/strata/src/terminal"}.items():
            self.assertEqual(cfg[k], v, k)
        self.assertIn("LimitMEMLOCK=infinity", kp.dropin(kp.load("chat-qwen4")))

    def test_render_flash_puts_native_first(self):
        cfg = kp.render(kp.load("chat-flash"))
        self.assertEqual(cfg["args"][:2], ["--native", "/opt/strata/data/models/unsloth-UD-Q4_K_XL/Qwen3.8-Flash-Next-UD-Q4_K_XL-00001-of-00004.gguf"])
        self.assertIn("--kv-grow", cfg["args"])
        self.assertEqual(cfg["env"], {"STRATA_HC_Q8": "1", "STRATA_ROUTE_TAIL_SKIP": "0"})
        self.assertEqual(cfg["model_name"], "qwen3.8-flash-next-unsloth-ud-q4_k_xl")
        self.assertEqual(cfg["cwd"], "/opt/strata/src")

    def test_list_is_names_and_labels(self):
        rc, out, _ = run("list")
        self.assertEqual(rc, 0)
        d = json.loads(out)
        by = {p["name"]: p for p in d["profiles"]}
        self.assertEqual(sorted(by), ["chat-flash", "chat-hy4", "chat-hy4-gguf", "chat-hy4-gguf-rp", "chat-hy4-rp", "chat-qwen4", "chat-qwen4-rp", "render", "vision"])
        self.assertEqual(by["chat-qwen4"]["strata"]["served_name"], "qwen4-35b-a3b-balanced")
        self.assertIs(by["chat-qwen4"]["comfy"], False)
        self.assertIs(by["render"]["strata"], False)
        self.assertIsNone(by["vision"]["comfy"], "left out = left alone")
        self.assertEqual(by["vision"]["ollama"]["models"], ["qwen3-vl:8b-instruct"])
        self.assertEqual(by["chat-qwen4"]["expect"]["vram_gib"], 23.1)


class TestCustomTemplate(FakeKvasir):
    """chat-qwen4-rp: same engine as chat-qwen4, its own tokenizer dir (deploy_kvasir_profiles.yaml builds it)."""

    TEMPLATE = os.path.join(os.path.dirname(PROFILES), "..", "files", "strata-templates", "qwen4-jailbreak", "chat_template.jinja")

    def test_only_the_tokenizer_differs(self):
        base, rp = kp.render(kp.load("chat-qwen4")), kp.render(kp.load("chat-qwen4-rp"))
        self.assertEqual(rp["tokenizer"], "/opt/strata/data/packs/qwen4-35b-a3b-balanced-rp/tokenizer")
        for k in set(base) | set(rp):
            if k not in ("tokenizer", "log"):
                self.assertEqual(base.get(k), rp.get(k), k)

    def test_template_keeps_what_strata_sniffs(self):
        # serve picks the Qwen4 dialect + output parser from the template text; losing either breaks effort and tool calls
        with open(self.TEMPLATE, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("Reasoning effort is set to", src)
        self.assertIn("<tool_call>", src)
        self.assertIn("<function=", src)
        self.assertIn("effective_jailbreak", src)


class TestHy4(FakeKvasir):
    TEMPLATE = os.path.join(os.path.dirname(PROFILES), "..", "files", "strata-templates", "hy4-flash-rp", "chat_template.jinja")

    def test_renders_the_hy4_engine_config(self):
        cfg = kp.render(kp.load("chat-hy4"))
        self.assertEqual(cfg["exe"], "component:strata-hy4")
        self.assertEqual(cfg["arch"], "hy4flash")
        self.assertEqual(cfg["args"][:2], ["--native", "/opt/strata/data/models/hy4-flash/Hy4-Flash-SQ-96.strata"])
        self.assertEqual(cfg["drafting"], "dfly2")

    def test_rp_only_swaps_the_tokenizer(self):
        base, rp = kp.render(kp.load("chat-hy4")), kp.render(kp.load("chat-hy4-rp"))
        self.assertEqual(rp["tokenizer"], "/opt/strata/data/packs/hy4-flash-sq-96-rp/tokenizer")
        for k in set(base) | set(rp):
            if k not in ("tokenizer", "log"):
                self.assertEqual(base.get(k), rp.get(k), k)

    def test_rp_template_keeps_the_tokenizers_markers(self):
        # the shipped tokenizer only has the :opensource control tokens; serve/hytk.py reads the suffix from the template
        with open(self.TEMPLATE, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("set HYTK = ':opensource'", src)
        self.assertNotIn("6124c78e", src)
        self.assertIn("effective_jailbreak", src)


class TestHy4Gguf(FakeKvasir):
    TEMPLATE = os.path.join(os.path.dirname(PROFILES), "..", "files", "strata-templates", "hy4-flash-gguf-rp", "chat_template.jinja")

    def test_gguf_rp_only_swaps_the_tokenizer(self):
        base, rp = kp.render(kp.load("chat-hy4-gguf")), kp.render(kp.load("chat-hy4-gguf-rp"))
        self.assertEqual(base["exe"], "/opt/strata/src/terminal/engine/strata")
        self.assertEqual(base["env"]["STRATA_HY4_FLASH_CPU_WORKERS"], "15")
        for k in set(base) | set(rp):
            if k not in ("tokenizer", "log"):
                self.assertEqual(base.get(k), rp.get(k), k)

    def test_gguf_rp_template_uses_the_gguf_suffix(self):
        with open(self.TEMPLATE, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("set HYTK = ':6124c78e'", src)
        self.assertIn("effective_jailbreak", src)


class TestSchema(unittest.TestCase):
    def bad(self, doc, stem=None):
        with self.assertRaises(kp.Bad) as c:
            kp.normalize(doc, stem)
        return str(c.exception)

    def test_names(self):
        self.assertIn("must match ^[a-z0-9-]+$", self.bad({"name": "../etc", "title": "x", "comfy": True}))
        self.assertIn("must match the file name", self.bad({"name": "a", "title": "x", "comfy": True}, "b"))
        for n in ("Chat", "a b", "a;b", "", "a/b"):
            with self.assertRaises(kp.Bad):
                kp.load(n)

    def test_needs_something(self):
        self.assertIn("at least one of", self.bad({"name": "a", "title": "x"}))

    def test_reserved_and_service_flags(self):
        s = {"served_name": "m", "exe": "/opt/strata/x", "model": "/m", "tokenizer": "/t", "args": ["--port", "9"], "extra": {"port": 9}}
        e = self.bad({"name": "a", "title": "x", "strata": s})
        self.assertIn("--port/--host/--config belong to strata.service", e)
        self.assertIn("strata.extra can't set port", e)

    def test_on_off_words(self):
        p = kp.normalize({"name": "a", "title": "x", "strata": False, "comfy": "on", "ollama": "off"})
        self.assertEqual((p["strata"], p["comfy"], p["ollama"]), (False, True, False))
        self.assertIn("strata: on needs the full block", self.bad({"name": "a", "title": "x", "strata": True}))

    def test_bare_on_off_in_run_config_values_stay_quoted(self):
        # YAML 1.1 reads bare on/off as booleans: the premade files quote them so the engine gets "on"
        p = kp.load_file(os.path.join(PROFILES, "chat-qwen4.yaml"))
        self.assertEqual(p["strata"]["extra"]["thinking"], "on")
        self.assertEqual(p["strata"]["extra"]["qwen4_mtp_mode"], "on")


class TestApplyDryRun(FakeKvasir):
    def test_plan_from_flash_plus_comfy_to_qwen4(self):
        kp.live = lambda: {"strata": {"active": True, "served": "qwen3.8-flash-next-unsloth-ud-q4_k_xl"}, "comfy": {"up": True},
                           "ollama": {"up": False, "loaded": []}}
        kp.strays = lambda: [{"pid": 8332, "port": 8081}]
        kp.serve_flags = lambda *_: set(json.load(open(FLAGS)))
        rc, out, _ = run("apply", "chat-qwen4", "--dry-run")
        self.assertEqual(rc, 0, out)
        lines = [l for l in out.splitlines() if l.startswith("would")]
        self.assertEqual(lines, ["would: systemctl stop strata", "would: comfy stop",
                                 "would: write /etc/kvasir/strata-active.json (qwen4-35b-a3b-balanced) + memlock unlimited",
                                 "would: systemctl enable --quiet strata", "would: systemctl start strata", "would apply chat-qwen4"])
        self.assertIn("outside strata.service is running (pid 8332, port 8081)", out)

    def test_plan_to_vision(self):
        kp.live = lambda: {"strata": {"active": True, "served": "x"}, "comfy": {"up": True}, "ollama": {"up": False, "loaded": []}}
        kp.strays = lambda: []
        rc, out, _ = run("apply", "vision", "--dry-run")
        self.assertEqual(rc, 0, out)
        self.assertEqual([l for l in out.splitlines() if l.startswith("would")],
                         ["would: systemctl stop strata", "would: systemctl disable --quiet strata", "would: ollama start",
                          "would: warm ollama qwen3-vl:8b-instruct", "would apply vision"])

    def test_unknown_name(self):
        rc, _, err = run("apply", "nope", "--dry-run")
        self.assertEqual(rc, 1)
        self.assertIn("no profile named nope", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
