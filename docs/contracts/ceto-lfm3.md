# Contract: ceto speech, Speaches + Chatterbox -> LFM3-Audio-2B (llama.cpp)

Spec: https://iris.julianverse.net/#/docs/spec-mxshm6p436ca15. One PR against `julianh2o/fairgrounds-infra`.
Do NOT run ansible against ceto, do NOT touch iris-board, do NOT change any other service.

## Evidence (checked by the planner, Dec 17 2026)

- Tag: `ghcr.io/ggml-org/llama.cpp:server-cuda-b12033` exists (ghcr manifest 200, amd64 + arm64). b11960 and
  b11977 also exist; b12033 is the newest found and the one whose `--help` was captured.
- `docker run <image> --help` output is saved at `tests/speech/llama-server-help-b12033.txt` (plan-owned).
  Relevant lines: `-hf, -hfr, --hf-repo <user>/<model>[:quant]` ("mmproj is also downloaded automatically"),
  `-ngl, --gpu-layers, --n-gpu-layers N`, `-c, --ctx-size N`, `--temp, --temperature N`,
  `-fa, --flash-attn [on|off|auto]` (takes a value now; a bare `-fa` is wrong), `--host HOST`, `--port PORT`
  (default 9931 in this build, so `--port 8080` is required).
- The server help has NO realtime / tts / vocoder options. The model card says `/v1/realtime` works on
  `llama serve` b11960+ with no extra flag; `--tts-voice`/`--tts-lang` belong to `llama-tts`, not the server.
  So: no extra flags. Do not invent any (the test rejects any flag not in the help snapshot).
- Image entrypoint `/app/llama-server`, env `LLAMA_ARG_HOST=0.0.0.0 LLAMA_ARG_PORT=8080`, image HEALTHCHECK is
  `["CMD","curl","-f","http://localhost:8080/health"]`, so curl exists in the image.
- Turing (sm_75) kernels: NOT verified (could not inspect `libggml-cuda.so` here). Say so in the PR body.

## Shapes

### Playbook var (owner: `playbooks/services/deploy_speech.yaml`, play `vars:`)
```yaml
speech_llama_image: ghcr.io/ggml-org/llama.cpp:server-cuda-b12033
```
The tag lives ONLY here; the template references `{{ speech_llama_image }}`. Exactly this string (tests pin it).

### Compose (`templates/speech-compose.yml.j2`), full target content
The template must render with ONLY the play's `vars:` (no `hostvars`, no `speech_stt_model`).
```yaml
name: speech

services:
  # LFM3-Audio-2B on llama.cpp (chat, /v1/realtime, /tts) on :8000
  lfm3:
    image: "{{ speech_llama_image }}"
    container_name: lfm3
    restart: unless-stopped
    ports:
      - "8000:8080"
    environment:
      - LLAMA_CACHE=/models
    volumes:
      - /opt/speech/models:/models
    command: >-
      -hf LiquidAI/LFM3-Audio-2B-GGUF:Q8_0 --host 0.0.0.0 --port 8080
      -ngl 99 -c 8192 --temp 0 -fa on
    mem_limit: 3g
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 900s
```
Rules: one service, key `lfm3`. `ports` exactly `["8000:8080"]`. `volumes` exactly the one entry. No comment or
string may contain `speaches`, `chatterbox`, `guard` or `hostvars` (case-insensitive).

### Playbook (`playbooks/services/deploy_speech.yaml`)
- One play, `hosts: ceto`, `become: yes`. Play name/header comment may change (e.g. "Deploy speech (LFM3)").
- `vars`: `speech_llama_image` (above) and `speech_cuda_smoke_image` (unchanged). Remove `speech_stt_model`.
- `pre_tasks`: the six existing tasks first, unchanged, same names, same order. Then ONE new task:
  ```yaml
  - name: Remove the old speech containers
    community.docker.docker_container:
      name: "{{ item }}"
      state: absent
    loop:
      - speaches
      - chatterbox
      - speech-guard
  ```
  (`state: absent` on a missing container is a no-op, so it is idempotent.) This task is the ONLY place in the
  playbook allowed to say speaches/chatterbox/guard; strip those words from comments elsewhere.
