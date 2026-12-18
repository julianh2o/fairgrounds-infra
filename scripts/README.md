# Scripts

Utility scripts for managing and monitoring infrastructure.

## formatDockerState

Format Docker container state snapshots into a simple summary.

**Usage:**
```bash
./scripts/formatDockerState reports/docker/melinoe_*.json
```

**Features:**
- Groups containers by Docker Compose project (using `com.docker.compose.project` label)
- Shows container counts per service
- Separates managed services from unmanaged containers
- Alphabetically sorted output

**Example Output:**
```
Docker Container Summary
========================

Managed Services:
  caddy: 1 running container
  grafana: 1 running container
  immich: 4 running containers
  myflix: 15 running containers
  prometheus: 1 running container

Other: 2 running containers

Total: 24 running container(s)
```

## lfm3_bench.py

Bench of the LFM3 realtime voice stack on ceto: renders 20 TTS clips (or uses your
own WAVs via `--clips-dir`), runs one timed turn per clip over `/v1/realtime`,
optionally ASRs each clip for WER, and probes VRAM / container RSS over ssh.

**Usage:**
```bash
python3 scripts/lfm3_bench.py --dry-run            # print the plan, touch nothing
python3 scripts/lfm3_bench.py --json tmp/lfm3.json # full run
```

Run it from arethusa. Stdlib only (Python 3.10+), no pip installs.

Key flags: `--base` (default `http://10.10.0.10:8000`), `--ws` (default derived
from `--base`), `--out` (clip cache + results, default `tmp/lfm3-bench`),
`--clips-dir`, `--limit`, `--ssh`, `--container`, `--no-probe`, `--no-asr`,
`--no-pace`, `--dry-run`.

**Go/scrap thresholds** (defined in `scripts/lfm3bench/stats.py`):
- p50 first audio <= 400 ms
- p95 first audio <= 700 ms
- corpus ASR WER <= 10%

Exit codes: 0 = run completed (GO or SCRAP), 1 = clip preparation failed,
2 = `--clips-dir` not found. See `docs/contracts/lfm3-bench.md` for the full spec.
