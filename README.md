# Agent Command Center — Linux coding-agent workspace

This repository is part of [Mt_stack](https://github.com/mikaeltorni/mt_stack), a collection of independent Linux setup projects.

On a clean install, Mt_stack sets up [Node.js](https://github.com/mikaeltorni/linux_installations_setup) and the [Codex token counter](https://github.com/mikaeltorni/linux_codex_token_counter_dep) for ACC. Selecting `agent_tracker` also requires [tmux](https://github.com/mikaeltorni/linux_installations_setup). Mt_stack checks and reuses installed prerequisites and installs missing ones before running ACC setup.

[![Last commit](https://img.shields.io/github/last-commit/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/commits/master)
[![Commit activity](https://img.shields.io/github/commit-activity/m/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/graphs/commit-activity)
[![Issues](https://img.shields.io/github/issues/mikaeltorni/linux_agent_command_center)](https://github.com/mikaeltorni/linux_agent_command_center/issues)

Agent Command Center (ACC) is a Linux coding-agent workspace for launching, tracking, and resuming tmux sessions across projects and providers. You start agents such as Claude Code or Codex with short commands. ACC then shows which ones are running, waiting for you, or finished, and lets you reopen any of them later. It is for people who run several terminal coding agents at once on an Ubuntu GNOME desktop.

[Features](#linux-coding-agent-workspace-features) · [Requirements](#requirements) · [Installation](#installation) · [Session commands](#usage) · [Configuration](#configuration) · [FAQ](#frequently-asked-questions) · [Documentation](#documentation) · [License](#disclaimer)

```mermaid
flowchart LR
    accTitle: ACC session lifecycle
    accDescr: A project launcher starts a native coding agent in tmux. ACC tracks the session in the monitor and lets the user reopen it later.
    A["Launch an agent from a project"] --> B["Track the tmux session"]
    B --> C["List and reopen a saved session"]
```

## Linux coding-agent workspace features

- **Short launch commands.** Start an agent in the current project with one command, such as `ca "fix the login test"`.
- **Session tracking.** Every agent runs in tmux, a terminal session that keeps running when its window closes. List, search, rename, and reopen sessions.
- **Live status.** A tmux monitor shows running, waiting, and finished work, with optional GNOME and Kitty terminal displays. Click an `INPUT` tile in **Awaiting answers** on the GNOME taskbar to jump to the terminal that needs a reply.
- **Plan progress.** See which agent is working on each flashing step, including steps Antigravity labels by name. The upper-right panel shows each active agent’s model and effort and lists completed checks from read-only workers. In Codex, it follows the current session’s model when you switch. Track each feature through tests, documentation, commit and final integration checks, with an estimate of the remaining work.
- **Several Codex accounts.** Use separate ChatGPT logins and choose where new work goes.
- **Optional extras.** Get [spoken announcements](docs/announcements.md) when work finishes. Restoring idle sessions at login stays quiet. You can also use AI-written window titles and an away screen with daily agent time.

## Currently supported harnesses

A harness is the command-line program that runs a coding agent. These five are maintained and actively tested:

| Harness | Launch command |
| --- | --- |
| **Codex** | `ca` |
| **Claude Code** | `cca` |
| **Google Antigravity** | `aa` |
| **Mistral Vibe** | `va` |
| **OpenCode** | `oca` |

Launchers for Grok, Qwen/Local, OpenRouter, NVIDIA, Cline, and API are still in the code, but they are outdated and might not work properly. The author has no subscriptions to verify them. Contributions are welcome.

See the [harness guides](docs/harnesses.md) for sign-in, models, and behavior specific to each one.

## Requirements

- **System:** Ubuntu 24.04 LTS with GNOME and a systemd user session. Tested on Ubuntu 24.04.5 LTS (x86_64) with GNOME Shell 46 on X11.
- **Packages:** tmux and Python 3.12 or newer. The desktop menus also need `python3-gi` and `gir1.2-gtk-3.0`.
- **Native build:** a C compiler (`build-essential`) and Rust/Cargo. The installer bootstraps pinned rustup when Cargo is absent. The tracker library and its 16 tools build together before the installer replaces tracker scripts. Claude notification setup builds its hook and configuration tool together and keeps a working hook if only the hook build fails. The installer shows Cargo's progress, including waits for other builds in the same checkout.
- **Node.js 22 and npm** for the default agent CLI setup.
- **Accounts:** a login for each agent you want to use. Installing downloads packages and sources, so it needs network access.
- **Optional:** an OpenRouter API key for AI window titles, and Kitty for terminal badges.

The installer does not need sudo. It prints an `apt install` command for any missing package; see [System packages and sudo](docs/installation.md#system-packages-and-sudo).

Window placement and overlays are X11-specific. The default installation also uses three sibling repositories, which the steps below clone. See [ACC dependencies](docs/installation.md#sibling-repositories-acc-depends-on) for what each one does.

## Installation

### Install ACC on Ubuntu

Check that `node --version` reports 22 and that `npm --version` works. If not, install the `nodejs` component from [Linux Installations Setup](https://github.com/mikaeltorni/linux_installations_setup) first. Then run:

```bash
mkdir -p ~/projects
git clone https://github.com/mikaeltorni/linux_codex_claude_code_setup.git ~/projects/linux_codex_claude_code_setup
git clone https://github.com/mikaeltorni/linux_window_selection_indicator.git ~/projects/linux_window_selection_indicator
git clone https://github.com/mikaeltorni/programming_prompts.git ~/projects/programming_prompts
git clone https://github.com/mikaeltorni/linux_agent_command_center.git ~/projects/linux_agent_command_center
cd ~/projects/linux_agent_command_center
bash install.sh --default
```

Open a new shell so the `acc` shortcut and launch commands are available.
The installer exits with status 1 if it cannot set up programming prompts after
installing components. Resolve the reported error and rerun the same command.

### Verify the installation

```bash
bash install.sh --detect
systemctl --user status agent-command-center-tmux.service
acc sessions list
```

### Inspect the coding-agent installer

Clone this repository and list its components before you install anything:

```bash
bash install.sh --list-components
bash install.sh --help
```

Run `bash install.sh` in a terminal for an interactive menu, or name the parts you want:

```bash
bash install.sh --select agent_tracker,agent_sessions
```

See [all ACC components and their defaults](docs/installation.md#component-selection).

### Install through Mt_stack

ACC can also be installed from the [Mt_stack hub](https://github.com/mikaeltorni/mt_stack), which prepares its sibling projects for you. See [Install from the Mt_stack hub](docs/installation.md#install-from-the-mt_stack-hub).

### Update or uninstall ACC

```bash
git pull --ff-only
bash install.sh --reconfigure agent_tracker     # reapply a component after updating
bash install.sh --uninstall tts_announcements   # remove a component
```

When you update just `agent_tracker`, ACC reuses the provider tools and skills that [Linux CLI Setup confirms are installed](docs/installation.md#standalone-installation).

Both options accept a comma-separated list. Uninstalling some components also deletes saved data, so check [what uninstalling removes](docs/installation.md#what-uninstalling-removes) first. See [Detect, reconfigure, and uninstall](docs/installation.md#detect-reconfigure-and-uninstall).

Removing `nvidia_notify_hook` keeps your NVIDIA data by default. Use `ACC_PURGE_NVIDIA_DATA=1` only to delete both default directories.
Uninstalling `lm_studio` keeps downloaded model weights. ACC reports failures from the linked LM Studio and Kitty title installers.

## Usage

Start agents from inside a project folder:

```bash
ca "fix the login test"          # Codex
cca "review the current changes" # Claude Code
```

These commands cover daily work:

| Command | What it does |
| --- | --- |
| `acc sessions list` | List saved sessions |
| `acc sessions browse` | Open the session picker |
| `acc sessions attach ID` | Reopen a session |
| `acc sessions rename ID "Title"` | Rename a session |
| `acc prompt-history` | Browse the prompts you sent |
| `acc projects` | List or add registered projects |
| `acc model-status` | Show agent and model status |
| `acc w 2,4` | Wait until windows 2 and 4 finish |
| `acc pp status` | Show which programming skills are enabled |
| `acc silent on` | Mute spoken announcements |
| `acc save` / `acc load` | Move sessions to another computer by USB stick |
| `tmux attach -t agent_command_center` | Open the live dashboard with warnings and worker errors. Routine workflow traces stay out of tmux. |

`acc rs` arms a computer shutdown for when all tracked agents finish. Read [shutdown commands](docs/commands.md#status-and-shutdown-commands) before using it, and cancel it with `acc cancel-shutdown`.

Run `acc help` for every command, flag, and default, or `acc help sessions` for one topic. In Kitty, press **Ctrl+F1** for a compact version. The [ACC command reference](docs/commands.md) also covers model shortcuts and resume commands.

## Configuration

ACC works without any of these. The installer writes its settings to `~/.config/codex-agent-tracker/env`.

| Variable | Default | What it does |
| --- | --- | --- |
| `OPENROUTER_API_KEY` | unset | Enables AI window titles and categories. Put it in this repository's `.env` |
| `ACC_CODEX_INSTANCE` | `1` | Codex account to use, for example `2` |
| `CLAUDE_MODEL` | Claude settings | Exact Claude model for new sessions |
| `ACC_SESSIONS_RESTORE_ON_BOOT` | `0` | `1` restores all agents after a reboot. A list such as `codex,vibe` restores only those |
| `ACC_PP_DEFAULT_SKILLS` | five v2 skills | Programming skills enabled at setup |
| `ACC_TTS_SPEED` | `1.5` | Speech speed. `acc speed VALUE` saves a new one |
| `ACC_TTS_VOLUME_PERCENT` | `1000` | Speech volume. `acc volume VALUE` saves a new one |
| `ACC_KITTY_BACKGROUND_LOGO` | `1` | `0` turns off the faint agent logo in Kitty |
| `ACC_KITTY_BACKGROUND_LOGO_OPACITY` | `0.16` | Logo opacity, above 0 and up to 1 |
| `ACC_TRACKER_STATE_DIR` | `~/.local/state/codex-agent-tracker` | Where plans, sessions, and history are stored |
| `ACC_PYTHON_UNICODE_VERSION` | Python sets its runtime version | Standalone native session-container formatting: `15.0.0`, `15.1.0`, or `16.0.0`; missing/unknown input fails closed when required |
| `CODEX_CLAUDE_SETUP_DIR` | auto-detected | Location of the agent CLI setup repository |
| `WINDOW_SELECTION_INDICATOR_DIR` | auto-detected | Location of the window outline repository |
| `PROGRAMMING_PROMPTS_DIR` | `~/projects/programming_prompts` | Location of the skills repository |
| `MT_STACK_VERBOSE` | `0` | Set to `1` to print owner installer diagnostic traces to stderr |

Never commit API keys. `.env` is ignored by git. The [ACC environment variable reference](docs/environment-variables.md) lists every variable, including internal ones.

## Troubleshooting

- **The monitor or terminal frames are missing.** At login, ACC starts the installed monitor while it updates launchers in the background. If window status stays blank, run `systemctl --user restart agent-command-center-tmux.service`, then attach again.
- **`acc` is not found.** Open a new shell, or run `~/.local/bin/agent-command-center help`.
- **A terminal prints stray `;...u` text after an agent exits.** Run `reset` or open a new shell.
- **Speech stopped across all agents or a hook exited with code 127.** Run `bash install.sh --select tts_announcements` from the ACC checkout to [restore speech](docs/announcements.md#restore-speech). Your saved voices and mute setting stay in place.
- **You need logs.** Look at `.log/events.log` and `.log/voice.log` in this repository.

See [Troubleshoot Agent Command Center](docs/troubleshooting.md) for more fixes.

## Frequently asked questions

### Can I install ACC without Linux Keyboard Workflows?

Yes. The installer, launch commands, tracker, and session browser work on their own. Install Linux Keyboard Workflows only if you also want to launch or revisit ACC sessions from Notes.

### Can I preview the install before making changes?

Yes. `bash install.sh --list-components` prints the available components without installing them. In an Mt_stack checkout, add `--dry-run` to a workstation selection to preview the installer commands.

### Which project installs the native provider CLIs?

Linux CLI Setup installs commands such as `codex` and `claude`. ACC installs the tracking launchers around them and leaves authentication to each provider.

### How do I cancel a run and keep the agent open?

In an ACC tmux session, press **Ctrl+C** once. ACC stops the current run and ignores repeated presses for 1.5 seconds. If nothing is running, it ignores Ctrl+C. Use `/exit` to leave Codex; other agents keep their own quit commands.

### How do I move console sessions between computers?

Install ACC on both computers and connect one USB stick. Run `acc save` on the first computer and `acc load` on the second, then enter the recovery code. Keep that code separate from the stick, because saved sessions can contain sensitive text. Follow the [session transfer steps](docs/session-recovery.md#move-console-sessions-between-computers) before you start.

### How do I find and reopen a tracked session?

Run `acc sessions list` to see saved sessions or `acc sessions browse` to open the picker. If you know the ID, run `acc sessions attach ID`.

### What do I need for the desktop features?

The supported desktop is Ubuntu 24.04 LTS with GNOME. The monitor runs in tmux and the desktop menus use GTK. X11-specific placement and overlays also need their own components.

## Documentation

| Page | Contents |
| --- | --- |
| [Install ACC components](docs/installation.md) | Components, dependencies, OpenRouter, updates, removal |
| [Harness guides](docs/harnesses.md) | Claude Code, Antigravity, Vibe, OpenCode |
| [Command reference](docs/commands.md) | Launchers, model shortcuts, window ids, shutdown |
| [Codex accounts](docs/codex-accounts.md) | Extra logins, routing, rate limits |
| [Session tracking](docs/session-tracking.md) | Status values, timers, quotas, monitor |
| [Session recovery](docs/session-recovery.md) | Restore after restart, move between computers |
| [Session handoff](docs/session-handoff.md) | Continue in another agent, prompt history |
| [Workflow progress](docs/workflow-status.md) | Plans, stages, programming skills |
| [Time estimates](docs/time-estimates.md) | Calibration and accuracy checks |
| [Model status](docs/model-status.md) | Taskbar menu, token totals |
| [Terminal display](docs/terminal-display.md) | Kitty badges, colors, and outlines |
| [Desktop configuration](docs/desktop-configuration.md) | Workspaces, monitors, GNOME shortcuts |
| [Announcements](docs/announcements.md) | Speech, silent mode, speed, volume |
| [Away screen](docs/away-screen.md) | Super+F dashboard, session countdowns and daily agent time |
| [Environment variables](docs/environment-variables.md) | Complete variable list |
| [Architecture](docs/architecture.md) | Internals, technology, project structure |
| [Development](docs/development.md) | Tests, logging, release checks |
| [Troubleshooting](docs/troubleshooting.md) | Logs and common fixes |
| [Terminal closures, October 2026](docs/terminal-closures-2026-10-07.md) | Why terminals closed when memory ran out, and the limits added since |

## Related projects

- [Linux CLI Setup](https://github.com/mikaeltorni/linux_codex_claude_code_setup) installs the native agent CLIs.
- [TTS Announcements](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) provides the optional speech engine.
- [Kitty Terminal Description](https://github.com/mikaeltorni/linux_kitty_terminal_description) writes the optional AI window titles.
- [Codex Token Counter Dependency](https://github.com/mikaeltorni/linux_codex_token_counter_dep) reads Codex token usage.
- [All Mt_stack projects](https://github.com/mikaeltorni/mt_stack#linked-public-projects)

## Contributing

Keep runtime behavior in this repository and cross-repository installer orchestration in MT Stack. Add tests before moving tracker behavior into a new module, and update this README and the matching `docs/` page when setup, commands, or module boundaries change.

## MT Stack membership

[MT Stack](https://github.com/mikaeltorni/mt_stack) lists this repository in its [public installer manifest](https://github.com/mikaeltorni/mt_stack/blob/master/repositories.json). You can select it from the hub or run its component installer from this checkout.

## Disclaimer

Agent Command Center is distributed under the [MIT License](LICENSE).
See the [project disclaimer](DISCLAIMER.md) for suitability and warranty information.
