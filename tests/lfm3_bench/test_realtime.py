"""t4: one realtime turn over /v1/realtime against a scratch server. Plan-owned: do not edit."""
import base64
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(os.path.dirname(HERE)), "scripts")]
import fakes  # noqa: E402
from lfm3bench import realtime, ws  # noqa: E402

KEYS = {"first_audio_ms", "reply_audio_s", "reply_words", "reply_text", "in_rate", "out_rate", "chunks_sent"}


def tone(seconds, rate):
    return [0.1] * int(round(seconds * rate))


class Rates(unittest.TestCase):
    def test_nested_format(self):
        ev = {"type": "session.created", "session": {"audio": {"input": {"format": {"rate": 16000}},
                                                               "output": {"format": {"rate": 24000}}}}}
        self.assertEqual(realtime.session_rates(ev), (16000, 24000))

    def test_flat_fields(self):
        ev = {"session": {"input_audio_sample_rate": 22050, "output_audio_sample_rate": 44100}}
        self.assertEqual(realtime.session_rates(ev), (22050, 44100))

    def test_nested_wins_over_flat(self):
        ev = {"session": {"audio": {"input": {"format": {"rate": 8000}}}, "input_audio_sample_rate": 22050}}
        self.assertEqual(realtime.session_rates(ev), (8000, 24000))

    def test_defaults(self):
        self.assertEqual(realtime.session_rates({"type": "session.created"}), (16000, 24000))
        self.assertEqual(realtime.session_rates({"session": {"audio": {}}}), (16000, 24000))
        self.assertEqual((realtime.DEFAULT_IN_RATE, realtime.DEFAULT_OUT_RATE), (16000, 24000))

    def test_instructions(self):
        self.assertEqual(realtime.INSTRUCTIONS, "Respond with interleaved text and audio.")


