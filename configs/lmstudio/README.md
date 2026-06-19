# LM Studio — Local Agent Models & Configuration

This directory contains configuration assets for running local LLM agents via LM Studio's headless server (`lms`). Agent Command Center copies these files into `~/.config/agent-command-center/configs/lmstudio/`, writes `~/.config/lm-studio/serve.env`, and sets up a systemd user service that starts the daemon, preloads models, and launches the OpenAI-compatible HTTP API on port 1234.

## Model variables (installer)

| Variable | Purpose | Default |
|---|---|---|
| `QWEN_CODEX_LMSTUDIO_MODEL` | Coding agent model key | `nex-n2-mini` |
| `LMSTUDIO_DOWNLOAD_MODELS` | Download every catalog model during installation | `1` |

This value is defaulted from `defaults.sh` and can be overridden by either the
standalone Agent Command Center installer or the full desktop installer.

## Boot preload flow

1. **`model-profiles.json`** — catalog of downloadable coding models, load settings, and launcher commands.
2. **`lmstudio-model`** — unloads every catalog model, loads the selected one, and persists the selection.
3. **`lmstudio-boot.sh`** — restores the persisted selection after reboot.
3. **`lmstudio-serve.service`** — systemd user service that starts the boot script on login.

## Adding additional models

Editor autocomplete is owned by `linux_programming_setup`, which installs an
optional profile at
`~/.config/linux-programming-setup/lmstudio/autocomplete.env`. The shared boot
script sources that file when present and loads its model after the coding
agent.

Add another object to `model-profiles.json`. The installer downloads it and
creates its `command` launcher automatically. Running `nex` or `ornstein`
unloads the other catalog models, loads the requested model, persists that
choice, and routes any prompt through `qa` with the matching model identifier.
With no arguments, the launcher prints the selected model key and exits; it does
not open the Local Codex console.

## Quantization reference (Unsloth GGUF)

| Quant | ~35B MoE size | ~1.5B size | Notes |
|---|---|---|---|
| Q8_0 | ~8 GB | ~1.6 GB | Near-lossless, highest quality |
| Q6_K | ~6.3 GB | — | Very high quality |
| Q5_K_M | ~5.2 GB | ~1 GB | Good balance (48 GB VRAM for 35B) |
| **Q4_K_M** ⭐ | ~4.4 GB | ~0.8 GB | Sweet spot for most GPUs (RTX 4090 24 GB: 262k context may require lower parallelism) |
| Q3_K_M | ~3.6 GB | — | Mid-range GPUs |
| Q3_K_S | ~3.1 GB | — | Current coding agent default (tight VRAM) |

Current coding-agent setup uses **Q3_K_S** (Unsloth UD).

## Manual model management

```bash
lms ls --llm                                  # list downloaded LLMs
lms load nex-n2-mini --gpu max -c 131072 --parallel 1 -y  # load manually
lms server status                            # check HTTP API
curl http://localhost:1234/v1/models         # OpenAI-compatible endpoint
```

## Troubleshooting

| Issue | Fix |
|---|---|
| Model download fails | Check disk space in `~/.lmstudio/models/`; run `lms model download` manually |
| Server won't start on boot | `systemctl --user status lmstudio-serve.service` and check logs |
| Out of VRAM | Lower context_length (-c), reduce GPU offload, or switch to a lower quantization |
