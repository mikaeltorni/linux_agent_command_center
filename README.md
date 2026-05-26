# Agent Command Center

A collection of reusable tools, scripts, and guidelines for managing AI agent workflows across projects. This repository contains the core components of the Agent Command Center system, including the codex-agent-tracker, wrapper generators, GNOME extensions, and supporting utilities.

## Contents

### Scripts (`scripts/`)

#### Core Components
- **`codex-agent-tracker`** — Main Python tracker that monitors agent sessions, manages workspaces, handles TTS voice announcements, tracks LM Studio model logs, and maintains state for the agent command center system. (2549 lines)
- **`agent-command-center`** — Bash wrapper script that invokes the codex-agent-tracker with subcommands (status, lmstudio-status, request-shutdown, cancel-shutdown, reset, etc.)

#### Wrapper Generators
- **`generate_codex_wrappers.py`** — Generates numbered `codex{i}` wrapper scripts for parallel Codex agent sessions.
- **`generate_qwen_wrappers.py`** — Generates numbered `qwen{i}` wrapper scripts for parallel Qwen agent sessions. Handles Python 3.12+ f-string backslash escaping.
- **`wrapper_template.py`** — Template engine for generating agent wrapper scripts with proper environment variable handling and activation script integration.

#### Configuration & Setup Tools
- **`configure_resource_monitor.py`** — Configures the system resource monitor (CPU, memory, disk, VRAM) displayed in the tmux monitor window.
- **`setup_codex_config.py`** — Sets up Codex agent configuration files.
- **`update_codex_config.py`** — Updates existing Codex agent configuration with new settings.
- **`generate_model_catalog.py`** — Generates a catalog of available LM Studio models for agent selection.

#### Utilities
- **`notify_agent.py`** — Sends notifications to active agent sessions.
- **`logger_class.py`** — Centralized logging utility with levels: `verbose`, `debug`, `info`, `warn`, `error`. Includes timestamps, context, and structured output.
- **`logging_core.py`** — Core logging infrastructure shared across all components.
- **`logging_utils.py`** — Helper functions for consistent logging throughout the application.
- **`toml_helpers.py`** — TOML file parsing and manipulation utilities.
- **`patch_extension_metadata.py`** — Patches GNOME extension metadata files.
- **`report_cuda_devices.py`** — Reports available CUDA devices for GPU-accelerated agent workloads.

#### JavaScript Patches
- **`patch_resource_monitor_disk.js`** — Patches the monitor-window-hotkeys extension to display disk usage.
- **`patch_resource_monitor_vram.js`** — Patches the monitor-window-hotkeys extension to display VRAM usage.

#### Activation & Integration
- **`activate_agent_instructions.sh`** — Detects agent environment variables (QA, CA, QR, CR, QWEN, CODEX) and merges `programming.md` into project `AGENTS.md`. Auto-commits changes when merge occurs.

### Bash Libraries (`lib/`)

- **`codex_agent_tracker.sh`** — Agent Command Center configuration helpers. Provides:
  - `configure_codex_agent_tracker()` — Full setup of the agent command center (tmux sessions, systemd services, wrapper scripts, shell environment).
  - `prewarm_codex_agent_tracker_start_voices()` — Pre-warms TTS voices for agent start/end announcements.

- **`systemd_helpers.sh`** — Common systemd user service management helpers:
  - `enable_systemd_service()` — Enable and start a systemd user service.
  - `restart_systemd_service()` — Restart a systemd user service.
  - `reload_systemd_daemon()` — Reload the systemd daemon.

### GNOME Extensions (`lib/configs/gnome-shell/extensions/`)

- **`monitor-window-hotkeys@local/`** — Custom GNOME Shell extension that provides:
  - Window management hotkeys (move, resize, tile windows)
  - System resource monitoring display in a dedicated window
  - Schema definitions for configurable keybindings via GSettings
  
  Contents:
  - `extension.js` — Main extension code (14246 lines)
  - `metadata.json` — Extension metadata
  - `schemas/` — GSchema XML definitions and compiled schemas
  - `apply-system-bindings.sh` — Script to apply system-level keybindings

