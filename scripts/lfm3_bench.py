#!/usr/bin/env python3
"""LFM3 Phase 0 bench CLI: realtime latency + ASR WER against a llama.cpp server.

Stdlib only. See docs/contracts/lfm3-bench.md. Run from arethusa, e.g.:
    python3 scripts/lfm3_bench.py --json tmp/lfm3.json
"""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True  # dry-run-pycache: never leave __pycache__ in scripts/
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from lfm3bench import audio, clips, probes, realtime, remote, report, stats  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def derive_ws(base: str) -> str:
    """--base with http->ws / https->wss, trailing '/' stripped, plus /v1/realtime."""
    url = base.rstrip("/")
    if url.startswith("https://"):
        url = "wss://" + url[len("https://"):]
    elif url.startswith("http://"):
        url = "ws://" + url[len("http://"):]
    return url + "/v1/realtime"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lfm3_bench.py", description="LFM3 Phase 0 bench")
    p.add_argument("--base", default="http://10.10.0.10:8000", help="HTTP base (tts, chat)")
    p.add_argument("--ws", default=None, help="realtime url (default derived from --base)")
    p.add_argument("--out", default="tmp/lfm3-bench", help="clip cache + results dir")
    p.add_argument("--clips-dir", default=None, help="extra WAVs (+ .txt sidecars)")
    p.add_argument("--limit", type=int, default=None, help="only the first N TTS lines")
    p.add_argument("--json", default=None, help="also write the report JSON here")
    p.add_argument("--ssh", default="ansible@10.10.0.10", help="probe target")
    p.add_argument("--container", default="lfm3", help="container for the RSS probe")
    p.add_argument("--no-probe", action="store_true", help="skip ssh probes")
    p.add_argument("--no-asr", action="store_true", help="skip the ASR pass")
    p.add_argument("--no-pace", action="store_true", help="stream as fast as possible")
    p.add_argument("--dry-run", action="store_true", help="print the plan, touch nothing")
    return p


def print_plan(args, plan) -> int:
    cached = sum(1 for c in plan if c["cached"])
    print("DRY RUN: nothing will be sent")
    print("base: %s" % args.base)
    print("ws: %s" % args.ws)
    print("out: %s" % args.out)
    print("clips: %d (%d cached)" % (len(plan), cached))
    for c in plan:
        print("  %s %s" % (c["id"], c["wav"]))
    ssh_config = os.path.join(REPO, "ssh.config")
    if args.no_probe:
        print("probes: skipped")
    else:
        for remote_cmd in (probes.VRAM_REMOTE, probes.rss_remote(args.container)):
            print("probe: %s" % " ".join(probes.ssh_cmd(args.ssh, remote_cmd, ssh_config)))
    return 0


def run_one_clip(args, clip):
    record = {"id": clip["id"], "source": clip["source"], "text": clip["text"],
              "first_audio_ms": None, "reply_audio_s": None, "reply_words": None,
              "reply_text": None, "asr_text": None, "wer": None, "error": None}
    try:
        with open(clip["wav"], "rb") as f:
            wav = f.read()
        samples, rate = audio.read_wav(wav)
        turn = realtime.run_turn(args.ws, samples, rate, pace=not args.no_pace)
        record.update({k: turn[k] for k in
                       ("first_audio_ms", "reply_audio_s", "reply_words", "reply_text")})
    except Exception as e:  # noqa: BLE001 - one bad clip must not kill the run
        record["error"] = f"{type(e).__name__}: {e}"
        return record
    if record["first_audio_ms"] is None:
        # partial-data-go: a turn that never produced audio bytes is a failed turn,
        # not a silent gap in the latency sample.
        record["error"] = "no audio in reply"
        return record
    # asr-failure-drops-latency: ASR has its own try so a failed transcription
    # keeps the clip's realtime measurements (error stays for realtime/WAV failures).
    if not args.no_asr:
        try:
            record["asr_text"] = remote.asr(args.base, wav)
        except Exception as e:  # noqa: BLE001
            print("%s: asr failed: %s: %s" % (clip["id"], type(e).__name__, e), file=sys.stderr)
            return record
        # per-clip-wer-empty-asr: an empty transcript is a 100% miss, like corpus_wer counts it.
        # A reference with no normalized words (e.g. punctuation-only sidecar) is skipped, like corpus_wer.
        if record["asr_text"] is not None and stats.normalize_words(clip["text"]):
            record["wer"] = stats.wer(clip["text"], record["asr_text"])
    return record


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.ws is None:
        args.ws = derive_ws(args.base)
    if args.clips_dir is not None and not os.path.isdir(args.clips_dir):
        print("clips dir not found: %s" % args.clips_dir, file=sys.stderr)
        return 2
    if args.dry_run:
        return print_plan(args, clips.plan_clips(args.out, args.clips_dir, args.limit))

    try:
        plan = clips.prepare_clips(args.out, lambda t: remote.tts(args.base, t),
                                   args.clips_dir, args.limit)
    except Exception as e:  # noqa: BLE001
        print("clip preparation failed: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 1

    results = []
    for i, clip in enumerate(plan, 1):
        print("[%d/%d] %s" % (i, len(plan), clip["id"]), file=sys.stderr)
        results.append(run_one_clip(args, clip))

    probes_result = None
    if not args.no_probe:
        probes_result = probes.probe(args.ssh, args.container, os.path.join(REPO, "ssh.config"))

    summary = report.aggregate(results)
    print(report.render_markdown(summary, probes_result))
    if args.json:
        parent = os.path.dirname(os.path.abspath(args.json))
        os.makedirs(parent, exist_ok=True)  # json-out-dir: write into a not-yet-existing dir
        with open(args.json, "w") as f:
            json.dump(report.to_json(summary, probes_result, results, vars(args)), f, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
