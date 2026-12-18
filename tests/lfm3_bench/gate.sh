#!/usr/bin/env bash
# Gate for the lfm3 bench build. Plan-owned: do not edit.
#   tests/lfm3_bench/gate.sh [test files...]   (no args = every tests/lfm3_bench/test_*.py)
# 1. the acceptance tests (stdlib unittest)
# 2. once scripts/lfm3_bench.py exists: python3 scripts/lfm3_bench.py --dry-run must exit 0
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONDONTWRITEBYTECODE=1  # keep __pycache__ out of the tree

if [ "$#" -eq 0 ]; then set -- tests/lfm3_bench/test_*.py; fi
echo "== acceptance tests"
python3 -m unittest -v "$@"

if [ -f scripts/lfm3_bench.py ]; then
  echo "== dry run"
  python3 scripts/lfm3_bench.py --dry-run
fi
