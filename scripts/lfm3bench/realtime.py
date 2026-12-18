"""One realtime turn over /v1/realtime with first-audio timing. Stdlib only. t4."""
import base64
import time

from lfm3bench import audio, ws

INSTRUCTIONS = "Respond with interleaved text and audio."
DEFAULT_IN_RATE = 16000
DEFAULT_OUT_RATE = 24000


class RealtimeError(Exception):
    pass


def _dig(d, *keys):
    """Nested dict get; None if any level is missing or not a dict."""
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def session_rates(event: dict) -> tuple[int, int]:
    """(in_rate, out_rate) from a session.created event.

    Tries session.audio.input.format.rate first, then the flat
    session.input_audio_sample_rate, then DEFAULT_IN_RATE (same for output).
    """
    session = event.get("session") if isinstance(event, dict) else None
    if not isinstance(session, dict):
        session = {}
    in_rate = _dig(session, "audio", "input", "format", "rate")
    if not isinstance(in_rate, int):
        flat = session.get("input_audio_sample_rate")
        in_rate = flat if isinstance(flat, int) else DEFAULT_IN_RATE
    out_rate = _dig(session, "audio", "output", "format", "rate")
    if not isinstance(out_rate, int):
        flat = session.get("output_audio_sample_rate")
        out_rate = flat if isinstance(flat, int) else DEFAULT_OUT_RATE
    return in_rate, out_rate


def _read_until(sock, wanted, timeout):
    """Read events until one has type == wanted. Returns the event dict.

    Raises RealtimeError on an error event or a closed socket; other event
    types are ignored. Raises TimeoutError if no event arrives in time.
    """
    while True:
        ev = sock.recv_json(timeout=timeout)
        if ev is None:
            raise RealtimeError(f"connection closed before {wanted}")
        t = ev.get("type")
        if t == wanted:
            return ev
        if t == "error":
            err = ev.get("error") or {}
            raise RealtimeError(err.get("message") if isinstance(err, dict) else str(err))


def run_turn(url, samples, rate, *, chunk_ms=100, pace=True, instructions=INSTRUCTIONS,
             max_output_tokens=512, timeout=60.0, connect=None) -> dict:
    """Stream one clip through /v1/realtime and time the reply. See contract t4."""
    if not samples:
        raise ValueError("empty clip")
    if connect is None:
        connect = ws.WebSocket.connect

    sock = connect(url, timeout)
    try:
        # 2. wait for session.created, take the rates from it
        ev = _read_until(sock, "session.created", timeout)
        in_rate, out_rate = session_rates(ev)

        # 3. configure the session exactly as the contract states
        sock.send_json({"type": "session.update", "session": {
            "instructions": instructions,
            "output_modalities": ["text", "audio"],
            "max_output_tokens": max_output_tokens}})
        _read_until(sock, "session.updated", timeout)

        # 4. stream resampled PCM16 in chunk_ms chunks, paced to real time
        pcm = audio.to_pcm16(audio.resample(samples, rate, in_rate))
        parts = audio.chunks(pcm, in_rate, chunk_ms)
        t0 = None
        for i, part in enumerate(parts):
            if pace:
                if t0 is None:
                    t0 = time.perf_counter()
                else:
                    delay = t0 + i * chunk_ms / 1000.0 - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
            sock.send_json({"type": "input_audio_buffer.append",
                            "audio": base64.b64encode(part).decode("ascii")})
            if t0 is None:
                t0 = time.perf_counter()
        chunks_sent = len(parts)

        # 5. end of speech, then commit + response.create
        t_end = time.perf_counter()
        sock.send_json({"type": "input_audio_buffer.commit"})
        sock.send_json({"type": "response.create"})

        # 6. collect deltas until response.done
        first_audio_ms = None
        total_bytes = 0
        text_parts = []
        transcript_parts = []
        while True:
            ev = sock.recv_json(timeout=timeout)
            if ev is None:
                raise RealtimeError("connection closed before response.done")
            t = ev.get("type")
            if t == "response.output_audio.delta":
                data = base64.b64decode(ev.get("delta") or "")
                if data:
                    if first_audio_ms is None:
                        first_audio_ms = (time.perf_counter() - t_end) * 1000.0
                    total_bytes += len(data)
            elif t == "response.output_text.delta":
                text_parts.append(ev.get("delta") or "")
            elif t == "response.output_audio_transcript.delta":
                transcript_parts.append(ev.get("delta") or "")
            elif t == "response.done":
                break
            elif t == "error":
                err = ev.get("error") or {}
                raise RealtimeError(err.get("message") if isinstance(err, dict) else str(err))
    finally:
        # 7. always close the socket
        sock.close()

    reply_text = "".join(text_parts)
    if not reply_text.strip():
        reply_text = "".join(transcript_parts)
    reply_text = reply_text.strip()
    return {
        "first_audio_ms": first_audio_ms,
        "reply_audio_s": audio.pcm16_seconds(total_bytes, out_rate),
        "reply_words": len(reply_text.split()),
        "reply_text": reply_text,
        "in_rate": in_rate,
        "out_rate": out_rate,
        "chunks_sent": chunks_sent,
    }
