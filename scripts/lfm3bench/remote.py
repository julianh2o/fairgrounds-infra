"""t5: HTTP helpers for the LFM3 bench: /tts render and ASR via chat completions.

Server-shape guesses live here on purpose (contract: "keep them in the constants named
below so a live run can fix them in one place"): TTS_PATH and the exact /tts and
chat-completions bodies are NOT verified against a live server. Stdlib only; no I/O
at import time.
"""
import base64
import json
import urllib.error
import urllib.request

TTS_PATH = "/tts"
ASR_PROMPT = "Perform ASR in English."


class RemoteError(Exception):
    pass


def _url(base: str, path: str) -> str:
    """Join base + path, tolerating a trailing slash on base."""
    return base.rstrip("/") + path


def _post(url: str, payload: dict, timeout: float) -> bytes:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.HTTPError as e:
        e.close()
        raise RemoteError("HTTP %d from %s" % (e.code, url))
    except urllib.error.URLError as e:
        raise RemoteError("cannot reach %s: %s" % (url, e.reason))
    except OSError as e:  # e.g. raw socket errors on odd platforms
        raise RemoteError("cannot reach %s: %s" % (url, e))


def tts(base: str, text: str, *, path: str = TTS_PATH, timeout: float = 120.0) -> bytes:
    """Render text to WAV bytes via POST base+path ({"input", "response_format"})."""
    body = _post(_url(base, path), {"input": text, "response_format": "wav"}, timeout)
    if not body.startswith(b"RIFF"):
        raise RemoteError("TTS reply is not a WAV")
    return body


def asr(base: str, wav: bytes, *, timeout: float = 120.0) -> str:
    """Transcribe WAV bytes via POST base + /v1/chat/completions; returns stripped text."""
    payload = {
        "messages": [
            {"role": "system", "content": ASR_PROMPT},
            {"role": "user", "content": [{
                "type": "input_audio",
                "input_audio": {
                    "data": base64.b64encode(wav).decode("ascii"),
                    "format": "wav",
                },
            }]},
        ],
        "temperature": 0,
        "stream": False,
    }
    raw = _post(_url(base, "/v1/chat/completions"), payload, timeout)
    try:
        reply = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise RemoteError("ASR reply is not JSON")
    content = _extract_content(reply)
    if content is None:
        raise RemoteError("ASR reply has no content")
    return content.strip()


def _extract_content(reply) -> str | None:
    """choices[0].message.content as a string, or None when the shape is missing."""
    if not isinstance(reply, dict):
        return None
    choices = reply.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    message = first.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    return content if isinstance(content, str) else None