- `roles`: one `docker_service` role with vars exactly:
  `service_name: speech`, `compose_template: speech-compose.yml.j2`, `service_directories: [models]`,
  `docker_compose_state: present`. No `config_files`.
- `post_tasks` (they run on ceto, so 127.0.0.1 is ceto):
  ```yaml
  - name: Wait for llama.cpp health (first start downloads ~3 GB)
    ansible.builtin.uri:
      url: http://127.0.0.1:8000/health
      status_code: 200
    register: speech_health
    until: speech_health.status == 200
    retries: 90
    delay: 10

  - name: Ask LFM3 for a short reply
    ansible.builtin.uri:
      url: http://127.0.0.1:8000/v1/chat/completions
      method: POST
      body_format: json
      body:
        messages:
          - role: user
            content: Say hello in five words.
      timeout: 120
    register: speech_chat

  - name: Check the reply is not empty
    ansible.builtin.assert:
      that:
        - speech_chat.json.choices[0].message.content | length > 0
  ```
  Health before chat. retries * delay >= 900. The emptiness check must mention the registered var and `content`.
- Leave `/opt/speech/{speaches-cache,chatterbox-cache,voices,guard,samples}` on disk: no task deletes them.

### CI triggers (`playbook_triggers.yml`), `speech` entry
```yaml
  - name: speech
    playbook: playbooks/services/deploy_speech.yaml
    paths:
      - templates/speech-compose.yml.j2
      - playbooks/services/deploy_speech.yaml
```
`playbooks/deploy_all_services.yaml` keeps its single `import_playbook: services/deploy_speech.yaml` (its `name:`
may become "Deploy speech (LFM3)"; nothing else there changes).

### Proxy/monitoring entry (`config/services.yaml`)
Replace BOTH "Speech to text" and "Text to speech" entries (and their shared comment) with exactly:
```yaml
  # Speech on ceto's GPU (deploy_speech.yaml). health_path is what Gatus checks.
  - name: Speech (LFM3)
    description: "LFM3-Audio-2B on ceto's GPU (llama.cpp: chat, /v1/realtime, /tts)"
    url: stt.julianverse.net
    type: api
    group: ai
    machine: 10.10.0.10
    port: 8000
    health_path: /health
```
Quote the description (it contains `: `). The entry must have exactly these 8 keys. No `tts.julianverse.net`
anywhere in the file. Touch no other entry.

## Ownership
- Image tag: the playbook var is the single source of truth; compose only references it.
- Which containers to kill: the playbook's removal task (the compose project no longer knows them).
- Health: compose healthcheck = container liveness; Gatus uses `health_path` from services.yaml; the playbook's
  post_tasks are the deploy-time smoke.
- Files under `tests/speech/` and this contract are plan-owned: never edit them.

## Tickets
| id | files | may assume |
|----|-------|-----------|
| t1 | `templates/speech-compose.yml.j2` (rewrite), `playbooks/services/deploy_speech.yaml` (ADD the `speech_llama_image` var line only) | base |
| t2 | `playbooks/services/deploy_speech.yaml` (rest: remove `speech_stt_model`, removal task, role vars, post_tasks, comments) | t1 |
| t3 | delete `templates/speech-guard.py.j2`, `scripts/speech_bench.py`; edit `playbook_triggers.yml` speech entry; optionally the speech `name:` in `playbooks/deploy_all_services.yaml` | t2 (config_files gone) |
| t4 | `config/services.yaml` (the two speech entries only) | t3 |

## Gate
```
bash tests/speech/gate.sh {tests}
```
It runs `ansible-playbook --syntax-check` on `playbooks/services/deploy_speech.yaml` and
`playbooks/deploy_all_services.yaml` (finding the vault password from the main checkout when the worktree has none),
then `python -m unittest -v <tests>` with a python that has PyYAML + jinja2 (ansible's own interpreter on this host;
system python3 lacks yaml). Green = exit 0: both syntax checks pass and every listed test passes.
Run all: `bash tests/speech/gate.sh`.

## PR body must list
Pinned tag (`server-cuda-b12033`), the final server flags with the help lines above as evidence, that the server
help has no realtime/tts flags (none added), Turing sm_75 kernels unverified, old `/opt/speech/*` dirs left on
disk for Julian to delete, iris-board voice mode on :8000/:8004 will break (accepted).
