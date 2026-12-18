"""Report helpers for the LFM3 bench: aggregate, markdown, JSON document.

Stdlib only. No I/O at import time. Thresholds come from summary["verdict"]
(stats owns them); nothing here re-types a limit.
"""

from lfm3bench import stats


def aggregate(results) -> dict:
    """Summary dict over per-clip result records (see contract t8)."""
    ok = [r for r in results if not r.get("error")]
    first_audio = stats.summarize([r.get("first_audio_ms") for r in ok])
    reply_audio = stats.summarize([r.get("reply_audio_s") for r in ok])
    reply_words = stats.summarize([r.get("reply_words") for r in ok])
    wer_value = stats.corpus_wer([(r.get("text"), r.get("asr_text")) for r in ok])
    return {
        "clips": len(results),
        "errors": sum(1 for r in results if r.get("error")),
        "first_audio_ms": first_audio,
        "reply_audio_s": reply_audio,
        "reply_words": reply_words,
        "wer": wer_value,
        "verdict": _with_coverage(stats.verdict(first_audio["p50"], first_audio["p95"], wer_value),
                                  _clips_ok(results), len(results)),
    }


CLIPS_OK = "clips ok"


def _clips_ok(results) -> int:
    """Clips that were fully measured (partial-data-go).

    A clip is not ok when it has an error, or when ASR ran on other clips but this
    clip has a reference text and no transcript (so it is missing from corpus WER).
    With no ASR at all the WER check fails on its own.
    """
    asr_ran = any(r.get("asr_text") is not None for r in results)
    n = 0
    for r in results:
        if r.get("error") or r.get("first_audio_ms") is None:
            continue
        if asr_ran and r.get("asr_text") is None and stats.normalize_words(r.get("text")):
            continue
        n += 1
    return n


def _with_coverage(verdict, n_ok, n) -> dict:
    """GO needs every clip measured: a failing 'clips ok' check is appended and forces SCRAP.

    It is only added when it fails, so a GO verdict keeps exactly the three stats checks.
    """
    if n_ok < n:
        check = {"name": CLIPS_OK, "value": n_ok, "limit": n, "ok": False}
        verdict = {"go": False, "checks": verdict["checks"] + [check]}
    return verdict


def _cell(value, fmt) -> str:
    return "-" if value is None else (fmt % value)


def _check_text(check) -> str:
    """One verdict check as `<name> <value> <op> <limit>` per the contract."""
    op = "<=" if check["ok"] else ">"
    value, limit = check["value"], check["limit"]
    if check["name"] == CLIPS_OK:
        return "%s %d/%d < all" % (check["name"], check["value"], check["limit"])
    if check["name"] == "ASR WER":
        v = "n/a" if value is None else "%.1f%%" % (value * 100)
        return "%s %s %s %g%%" % (check["name"], v, op, limit * 100)
    v = "n/a" if value is None else "%.0f" % value
    return "%s %s %s %.0f ms" % (check["name"], v, op, limit)


def render_markdown(summary, probes) -> str:
    """Markdown report: table, value lines, Verdict line. Ends with a newline."""
    fa = summary["first_audio_ms"]
    ra = summary["reply_audio_s"]
    rw = summary["reply_words"]

    lines = [
        "| metric | n | p50 | p95 | mean |",
        "|---|---|---|---|---|",
        "| first audio (ms) | %d | %s | %s | %s |"
        % (fa["n"], _cell(fa["p50"], "%.0f"), _cell(fa["p95"], "%.0f"), _cell(fa["mean"], "%.0f")),
        "| reply audio (s) | %d | %s | %s | %s |"
        % (ra["n"], _cell(ra["p50"], "%.2f"), _cell(ra["p95"], "%.2f"), _cell(ra["mean"], "%.2f")),
        "| reply words | %d | %s | %s | %s |"
        % (rw["n"], _cell(rw["p50"], "%.1f"), _cell(rw["p95"], "%.1f"), _cell(rw["mean"], "%.1f")),
        "",
    ]

    wer_value = summary["wer"]
    lines.append("ASR WER: " + ("n/a" if wer_value is None else "%.1f%%" % (wer_value * 100)))

    vram = probes.get("vram_mib") if probes else None
    rss = probes.get("rss_mib") if probes else None
    lines.append("VRAM: " + ("n/a" if vram is None else "%.0f MiB" % vram))
    lines.append("container RSS: " + ("n/a" if rss is None else "%.0f MiB" % rss))
    lines.append("clips: %d (%d errors)" % (summary["clips"], summary["errors"]))

    checks = summary["verdict"]["checks"]
    shown = checks if summary["verdict"]["go"] else [c for c in checks if not c["ok"]]
    label = "GO" if summary["verdict"]["go"] else "SCRAP"
    lines.append("Verdict: %s (%s)" % (label, ", ".join(_check_text(c) for c in shown)))
    return "\n".join(lines) + "\n"


def to_json(summary, probes, results, config) -> dict:
    """The JSON document: json.dumps-safe, clips is the results list itself."""
    return {"config": config, "summary": summary, "probes": probes, "clips": results}
