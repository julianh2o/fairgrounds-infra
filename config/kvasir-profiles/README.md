# kvasir profiles

One YAML file per named GPU setup on kvasir: which Strata model serves on :8080 (or none), whether ComfyUI
and Ollama run, and which Ollama models to keep warm. The Iris board lists them and activates them **by
name only**; it never sees or sends paths or flags.

Adding a newly downloaded model = a new file here + a PR + `./run services deploy kvasir_profiles`.
No board change.

## Flow

- `playbooks/services/deploy_kvasir_profiles.yaml` installs `/usr/local/bin/kvasir-profile`
  (`files/kvasir-profile`), copies these files to `/etc/kvasir/profiles/` (root, 0644) and validates every
  one first: schema, every path exists on kvasir, `exe` is a known Strata component, and for Qwen4
  (`strata-q4-lite`) every flag is in `STRATA_SERVE_FLAGS`, because `serve/server.py` drops unknown flags
  without a word (that's how `--vram-reserve-mib` never reached the engine). One bad file fails the play.
- `kvasir-svc profile list | status | apply <name>` (the board's forced-command key) calls
  `kvasir-profile`; `apply` runs as root through a narrow sudo rule.
- `apply <name>` renders the profile's `strata` block to `/etc/kvasir/strata-active.json` (the shape setup
  writes), writes the memlock drop-in, stops what the profile turns off, starts what it turns on, warms
  the Ollama models. `strata.service` always runs `server.py --config /etc/kvasir/strata-active.json` on
  :8080, so whichever model is active gets systemd and survives WSL restarts.
- `kvasir-profile apply <name> --dry-run` prints the steps without touching anything.

## Schema

```yaml
name: chat-qwen4            # ^[a-z0-9-]+$, same as the file name
title: Qwen4 chat           # dashboard label
about: one line for the picker
strata:                     # off | the block below | left out (= leave Strata alone)
  served_name: qwen4-35b-a3b-balanced   # what /v1/models reports; requests must name it
  exe: component:strata-q4-lite/strata-q4-lite   # or a path under /opt/strata/
  model_flag: --model       # optional: --model (default) | --native (Flash-Next GGUFs)
  model: /opt/strata/data/models/...    # becomes the first arg: <model_flag> <model>
  tokenizer: /opt/strata/data/packs/.../tokenizer
  arch: qwen4exp_q4_lite    # optional
  args: [--max-ctx, "196608", --kv, int8]   # engine flags (no --port/--host/--config)
  extra: {...}              # other run-config keys, copied as-is (cwd, lib_dirs, env, vision, qwen4_mtp, thinking...)
  memlock: unlimited        # unlimited | default (LimitMEMLOCK drop-in)
comfy: on                   # on | off | left out
ollama: off                 # off | on | {models: ["name:tag"], keep_alive: 10m} | left out
expect:
  vram_gib: 23.1            # shown on the dashboard; measured numbers only
```

A service left out is left alone. One Strata engine at a time, always on :8080.

Gotcha: YAML reads bare `on`/`off` as booleans. That's fine for `strata`/`comfy`/`ollama`, but values that
go into the run config (`thinking: "on"`) must be quoted.

## Custom chat templates

Strata has no template flag; it reads `<tokenizer dir>/chat_template.jinja` at startup. To run a model with a
different template, add an entry to `strata_custom_tokenizers` in `deploy_kvasir_profiles.yaml` (the pack's
tokenizer dir, a new dir, and a template under `files/strata-templates/`) and point the profile's `tokenizer`
at the new dir. Keep whatever the template text Strata sniffs to pick the dialect and output parser (for Qwen4:
the `Reasoning effort is set to` header and the `<tool_call><function=...>` form). Example: `chat-qwen4-rp`.

Hy4-Flash `.strata` builds run on the `strata-hy4` component (`model_flag: --native`); that engine refuses unknown
flags at start, so its args are not checked against `STRATA_SERVE_FLAGS`. (SQ-96 is archived on Store, Dec 10;
the GGUF profiles `chat-hy4-gguf*` run on the main engine.)

## Checking without kvasir

```sh
python3 tests/kvasir-profiles/test_kvasir_profile.py      # schema, render, flag check, the bad fixture
```

On kvasir (read-only): `kvasir-profile validate /etc/kvasir/profiles/*.yaml`, `kvasir-profile render chat-qwen4`,
`kvasir-profile apply chat-flash --dry-run`.
