#!/usr/bin/env bash
# Gate for the ceto speech (LFM3) build. Plan-owned: do not edit.
#   tests/speech/gate.sh [test files...]   (no args = every tests/speech/test_*.py)
# 1. ansible-playbook --syntax-check on deploy_speech.yaml and deploy_all_services.yaml
# 2. the acceptance tests (unittest) with a python that has PyYAML + jinja2
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1  # keep __pycache__ out of the tree

# A python with yaml + jinja2: $SPEECH_TEST_PYTHON, python3, or ansible's own interpreter.
PY=""
ANSIBLE_PY=""
if command -v ansible-playbook >/dev/null; then
  ANSIBLE_PY="$(head -1 "$(command -v ansible-playbook)" | sed 's/^#!//' | awk '{print $1}')"
fi
for c in "${SPEECH_TEST_PYTHON:-}" python3 "$ANSIBLE_PY"; do
  [ -n "$c" ] || continue
  if "$c" -c 'import yaml, jinja2' 2>/dev/null; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then echo "gate: no python with PyYAML + jinja2 found" >&2; exit 2; fi

# Vault password (deploy_all_services needs it to parse): env, ./.vault_pass, or the main checkout's.
if [ -z "${ANSIBLE_VAULT_PASSWORD_FILE:-}" ] && [ ! -f .vault_pass ]; then
  main="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
  if [ -f "$main/.vault_pass" ]; then export ANSIBLE_VAULT_PASSWORD_FILE="$main/.vault_pass"; fi
fi

echo "== syntax-check"
ansible-playbook --syntax-check playbooks/services/deploy_speech.yaml
ansible-playbook --syntax-check playbooks/deploy_all_services.yaml

echo "== acceptance tests ($PY)"
if [ "$#" -eq 0 ]; then set -- tests/speech/test_*.py; fi
"$PY" -m unittest -v "$@"