class Turn(unittest.TestCase):
    def serve(self, **kw):
        srv = fakes.FakeWS(fakes.realtime(**kw)).start()
        self.addCleanup(srv.stop)
        return srv

    def turn(self, srv, samples=None, rate=24000, **kw):
        kw.setdefault("pace", False)
        kw.setdefault("timeout", 10)
        if samples is None:
            samples = tone(1.0, rate)
        return realtime.run_turn(srv.url, samples, rate, connect=ws.WebSocket.connect, **kw)

    def test_happy_path(self):
        srv = self.serve(text="Sure, the porch light is on now.", audio_s=0.5)
        r = self.turn(srv)
        self.assertEqual(set(r), KEYS)
        self.assertEqual(r["reply_text"], "Sure, the porch light is on now.")
        self.assertEqual(r["reply_words"], 7)
        self.assertAlmostEqual(r["reply_audio_s"], 0.5, places=3)
        self.assertEqual((r["in_rate"], r["out_rate"]), (16000, 24000))
        self.assertIsInstance(r["first_audio_ms"], float)
        self.assertGreaterEqual(r["first_audio_ms"], 0.0)
        self.assertLess(r["first_audio_ms"], 2000.0)
        self.assertEqual(srv.errors, [])

    def test_message_sequence(self):
        srv = self.serve()
        r = self.turn(srv, samples=tone(1.0, 24000), rate=24000, max_output_tokens=300)
        types = [m["type"] for m in srv.msgs()]
        self.assertEqual(types[0], "session.update")
        self.assertEqual(types[-2:], ["input_audio_buffer.commit", "response.create"])
        self.assertTrue(all(t == "input_audio_buffer.append" for t in types[1:-2]))
        self.assertEqual(len(types[1:-2]), 10)          # 1 s at 16 kHz in 100 ms chunks
        self.assertEqual(r["chunks_sent"], 10)
        upd = srv.msgs("session.update")[0]
        self.assertEqual(upd, {"type": "session.update", "session": {
            "instructions": "Respond with interleaved text and audio.",
            "output_modalities": ["text", "audio"], "max_output_tokens": 300}})
        self.assertEqual(srv.msgs("input_audio_buffer.commit")[0], {"type": "input_audio_buffer.commit"})
        self.assertEqual(srv.msgs("response.create")[0], {"type": "response.create"})

    def test_audio_resampled_to_session_rate(self):
        srv = self.serve()
        self.turn(srv, samples=tone(0.25, 24000), rate=24000)
        appends = srv.msgs("input_audio_buffer.append")
        sizes = [len(base64.b64decode(m["audio"])) for m in appends]
        self.assertEqual(sizes, [3200, 3200, 1600])      # 0.25 s at 16 kHz PCM16
        pcm = base64.b64decode(appends[0]["audio"])
        self.assertEqual(pcm[:2], (3277).to_bytes(2, "little", signed=True))   # round(0.1 * 32767)

    def test_input_rate_from_session(self):
        srv = self.serve(session={"input_audio_sample_rate": 8000, "output_audio_sample_rate": 16000}, audio_s=1.0,
                         out_rate=16000)
        r = self.turn(srv, samples=tone(0.5, 16000), rate=16000)
        sizes = [len(base64.b64decode(m["audio"])) for m in srv.msgs("input_audio_buffer.append")]
        self.assertEqual(sizes, [1600] * 5)
        self.assertEqual((r["in_rate"], r["out_rate"]), (8000, 16000))
        self.assertAlmostEqual(r["reply_audio_s"], 1.0, places=3)

    def test_custom_chunk_ms(self):
        srv = self.serve()
        r = self.turn(srv, samples=tone(1.0, 16000), rate=16000, chunk_ms=200)
        self.assertEqual(r["chunks_sent"], 5)

    def test_first_audio_measured_from_end_of_speech(self):
        srv = self.serve(reply_delay=0.3)
        r = self.turn(srv)
        self.assertGreaterEqual(r["first_audio_ms"], 280.0)
        self.assertLess(r["first_audio_ms"], 2000.0)

    def test_pacing_real_time(self):
        srv = self.serve()
        t = time.perf_counter()
        r = self.turn(srv, samples=tone(0.6, 16000), rate=16000, pace=True)
        elapsed = time.perf_counter() - t
        self.assertEqual(r["chunks_sent"], 6)
        self.assertGreaterEqual(elapsed, 0.45)          # chunk 5 waits until t0 + 0.5 s
        times = [t for t, m in srv.received if m["type"] == "input_audio_buffer.append"]
        self.assertGreaterEqual(times[-1] - times[0], 0.45)

    def test_no_pacing_is_fast(self):
        srv = self.serve()
        t = time.perf_counter()
        self.turn(srv, samples=tone(3.0, 16000), rate=16000, pace=False)
        self.assertLess(time.perf_counter() - t, 2.0)

    def test_transcript_fallback(self):
        srv = self.serve(transcript_only=True, text="hello there friend")
        r = self.turn(srv)
        self.assertEqual(r["reply_text"], "hello there friend")
        self.assertEqual(r["reply_words"], 3)

    def test_no_audio(self):
        srv = self.serve(no_audio=True)
        r = self.turn(srv)
        self.assertIsNone(r["first_audio_ms"])
        self.assertEqual(r["reply_audio_s"], 0.0)

    def test_ignores_unknown_events(self):
        srv = self.serve(extra_events=[{"type": "response.output_item.added", "item": {}},
                                       {"type": "conversation.item.created"}])
        r = self.turn(srv)
        self.assertEqual(r["reply_words"], 7)

    def test_error_event(self):
        srv = self.serve(error_on_create="model is busy")
        with self.assertRaisesRegex(realtime.RealtimeError, "model is busy"):
            self.turn(srv)
        deadline = time.time() + 3
        while srv.client_closed == 0 and time.time() < deadline:
            time.sleep(0.02)
        self.assertEqual(srv.client_closed, 1, "socket must be closed after an error")

    def test_closed_before_done(self):
        srv = self.serve(close_before_done=True)
        with self.assertRaisesRegex(realtime.RealtimeError, "response.done"):
            self.turn(srv)

    def test_empty_clip_does_not_connect(self):
        srv = self.serve()
        with self.assertRaisesRegex(ValueError, "empty clip"):
            self.turn(srv, samples=[])
        time.sleep(0.1)
        self.assertEqual(srv.connections, 0)

    def test_default_connect_is_ws(self):
        srv = self.serve()
        r = realtime.run_turn(srv.url, tone(0.2, 16000), 16000, pace=False, timeout=10)
        self.assertEqual(r["chunks_sent"], 2)


if __name__ == "__main__":
    unittest.main()
