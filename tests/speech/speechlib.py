"""Shared helpers for the ceto speech (LFM3) acceptance tests. Plan-owned: do not edit.

Needs a python with PyYAML + jinja2 (tests/speech/gate.sh finds one).
"""
import os
import shlex

import jinja2
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

COMPOSE = os.path.join(REPO, "templates", "speech-compose.yml.j2")
PLAYBOOK = os.path.join(REPO, "playbooks", "services", "deploy_speech.yaml")
ALL_SERVICES = os.path.join(REPO, "playbooks", "deploy_all_services.yaml")
TRIGGERS = os.path.join(REPO, "playbook_triggers.yml")
SERVICES = os.path.join(REPO, "config", "services.yaml")
HELP = os.path.join(HERE, "llama-server-help-b12033.txt")

PINNED_IMAGE = "ghcr.io/ggml-org/llama.cpp:server-cuda-b12033"
OLD_NAMES = ("speaches", "chatterbox", "speech-guard")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def load_yaml(path):
    return yaml.safe_load(read(path))


def play():
    """The single play in deploy_speech.yaml."""
    doc = load_yaml(PLAYBOOK)
    assert isinstance(doc, list) and len(doc) == 1, "deploy_speech.yaml must hold exactly one play"
    return doc[0]


def play_vars():
    return play().get("vars") or {}


def render_compose():
    """Render the compose template the way the docker_service role does, with the play's vars.

    StrictUndefined: any variable the template uses must be defined in the play's `vars:`.
    """
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    text = env.from_string(read(COMPOSE)).render(**play_vars())
    return text, yaml.safe_load(text)


def tokens(command):
    """Compose `command:` (string or list) -> flat list of argv tokens."""
    if isinstance(command, str):
        return shlex.split(command)
    out = []
    for item in command or []:
        out.extend(shlex.split(str(item)))
    return out


def flag_value(argv, *names):
    """Value after the first of `names` found in argv (None if absent)."""
    for i, tok in enumerate(argv):
        if tok in names:
            return argv[i + 1] if i + 1 < len(argv) else ""
    return None


def module_of(task):
    """(module_name, args) for an ansible task dict, ignoring task keywords."""
    keywords = {
        "name", "when", "loop", "with_items", "register", "until", "retries", "delay",
        "changed_when", "failed_when", "check_mode", "become", "tags", "vars", "ignore_errors",
        "no_log", "notify", "environment", "delegate_to", "loop_control", "args",
    }
    for key, val in task.items():
        if key not in keywords:
            return key, (val if isinstance(val, dict) else {})
    return None, {}
