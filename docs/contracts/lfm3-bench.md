# Contract: LFM3 bench on ceto (`scripts/lfm3_bench.py`)

Spec: https://iris.julianverse.net/#/docs/spec-mxshyw8jc48c1f (Snapdragon Phase 0). One PR against
`julianh2o/fairgrounds-infra`. Stdlib only (Python 3.10+; this host runs 3.14). Run from arethusa.
No live runs inside the task: never connect to 10.10.0.10, never ssh anywhere, never run ansible.

## Layout (who owns what)

```
scripts/lfm3_bench.py          # t9: CLI only (argparse, dry-run, orchestration). Imports the package below.
scripts/lfm3bench/__init__.py  # t1: empty file
scripts/lfm3bench/stats.py     # t1: percentile, summarize, WER, verdict
scripts/lfm3bench/audio.py     # t2: WAV read/write, PCM16, resample, 100 ms chunks
scripts/lfm3bench/ws.py        # t3: minimal WebSocket client (RFC 6455, ws:// only)
scripts/lfm3bench/realtime.py  # t4: one realtime turn over /v1/realtime, timing
scripts/lfm3bench/remote.py    # t5: HTTP: /tts render, ASR via chat completions
scripts/lfm3bench/probes.py    # t6: VRAM + container RSS over ssh (parsers + commands)
scripts/lfm3bench/clips.py     # t7: the 20 lines, clip cache, --clips-dir loading, plan
scripts/lfm3bench/report.py    # t8: aggregate, markdown table, JSON document
tests/lfm3_bench/*             # plan-owned: never edit. fakes.py = scratch WS/HTTP servers for the tests.
```
Each module is one ticket and stays under ~200 lines. Modules import each other only "downward"
(realtime -> ws, audio; report -> stats; clips -> nothing; CLI -> all). Use
`from lfm3bench import stats` style imports inside the package (the CLI puts `scripts/` on `sys.path`
with `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` before importing).
Tests import the same way (`sys.path` gets `scripts/`). No module may do network, subprocess or file
I/O at import time.

## Protocol evidence (planner, Dec 17 2026; from llama.cpp PR #31269 docs and the llama-swap realtime guide)

- `ws://<host>:8000/v1/realtime`, OpenAI Realtime event names. Audio in is PCM16 mono little-endian,
  base64, at the INPUT rate stated in `session.created` (16 kHz for LFM3); audio out is PCM16 at 24 kHz.
- No server-side turn detection: client sends `input_audio_buffer.append` chunks, then
  `input_audio_buffer.commit` and `response.create`.
- Ask for `output_modalities: ["text","audio"]`; instructions must start with
  `Respond with interleaved text and audio.` (otherwise the model describes the audio).
- Server events used: `session.created`, `session.updated`, `response.output_audio.delta` (`delta` = b64 PCM16),
  `response.output_text.delta` (`delta` = text), `response.output_audio_transcript.delta` (text, may not be sent),
  `response.done`, `error` (`error.message`).
- Exact /tts body and the session.created rate field are NOT verified against a live server: keep them in
  the constants named below so a live run can fix them in one place. Say so in the PR body.

## t1 `stats.py`

