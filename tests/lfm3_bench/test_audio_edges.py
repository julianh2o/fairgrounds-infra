"""t2 edge cases for audio.py (mine, not plan-owned)."""
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
from lfm3bench import audio  # noqa: E402


def wav_with_odd_chunk(pcm16_frames: bytes, rate=8000) -> bytes:
    """A PCM16 WAV whose data chunk is followed by an odd-sized LIST chunk."""
    frames = pcm16_frames
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(frames)) + frames
    body += b"LIST" + struct.pack("<I", 3) + b"abc"  # odd size -> 1 pad byte
    return b"RIFF" + struct.pack("<I", len(body)) + body


class ReadWavEdges(unittest.TestCase):
    def test_odd_sized_trailing_chunk_is_skipped(self):
        src = b"\x00\x00\x10\x27"  # two int16 frames: 0, 10000
        s, rate = audio.read_wav(wav_with_odd_chunk(src))
        self.assertEqual(rate, 8000)
        self.assertEqual(len(s), 2)
        self.assertAlmostEqual(s[0], 0.0)
        self.assertAlmostEqual(s[1], 10000 / 32768.0)

    def test_truncated_riff_header(self):
        for bad in (b"RIFF", b"RIFF\x00\x00\x00\x00WAV"):
            with self.assertRaisesRegex(ValueError, "not a WAV file"):
                audio.read_wav(bad)

    def test_extensible_pcm16(self):
        # WAVE_FORMAT_EXTENSIBLE wrapping PCM16 (subformat tag 1 at fmt offset 24)
        inner = struct.pack("<HHIIHH", 0xFFFE, 1, 16000, 32000, 2, 16)
        inner += struct.pack("<HHI", 22, 16, 3) + struct.pack("<H", 1)
        inner += b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38"
        frames = struct.pack("<2h", 0, -32768)
        body = (b"WAVE" + b"fmt " + struct.pack("<I", len(inner)) + inner
                + b"data" + struct.pack("<I", len(frames)) + frames)
        s, rate = audio.read_wav(b"RIFF" + struct.pack("<I", len(body)) + body)
        self.assertEqual(rate, 16000)
        self.assertEqual(len(s), 2)
        self.assertAlmostEqual(s[0], 0.0)
        self.assertAlmostEqual(s[1], -1.0)

    def test_unsupported_message_names_tag_and_bits(self):
        bad = b"RIFF\x00\x00\x00\x00WAVEfmt \x10\x00\x00\x00" + struct.pack("<HHIIHH", 1, 1, 8000, 8000, 1, 8)
        bad += b"data\x02\x00\x00\x00\x80\x80"
        with self.assertRaises(ValueError) as cm:
            audio.read_wav(bad)
        self.assertIn("tag=1", str(cm.exception))
        self.assertIn("bits=8", str(cm.exception))


class ResampleEdges(unittest.TestCase):
    def test_positions_past_end_use_last_sample(self):
        # 2 -> 5: last positions read past the end
        out = audio.resample([0.0, 1.0], 2, 5)
        self.assertEqual(len(out), 5)
        self.assertAlmostEqual(out[4], 1.0)

    def test_single_sample(self):
        out = audio.resample([0.7], 16000, 24000)
        self.assertEqual(out, [0.7, 0.7])

    def test_input_not_mutated(self):
        src = [0.1, 0.2, 0.3]
        audio.resample(src, 48000, 16000)
        self.assertEqual(src, [0.1, 0.2, 0.3])


class ChunksEdges(unittest.TestCase):
    def test_exact_multiple_no_short_tail(self):
        c = audio.chunks(b"\x00" * 6400, 16000, 100)
        self.assertEqual([len(x) for x in c], [3200, 3200])

    def test_join_identity_odd_length(self):
        pcm = bytes(range(255)) * 13 + b"\x7f"
        self.assertEqual(b"".join(audio.chunks(pcm, 16000, 50)), pcm)

    def test_pcm16_seconds_rounding(self):
        self.assertAlmostEqual(audio.pcm16_seconds(3201, 16000), 0.10003125)


class PcmEdges(unittest.TestCase):
    def test_to_pcm16_just_over_clamp(self):
        self.assertEqual(audio.to_pcm16([1.5]), struct.pack("<h", 32767))
        self.assertEqual(audio.to_pcm16([-1.5]), struct.pack("<h", -32767))

    def test_wav_bytes_empty_is_valid(self):
        s, rate = audio.read_wav(audio.wav_bytes([], 22050))
        self.assertEqual(s, [])
        self.assertEqual(rate, 22050)


if __name__ == "__main__":
    unittest.main()
