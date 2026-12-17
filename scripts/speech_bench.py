#!/usr/bin/env python3
"""Benchmark the speech stack on ceto (Speaches STT + Chatterbox TTS via speech-guard).

Stdlib only. Run from the repo root on arethusa (or anywhere on the LAN):

    python3 scripts/speech_bench.py --dry-run          # print the plan, touch nothing
    python3 scripts/speech_bench.py                     # full bench + samples
    python3 scripts/speech_bench.py --push-samples      # also copy samples to ceto:/opt/speech/samples

What it measures (prints a markdown table at the end, --json for raw numbers):
  - STT warm/cold latency on ~3 / 10 / 30 s clips per model (faster-whisper large-v3-turbo,
    plus parakeet-tdt-0.6b-v3 when this Speaches build lists it), with WER against the script.
    The clips are rendered by Chatterbox, so no private audio is needed.
  - Chatterbox time-to-first-byte, total time and real-time factor for a 1-sentence and a
    4-sentence reply on /v1/audio/speech (not streamed) and /tts with stream=true.
  - Chatterbox cold start in on-demand mode (POST /api/unload, then time the next request).
  - VRAM per process (nvidia-smi) and container RSS (docker stats) over SSH, all loaded and
    with Chatterbox unloaded (so the guard's RAM saving is visible).
  - Samples: the same two lines in the default voice at 3-4 dial settings
    (exaggeration/cfg on the original model; Turbo ignores those, so temperature there).

Side effects: loads/unloads models (the guard and STT TTL=-1 put things back), writes files
under --out. Run it when nobody is mid-conversation with the voice lane.
"""
import argparse
import http.client
import io
import json
import os
import statistics
import struct
import subprocess
import sys
import time
import urllib.parse
import wave

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

WHISPER = "deepdml/faster-whisper-large-v3-turbo-ct2"
PARAKEET = "istupakov/parakeet-tdt-0.6b-v3-onnx"

CLIPS = {
    "3s": "Turn the living room lights down to twenty percent.",
    "10s": ("Remind me tomorrow morning to call the plumber about the leak under the kitchen sink, "
            "and add dish soap and coffee filters to the shopping list."),
    "30s": ("Okay, here is the plan for Saturday. We leave the house around nine, stop for coffee on the "
            "way, and get to the trailhead before it gets crowded. The loop is about seven miles with one "
            "long climb in the middle, so bring two bottles of water and something salty to eat. If the "
            "weather turns, we can cut across the meadow and be back at the car in under an hour. "
            "Text me if you want to bring the dog."),
}
ONE_SENTENCE = "Sure, I turned the porch light on for you."
FOUR_SENTENCES = ("Sure, I turned the porch light on for you. It will switch off again at midnight. "
                  "The back door is still unlocked, by the way. Want me to lock it too?")
SAMPLE_LINES = {
    "line1": "Hey Jules, the laundry is done and the dryer is cooling down.",
    "line2": "Okay, that was genuinely impressive. Tell me how you pulled it off.",
}
DIALS_ORIGINAL = [  # (label, params) for the original Chatterbox model
    ("exag0.3-cfg0.6", {"exaggeration": 0.3, "cfg_weight": 0.6}),
    ("exag0.5-cfg0.5", {"exaggeration": 0.5, "cfg_weight": 0.5}),
    ("exag0.8-cfg0.4", {"exaggeration": 0.8, "cfg_weight": 0.4}),
    ("exag1.2-cfg0.3", {"exaggeration": 1.2, "cfg_weight": 0.3}),
]
DIALS_TURBO = [  # Turbo ignores exaggeration/cfg; temperature is the dial that changes delivery
    ("temp0.5", {"temperature": 0.5}),
    ("temp0.8", {"temperature": 0.8}),
    ("temp1.1", {"temperature": 1.1}),
]


# --------------------------------------------------------------------------- http