```python
P50_MAX_MS = 400.0
P95_MAX_MS = 700.0
WER_MAX = 0.10

def percentile(values, p) -> float
```
Linear interpolation on the sorted values (numpy's default): `k = (n-1) * p / 100`, `f = floor(k)`,
`c = min(f+1, n-1)`, result `v[f] + (v[c]-v[f]) * (k-f)`. `None` entries are dropped first. Empty (after
dropping) -> `ValueError("no values")`. `p` outside 0..100 -> `ValueError`.
Example: `percentile([4, 1, 3, 2], 50) == 2.5`, `percentile([1,2,3,4], 95) == 3.85` (float compare with tolerance).

```python
def summarize(values) -> dict   # {"n": int, "p50": float|None, "p95": float|None, "mean": float|None}
```
Exactly these 4 keys. Drops `None`. Empty -> `{"n": 0, "p50": None, "p95": None, "mean": None}`.
`summarize([100, 200, None, 300]) == {"n": 3, "p50": 200.0, "p95": 290.0, "mean": 200.0}`.

```python
def normalize_words(text) -> list[str]
```
Lowercase; every char that is not `a-z`, `0-9` or `'` becomes a space; split; strip `'` from both ends of
each word; drop words that become empty. `None` -> `[]`.
`normalize_words("Hey, Jules! It's 9:30.") == ["hey", "jules", "it's", "9", "30"]`.

```python
def wer(ref, hyp) -> float
def corpus_wer(pairs) -> float | None
```
`wer`: word-level Levenshtein distance (sub/ins/del cost 1) over `normalize_words`, divided by the number of
reference words. Empty reference -> `ValueError("empty reference")`. Can exceed 1.0.
`wer("the cat sat", "the cat sat down") == 1/3`; `wer("a b c", "") == 1.0`.
`corpus_wer`: pairs of `(ref, hyp)`; pairs with `ref is None` or `hyp is None` or an empty normalized ref are
skipped; result = total edits / total ref words; nothing left -> `None`.

```python
def verdict(p50_ms, p95_ms, wer_value) -> dict
```
```json
{"go": true, "checks": [
  {"name": "p50 first audio", "value": 312.0, "limit": 400.0, "ok": true},
  {"name": "p95 first audio", "value": 650.0, "limit": 700.0, "ok": true},
  {"name": "ASR WER", "value": 0.042, "limit": 0.1, "ok": true}]}
```
Limits are inclusive (`value <= limit`). A `None` value -> that check `ok: false` (so `go: false`).
`go` = all three ok. Checks always in this order with these names.

## t2 `audio.py`

```python
def read_wav(data: bytes) -> tuple[list[float], int]      # (mono samples in -1..1, rate)
def wav_bytes(samples, rate: int) -> bytes                # PCM16 mono WAV (use the `wave` module)
def to_pcm16(samples) -> bytes                            # little-endian int16
def resample(samples, src_rate: int, dst_rate: int) -> list[float]
def chunks(pcm: bytes, rate: int, chunk_ms: int = 100) -> list[bytes]
def pcm16_seconds(nbytes: int, rate: int) -> float        # nbytes / 2 / rate
```
- `read_wav`: RIFF/WAVE walk of chunks; supports PCM16 (tag 1) and float32 (tag 3), WAVE_FORMAT_EXTENSIBLE
  (0xFFFE, real tag at fmt offset 24), any channel count (average to mono). Not RIFF/WAVE ->
  `ValueError("not a WAV file")`. Other formats -> `ValueError` naming the tag/bits.
- `to_pcm16`: clamp each sample to [-1, 1], then `int(round(s * 32767))`. `to_pcm16([1.0, -1.0, 0.0])`
  == `struct.pack("<3h", 32767, -32767, 0)`.
- `resample`: same rate -> a copy. Otherwise linear interpolation; output length `round(len * dst / src)`;
  output sample `i` reads source position `i * src / dst` (interpolate between the two neighbours; a position
  at or past the last sample uses the last sample). Empty -> `[]`. 24000 samples at 24 kHz ->
  16000 samples at 16 kHz; a constant signal stays constant.
- `chunks`: chunk size in bytes = `rate * chunk_ms // 1000 * 2` (16 kHz, 100 ms -> 3200 bytes); last chunk
  may be shorter; empty -> `[]`; `b"".join(chunks(x, ...)) == x`.

## t3 `ws.py`

```python
class WebSocketError(Exception): ...
class WebSocket:
    @classmethod
    def connect(cls, url: str, timeout: float = 10.0) -> "WebSocket"
    def send_json(self, obj) -> None
    def send_text(self, text: str) -> None
    def recv_json(self, timeout: float | None = None) -> dict | None
    def close(self) -> None
```
- `ws://host[:port]/path[?query]` only (default port 80). `wss://` or another scheme ->
  `WebSocketError("only ws:// urls are supported")` (message must contain `ws://`).
- Handshake: `GET <path?query> HTTP/1.1`, `Host`, `Upgrade: websocket`, `Connection: Upgrade`,
  `Sec-WebSocket-Key` (16 random bytes, base64), `Sec-WebSocket-Version: 13`. Read headers up to `\r\n\r\n`
  (bytes after it are the first frame bytes: keep them buffered). Status other than 101 ->
  `WebSocketError` whose message contains `HTTP <status>` (e.g. `HTTP 404`). Wrong
  `Sec-WebSocket-Accept` -> `WebSocketError` containing `accept`.
- Client frames: FIN=1, MASKED (random 4-byte key), opcode 1 for text; 7-bit / 16-bit (126) / 64-bit (127)
  payload lengths.
- `recv_json`: returns the next complete TEXT message parsed with `json.loads`. Reassembles fragmented
  messages (opcode 0 continuations). Ping (9) -> reply pong (10) with the same payload, keep reading.
  Pong and binary messages -> ignored. Close (8) -> send a close frame back (if not already sent), return
  `None`; every later call also returns `None`. `timeout` -> `TimeoutError` (`socket.timeout` is fine,
  it is a subclass) when no complete message arrives in time. Server frames are unmasked (handle a mask
  bit anyway).
- `close()`: send close frame (code 1000) once, close the socket; calling it twice is fine.

## t4 `realtime.py`

```python
INSTRUCTIONS = "Respond with interleaved text and audio."
DEFAULT_IN_RATE = 16000
DEFAULT_OUT_RATE = 24000
class RealtimeError(Exception): ...
def session_rates(event: dict) -> tuple[int, int]
def run_turn(url, samples, rate, *, chunk_ms=100, pace=True, instructions=INSTRUCTIONS,
             max_output_tokens=512, timeout=60.0, connect=None) -> dict
```
`session_rates(session_created_event)`: input rate from `session.audio.input.format.rate`, else
`session.input_audio_sample_rate`, else `DEFAULT_IN_RATE`; output rate from `session.audio.output.format.rate`,
else `session.output_audio_sample_rate`, else `DEFAULT_OUT_RATE`. Missing `session` -> defaults.

`run_turn` (`connect=None` means `ws.WebSocket.connect`; the tests pass the real `connect` to a scratch server):
1. Empty `samples` -> `ValueError("empty clip")` BEFORE connecting.
2. `ws = connect(url, timeout)`. Read events until `type == "session.created"` (ignore others; `error` ->
   `RealtimeError`; `None` -> `RealtimeError("connection closed ...")`). `in_rate, out_rate = session_rates(ev)`.
3. Send exactly:
   `{"type": "session.update", "session": {"instructions": <instructions>, "output_modalities": ["text", "audio"], "max_output_tokens": <max_output_tokens>}}`
   then read until `session.updated` (same error rules).
4. `pcm = audio.to_pcm16(audio.resample(samples, rate, in_rate))`; for each `audio.chunks(pcm, in_rate, chunk_ms)`
   chunk `i` send `{"type": "input_audio_buffer.append", "audio": <base64 ascii str>}`. With `pace=True`,
   before sending chunk `i` sleep until `t0 + i * chunk_ms / 1000` (`t0` = when chunk 0 was sent), so a clip
   streams at real-time speed. `pace=False` sends as fast as possible.
5. End of speech `t_end = time.perf_counter()` right after the last append is sent. Then send
   `{"type": "input_audio_buffer.commit"}` and `{"type": "response.create"}` (in that order, nothing else).
6. Read events until `response.done`:
   `response.output_audio.delta` -> base64-decode `delta`; the first non-empty one sets
   `first_audio_ms = (now - t_end) * 1000`; sum the bytes. `response.output_text.delta` -> append `delta` to
   text. `response.output_audio_transcript.delta` -> append to transcript. `error` ->
   `RealtimeError(<error.message>)`. Socket closed (`None`) before `response.done` ->
   `RealtimeError` whose message contains `response.done`. Other event types are ignored.
7. Always `ws.close()` (try/finally), also on errors.

Returns exactly these keys:
```json
{"first_audio_ms": 182.4, "reply_audio_s": 2.5, "reply_words": 7, "reply_text": "Sure, the porch light is on.",
 "in_rate": 16000, "out_rate": 24000, "chunks_sent": 15}
```
`first_audio_ms` is `None` when no audio delta had bytes. `reply_audio_s = audio.pcm16_seconds(total_bytes, out_rate)`.
`reply_text` = the text deltas joined if non-empty after strip, else the transcript deltas joined; stripped.
`reply_words = len(reply_text.split())`.

## t5 `remote.py`

```python
TTS_PATH = "/tts"
ASR_PROMPT = "Perform ASR in English."
class RemoteError(Exception): ...
def tts(base: str, text: str, *, path: str = TTS_PATH, timeout: float = 120.0) -> bytes
def asr(base: str, wav: bytes, *, timeout: float = 120.0) -> str
```
`base` like `http://10.10.0.10:8000` (no trailing slash needed; tolerate one). Use `urllib.request`.
- `tts`: `POST base+path`, `Content-Type: application/json`, body `{"input": <text>, "response_format": "wav"}`.
  Non-2xx -> `RemoteError` containing `HTTP <status>` (catch `urllib.error.HTTPError`, use `e.code`, and
  `e.close()` it). A 200 whose body does not start with `RIFF` -> `RemoteError("TTS reply is not a WAV")`
  (the test matches the substring `not a WAV`). Returns the body bytes.
- `asr`: `POST base + "/v1/chat/completions"`, JSON body exactly:
  ```json
  {"messages": [{"role": "system", "content": "Perform ASR in English."},
                {"role": "user", "content": [{"type": "input_audio",
                                              "input_audio": {"data": "<base64 wav>", "format": "wav"}}]}],
   "temperature": 0, "stream": false}
  ```
  Returns `choices[0].message.content` stripped. Non-2xx -> `RemoteError` containing `HTTP <status>`;
  missing content -> `RemoteError`. Connection refused / URLError -> `RemoteError`.

## t6 `probes.py`

```python
VRAM_REMOTE = "nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits"
def rss_remote(container: str = "lfm3") -> str   # "sudo -n docker stats --no-stream --format '{{.MemUsage}}' lfm3"
def ssh_cmd(target: str, remote: str, ssh_config: str | None = None) -> list[str]
def parse_nvidia_smi(text: str) -> int
def parse_docker_mem(text: str) -> float
def probe(target: str, container: str = "lfm3", ssh_config: str | None = None, run=None) -> dict
```
- `ssh_cmd("ansible@10.10.0.10", VRAM_REMOTE, "/r/ssh.config")` ==
  `["ssh", "-F", "/r/ssh.config", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "ansible@10.10.0.10", VRAM_REMOTE]`;
  with `ssh_config=None` the `"-F", path` pair is left out.
- `parse_nvidia_smi`: one integer MiB per non-blank line, summed (`"2345\n"` -> 2345, `"2345\n100\n"` -> 2445).
  No numbers / a non-integer line -> `ValueError`.
- `parse_docker_mem`: the part before ` / `, `<number><unit>`; units `B`, `KiB`, `MiB`, `GiB`, `TiB` (1024-based)
  and `kB`, `KB`, `MB`, `GB` (1000-based), result in MiB. `"1.5GiB / 3GiB"` -> 1536.0; `"512MiB / 3GiB"` -> 512.0;
  `"1.5GB / 3GB"` -> 1430.511474609375 (1.5e9 / 1048576). Garbage -> `ValueError`.
- `probe`: `run(cmd_list) -> str stdout` (default: `subprocess.run(cmd, capture_output=True, text=True, timeout=20)`,
  non-zero exit -> raise `RuntimeError(stderr)`). Runs the VRAM command then the RSS command, both via `ssh_cmd`.
  Never raises: any exception (run or parse) is recorded as a string in `errors` and that value is `None`.
  Returns `{"vram_mib": 2345 | None, "rss_mib": 1536.0 | None, "errors": []}`.

## t7 `clips.py`

```python
LINES = [...]   # exactly 20 distinct short English lines (3-20 words each), voice-assistant style
def plan_clips(out_dir, clips_dir=None, limit=None) -> list[dict]
def prepare_clips(out_dir, tts_fn, clips_dir=None, limit=None) -> list[dict]
```
Clip dict, exactly these keys:
`{"id": "tts-01", "text": "Turn the porch light on.", "wav": "<out_dir>/clips/tts-01.wav", "source": "tts", "cached": true}`
- TTS clips: `LINES[:limit]` (`limit=None` = all 20), ids `tts-01`..`tts-20` (1-based, 2 digits), wav path
  `os.path.join(out_dir, "clips", f"{id}.wav")`, source `"tts"`, text = the line. `cached` = the wav exists
  with size > 0.
- User clips (only if `clips_dir`): every file in `clips_dir` (not recursive) whose name ends in `.wav`
  (case-insensitive), sorted by name; id `"user-" + stem`; wav = that path; source `"user"`; text = sidecar
  `<stem>.txt` content stripped, or `None` when there is no sidecar or it is blank; `cached: true`.
  `limit` does NOT apply to user clips. Missing `clips_dir` -> `FileNotFoundError`.
- `plan_clips` touches nothing (no dirs created, no files written).
- `prepare_clips`: same list, but for each TTS clip not cached it calls `tts_fn(text) -> wav bytes`, creates
  `out_dir/clips/` as needed, writes the wav and also `tts-NN.txt` with the text. Cached clips never call
  `tts_fn`. Returned dicts have `cached` as it was BEFORE rendering.

## t8 `report.py`

Per-clip result record (built by the CLI, consumed here), exactly these keys:
```json
{"id": "tts-01", "source": "tts", "text": "Turn the porch light on.", "first_audio_ms": 312.5,
 "reply_audio_s": 2.4, "reply_words": 6, "reply_text": "...", "asr_text": "turn the porch light on",
 "wer": 0.0, "error": null}
```
(`wer` is `stats.wer(text, asr_text)` or `None` when either is missing; `error` is a string when the turn failed.)

```python
def aggregate(results) -> dict
def render_markdown(summary, probes) -> str
def to_json(summary, probes, results, config) -> dict
```
- `aggregate` -> exactly
  `{"clips": n, "errors": <count with error>, "first_audio_ms": summarize, "reply_audio_s": summarize,
    "reply_words": summarize, "wer": corpus_wer([(text, asr_text) ...]), "verdict": verdict(p50, p95, wer)}`
  where the summaries skip records with an `error` and the verdict uses `first_audio_ms` p50/p95.
- `render_markdown(summary, probes)` (`probes` is the t6 dict or `None`). Lines, in order:
  ```
  | metric | n | p50 | p95 | mean |
  |---|---|---|---|---|
  | first audio (ms) | 20 | 312 | 650 | 330 |
  | reply audio (s) | 20 | 2.40 | 4.10 | 2.61 |
  | reply words | 20 | 7.0 | 12.0 | 7.6 |

  ASR WER: 4.2%
  VRAM: 2345 MiB
  container RSS: 1536 MiB
  clips: 20 (0 errors)
  Verdict: GO (p50 first audio 312 <= 400 ms, p95 first audio 650 <= 700 ms, ASR WER 4.2% <= 10%)
  ```
  Formats: ms `"%.0f"`, seconds `"%.2f"`, words `"%.1f"`, WER `"%.1f%%"` of value*100, MiB `"%.0f"`; any
  `None` -> `-` in the table and `n/a` on the value lines (`ASR WER: n/a`, `VRAM: n/a`). Last line starts with
  `Verdict: GO` or `Verdict: SCRAP`. GO lists all three checks; SCRAP lists the failing checks only, joined
  by `, `. Check text: `<name> <value> <op> <limit>` where op is `<=` (ok) or `>` (failed); latency checks
  are `p50 first audio 312 <= 400 ms` (value `%.0f`, limit `%.0f`, then ` ms`); the WER check is
  `ASR WER 4.2% <= 10%` (value `%.1f%%` of value*100, limit `%g%%` of limit*100). A `None` value prints
  `n/a`. Examples: `Verdict: SCRAP (p50 first audio 510 > 400 ms)`,
  `Verdict: SCRAP (p50 first audio n/a > 400 ms, p95 first audio n/a > 700 ms, ASR WER n/a > 10%)`.
  The verdict and limits come from `summary["verdict"]` (do not recompute them). A blank line separates the
  table from the value lines; the text ends with a newline.
- `to_json` -> `{"config": config, "summary": summary, "probes": probes, "clips": results}` and must survive
  `json.dumps`.

## t9 CLI `scripts/lfm3_bench.py`

```
--base      http://10.10.0.10:8000           HTTP base (tts, chat)
--ws        <base with http->ws>/v1/realtime  realtime url (default derived from --base)
--out       tmp/lfm3-bench                     clip cache + results (tmp/ is gitignored)
--clips-dir DIR                                extra WAVs (+ .txt sidecars)
--limit N                                      only the first N TTS lines
--json PATH                                    also write the to_json document here
--ssh       ansible@10.10.0.10                 probe target; --no-probe skips probes
--container lfm3
--no-asr                                       skip the ASR pass
--no-pace                                      stream as fast as possible (default: real time)
--dry-run
```
`main(argv=None) -> int`; `if __name__ == "__main__": sys.exit(main())`. ssh uses `-F <repo>/ssh.config`.
- `--clips-dir` given but not a directory -> print `clips dir not found: <path>` to stderr, exit 2 (dry-run too).
- `--dry-run`: print a plan to stdout and exit 0. First line exactly `DRY RUN: nothing will be sent`. Must
  contain a line `clips: <total> (<cached> cached)` (e.g. `clips: 20 (0 cached)`), one line per clip containing
  its id, the base url, the ws url, the out dir, and the two ssh probe commands (or `probes: skipped`).
  Suggested layout: `base: ...`, `ws: ...`, `out: ...`, `clips: N (M cached)`, `  tts-01 <wav path>` per clip,
  `probe: <" ".join(ssh_cmd)>` per probe. ws default = `--base` with `http` -> `ws` (and `https` -> `wss`),
  trailing `/` stripped, plus `/v1/realtime`.
  Uses `clips.plan_clips` only. Creates NO files or dirs, opens no sockets, runs no subprocess.
- Live run: `prepare_clips(out, lambda t: remote.tts(base, t))`; per clip: read wav, `realtime.run_turn(ws, ...)`
  (pace unless `--no-pace`), then unless `--no-asr` `remote.asr(base, <wav file bytes>)` (the exact bytes of
  the clip file, not re-encoded) and per-clip `wer` (only when the clip has text). Every record has all 10
  keys from the t8 record shape (unset values `None`). A failing clip (any Exception) gets
  `error: f"{type(e).__name__}: {e}"` and the run continues. Probes: `probes.probe(args.ssh, args.container,
  os.path.join(REPO, "ssh.config"))` where `REPO` is the repo root (parent of `scripts/`), skipped with
  `--no-probe` (probes = `None`). Order after the clips: probes, print `render_markdown` to stdout, then
  `--json` writes `report.to_json(summary, probes, results, vars(args))` with `json.dump(..., indent=2)`.
  Progress lines go to stderr. Exit 0 when the run
  completed (GO or SCRAP alike), 1 when clip preparation fails (before any websocket connection).

## Ownership
- Clip text: `clips.LINES` (TTS) or the sidecar `.txt` (user clips). The bench never transcribes to get a reference.
- Timing: `realtime.run_turn` owns `t_end` and `first_audio_ms`; nothing else measures latency.
- Thresholds: `stats.P50_MAX_MS / P95_MAX_MS / WER_MAX` only; `report` and the CLI read them, never re-type them.
- Server-shape guesses (`remote.TTS_PATH`, tts body, `session_rates` fields): only in those places.
- `tests/lfm3_bench/` and this contract are plan-owned: never edit them.

## Tickets
| id | files | may assume |
|----|-------|-----------|
| t1 | `scripts/lfm3bench/__init__.py` (empty), `scripts/lfm3bench/stats.py` | base |
| t2 | `scripts/lfm3bench/audio.py` | t1 (package exists) |
| t3 | `scripts/lfm3bench/ws.py` | t1 |
| t4 | `scripts/lfm3bench/realtime.py` | t2, t3 |
| t5 | `scripts/lfm3bench/remote.py` | t1 |
| t6 | `scripts/lfm3bench/probes.py` | t1 |
| t7 | `scripts/lfm3bench/clips.py` | t1 |
| t8 | `scripts/lfm3bench/report.py` | t1 |
| t9 | `scripts/lfm3_bench.py`, `scripts/README.md` (add a short `## lfm3_bench.py` section) | t1-t8 |

## Gate
```
bash tests/lfm3_bench/gate.sh {tests}
```
Runs `python3 -m unittest -v <tests>` (stdlib only, `PYTHONDONTWRITEBYTECODE=1`), then, if
`scripts/lfm3_bench.py` exists, `python3 scripts/lfm3_bench.py --dry-run` (must exit 0). Green = exit 0.
Run all: `bash tests/lfm3_bench/gate.sh`. The tests start scratch servers on 127.0.0.1 only.
The planner checked these tests against a throwaway reference implementation (all 129 pass, 3 runs, ~12 s);
if a test looks impossible, re-read this contract before suspecting the test.

## PR body must list
That no live run happened; the unverified guesses (`/tts` body `{"input","response_format"}`, the session.created
rate fields, `session.updated` being sent); how to run it (`python3 scripts/lfm3_bench.py --json tmp/lfm3.json`);
the go/scrap thresholds.
