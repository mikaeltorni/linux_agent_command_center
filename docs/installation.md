# Install Agent Command Center: components and dependencies

Everything about installing, selecting, updating and removing Agent Command Center (ACC) components.

[Back to the README](../README.md)

- [Install from the Mt_stack hub](#install-from-the-mt_stack-hub)
- [Standalone installation](#standalone-installation)
- [Component selection](#component-selection)
- [Local Qwen model component](#local-qwen-model-component)
- [Graphify component](#graphify-component)
- [Pxpipe proxy component](#pxpipe-proxy-component)
- [Git identity component](#git-identity-component)
- [Sibling repositories ACC depends on](#sibling-repositories-acc-depends-on)
- [Codex token counter dependency](#codex-token-counter-dependency)
- [Optional OpenRouter setup](#optional-openrouter-setup)
- [Detect, reconfigure, and uninstall](#detect-reconfigure-and-uninstall)
- [System packages and sudo](#system-packages-and-sudo)
- [What uninstalling removes](#what-uninstalling-removes)
- [Installer lifecycle and commands](#installer-lifecycle-and-commands)
- [Global instruction snapshots](#global-instruction-snapshots)
- [GPT Reserve automatic-switch default](#gpt-reserve-automatic-switch-default)

## Install from the Mt_stack hub

From a Mt_stack checkout with ACC support in the workstation profile, preview
the selection and then apply it as the desktop user:

```bash
bash install.sh --workstation --fetch --select linux_agent_command_center --dry-run
bash install.sh --workstation --fetch --select linux_agent_command_center
```

With the public project checkouts already in place, use `--offline` instead of `--fetch`. Use the same
`--projects-dir` value for both commands if you keep the checkouts in a custom
directory. Workstation profiles with dependency staging prepare Linux CLI
Setup, the window selection indicator, and Programming Prompts. With an
earlier profile, place those three checkouts alongside ACC under the same
projects directory before applying the selection. The workstation profile
with Node.js dependency routing supplies Node.js 22 and npm through Linux
Installations Setup before it runs ACC. With an earlier profile, prepare
the runtime as described below.

## Standalone installation

ACC launches, tracks, resumes, and transfers sessions independently of Phrase
Automation. Notes integration is available when Linux Keyboard Workflows is installed.
The default CLI setup requires Node.js 22 and npm for Cline. Check the active
runtime with `node --version` and `npm --version`. If needed, use the
`nodejs` component in your [Linux Installations Setup checkout](https://github.com/mikaeltorni/linux_installations_setup)
with `sudo bash ~/projects/linux_installations_setup/install.sh --select nodejs`.
The native installers need network access for missing packages and sources.

For a direct install, prepare the CLI setup, focused-window indicator and
Programming Prompts checkouts first. These examples use the default
`~/projects` location.

```bash
mkdir -p ~/projects
git clone https://github.com/mikaeltorni/linux_codex_claude_code_setup.git ~/projects/linux_codex_claude_code_setup
git clone https://github.com/mikaeltorni/linux_window_selection_indicator.git ~/projects/linux_window_selection_indicator
git clone https://github.com/mikaeltorni/programming_prompts.git ~/projects/programming_prompts
git clone https://github.com/mikaeltorni/linux_agent_command_center.git ~/projects/linux_agent_command_center
cd ~/projects/linux_agent_command_center
bash install.sh --list-components
bash install.sh --default
"$HOME/.local/bin/agent-command-center" help
"$HOME/.local/bin/agent-command-center" sessions list
```

ACC looks for these three owners alongside its checkout, then falls back to
`~/projects`. To use different locations, set `CODEX_CLAUDE_SETUP_DIR`,
`WINDOW_SELECTION_INDICATOR_DIR`, and `PROGRAMMING_PROMPTS_DIR` to their paths.
Open a new shell after install to use the `acc` shortcut.

After installing components, ACC configures the selected programming prompts and
rebuilds the instructions for each harness. If setup fails, the installer reports
a required postflight error and exits with status 1. Fix the reported error and
rerun the same installer command. Components installed before the error may
already be present.

The installer checks for `python3`, `python3-gi`, and
`gir1.2-gtk-3.0` for the desktop transfer menu and prompt history. ACC uses
the distribution's Python to load those GTK bindings, including when a hotkey
comes from Linux Keyboard Workflows's virtual environment. An unprivileged install
reports the package command if any of the system packages are missing.

The standalone installer:

- Reuses the enabled focus outline when available. Otherwise, it delegates
  installation of the `outline` component to the window selection indicator.
- Uses `linux_codex_claude_code_setup` to install Codex, Claude Code, and
  its other default components. For an existing tracker, `--select agent_tracker`
  and `--reconfigure agent_tracker` reuse this setup when it reports every
  required component installed. If anything is missing or the check fails,
  ACC runs setup again. The general programming
  prompt is excluded from this automatic preflight. The standalone installer
  builds the local Codex fork's committed `main` revision and installs the
  same CLI and code-mode host into Qwen, OpenRouter, and NVIDIA prefixes. Build progress
  is shown when the fork revision changes.
- Installs runtime packages including `tmux`, `ffmpeg`, `xdotool`, and
  `libglib2.0-bin` (which provides `gdbus` for monitor routing).
- Installs the shared library `libacc_tools.so` in `~/.local/bin` before replacing
  runtime modules. Cargo builds the tracker helpers together. If another
  build holds the lock, Cargo shows a waiting message and resumes automatically.
  The installer sets up Cargo with pinned rustup if needed.
- Copies `codex-agent-tracker`, `agent-command-center`, `programming_prompts.py`,
  `agent_model_catalog.py`, `acc_help.py`, and tracker helper modules to
  `~/.local/bin`. (OpenRouter summarization is no longer bundled here — it lives
  in `linux_kitty_terminal_description` and is reached through its CLI.)
- Installs the linked [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) repository through its recommended (default-on) `kitty_titles` component — cloning it on demand into `~/projects/linux_kitty_terminal_description` and transferring `OPENROUTER_API_KEY` from this repo's `.env` into that tool's private env file when present. Both the component and the OpenRouter key are **optional**: without `OPENROUTER_API_KEY`, ACC makes no OpenRouter API calls, skips AI naming and categorization, names sessions with the agent kind (such as `(codex)` or `(claude)`), and keeps the taskbar logo in its default white color.
- Creates `agent-command-center-tmux.service` as a systemd user service.
- Optional graphical-login startup for `acc s` is off by default. Select
  `bash install.sh --select agent_tracker,rate_limit_startup` to install and
  enable `acc-rate-limit-startup.service`; it runs the account and harness
  refresh from the ACC checkout after the graphical session starts.
- Enables `acc-harness-refresh.service` at login. The installed monitor starts
  first so restored terminals can show frames and session details while ACC
  builds its tools and updates installed launchers in the background.
  Commands such as `oa` use the installed version until the update reaches them.
  NVIDIA's login refresh regenerates configuration and launchers using the
  installed runtime; native Codex builds remain part of explicit installation.
  Run `bash install.sh --refresh-harnesses` to apply this refresh manually,
  followed by `systemctl --user restart agent-command-center-tmux.service` to
  reload the monitor and overlays.
- For unexpected terminal closures, check the kernel journal for OOM kills of
  the shared tmux server. Background diagnostic panes can consume gigabytes
  under unlimited history. See the [7 October closure investigation](terminal-closures-2026-10-07.md)
  for preserved evidence, overlay recovery, and the limits of the current
  background-buffer mitigation.
- Generates the shared-dispatcher front ends for the applicable selected components:
  `ca`, `cx`, `cap`, `cca`, `cla`, `qa`, `ga`, `oa`, `na`, `oca`, `cr`, `ccr`,
  `clr`, `qr`, `gr`, `nr`, `ocr`, `cra`, `ccra`, `clra`, `qra`, `gra`, `ora`,
  `nra`, `fr`, `acc`, `cac`, `ccc`, `clac`, `qac`, `gac`, `ocac`, `oac`, `nac`,
  `va`, `vx`, `aa`, `ag`, `at`, `sp`, `vol`, `sil`, and `gd`. Numbered
  `vaN`/`vxN`/`caN`/`cxN`/`crN`/`cacN`/`catN` variants are generated for N=1..9.
- Installs the isolated **OpenRouter Codex** launchers `oa` (tracking-aware,
  with the reserved energetic-female voice) and `openr` (plain,
  un-tracked). Both
  point an isolated `~/.codex-openrouter` Codex home at the OpenRouter HTTP API
  with a configurable model (`OPENROUTER_CODEX_MODEL`, default
  `stealth/ox-alpha`) and read `OPENROUTER_API_KEY` from the primary checkout's
  `.env` (the same key file `kitty_titles` consumes) or the environment. The
  installer prints a note reminding you to add `OPENROUTER_API_KEY` to that
  `.env` before the agent can reach OpenRouter.

  Credential paths baked into generated launchers always resolve to the
  **primary checkout** via `lib/repo_paths.sh`, even when `install.sh` runs from
  a linked task worktree. Without that, removing the worktree left `oa`/`na`
  failing with `OPENROUTER_API_KEY is not set`. Override per run with
  `OPENROUTER_CODEX_ENV_FILE` / `NVIDIA_CODEX_ENV_FILE`.
- Installs the isolated **NVIDIA Codex** launchers, modeled exactly on the
  OpenRouter ones: `na` (tracking-aware front-end, start), `nr` (resume the most
  recent NVIDIA session), `nvidia` (the primary tracked launcher `na`/`nr` route
  through — analogous to `codex`), and `nvi` (plain, un-tracked). All point an
  isolated `~/.codex-nvidia` Codex home at the NVIDIA build HTTP API
  (`https://integrate.api.nvidia.com/v1`, OpenAI-compatible) with a configurable
  model (`NVIDIA_CODEX_MODEL`, default `deepseek-ai/deepseek-v4-pro`) and read `NVIDIA_API_KEY`
  from this repo's `.env` or the environment. The installer prints a note
  reminding you to add `NVIDIA_API_KEY` to that `.env` before the agent can reach
  NVIDIA.
  - **Responses→Chat proxy**: recent Codex (>= 0.116) dropped `wire_api = "chat"`
    and speaks only the OpenAI *Responses* API, while the NVIDIA build endpoint
    speaks only *Chat Completions* (`/v1/responses` returns 404). So the NVIDIA
    config points at a small local translating proxy
    (`src/nvidia_proxy`, run as the `nvidia-responses-proxy`
    systemd **user** service on `127.0.0.1:11435`) with
    `wire_api = "responses"`; the proxy converts each request to Chat Completions
    against the real NVIDIA endpoint and streams the responses back. The `na`/`nvi`
    launchers start the service on demand if it is not already running.
- Writes `~/.config/codex-agent-tracker/env` and appends a `.bashrc` source hook.
- Removes retired `codex1..codex10` and `qwen1..qwen10` wrappers, and generates optional numbered API wrappers `api1..api10`.
- Installs the linked [`linux_codex_claude_code_tts_announcements`](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) repository through its optional `tts_announcements` component (off until selected), providing the `agent-tts` speech engine the tracker delegates to plus the notify hooks.

## Component selection

Run this repository's `install.sh` directly for an interactive component menu. MT Stack also passes component selections to the same installer.

```bash
bash install.sh                 # interactive component selection (TTY), else defaults
bash install.sh --default       # install all default-on components, no prompts
bash install.sh --all           # install every component, no prompts
bash install.sh --select a,b    # install exactly these component ids
bash install.sh --select qwen3_8_27b_model  # opt in to the LM Studio Qwen model
bash install.sh --list-components  # print: id<TAB>label<TAB>default
```

In the interactive menu, **space** toggles a component, `a`/`n` select all
or none, and **Enter** installs the selection. Components:

| Component id | Description | Default |
|---|---|---|
| `codex_wrapper` | Tracking-aware Codex wrapper | on |
| `grok_wrapper` | Tracking-aware Grok wrapper | on |
| `lm_studio` | LM Studio local-agent serving (optional delegated install; the master installer exposes `linux_lmstudio_local_agents` directly) | off |
| `qwen3_8_27b_model` | Local LM Studio Qwen4-35B-A3B model and catalog configurator | off |
| `qwen_notify_hook` | Qwen notify hook refresh | on |
| `openrouter_notify_hook` | OpenRouter Codex (`oa`/`openr`) CLI install/refresh | on |
| `nvidia_notify_hook` | NVIDIA Codex (`na`/`nvi`) CLI install/refresh | on |
| `claude_integration` | Claude Code ACC project-instruction hook | on |
| `agent_tracker` | Codex agent tracker tmux service | on |
| `kitty_command_help` | Kitty Ctrl+F1 ACC command reference (requires `agent_tracker`) | on |
| `agent_sessions` | Agent tmux session list (Super+S; requires `agent_tracker`) | on |
| `afk_indicator` | AFK agent status display (idle dashboard + Super+letter hotkey; requires `agent_tracker`) | on |
| `rate_limit_startup` | Codex account boot rate-limit probes (`acc s`) | off |
| `pxpipe_proxy` | pxpipe Claude proxy (significantly reduces Fable 5 usage) | off |
| `kitty_titles` | Linked Kitty prompt-title summaries (OpenRouter, optional) | on |
| `git_identity` | Git/Claude/Codex/Vibe author identity & attribution | on |
| `tts_announcements` | Linked TTS engine + hooks; right arrow configures voices | off |
| `graphify` | graphify knowledge-graph CLI for Claude Code | on |

The mandatory core (`ISC_CORE`) delegates base CLI installation to
`linux_codex_claude_code_setup`.

## Local Qwen model component

The component list identifies session tracking, command wrappers, and optional
integrations. The [Linux CLI Setup installer](https://github.com/mikaeltorni/linux_codex_claude_code_setup)
owns installation of the native provider CLIs.

The `qwen3_8_27b_model` component is optional and off by default. Select it with
`bash install.sh --select qwen3_8_27b_model`, or enable it in the standalone or
master component menu. It delegates Qwen4-35B-A3B model installation to
`linux_lmstudio_local_agents`, where the model is also not installed or loaded
at startup by default. In the model configurator, press `A` to add Hugging Face
URLs or `owner/model@quant` entries. Model downloads and runtime
group/environment behavior remain centralized in the owner repository. A
standalone ACC checkout clones that public owner on first model
configuration/install when no sibling checkout exists. This component controls
the LM Studio model; the separate Qwen Codex CLI harness remains available.

## Graphify component

The `graphify` component installs the [`graphifyy`](https://pypi.org/project/graphifyy/)
CLI pinned to `graphifyy==0.9.124` as an isolated `uv` tool (`~/.local/bin/graphify`) and registers the graphify
skill with Claude Code only. Re-running the installer removes leftover
non-Claude skill/plugin/rule copies — including `~/.codex/skills/graphify`,
the shared `~/.agents/skills/graphify` directory Codex still loads, Cursor
(`~/.cursor/rules/graphify.mdc`, `~/.cursor/skills/graphify`), and other
per-CLI leftover folders — while preserving the shared CLI and Claude
registration. It also registers the user-level Claude Code `PreToolUse`
hook-guard, so every project consults the knowledge graph before raw search/read
sweeps. The guard is a silent no-op in repositories that have no `graphify-out/`
graph.

Confirm it is active with:

```bash
graphify --version                                    # CLI present
ls ~/.claude/skills/graphify                          # skill registered
grep -c 'graphify hook-guard' ~/.claude/settings.json # 2 = hooks active
```

Inside Claude Code, `/graphify .` builds the graph for the current repo and the
skill appears in `/help` skill listings.

## Pxpipe proxy component

The default-off `pxpipe_proxy` tweak installs the public npm package
[`pxpipe-proxy`](https://www.npmjs.com/package/pxpipe-proxy)
([teamchong/pxpipe](https://github.com/teamchong/pxpipe)) into an isolated npm
prefix (`~/.local/pxpipe-proxy`) and runs its loopback service on
`127.0.0.1:47821`. Published 0.11.x+ includes `claude-opus-5` in the default
model scope alongside `claude-fable-5`. When the package is detected, the
installer enables the user service so it starts with Linux; Claude commands also
start it on demand as a fallback. An existing global install or package
previously fetched with `npx pxpipe-proxy` is still detected as installed without
downloading anything during detection. When detected, the Claude family (`cca`,
`ccr`, `ccra`, and `ccc`) receives `ANTHROPIC_BASE_URL=http://127.0.0.1:47821`;
the Codex family (`ca`, `cx`, `cr`, `cra`, and `cac`) continues through Codex unchanged.
This significantly reduces Fable 5 / Opus usage when those models are enabled in
the proxy dashboard.

## Git identity component

The `git_identity` component re-applies your existing public Git author
identity (read only from `git config --global user.name`/`user.email` — never
from Claude, OpenAI, GitHub, SSH, or token credentials), disables Claude's
commit co-author trailer in `~/.claude/settings.json`, removes
deprecated `commit_attribution` entries and disables `codex_git_commit` across
`~/.codex/config.toml` and any `~/.codex-*/config.toml`, disables
Mistral Vibe commit attribution (`include_commit_signature = false`) across
`~/.vibe/config.toml` and any `~/.vibe-*/config.toml`, disables Cursor commit
attribution in an existing `~/.cursor/cli-config.json`, and installs a global
`commit-msg` sanitizer hook (`~/.git-hooks/`) that strips co-author trailers
from every agent (Claude, Codex, Vibe, Cursor, Grok, Cline, OpenCode, Qwen,
OpenRouter and others) while keeping human co-authors. It never creates
a commit or rewrites history. If a global `core.hooksPath` is already set
elsewhere it is preserved, and a missing global identity is reported and
skipped rather than invented.

Uninstalling `git_identity` removes the sanitizer hook and the `core.hooksPath`
pointer this installer set (a hooks path you redirected elsewhere, and any other
file in `~/.git-hooks/`, is left alone). Your author identity and the
Claude/Codex/Vibe/Cursor attribution settings are deliberately **not** reverted:
putting them back would re-enable AI co-author trailers and private-email
attribution you never asked for.

## Sibling repositories ACC depends on

Agent Command Center installs and runs **standalone**; the sibling repositories
below only enhance it and never block installation when absent.

- **Installer support:** the maintained MIT library is included in
  `.installer-support/`, with its license and verifiable source manifest.
  Framework discovery works offline without a private checkout or credentials.
- **Delegated provider setup (attempted first; failure warns and leaves non-Codex components usable):**
  [`linux_codex_claude_code_setup`](https://github.com/mikaeltorni/linux_codex_claude_code_setup) —
  cloned and installed before any ACC component; it owns all three CLIs and consumes
  the content-only `programming_prompts` marketplaces. ACC excludes that
  installer's `Models` section so it cannot override model choices made in the
  Codex/Claude/Cline setup menu.
- **Optional integration:**
  [`linux_kitty_terminal_description`](https://github.com/mikaeltorni/linux_kitty_terminal_description) —
  when present, ACC transfers its `OPENROUTER_API_KEY` and wires Kitty
  prompt-title summaries.
- **Speech engine (optional, opt-in):**
  [`linux_codex_claude_code_tts_announcements`](https://github.com/mikaeltorni/linux_codex_claude_code_tts_announcements) —
  ships the standalone `agent-tts` engine the tracker delegates *all* speech to.
  ACC installs it through its optional `tts_announcements` component; when the
  engine is absent the tracker stays fully functional but silent, so TTS is a
  soft dependency, never a hard one. (That repository's notify *hooks* in turn
  call back into `codex-agent-tracker` for announcement orchestration.)
- **Window focus indicator (required for the teal selection outline):**
  `linux_window_selection_indicator` installs a lightweight GNOME Shell
  extension that highlights the focused application window, whether it is an
  ACC terminal, browser, editor, or another normal window. The master setup
  chain now clones and installs this repository directly; ACC retains its
  standalone dependency install for users who run ACC by itself. Its installer
  owns the extension and ACC retains all agent state and colored Kitty outlines.
  The currently focused in-progress Kitty window uses the same teal for its ACC
  border; other agent terminals retain their phase or rate-limit colors. The
  selector reads GNOME focus directly and never enters Linux Keyboard Workflows's note
  display or ACC's agent-status payload.

See the [MT Stack linked projects](https://github.com/mikaeltorni/mt_stack#linked-public-projects) for the other workstation components.

## Codex token counter dependency

ACC reads Codex usage and local commits through the [Linux Codex Token Counter Dependency](https://github.com/mikaeltorni/linux_codex_token_counter_dep)
in the tracker runtime. The installer reuses collectors that provide both queries
and upgrades older token-only installations.
On a clean install it installs only the collector's `token_counter` component
through the dependency's installer. A sibling checkout, a checkout in
`~/projects`, or `CODEX_TOKEN_COUNTER_DIR` works offline. An authorized
clone is available once the dependency repository is published. ACC discovers
numbered Codex homes and retains their totals with other provider usage.
Tests find the dependency checkout in the same places: `CODEX_TOKEN_COUNTER_DIR`,
a sibling checkout, then `~/projects`. Run them with `.venv/bin/python -m pytest -q`.
The Kitty logo artwork tests render with `/usr/bin/python3` and are skipped when
it lacks `python3-gi` or `librsvg2-common`.

## Optional OpenRouter setup

An OpenRouter API key (`OPENROUTER_API_KEY`) is **optional**. It enables:

- AI window and session naming (`kitty_titles` / `linux_kitty_terminal_description`)
- Automatic task categorization and category-colored taskbar logos / idle clocks
- Workflow code-action summaries
- The optional `oa` / `openr` OpenRouter Codex agent

If you do not want to configure or pay for OpenRouter, leave `OPENROUTER_API_KEY`
unset (or skip creating `.env`):

- ACC checks `.env` on every window-naming attempt and skips all OpenRouter API
  calls and helper subprocesses when no key is configured, avoiding extra
  overhead.
- Window naming and task categorization are disabled.
- Sessions and windows are named with the agent kind (for example `(codex)` or
  `(claude)`).
- No task category is stored, so the taskbar provider logo stays in its default
  white color.

You can add (or remove) the key at any time without reinstalling or restarting
ACC:

```bash
install -m 0600 /dev/null ~/projects/linux_agent_command_center/.env
printf 'OPENROUTER_API_KEY=sk-or-your-key-here\n' >> ~/projects/linux_agent_command_center/.env
```

Replace the path above with your primary ACC checkout path if cloned elsewhere.
`.env` is listed in `.gitignore` and must stay private outside version control.
As soon as `OPENROUTER_API_KEY` is present in `.env`, the next window-naming
attempt picks it up automatically.

## Optional speech announcements

Select speech in the installer menu or install it explicitly.

```bash
bash install.sh --select tts_announcements
bash install.sh --configure-component tts_announcements  # terminal voice picker
bash install.sh --uninstall tts_announcements             # disable managed hooks
```

The configuration action detects installed harnesses and opens the standalone
TTS owner's arrow-key voice picker. Its editable `TTS_VOICES` array lives near
the top of that repository's `install.sh`; saved per-family choices live in
`~/.config/agent-tts/voices.json`. Ordinary installation calls the owner with
`--prepare-speech`, installing the speech owner's hash-locked CPU runtime and
verified Kokoro model/voice assets before reusing choices without prompting.
On Ubuntu, missing `ffmpeg` or `libportaudio2` is reported as a separate
`sudo apt-get install -y ffmpeg libportaudio2` step; user-level setup never
runs sudo for those packages. The existing
`ACC_INSTALL_TTS_ANNOUNCEMENTS=1` environment opt-in remains
supported. No existing voice fallback is changed when no choice has been saved.

ACC keeps its existing tracking, title updates, task summaries, lifecycle
ownership, mute/speed/volume settings, and duplicate-announcement handling.
When its tracker executable is absent, standalone notify hooks can call the
same `agent-tts` engine directly. An installed tracker failure does not replay
speech through that fallback. The fast `tts-reconcile` path continues to reuse
the prepared runtime without builds or downloads.

With speech enabled, a normal ACC install restores a missing `agent-tts`,
`tts-reconcile` or `notify-agent`. The login refresh skips downloads and
reports the [repair command](announcements.md#restore-speech) if any of
these programs are missing. Removing speech hooks disables automatic repair.

With the tools installed and speech enabled, `acc ca instance create` and
harness refreshes run `tts-reconcile`. This replaces duplicate managed entries
and preserves user hooks, saved voices and event settings. Existing Codex
accounts, Local/Qwen, API, OpenRouter and NVIDIA homes receive start, finish
and attention hooks. Claude Code, Cline and Grok use their own configuration.
Removing the optional component disables reconciliation and removes managed
TTS hooks. ACC installs a separate OpenCode lifecycle plugin as part of the
tracker so tracked OpenCode turns also use the shared speech engine.

## Provider setup

The standalone installer delegates Codex and Claude Code to their standalone
setup repository. LM Studio serving and Local/Qwen remain separate ACC
components.

Local/Qwen wrappers use Codex's profile-file layout. The shared config lives in
`~/.codex-qwen/config.toml`, while the `qwen` profile passed by `--profile qwen`
lives in `~/.codex-qwen/qwen.config.toml`.
The Local/Qwen profile disables Codex's `multi_agent`, `apps`, and
`enable_mcp_apps` features because LM Studio's Responses endpoint rejects those
custom tool types with `tools.N.type`.
The installer uses `high` reasoning effort for this local Qwen profile so
short commands do not get stuck on underpowered reasoning defaults.

## Detect, reconfigure, and uninstall

This installer tracks what it has installed and can re-apply or remove it, so you
can refresh configuration after a repo update or cleanly back a feature out.

```bash
bash install.sh --detect            # show each component as installed|absent
bash install.sh --reconfigure a,b   # re-apply (idempotent) these component ids
bash install.sh --uninstall a,b     # uninstall these component ids
```

In the interactive menu (run `bash install.sh` on a terminal, or via the master
installer), already-installed components show a green `✓`. Select one with
**space** to **reconfigure** it (`~`), press **`u`** to mark it for **uninstall**
(`✗`), or press **`r`** to reconfigure every installed component at once. Detection
uses a live check where deterministic and otherwise an install receipt under
`${XDG_STATE_HOME:-~/.local/state}/isc/receipts/`; a component without a reversal
step simply clears that receipt on uninstall.

## System packages and sudo

Run `bash install.sh` as your normal user. It never needs sudo for its own
files. If system packages are missing, it skips them and prints the
`apt install` command to run. Run that command with `sudo`, then run the same
install command again.

| Part | Ubuntu packages |
| --- | --- |
| Every installation | `python3` `python3-gi` `gir1.2-gtk-3.0` `librsvg2-common` `gpg` `util-linux` `build-essential` `curl`, and `chromium-browser` when neither Chrome nor Chromium is present |
| `agent_tracker` | `tmux` `ffmpeg` `xdotool` `libglib2.0-bin` `libxinerama1` `xclip` `libnotify-bin` `wl-clipboard` `zenity` `gpg` `util-linux` `python3-gi` `gir1.2-gdkpixbuf-2.0` `librsvg2-common` |
| `afk_indicator` | `python3-tk` `libcairo2` `libpango-1.0-0` `libpangocairo-1.0-0` `libglib2.0-0` `xinput` `x11-xserver-utils` `python3-gi` `gir1.2-wnck-3.0` `pulseaudio-utils` |
| `qwen_notify_hook` | `curl` `libportaudio2` `python3` |
| `openrouter_notify_hook` | `curl` `python3` |
| `nvidia_notify_hook` | `curl` `python3` `build-essential`; Rust is set up for the user when missing |

`sudo bash install.sh` also works. It installs the packages itself and puts
user files in your home folder, not in root's.

Open a new shell after installing so the launch commands are available.

## What uninstalling removes

`bash install.sh --uninstall ID,...` removes the parts you name. It does not
delete this checkout, your `.env` file or your session history in
`~/.local/state/codex-agent-tracker`.

| Component | What to know |
| --- | --- |
| `agent_tracker` | Stops and removes its three user services and deletes `~/.config/codex-agent-tracker/env`. The line in `~/.bashrc` stays but does nothing without that file. |
| `afk_indicator` | Stops/removes the service, programs and hotkey, and deletes `~/.local/state/codex-agent-tracker/afk-window-positions.json`. |
| `nvidia_notify_hook` | Removes the NVIDIA launchers and proxy. Your Codex home and runtime stay on disk. |
| `openrouter_notify_hook` | Removes the launcher. `~/.codex-openrouter` stays. |
| `git_identity` | Removes the commit message hook. Your Git name, email and attribution settings stay. |
| `graphify` | Removes the program and its Claude Code hook. Skill folders stay. |
| `lm_studio` | Asks the linked installer to remove `lm_studio_app` and `models`. Downloaded model weights stay on disk. |
| `tts_announcements` | Turns off the spoken hooks. The speech engine stays installed. |
| `qwen3_8_27b_model` | Has no uninstaller. Only the installed mark is cleared; the model stays on disk. |

To permanently delete both `~/.codex-nvidia` and `~/.local/codex-nvidia`, back up anything you need first, then run `ACC_PURGE_NVIDIA_DATA=1 bash install.sh --uninstall nvidia_notify_hook`. The purge refuses custom paths and symlinks at either directory or at `~/.local`.

## Installer lifecycle and commands

Run these commands from this checkout. The component IDs printed by discovery
are the same IDs used by the terminal menu and programmatic actions.

| Command | Behavior |
| --- | --- |
| `bash install.sh` | Open component selection on a terminal; use the default/config selection otherwise. |
| `bash install.sh --help` | Show accepted options (`-h` is equivalent). |
| `bash install.sh --list-components` | Print component IDs, labels and defaults. |
| `bash install.sh --default` | Apply default-on components. |
| `bash install.sh --all` | Apply every component. |
| `bash install.sh --select ID,...` | Apply exactly the named components. |
| `bash install.sh --reconfigure ID,...` | Reapply those components through the same install operations. |
| `bash install.sh --uninstall ID,...` | Run the selected removal operations. |
| `bash install.sh --detect` | Print `ID<TAB>installed` or `ID<TAB>absent`. |
| `bash install.sh --export-selection` | Print selection JSON without applying it. |

The shared interface also accepts `--config NAME` (an installation JSON name
or path) and `--auth` (explicit permission for authenticated component actions).
`--config=NAME`, `--select=ID,...`, `--reconfigure=ID,...`,
`--uninstall=ID,...` and `--configure-component=ID` are equivalent forms.
Advanced discovery is available through `--list-configurable-components`,
`--list-select-configure-components` and `--list-component-config-values`;
`--configure-component ID` opens an available nested screen. Atomic owners
return empty advanced listings and reject unavailable nested configuration.

Explicit `--select ""` selects no optional components; a defined mandatory core
or installation preflight still runs. `--uninstall ""` is a no-op. Unknown or
duplicate IDs, missing operands and conflicting modes reject before component
installation/removal. Help, discovery, detection and export perform no installation.
Cancelling the component menu performs no install/removal. Configuration screens
may save their own settings when explicitly accepted.

The shared terminal screen uses arrows to move, Space to toggle, Enter to
apply and `q`/Escape to cancel; installed components support `u` for removal.
A right-arrow detail action appears where the owner provides configuration.
Removal-only selections skip core installation.

The licensed `.installer-support/` package is generated by
`linux_installation_scripts_functions`; `manifest.json` records provenance and
SHA-256 hashes, and `LICENSE.md` retains the MIT grant. It is a shared library
subset, not an application checkout. The default bootstrap requires no private
download or sibling repository. Explicit `ISC_COMPONENT_LIB_DIR` /
`ISC_FUNCTIONS_DIR` overrides remain available for development and the old setup
chain. Regenerate support from its owner rather than editing copies. Bash and
Python 3 are needed for this library; project build/runtime requirements above
still apply.

Components without a reversible uninstall callback clear their installation
receipt only; they do not undo installed packages, downloaded models or settings.
Live detection can therefore continue to report an installed resource afterward.
This applies to: `qwen3_8_27b_model`.

For example, inspect IDs first, then use the same ID with either interface:

```bash
bash install.sh --list-components
bash install.sh --select codex_wrapper
bash install.sh --detect
bash install.sh --uninstall codex_wrapper
```

## Global instruction snapshots

`scripts/programming_prompts.py` exposes `save_instruction_snapshot` for
assembling the persisted harness selection into its native global instruction
file. Codex snapshots cover every account registered with ACC. The canonical
assembler is owned by `programming_prompts/scripts/global_instructions.py`.

Fresh and queued launch prompts now retain the user text without automatic
skill lists or read-first preambles. Global instruction loading supplies
selected policies independently of the launch directory.

`bash install.sh --instructions-only` installs the shared `acc-build-instructions`
tool and ACC runtime modules, reapplies persisted selections to every harness
and registered Codex instance, and restarts the ACC tracker service. It performs
no provider CLI build and launches no agent. Normal installs package the same
tool. Codex homes receive a document budget of at least 1 MiB; custom
`CLAUDE_CONFIG_DIR`, `CODEX_HOME`, and `GROK_HOME` are included when configured.
Start a fresh session to load the regenerated files; an existing conversation
may retain its earlier startup context.

Use `acc pp configure` for the menu, `acc pp enable -v2 --skill commits,docs`
or `acc pp disable -v2 --skill docs` to change selections, and `acc pp rebuild`
to regenerate all snapshots without changing any selection. Harness selectors
(such as `-ca -cca`) narrow these operations. Defaults and selections are
persisted in `~/.local/state/codex-agent-tracker/settings.json` under
`programming_prompts`; `default_skills` records the installation baseline from
`ACC_PP_DEFAULT_SKILLS`. Reinstallation preserves configured choices.

Original and V2 policies can share a native skill name. For a policy with no
saved selection, ACC checks its managed instruction block or matches the
installed skill to its source. When a source has been retired, `acc pp disable`
can remove a managed copy whose contents match its saved instruction snapshot.
Edited skill copies are kept.

Fresh installs enable only real V2 policies with positive archived evaluation
evidence. `debug_logs` stays selectable but outside the default until its
focused positive run is scored. `logging-vague` is an evaluation control and
is never a runtime default.

For an explicit instance destination, the standalone builder accepts the same
policy names, for example:

```bash
acc-build-instructions --skills v2:commits,v2:worktree,v2:docs --runtime claude --config-home ~/.claude
```

Use `acc pp` to keep ACC's saved selection and generated files in sync. The
standalone builder writes only the requested destination.

## GPT Reserve automatic-switch default

ACC's Qwen, OpenRouter and NVIDIA config writers set
`[features] luna_reserve_auto_switch = false`, including the separate Qwen
profile. Regenerating provider configuration keeps automatic Reserve switching
disabled. The native CLI installer also disables the flag in every existing
Codex account home; the runtime needs the patched 0.160.1 fork.

Reapply ACC wrappers/configuration with `bash install.sh --select
codex_wrapper,openrouter_notify_hook,qwen_notify_hook,nvidia_notify_hook,agent_tracker`,
then run `systemctl --user restart agent-command-center-tmux.service`. Resume
existing conversations using `agent-command-center sessions reload <id>`.
The saved template checks run with
`python3 -m unittest discover -s tests -p test_reserve_provider_defaults.py -v`.
