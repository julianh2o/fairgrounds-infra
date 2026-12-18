"""Stats helpers for the LFM3 bench: percentiles, WER, GO/SCRAP verdict.

Stdlib only. No I/O at import time. Thresholds live here and nowhere else.
"""

import math
import re

P50_MAX_MS = 400.0
P95_MAX_MS = 700.0
WER_MAX = 0.10


def percentile(values, p) -> float:
    """Linear-interpolation percentile (numpy's default) over non-None values."""
    if p < 0 or p > 100:
        raise ValueError("p must be between 0 and 100")
    v = sorted(x for x in values if x is not None)
    n = len(v)
    if n == 0:
        raise ValueError("no values")
    k = (n - 1) * p / 100
    f = math.floor(k)
    c = min(f + 1, n - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def summarize(values) -> dict:
    """{"n", "p50", "p95", "mean"} over the non-None values; None when empty."""
    v = [x for x in values if x is not None]
    if not v:
        return {"n": 0, "p50": None, "p95": None, "mean": None}
    return {
        "n": len(v),
        "p50": percentile(v, 50),
        "p95": percentile(v, 95),
        "mean": sum(v) / len(v),
    }


_NON_WORD = re.compile(r"[^a-z0-9']+")


def normalize_words(text) -> list:
    """Lowercase, keep [a-z0-9'], split, strip quotes, drop empties. None -> []."""
    if text is None:
        return []
    tokens = _NON_WORD.sub(" ", text.lower()).split()
    return [t for t in (tok.strip("'") for tok in tokens) if t]


def _levenshtein(ref: list, hyp: list) -> int:
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[len(hyp)]


def wer(ref, hyp) -> float:
    """Word-level Levenshtein / reference word count. Can exceed 1.0."""
    ref_words = normalize_words(ref)
    if not ref_words:
        raise ValueError("empty reference")
    return _levenshtein(ref_words, normalize_words(hyp)) / len(ref_words)


def corpus_wer(pairs):
    """Total edits / total reference words over (ref, hyp) pairs; None if nothing left."""
    total_edits = 0
    total_ref = 0
    for ref, hyp in pairs:
        if ref is None or hyp is None:
            continue
        ref_words = normalize_words(ref)
        if not ref_words:
            continue
        total_edits += _levenshtein(ref_words, normalize_words(hyp))
        total_ref += len(ref_words)
    if total_ref == 0:
        return None
    return total_edits / total_ref


def verdict(p50_ms, p95_ms, wer_value) -> dict:
    """GO/SCRAP over the three named checks (fixed order, inclusive limits)."""
    checks = [
        {"name": "p50 first audio", "value": p50_ms, "limit": P50_MAX_MS},
        {"name": "p95 first audio", "value": p95_ms, "limit": P95_MAX_MS},
        {"name": "ASR WER", "value": wer_value, "limit": WER_MAX},
    ]
    for c in checks:
        c["ok"] = c["value"] is not None and c["value"] <= c["limit"]
    return {"go": all(c["ok"] for c in checks), "checks": checks}
