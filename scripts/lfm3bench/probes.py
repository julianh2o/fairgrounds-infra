"""t6: VRAM and container RSS probes over ssh (command builders, parsers, probe()).

No real ssh or subprocess happens at import time; probe() takes an injectable run()
so the tests never shell out. Stdlib only.
"""
import re
import subprocess

VRAM_REMOTE = "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits"

_INT_RE = re.compile(r"[+-]?\d+")

# Unit multipliers to bytes. 1024-based binary units and 1000-based SI units.
_UNIT_TO_BYTES = {
    "b": 1.0,
    "kib": 1024.0,
    "mib": 1024.0 ** 2,
    "gib": 1024.0 ** 3,
    "tib": 1024.0 ** 4,
    "kb": 1000.0,
    "mb": 1000.0 ** 2,
    "gb": 1000.0 ** 3,
    "tb": 1000.0 ** 4,
}

_MEM_RE = re.compile(r"([0-9]*\.?[0-9]+)\s*([A-Za-z]+)")


def rss_remote(container: str = "lfm3") -> str:
    return f"sudo -n docker stats --no-stream --format '{{{{.MemUsage}}}}' {container}"


def ssh_cmd(target: str, remote: str, ssh_config: str | None = None) -> list[str]:
    cmd = ["ssh"]
    if ssh_config:
        cmd += ["-F", ssh_config]
    cmd += ["-o", "BatchMode=yes", "-o", "ConnectTimeout=5", target, remote]
    return cmd


def parse_nvidia_smi(text: str) -> int:
    """Sum of one integer MiB value per non-blank line; ValueError otherwise."""
    total = 0
    count = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if not _INT_RE.fullmatch(line):
            raise ValueError(f"not an integer line: {line!r}")
        total += int(line)
        count += 1
    if count == 0:
        raise ValueError("no values")
    return total


def parse_docker_mem(text: str) -> float:
    """Container RSS in MiB from docker stats MemUsage ("<used> / <limit>")."""
    head = text.split(" / ", 1)[0].strip()
    m = _MEM_RE.fullmatch(head)
    if not m:
        raise ValueError(f"cannot parse memory value: {text!r}")
    number_s, unit_s = m.group(1), m.group(2).lower()
    if unit_s not in _UNIT_TO_BYTES:
        raise ValueError(f"unknown unit: {m.group(2)!r}")
    return float(number_s) * _UNIT_TO_BYTES[unit_s] / (1024.0 ** 2)


def _run_subprocess(cmd: list[str]) -> str:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if res.returncode != 0:
        raise RuntimeError(res.stderr)
    return res.stdout


def probe(target: str, container: str = "lfm3", ssh_config: str | None = None,
          run=None) -> dict:
    """Run VRAM then RSS probes; never raises (failures land in errors as strings)."""
    if run is None:
        run = _run_subprocess
    out = {"vram_mib": None, "rss_mib": None, "errors": []}

    jobs = [
        ("vram_mib", VRAM_REMOTE, parse_nvidia_smi),
        ("rss_mib", rss_remote(container), parse_docker_mem),
    ]
    for key, remote, parse in jobs:
        try:
            out[key] = parse(run(ssh_cmd(target, remote, ssh_config)))
        except Exception as e:  # any failure is recorded, never raised
            out["errors"].append(f"{type(e).__name__}: {e}")
    return out
