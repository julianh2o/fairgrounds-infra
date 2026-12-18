"""t2: WAV / PCM16 / resample / chunk helpers. Plan-owned: do not edit."""
import io
import os
import struct
import sys
import unittest
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
import fakes  # noqa: E402
from lfm3bench import audio  # noqa: E402


def float32_wav(samples, rate, channels=1, extensible=False):
    data = struct.pack("<%df" % len(samples), *samples)
    if extensible:
        fmt = struct.pack("<HHIIHH", 0xFFFE, channels, rate, rate * 4 * channels, 4 * channels, 32)
        fmt += struct.pack("<HHI", 22, 32, 0) + struct.pack("<H", 3) + b"\x00\x00\x00\x00\x10\x00\x80\x00\x00\xaa\x00\x38\x9b\x71"
    else:
        fmt = struct.pack("<HHIIHH", 3, channels, rate, rate * 4 * channels, 4 * channels, 32)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"LIST" + struct.pack("<I", 4) + b"INFO"   # an extra chunk to skip
    body += b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


class ReadWav(unittest.TestCase):
    def test_pcm16_mono(self):
        s, rate = audio.read_wav(fakes.make_wav(0.1, 16000))
        self.assertEqual(rate, 16000)
        self.assertEqual(len(s), 1600)
        self.assertTrue(all(-1.0 <= x <= 1.0 for x in s))
        self.assertAlmostEqual(max(s), 0.3, places=2)

    def test_stereo_mixed_to_mono(self):
        s, rate = audio.read_wav(fakes.make_wav(0.1, 24000, channels=2))
        self.assertEqual(rate, 24000)
        self.assertEqual(len(s), 2400)
        self.assertAlmostEqual(max(s), 0.3, places=2)

    def test_float32_and_extensible(self):
        for ext in (False, True):
            s, rate = audio.read_wav(float32_wav([0.5, -0.25, 0.0], 22050, extensible=ext))
            self.assertEqual(rate, 22050)
            self.assertEqual(len(s), 3)
            self.assertAlmostEqual(s[0], 0.5)
            self.assertAlmostEqual(s[1], -0.25)

    def test_float32_stereo(self):
        s, _ = audio.read_wav(float32_wav([0.5, 0.1, -0.5, -0.1], 8000, channels=2))
        self.assertEqual(len(s), 2)
        self.assertAlmostEqual(s[0], 0.3)
        self.assertAlmostEqual(s[1], -0.3)

    def test_not_wav(self):
        with self.assertRaisesRegex(ValueError, "not a WAV file"):
            audio.read_wav(b"ID3\x03 definitely an mp3")
        with self.assertRaisesRegex(ValueError, "not a WAV file"):
            audio.read_wav(b"")

    def test_unsupported_format(self):
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(1)   # 8-bit PCM: not supported
            w.setframerate(8000)
            w.writeframes(b"\x80" * 10)
        with self.assertRaises(ValueError):
            audio.read_wav(out.getvalue())


class Pcm(unittest.TestCase):
    def test_to_pcm16_exact(self):
        self.assertEqual(audio.to_pcm16([1.0, -1.0, 0.0]), struct.pack("<3h", 32767, -32767, 0))

    def test_to_pcm16_clamps(self):
        self.assertEqual(audio.to_pcm16([2.0, -3.0]), struct.pack("<2h", 32767, -32767))
        self.assertEqual(audio.to_pcm16([]), b"")

    def test_wav_round_trip(self):
        src = [0.0, 0.5, -0.5, 0.25]
        back, rate = audio.read_wav(audio.wav_bytes(src, 16000))
        self.assertEqual(rate, 16000)
        self.assertEqual(len(back), 4)
        for a, b in zip(src, back):
            self.assertAlmostEqual(a, b, places=3)
        with wave.open(io.BytesIO(audio.wav_bytes(src, 16000))) as w:
            self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()), (1, 2, 16000))

    def test_seconds(self):
        self.assertEqual(audio.pcm16_seconds(48000, 24000), 1.0)
        self.assertEqual(audio.pcm16_seconds(0, 24000), 0.0)


class Resample(unittest.TestCase):
    def test_same_rate_copy(self):
        src = [0.1, 0.2]
        out = audio.resample(src, 16000, 16000)
        self.assertEqual(out, src)
        self.assertIsNot(out, src)

    def test_down_length_and_constant(self):
        out = audio.resample([0.25] * 24000, 24000, 16000)
        self.assertEqual(len(out), 16000)
        self.assertTrue(all(abs(x - 0.25) < 1e-9 for x in out))

    def test_up_linear(self):
        out = audio.resample([0.0, 1.0], 1, 2)
        self.assertEqual(len(out), 4)
        self.assertAlmostEqual(out[0], 0.0)
        self.assertAlmostEqual(out[1], 0.5)
        self.assertAlmostEqual(out[2], 1.0)

    def test_empty(self):
        self.assertEqual(audio.resample([], 24000, 16000), [])


class Chunks(unittest.TestCase):
    def test_100ms_at_16k(self):
        pcm = b"\x00\x01" * 16000   # 1 s
        c = audio.chunks(pcm, 16000)
        self.assertEqual(len(c), 10)
        self.assertTrue(all(len(x) == 3200 for x in c))
        self.assertEqual(b"".join(c), pcm)

    def test_short_tail(self):
        pcm = b"\x00\x00" * 1700
        c = audio.chunks(pcm, 16000, 100)
        self.assertEqual([len(x) for x in c], [3200, 200])
        self.assertEqual(b"".join(c), pcm)

    def test_other_size_and_empty(self):
        self.assertEqual([len(x) for x in audio.chunks(b"\x00" * 9600, 24000, 200)], [9600])
        self.assertEqual(audio.chunks(b"", 16000), [])


if __name__ == "__main__":
    unittest.main()