def request(base, method, path, body=None, headers=None, timeout=180, stream_first=False):
    """Returns dict(status, ttfb, total, body). ttfb = first body byte after sending."""
    u = urllib.parse.urlsplit(base)
    conn = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=timeout)
    hdrs = dict(headers or {})
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    t0 = time.perf_counter()
    try:
        conn.request(method, path, body=body, headers=hdrs)
        resp = conn.getresponse()
        first = resp.read(1)
        ttfb = time.perf_counter() - t0
        rest = resp.read()
        total = time.perf_counter() - t0
        return {"status": resp.status, "ttfb": ttfb, "total": total, "body": first + rest,
                "headers": dict(resp.getheaders())}
    finally:
        conn.close()


def get_json(base, path, timeout=30):
    r = request(base, "GET", path, timeout=timeout)
    if r["status"] != 200:
        raise RuntimeError(f"GET {base}{path}: HTTP {r['status']}: {r['body'][:200]!r}")
    return json.loads(r["body"] or b"null")


def multipart(fields, file_field, filename, data, ctype="audio/wav"):
    boundary = "speechbench%d" % int(time.time() * 1000)
    out = io.BytesIO()
    for k, v in fields.items():
        out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode())
    out.write(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; "
              f"filename=\"{filename}\"\r\nContent-Type: {ctype}\r\n\r\n".encode())
    out.write(data)
    out.write(f"\r\n--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


# --------------------------------------------------------------------------- audio

def read_wav(data):
    """Parse PCM16 / float32 / extensible WAV bytes -> (samples as floats per frame (mono mix), rate)."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    pos, fmt, raw = 12, None, None
    while pos + 8 <= len(data):
        cid, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        chunk = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            tag, ch, rate, _, _, bits = struct.unpack("<HHIIHH", chunk[:16])
            if tag == 0xFFFE:  # extensible: real format in the sub-format GUID
                tag = struct.unpack("<H", chunk[24:26])[0]
            fmt = (tag, ch, rate, bits)
        elif cid == b"data":
            raw = chunk if size != 0xFFFFFFFF else data[pos + 8:]
        pos += 8 + size + (size & 1)
        if size == 0xFFFFFFFF:
            break
    if not fmt or raw is None:
        raise ValueError("WAV without fmt/data chunk")
    tag, ch, rate, bits = fmt
    if tag == 1 and bits == 16:
        n = len(raw) // 2
        vals = [v / 32768.0 for v in struct.unpack("<%dh" % n, raw[:n * 2])]
    elif tag == 3 and bits == 32:
        n = len(raw) // 4
        vals = list(struct.unpack("<%df" % n, raw[:n * 4]))
    else:
        raise ValueError(f"unsupported WAV format tag={tag} bits={bits}")
    if ch > 1:
        vals = [sum(vals[i:i + ch]) / ch for i in range(0, len(vals) - ch + 1, ch)]
    return vals, rate


def to_wav16k(samples, rate):
    """Linear-resample to 16 kHz mono PCM16 (what cam.html sends)."""
    out_rate = 16000
    n_out = int(len(samples) * out_rate / rate)
    step = rate / out_rate
    pcm = bytearray()
    for i in range(n_out):
        x = i * step
        j = int(x)
        frac = x - j
        a = samples[j]
        b = samples[j + 1] if j + 1 < len(samples) else a
        v = max(-1.0, min(1.0, a + (b - a) * frac))
        pcm += struct.pack("<h", int(v * 32767))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(out_rate)
        w.writeframes(bytes(pcm))
    return buf.getvalue(), n_out / out_rate


def wav_duration(data):
    samples, rate = read_wav(data)
    return len(samples) / rate


def wer(ref, hyp):
    norm = lambda s: "".join(c.lower() if c.isalnum() or c.isspace() else " " for c in s).split()
    r, h = norm(ref), norm(hyp)
    d = list(range(len(h) + 1))
    for i in range(1, len(r) + 1):
        prev, d[0] = d[0], i
        for j in range(1, len(h) + 1):
            cur = d[j]
            d[j] = min(d[j] + 1, d[j - 1] + 1, prev + (r[i - 1] != h[j - 1]))
            prev = cur
    return d[len(h)] / max(1, len(r))


# --------------------------------------------------------------------------- ssh probes

def ssh(args, cmd):
    if args.no_ssh:
        return None
    full = ["ssh", "-F", os.path.join(REPO, "ssh.config"), "-o", "BatchMode=yes", args.ssh, cmd]
    try:
        out = subprocess.run(full, cwd=REPO, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"  ssh failed: {e}", file=sys.stderr)
        return None
    if out.returncode != 0:
        print(f"  ssh '{cmd[:60]}' failed: {out.stderr.strip()[:200]}", file=sys.stderr)
        return None
    return out.stdout


def resources(args, label):
    """VRAM per process + total, container RSS, MemAvailable."""
    snap = {"label": label}
    q = ssh(args, "nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader,nounits; "
                  "echo ---; nvidia-smi --query-compute-apps=pid,used_memory --format=csv,noheader,nounits "
                  "| while IFS=', ' read pid mem; do echo \"$mem $(ps -o args= -p $pid | cut -c1-80)\"; done; "
                  "echo ---; sudo -n docker stats --no-stream --format '{{.Name}} {{.MemUsage}}'; "
                  "echo ---; grep MemAvailable /proc/meminfo")
    if q is None:
        return snap
    parts = q.split("---\n")
    try:
        used, total = [int(x) for x in parts[0].strip().split(",")]
        snap["vram_used_mib"], snap["vram_total_mib"] = used, total
        procs = []
        for line in parts[1].strip().splitlines():
            mem, _, cmd = line.partition(" ")
            who = "chatterbox" if "server.py" in cmd else "speaches" if ("speaches" in cmd or "uvicorn" in cmd) else cmd
            procs.append({"proc": who, "vram_mib": int(mem)})
        snap["vram_procs"] = procs
        snap["rss"] = {l.split()[0]: " ".join(l.split()[1:]) for l in parts[2].strip().splitlines()
                       if l.split() and l.split()[0] in ("speaches", "chatterbox", "speech-guard")}
        snap["mem_available_mb"] = int(parts[3].split()[1]) // 1024
    except (ValueError, IndexError) as e:
        snap["error"] = f"could not parse probe output: {e}"
    return snap


# --------------------------------------------------------------------------- steps

def tts_wav(args, text):
    r = request(args.tts_url, "POST", "/v1/audio/speech",
                {"model": "chatterbox", "input": text, "voice": args.voice, "response_format": "wav"})
    if r["status"] != 200:
        raise RuntimeError(f"TTS HTTP {r['status']}: {r['body'][:300]!r}")
    return r


def stt(args, model, wav):
    body, ctype = multipart({"model": model, "language": "en", "response_format": "json"},
                            "file", "clip.wav", wav)
    r = request(args.stt_url, "POST", "/v1/audio/transcriptions", body, {"Content-Type": ctype})
    if r["status"] != 200:
        raise RuntimeError(f"STT {model} HTTP {r['status']}: {r['body'][:300]!r}")
    return r["total"], json.loads(r["body"]).get("text", "")


def bench_tts(args, res):
    rows = []
    for label, text in (("1 sentence", ONE_SENTENCE), ("4 sentences", FOUR_SENTENCES)):
        runs = []
        for _ in range(args.runs):
            r = tts_wav(args, text)
            runs.append((r["ttfb"], r["total"], wav_duration(r["body"])))
        ttfb = statistics.median(x[0] for x in runs)
        total = statistics.median(x[1] for x in runs)
        dur = statistics.median(x[2] for x in runs)
        rows.append({"case": label, "endpoint": "/v1/audio/speech", "ttfb_s": ttfb, "total_s": total,
                     "audio_s": dur, "rtf": total / dur})
        # /tts streaming: WAV yielded per sentence chunk
        runs = []
        for _ in range(args.runs):
            r = request(args.tts_url, "POST", "/tts",
                        {"text": text, "voice_mode": "predefined", "predefined_voice_id": args.voice,
                         "stream": True, "split_text": True, "chunk_size": 120})
            if r["status"] != 200:
                raise RuntimeError(f"/tts stream HTTP {r['status']}: {r['body'][:300]!r}")
            runs.append((r["ttfb"], r["total"]))
        rows.append({"case": label, "endpoint": "/tts stream", "ttfb_s": statistics.median(x[0] for x in runs),
                     "total_s": statistics.median(x[1] for x in runs), "audio_s": dur,
                     "rtf": statistics.median(x[1] for x in runs) / dur})
    res["tts"] = rows

    # On-demand cold start. Force the guard into on-demand with a threshold override (this is
    # also the forced flip test: it logs + pushes to ntfy), so its resident tick can't reload
    # the model behind us. Then unload, measure, and time the next request (guard loads first).
    try:
        request(args.tts_url, "POST", "/guard/thresholds",
                {"ondemand_below_mb": 999999, "resident_above_mb": 1000000})
        wait_guard(args, lambda s: s["mode"] == "on-demand", "on-demand")
        r = request(args.tts_url, "POST", "/api/unload")
        if r["status"] != 200:
            raise RuntimeError(f"unload HTTP {r['status']}")
        res["resources"].append(resources(args, "chatterbox unloaded"))
        r = tts_wav(args, ONE_SENTENCE)
        res["tts_cold"] = {"case": "1 sentence, model unloaded", "ttfb_s": r["ttfb"], "total_s": r["total"]}
    finally:
        request(args.tts_url, "DELETE", "/guard/thresholds")
        res["guard_status"] = wait_guard(args, lambda s: s["mode"] == "resident" and s["loaded"], "resident + loaded")


def wait_guard(args, ok, what, timeout=120):
    deadline = time.time() + timeout
    while True:
        s = get_json(args.tts_url, "/guard/status")
        if ok(s):
            return s
        if time.time() > deadline:
            raise RuntimeError(f"guard never reached {what}: {s}")
        time.sleep(2)


def bench_stt(args, res, clips):
    available = {m["id"] for m in get_json(args.stt_url, "/v1/models").get("data", [])}
    models = args.stt_models or [m for m in (WHISPER, PARAKEET) if m in available]
    missing = [m for m in (args.stt_models or [WHISPER]) if m not in available]
    if missing:
        print(f"  not downloaded in Speaches: {missing} (PRELOAD_MODELS?)", file=sys.stderr)
    rows = []
    for model in models:
        if model not in available:
            continue
        request(args.stt_url, "DELETE", "/api/ps/" + model)  # cold = load + first transcription
        cold, _ = stt(args, model, clips["3s"]["wav"])
        for name, clip in clips.items():
            times, text = [], ""
            for _ in range(args.runs):
                t, text = stt(args, model, clip["wav"])
                times.append(t)
            rows.append({"model": model, "clip": name, "clip_s": clip["dur"], "cold_s": cold if name == "3s" else None,
                         "warm_s": statistics.median(times), "wer": wer(clip["text"], text), "text": text})
        if model != WHISPER:
            request(args.stt_url, "DELETE", "/api/ps/" + model)  # TTL -1: unload the A/B candidate
    request(args.stt_url, "POST", "/api/ps/" + WHISPER)  # make sure the default is back (409 = already)
    res["stt"] = rows


def render_samples(args, res, model_type):
    dials = DIALS_TURBO if model_type == "turbo" else DIALS_ORIGINAL
    outdir = os.path.join(args.out, "samples")
    os.makedirs(outdir, exist_ok=True)
    made = []
    for line, text in SAMPLE_LINES.items():
        for label, params in dials:
            body = {"text": text, "voice_mode": "predefined", "predefined_voice_id": args.voice,
                    "output_format": "mp3", "seed": 42, **params}
            r = request(args.tts_url, "POST", "/tts", body)
            if r["status"] != 200:
                raise RuntimeError(f"sample {line}/{label} HTTP {r['status']}: {r['body'][:200]!r}")
            path = os.path.join(outdir, f"{line}-{label}.mp3")
            with open(path, "wb") as f:
                f.write(r["body"])
            made.append(path)
    res["samples"] = {"dial": "temperature (Turbo ignores exaggeration/cfg)" if model_type == "turbo"
                      else "exaggeration/cfg_weight", "files": made}
    if args.push_samples:
        for path in made:
            with open(path, "rb") as f:
                data = f.read()
            dest = "/opt/speech/samples/" + os.path.basename(path)
            subprocess.run(["ssh", "-F", os.path.join(REPO, "ssh.config"), "-o", "BatchMode=yes", args.ssh,
                            f"sudo -n tee {dest} >/dev/null"], input=data, cwd=REPO, check=True, timeout=60)
        res["samples"]["pushed_to"] = "ceto:/opt/speech/samples/"


# --------------------------------------------------------------------------- report

def fmt(x, unit="s"):
    return "-" if x is None else f"{x:.2f}{unit}" if isinstance(x, float) else str(x)


def report(res):
    out = ["## Speech bench", "", f"TTS model: {res.get('tts_model', '?')}, voice {res.get('voice')}", ""]
    if res.get("stt"):
        out += ["### STT", "", "| model | clip | clip len | cold | warm (median) | WER |", "|---|---|---|---|---|---|"]
        for r in res["stt"]:
            out.append(f"| {r['model'].split('/')[-1]} | {r['clip']} | {fmt(r['clip_s'])} | {fmt(r['cold_s'])} "
                       f"| {fmt(r['warm_s'])} | {r['wer']:.1%} |")
        out.append("")
    if res.get("tts"):
        out += ["### TTS (resident)", "", "| case | endpoint | first byte | total | audio | RTF |",
                "|---|---|---|---|---|---|"]
        for r in res["tts"]:
            out.append(f"| {r['case']} | {r['endpoint']} | {fmt(r['ttfb_s'])} | {fmt(r['total_s'])} "
                       f"| {fmt(r['audio_s'])} | {r['rtf']:.2f} |")
        c = res.get("tts_cold")
        if c:
            out += ["", f"On-demand cold start ({c['case']}): first byte {fmt(c['ttfb_s'])}, total {fmt(c['total_s'])}"]
        out.append("")
    if res.get("resources"):
        out += ["### Resources", "", "| state | VRAM used | per process | RSS | MemAvailable |", "|---|---|---|---|---|"]
        for s in res["resources"]:
            procs = ", ".join(f"{p['proc']} {p['vram_mib']} MiB" for p in s.get("vram_procs", []))
            rss = ", ".join(f"{k} {v}" for k, v in s.get("rss", {}).items())
            out.append(f"| {s['label']} | {s.get('vram_used_mib', '-')} / {s.get('vram_total_mib', '-')} MiB "
                       f"| {procs or '-'} | {rss or '-'} | {s.get('mem_available_mb', '-')} MB |")
        out.append("")
    if res.get("samples"):
        out += ["### Samples", "", f"Dial: {res['samples']['dial']}", ""]
        out += [f"- {os.path.basename(p)}" for p in res["samples"]["files"]]
        if res["samples"].get("pushed_to"):
            out.append(f"\nCopied to {res['samples']['pushed_to']}")
        out.append("")
    if res.get("errors"):
        out += ["### Errors", ""] + [f"- {e}" for e in res["errors"]]
    return "\n".join(out)


PLAN = """Plan (nothing is sent in --dry-run):
  1. GET {stt}/health, GET {tts}/health, GET {tts}/api/model-info
  2. render {nclips} STT clips (~3/10/30 s) with Chatterbox voice {voice}, resample to 16 kHz mono
  3. resources: nvidia-smi + docker stats + MemAvailable over ssh {ssh} (all loaded)
  4. TTS: 1 and 4 sentences x {runs} runs on /v1/audio/speech and /tts stream=true
  5. TTS cold: force the guard on-demand (POST {tts}/guard/thresholds, a logged + ntfy'd flip),
     POST /api/unload, resources again, time the next 1-sentence request, reset thresholds
  6. STT: per model (whisper large-v3-turbo, parakeet-tdt-0.6b-v3 if listed): unload, cold 3 s,
     then {runs} warm runs per clip + WER; unload parakeet, reload whisper
  7. samples: 2 lines x 3-4 dials -> {out}/samples{push}
  8. print the markdown table{json}"""


def main():
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--stt-url", default="http://10.10.0.10:8000")
    ap.add_argument("--tts-url", default="http://10.10.0.10:8004")
    ap.add_argument("--voice", default="Emily.wav", help="Chatterbox voice file (server default: Emily.wav)")
    ap.add_argument("--stt-models", nargs="*", help=f"default: {WHISPER} + {PARAKEET} if listed")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--ssh", default="ansible@10.10.0.10", help="ssh target for nvidia-smi/docker stats")
    ap.add_argument("--no-ssh", action="store_true", help="skip the VRAM/RSS probes")
    ap.add_argument("--out", default="speech-bench-out", help="local dir for clips + samples")
    ap.add_argument("--push-samples", action="store_true", help="copy samples to ceto:/opt/speech/samples")
    ap.add_argument("--skip-samples", action="store_true")
    ap.add_argument("--json", help="also write raw results here")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.dry_run:
        print(PLAN.format(stt=args.stt_url, tts=args.tts_url, nclips=len(CLIPS), voice=args.voice,
                          ssh="(skipped)" if args.no_ssh else args.ssh, runs=args.runs, out=args.out,
                          push=" + ceto:/opt/speech/samples" if args.push_samples else "",
                          json=f" + {args.json}" if args.json else ""))
        return 0

    res = {"voice": args.voice, "resources": [], "errors": []}
    for base in (args.stt_url, args.tts_url):
        r = request(base, "GET", "/health", timeout=30)
        if r["status"] != 200:
            print(f"{base}/health: HTTP {r['status']}: {r['body'][:300]!r}", file=sys.stderr)
            return 1
    info = get_json(args.tts_url, "/api/model-info", timeout=60)
    model_type = info.get("type") or "?"
    res["tts_model"] = f"{info.get('class_name', '?')} ({model_type})"

    print("rendering STT clips...", file=sys.stderr)
    os.makedirs(os.path.join(args.out, "clips"), exist_ok=True)
    clips = {}
    for name, text in CLIPS.items():
        r = tts_wav(args, text)
        samples, rate = read_wav(r["body"])
        wav16, dur = to_wav16k(samples, rate)
        with open(os.path.join(args.out, "clips", f"{name}.wav"), "wb") as f:
            f.write(wav16)
        clips[name] = {"text": text, "wav": wav16, "dur": dur}

    res["resources"].append(resources(args, "all loaded"))
    steps = [("tts", lambda: bench_tts(args, res)), ("stt", lambda: bench_stt(args, res, clips))]
    if not args.skip_samples:
        steps.append(("samples", lambda: render_samples(args, res, model_type)))
    for name, fn in steps:
        print(f"{name}...", file=sys.stderr)
        try:
            fn()
        except Exception as e:
            res["errors"].append(f"{name}: {type(e).__name__}: {e}")
    res["resources"].append(resources(args, "after bench"))

    print(report(res))
    if args.json:
        for c in res.get("stt", []):
            c.pop("wav", None)
        with open(args.json, "w") as f:
            json.dump(res, f, indent=2, default=str)
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
