"""t7: the 20 TTS lines, clip cache and --clips-dir loading. No I/O at import."""
import os

# Exactly 20 distinct voice-assistant style lines, 3-20 words each, stripped.
LINES = [
    "Turn the porch light on.",
    "What time is it right now?",
    "Set a timer for ten minutes.",
    "Play something calm in the kitchen.",
    "Is it going to rain today?",
    "Add milk to the shopping list.",
    "How long until the timer goes off?",
    "Turn the music down a little.",
    "Tell me a short joke please.",
    "Remind me to call Bri at six.",
    "What is on my calendar tomorrow?",
    "Switch the living room to warm light.",
    "Start a stopwatch for the workout.",
    "Read me the latest news headline.",
    "Lock the front door when I leave.",
    "How many steps have I walked today?",
    "Play white noise for twenty minutes.",
    "Translate good morning into Spanish.",
    "Cancel all my reminders for tonight.",
    "Turn off every light in the house.",
]


def _cached(wav_path):
    try:
        return os.path.getsize(wav_path) > 0
    except OSError:
        return False


def _tts_clips(out_dir, limit):
    lines = LINES if limit is None else LINES[:limit]
    clip_dir = os.path.join(out_dir, "clips")
    out = []
    for i, line in enumerate(lines, start=1):
        cid = f"tts-{i:02d}"
        wav = os.path.join(clip_dir, f"{cid}.wav")
        out.append({"id": cid, "text": line, "wav": wav,
                    "source": "tts", "cached": _cached(wav)})
    return out


def _read_sidecar(path):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
    except OSError:
        return None
    return text or None


def _user_clips(clips_dir):
    if not os.path.isdir(clips_dir):
        raise FileNotFoundError(clips_dir)
    names = sorted(
        n for n in os.listdir(clips_dir)
        if n.lower().endswith(".wav")
        and os.path.isfile(os.path.join(clips_dir, n))
    )
    out = []
    for name in names:
        path = os.path.join(clips_dir, name)
        stem = name[: -len(".wav")]
        out.append({"id": "user-" + stem,
                    "text": _read_sidecar(os.path.join(clips_dir, stem + ".txt")),
                    "wav": path, "source": "user", "cached": True})
    return out


def plan_clips(out_dir, clips_dir=None, limit=None):
    """Return clip dicts without touching the disk (except stat/read for flags)."""
    plan = _tts_clips(out_dir, limit)
    if clips_dir is not None:
        plan += _user_clips(clips_dir)
    return plan


def prepare_clips(out_dir, tts_fn, clips_dir=None, limit=None):
    """Like plan_clips, but render uncached TTS clips via tts_fn(text) -> wav bytes."""
    plan = plan_clips(out_dir, clips_dir, limit)
    clip_dir = os.path.join(out_dir, "clips")
    for clip in plan:
        if clip["source"] != "tts" or clip["cached"]:
            continue
        wav = tts_fn(clip["text"])
        os.makedirs(clip_dir, exist_ok=True)
        with open(clip["wav"], "wb") as f:
            f.write(wav)
        with open(clip["wav"][: -len(".wav")] + ".txt", "w", encoding="utf-8") as f:
            f.write(clip["text"])
    return plan
