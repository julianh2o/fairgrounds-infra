"""WAV read/write, PCM16, linear resample, fixed-size chunks. Stdlib only."""
import io
import struct
import wave


def read_wav(data: bytes) -> tuple[list[float], int]:
    """Parse WAV bytes -> (mono samples in -1..1, sample rate).

    RIFF/WAVE chunk walk. Supports PCM16 (tag 1), float32 (tag 3) and
    WAVE_FORMAT_EXTENSIBLE (0xFFFE, real tag at fmt offset 24). Any channel
    count is averaged down to mono.
    """
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        raise ValueError("not a WAV file")
    fmt = None
    raw = None
    pos = 12
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        body = data[pos + 8:pos + 8 + size]
        if cid == b"fmt ":
            fmt = body
        elif cid == b"data":
            raw = body
        pos += 8 + size + (size & 1)
    if fmt is None or raw is None or len(fmt) < 16:
        raise ValueError("not a WAV file")
    tag, channels, rate, _bps, _align, bits = struct.unpack_from("<HHIIHH", fmt, 0)
    if channels < 1:
        raise ValueError(f"bad channel count {channels}")
    if tag == 0xFFFE:
        if len(fmt) < 26:
            raise ValueError("truncated WAVE_FORMAT_EXTENSIBLE fmt chunk")
        tag = struct.unpack_from("<H", fmt, 24)[0]
    if tag == 1 and bits == 16:
        kind, width = "i16", 2
    elif tag == 3 and bits == 32:
        kind, width = "f32", 4
    else:
        raise ValueError(f"unsupported WAV format: tag={tag} bits={bits}")
    frame_bytes = width * channels
    n_frames = len(raw) // frame_bytes
    samples: list[float] = []
    for i in range(n_frames):
        if kind == "i16":
            frame = struct.unpack_from("<%dh" % channels, raw, i * frame_bytes)
            samples.append(sum(frame) / (channels * 32768.0))
        else:
            frame = struct.unpack_from("<%df" % channels, raw, i * frame_bytes)
            samples.append(sum(frame) / channels)
    return samples, rate


def to_pcm16(samples) -> bytes:
    """Clamp each sample to [-1, 1] and encode little-endian int16."""
    out = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, float(s)))
        out += struct.pack("<h", int(round(v * 32767)))
    return bytes(out)


def wav_bytes(samples, rate: int) -> bytes:
    """PCM16 mono WAV bytes for `samples` at `rate`."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(to_pcm16(samples))
    return buf.getvalue()


def resample(samples, src_rate: int, dst_rate: int) -> list[float]:
    """Linear interpolation to dst_rate; same rate -> a copy. Positions at or
    past the last sample use the last sample."""
    if src_rate == dst_rate:
        return list(samples)
    n = len(samples)
    if n == 0:
        return []
    out_len = round(n * dst_rate / src_rate)
    last = n - 1
    out = []
    for i in range(out_len):
        pos = i * src_rate / dst_rate
        f = int(pos)
        frac = pos - f
        a = samples[f] if f <= last else samples[last]
        b = samples[f + 1] if f + 1 <= last else samples[last]
        out.append(a + (b - a) * frac)
    return out


def chunks(pcm: bytes, rate: int, chunk_ms: int = 100) -> list[bytes]:
    """Split PCM16 into chunk_ms pieces; the last chunk may be shorter."""
    size = rate * chunk_ms // 1000 * 2
    if size <= 0:
        raise ValueError(f"bad chunk size {size}")
    return [pcm[i:i + size] for i in range(0, len(pcm), size)]


def pcm16_seconds(nbytes: int, rate: int) -> float:
    """Duration in seconds of `nbytes` of PCM16 mono at `rate`."""
    return nbytes / 2 / rate