### Systemd Services (`lib/configs/window-hotkeys/`)

- **`ctrl-back-window-tiler.service`** — Auto-starts the Ctrl+Back window right-half tiler on login.

### Skills (`.agents/skills/`)

- **`commit`** — Cautious git commit composer that inspects diffs, groups changes by feature, and stages commits one at a time.
- **`refactoring`** — Systematic refactoring workflow following TDD principles with modular code organization.
- **`programming_guidelines`** — Universal programming guidelines for writing clean, well-structured code. Portable version of AGENTS.md universal guidelines; apply directly when a repo doesn't have its own AGENTS.md or `programming.md` file.

### Files

- **`AGENTS.md`** — Full agent instructions (universal programming guidelines + project-specific rules).
- **`LICENSE`** — MIT License (copied from [programming_prompts](https://github.com/mikaeltorni/programming_prompts)).

## Architecture Overview

```
agent_command_center/
├── scripts/                    # Executable scripts and utilities
│   ├── codex-agent-tracker     # Main tracker (Python)
│   ├── agent-command-center    # Wrapper (Bash)
│   ├── generate_*_wrappers.py  # Wrapper generators
│   ├── wrapper_template.py     # Template engine
│   ├── configure_resource_monitor.py
│   ├── setup_codex_config.py
│   ├── update_codex_config.py
│   ├── generate_model_catalog.py
│   ├── notify_agent.py
│   ├── logger_class.py
│   ├── logging_core.py
│   ├── logging_utils.py
│   ├── toml_helpers.py
│   ├── patch_extension_metadata.py
│   ├── report_cuda_devices.py
│   ├── patch_resource_monitor_*.js
│   └── activate_agent_instructions.sh
├── lib/                        # Bash libraries and configs
│   ├── codex_agent_tracker.sh  # Tracker configuration helpers
│   ├── systemd_helpers.sh      # Systemd service helpers
│   └── configs/                # Configuration files
│       ├── gnome-shell/extensions/monitor-window-hotkeys@local/
│       └── window-hotkeys/ctrl-back-window-tiler.service
├── .agents/skills/             # Codex agent skills
├── AGENTS.md                   # Agent instructions
└── README.md                   # This file
```

## Installation & Setup

The Agent Command Center is typically installed as part of the [installation_scripts](https://github.com/mikaeltorni/installation_scripts) project. To install manually:

### Prerequisites

- Ubuntu 24.04 (or compatible)
- Python 3.10+
- tmux
- ffmpeg (for TTS)
- GNOME Shell

### Manual Installation Steps

```bash
# Clone the repository
git clone https://github.com/mikaeltorni/agent_command_center.git ~/projects/agent_command_center
cd ~/projects/agent_command_center

# Install dependencies
sudo apt install tmux python3 ffmpeg

# Copy scripts to ~/.local/bin
mkdir -p ~/.local/bin
cp scripts/codex-agent-tracker ~/.local/bin/
cp scripts/agent-command-center ~/.local/bin/
chmod +x ~/.local/bin/codex-agent-tracker ~/.local/bin/agent-command-center

# Generate wrapper scripts
python3 scripts/generate_codex_wrappers.py
python3 scripts/generate_qwen_wrappers.py

# Install GNOME extension
mkdir -p ~/.local/share/gnome-shell/extensions/monitor-window-hotkeys@local
cp -r lib/configs/gnome-shell/extensions/monitor-window-hotkeys@local/* \
    ~/.local/share/gnome-shell/extensions/monitor-window-hotkeys@local/

# Compile schemas
glib-compile-schemas lib/configs/gnome-shell/extensions/monitor-window-hotkeys@local/schemas/

# Set up systemd services (requires target user context)
mkdir -p ~/.config/systemd/user
cp lib/codex_agent_tracker.sh .  # Source from install.sh instead
```

### Using the Installation Script

The recommended approach is to use the installation_scripts project which handles all setup automatically:

```bash
git clone https://github.com/mikaeltorni/installation_scripts.git ~/projects/installation_scripts
cd ~/projects/installation_scripts
sudo bash install.sh
```

## Usage

### Shell Helper Commands

After installation, the following commands are available in your PATH:

| Command | Description |
|---------|-------------|
| `ca`    | Start Codex agent with interactive prompt |
| `qa`    | Start QA agent with interactive prompt |
| `cr`    | Start Code Review agent |
| `qr`    | Start Quick Review agent |
| `acc`   | Open Agent Command Center monitor (tmux session) |

### Agent Command Center Subcommands

```bash
# Check status of all agents
agent-command-center status

# Check LM Studio model status
agent-command-center lmstudio-status

# Request system shutdown when all agents are done
agent-command-center request-shutdown

# Cancel pending shutdown request
agent-command-center cancel-shutdown

# Reset agent state
agent-command-center reset
```

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `CODEX_AGENT_TRACKER_STATE_DIR` | State directory for tracker | `~/.local/state/codex-agent-tracker` |
| `AGENT_COMMAND_CENTER_TMUX_SESSION` | tmux session name | `agent_command_center` |
| `AGENT_COMMAND_CENTER_WORKSPACE_COUNT` | Number of workspaces | `8` |
| `AGENT_COMMAND_CENTER_QWEN_PARALLELISM` | Qwen parallelism level | `1` |

## Development Workflow

### Running Tests

```bash
# Run Python tests (if any exist)
python3 -m pytest scripts/ -v

# Run bash script syntax checks
bash -n scripts/*.sh
```

### Building for Production

The scripts are self-contained and don't require a build step. Ensure all dependencies are installed:

```bash
pip install toml  # For toml_helpers.py
```

## Project Structure

This repository is designed as a shared library of agent management tools. It is cloned into the [installation_scripts](https://github.com/mikaeltorni/installation_scripts) project during setup, where the installation scripts reference these components to configure the user's system.

### Key Relationships

- `install.sh` in installation_scripts sources `lib/codex_agent_tracker.sh` from this repo
- The codex-agent-tracker Python script is installed to `~/.local/bin/`
- GNOME extension files are copied to `~/.local/share/gnome-shell/extensions/`
- Systemd services are enabled via the installation process

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly on Ubuntu 24.04
5. Submit a pull request

## Known Issues and Troubleshooting

### Tracker not showing agent activity
- Check logs: `cat ~/.local/state/codex-agent-tracker/events.log`
- Verify tmux session: `tmux list-sessions`
- Restart tracker: `systemctl --user restart codex-agent-tracker-tmux.service`

### TTS voices not working
- Ensure ffmpeg is installed: `sudo apt install ffmpeg`
- Check voice gain: `CODEX_AGENT_TRACKER_VOICE_GAIN_DB=5`

### GNOME extension not loading
- Compile schemas: `glib-compile-schemas ~/.local/share/glib-2.0/schemas/`
- Restart GNOME Shell (log out and back in required on Wayland)

## License

MIT License - see [LICENSE](LICENSE) file for details.

## Disclaimer

This software is provided under the MIT License on an **“as is”** basis, without warranties of any kind. To the maximum extent permitted by applicable law, the authors and copyright holders shall not be liable for any claims, damages, losses, or other liability arising from the use of this software.

You are solely responsible for determining whether this software is suitable, safe, lawful, and appropriate for your intended use. Unless explicitly stated otherwise, this project is general-purpose software and is not designed, tested, certified, or approved for safety-critical, medical, automotive, aviation, industrial-control, life-support, cybersecurity-critical, financial-critical, or other high-risk use cases.

The authors and copyright holders make no guarantees regarding security, reliability, availability, correctness, compliance, non-infringement, or fitness for any particular purpose.

This notice is intended to clarify the nature of the project and does not impose additional restrictions beyond the MIT License.
