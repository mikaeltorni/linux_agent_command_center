# Agent Command Center

Agent Command Center is the standalone runtime for project-aware Codex, Local/Qwen, and FreeLLMAPI agent sessions. It owns the tracker, tmux monitor, Local queue, workspace assignments, activation automation, wrapper generators, and TTS notifications. The `installation_scripts` repo can still install and start it, but the implementation lives here.

## Technology Stack

- Bash for setup, systemd user-service generation, and wrapper entrypoints.
- Python 3.10+ for tracker state, prompt activation, wrapper generation, model catalogs, and notifications.
- tmux for the live monitor and Local queue worker.
- systemd user services for persistent startup.
- Optional LM Studio CLI integration for Local model throughput stats.
- Optional FreeLLMAPI integration through an OpenAI-compatible `/v1` endpoint.

## Project Structure

```
agent_command_center/
├── lib/
│   ├── codex_agent_tracker.sh      # Shared setup helper used by standalone and installation_scripts
│   ├── codex_cli.sh                # Codex notify hook and tracking helpers
│   ├── qwen_terminal.sh            # Qwen terminal restoration and follow-up input helpers
│   └── qwen_codex.sh               # Qwen/Codex wrapper installation and model catalog helpers
├── scripts/
│   ├── codex-agent-tracker         # Main tracker CLI
│   ├── agent-command-center        # Thin command wrapper for codex-agent-tracker
│   ├── agent_command_center_activation.py
│   ├── activate_agent_instructions.sh
│   ├── install_standalone.sh       # Standalone installer entrypoint
│   ├── generate_codex_wrappers.py
│   ├── generate_qwen_wrappers.py
│   ├── generate_api_wrappers.py
│   ├── generate_model_catalog.py
│   ├── notify_agent.py
│   └── wrapper_template.py
├── tests/
│   └── test_*.py
├── AGENTS.md
└── README.md
```

## Installation

### Via `installation_scripts`

This is the full desktop setup path. The installer clones this repository to `~/projects/agent_command_center`, sources `lib/codex_agent_tracker.sh` from that clone, and creates the command-center user service and shell helpers.

```bash
git clone https://github.com/mikaeltorni/installation_scripts.git ~/projects/installation_scripts
cd ~/projects/installation_scripts
sudo bash install.sh
```

### Standalone Install

Use this when you only want Agent Command Center without the rest of the desktop installer.

```bash
git clone https://github.com/mikaeltorni/agent_command_center.git ~/projects/agent_command_center
cd ~/projects/agent_command_center
sudo bash scripts/install_standalone.sh
```

The standalone installer:

- Installs runtime packages: `tmux`, `python3`, and `ffmpeg`.
- Copies `codex-agent-tracker`, `agent-command-center`, and `agent_command_center_activation.py` to `~/.local/bin`.
- Creates `agent-command-center-tmux.service` as a systemd user service.
- Adds shell helpers: `ca`, `qa`, `cr`, `qr`, `fla`, `fr`, and `acc`.
- Installs the bundled `commit` skill to `~/.agents/skills/commit/SKILL.md`.
- Writes `~/.config/codex-agent-tracker/env` and appends a `.bashrc` source hook.
- Generates optional numbered wrappers `codex1..codex10`, `qwen1..qwen10`, and `api1..api10`.

The standalone installer does not install the OpenAI Codex CLI, LM Studio, or the base `qwen` wrapper. Install those first or use the full `installation_scripts` installer.

Local/Qwen wrappers use Codex's profile-file layout. The shared config lives in
`~/.codex-qwen/config.toml`, while the `qwen` profile passed by `--profile qwen`
lives in `~/.codex-qwen/qwen.config.toml`. Regenerate numbered wrappers with
`scripts/generate_qwen_wrappers.py` after changing `scripts/wrapper_template.py`.
The Local/Qwen profile disables Codex's `multi_agent` feature because LM Studio's
Responses endpoint rejects that custom tool type with `tools.N.type`.
The installer uses `high` reasoning effort for this local Qwen profile so
short commands do not get stuck on underpowered reasoning defaults.

## Usage

```bash
ca "prompt for OpenAI Codex"
qa "prompt for the Local/Qwen queue"
cr "resume Codex with a follow-up"
qr "resume Local/Qwen with a follow-up"
fla "prompt for FreeLLMAPI via Codex"
fr "resume FreeLLMAPI via Codex"
acc
```

Useful status commands:

```bash
agent-command-center status
agent-command-center queue list
agent-command-center workspace list
agent-command-center lmstudio-status
codex-agents-shutdown-when-done
codex-agents-cancel-shutdown
```

## Architecture

`scripts/codex-agent-tracker` is the main CLI. It records live agent state in `~/.local/state/codex-agent-tracker/state.json`, watches Codex session logs, updates queue state, and renders the tmux monitor.

`scripts/agent_command_center_activation.py` owns prompt instruction injection and activation-script resolution. The tracker imports this module and passes its event logger into the module, so activation diagnostics still land in `~/.local/state/codex-agent-tracker/events.log`.

`lib/codex_agent_tracker.sh` is the shared installation boundary. Both the standalone installer and `installation_scripts` call `configure_codex_agent_tracker()` from this file, which keeps service generation and shell-helper creation single-sourced.

`lib/qwen_codex.sh` owns the Qwen/Local Codex wrapper installation, Codex notify hook setup, model catalog generation, and Qwen config regeneration. It sources `lib/qwen_terminal.sh` for terminal reset and follow-up input helpers. The desktop installer reaches these functions only through its local `lib/agent_command_center.sh` entrypoint after this repository has been cloned.

When called from `installation_scripts`, model-catalog generation resolves
LM Studio defaults from the installer checkout via `INSTALLATION_SCRIPTS_DIR`
or `~/projects/installation_scripts/configs/lmstudio/defaults.py`. This keeps
the runtime self-contained while still letting the desktop installer own local
model defaults.

FreeLLMAPI support is generated by `scripts/generate_api_wrappers.py`. The base `api` wrapper starts a local Responses API compatibility proxy, points Codex at that proxy, and forwards requests to `FREELLMAPI_BASE_URL` with `FREELLMAPI_MODEL=auto`. FreeLLMAPI owns fallback-chain failover when budget, rate limits, or provider errors are hit. The coding-priority model order from the fallback screenshot is written to `~/.codex-api/fallback-chain-coding-rank.md`.

## Configuration

Common environment overrides:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENT_COMMAND_CENTER_TMUX_SESSION` | `agent_command_center` | tmux session name |
| `AGENT_COMMAND_CENTER_WORKSPACE_COUNT` | `8` | workspace assignment count |
| `AGENT_COMMAND_CENTER_QWEN_PARALLELISM` | `1` | concurrent Local/Qwen turns |
| `CODEX_AGENT_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | tracker state/log directory |
| `AGENT_COMMAND_CENTER_PROGRAMMING_MD` | repo `AGENTS.md` for standalone | shared fallback instructions |
| `AGENT_COMMAND_CENTER_ACTIVATION_SCRIPT` | repo activation script | shared fallback activation script |
| `FREELLMAPI_BASE_URL` | `http://localhost:3001/v1` | FreeLLMAPI OpenAI-compatible endpoint |
| `FREELLMAPI_API_KEY` | falls back to `OPENAI_API_KEY`, then `freellmapi-dev-key` | API key passed to FreeLLMAPI |
| `FREELLMAPI_MODEL` | `auto` | model requested from FreeLLMAPI |
| `FREELLMAPI_PROXY_HOST` | `127.0.0.1` | local Responses compatibility proxy host |
| `FREELLMAPI_PROXY_PORT` | `3311` | local Responses compatibility proxy port |
| `FREELLMAPI_TTS_VOICE` | `af_heart` | TTS voice for API agents |
| `FREELLMAPI_WRAPPER_COUNT` | `10` | optional numbered `apiN` wrappers |

## Development

Run tests:

```bash
python3 -m pytest -q
python3 tests/test_activation_module.py
python3 tests/test_standalone_install.py
bash -n scripts/install_standalone.sh lib/codex_agent_tracker.sh scripts/agent-command-center
```

After editing `scripts/codex-agent-tracker` or imported runtime modules, update the installed copy and restart the user service:

```bash
cp scripts/codex-agent-tracker "$HOME/.local/bin/codex-agent-tracker"
cp scripts/agent_command_center_activation.py "$HOME/.local/bin/agent_command_center_activation.py"
chmod +x "$HOME/.local/bin/codex-agent-tracker"
systemctl --user restart agent-command-center-tmux.service
```

Verify:

```bash
grep 'agent_command_center_activation' "$HOME/.local/bin/codex-agent-tracker"
ps aux | grep codex-agent-tracker | grep -v grep
```

## Troubleshooting

- Logs: `cat ~/.local/state/codex-agent-tracker/events.log`
- Voice logs: `cat ~/.local/state/codex-agent-tracker/voice.log`
- Service status: `systemctl --user status agent-command-center-tmux.service`
- Restart monitor: `systemctl --user restart agent-command-center-tmux.service`
- Attach monitor: `tmux attach -t agent_command_center`

## Contributing

Keep runtime behavior in this repository and installer orchestration in `installation_scripts`. Add tests before moving tracker behavior into a new module, and update this README when setup, commands, or module boundaries change.

## Disclaimer

This software is provided under the MIT License on an **“as is”** basis, without warranties of any kind. To the maximum extent permitted by applicable law, the authors and copyright holders shall not be liable for any claims, damages, losses, or other liability arising from the use of this software.

You are solely responsible for determining whether this software is suitable, safe, lawful, and appropriate for your intended use. Unless explicitly stated otherwise, this project is general-purpose software and is not designed, tested, certified, or approved for safety-critical, medical, automotive, aviation, industrial-control, life-support, cybersecurity-critical, financial-critical, or other high-risk use cases.

The authors and copyright holders make no guarantees regarding security, reliability, availability, correctness, compliance, non-infringement, or fitness for any particular purpose.

This notice is intended to clarify the nature of the project and does not impose additional restrictions beyond the MIT License.
