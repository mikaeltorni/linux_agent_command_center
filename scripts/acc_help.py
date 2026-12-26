#!/usr/bin/env python3
"""Full ``acc help`` reference for every Agent Command Center parameter.

This module renders the complete operator reference printed by ``acc help``:
every harness front-end command, every flag those commands accept, every
reasoning/effort level, every selectable model (flag, alias, exact upstream id),
the runtime binaries and environment variables behind each harness, and the
management subcommands of the dispatcher.

Components:
  - ``HARNESS_FAMILIES``: Ordered per-runtime grouping of the user-facing
    launch/resume/commit commands and what each one does.
  - ``MANAGEMENT_COMMANDS``: Descriptions for the non-harness dispatcher
    subcommands (tracker lifecycle, TTS, sessions, queue, internal hooks).
  - ``INACTIVE_WRAPPERS``: Shell wrappers that the installer creates but the
    dispatcher does not implement, reported so the reference never implies they
    work.
  - ``GLOBAL_ENVIRONMENT``: Cross-cutting environment variables that change
    dispatcher behavior.
  - ``render_reference``: Build the whole document (or one topic) by
    introspecting the live dispatcher parser, ``AGENT_TYPES``, and the shared
    model catalogs, so the text cannot drift from the code.

Usage:
    from acc_help import render_reference

    print(render_reference(_build_parser(), AGENT_TYPES, topic="cca"))
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
import textwrap
import sys
from dataclasses import dataclass, field

try:
    import agent_parameter_catalog
    from active_harnesses import available_harnesses, read_current_harness_status
    from tracker_sessions import live_wrapped_sessions
    from rate_limit_timer import available_cli_instances
    from acc_logging_utils import get_logger
    from agent_model_catalog import (
        ANTIGRAVITY_MODELS,
        CODEX_COMPAT_CATALOG,
        DEFAULT_EFFORTS,
        DEFAULT_MODELS,
        VIBE_DEFAULT_MODEL,
        VIBE_MODELS,
        supported_efforts,
        MODEL_CATALOGS,
        MODEL_FLAG_COMMAND_KINDS,
        effort_specs,
        model_specs,
        resolve_model_effort_flag,
        resolve_model_flag,
    )
except ModuleNotFoundError:  # Imported as part of the ``scripts`` package.
    from scripts import agent_parameter_catalog
    from scripts.active_harnesses import available_harnesses, read_current_harness_status
    from scripts.tracker_sessions import live_wrapped_sessions
    from scripts.rate_limit_timer import available_cli_instances
    from scripts.acc_logging_utils import get_logger
    from scripts.agent_model_catalog import (
        ANTIGRAVITY_MODELS,
        CODEX_COMPAT_CATALOG,
        DEFAULT_EFFORTS,
        DEFAULT_MODELS,
        VIBE_DEFAULT_MODEL,
        VIBE_MODELS,
        supported_efforts,
        MODEL_CATALOGS,
        MODEL_FLAG_COMMAND_KINDS,
        model_specs,
        effort_specs,
        resolve_model_effort_flag,
        resolve_model_flag,
    )

logger = get_logger(__name__)

# Rendered width for wrapped flag/description lines.
_WIDTH = 100


@dataclass(frozen=True)
class HarnessCommand:
    """One user-facing front-end command and the action it performs."""

    name: str
    role: str


@dataclass(frozen=True)
class HarnessFamily:
    """One runtime family: its front-end commands and model-flag catalog."""

    kind: str
    title: str
    summary: str
    commands: tuple[HarnessCommand, ...]
    model_catalog: str = ""
    aliases: tuple[str, ...] = field(default=())


HARNESS_FAMILIES: tuple[HarnessFamily, ...] = (
    HarnessFamily(
        kind="antigravity", title="Google Antigravity", model_catalog="antigravity",
        summary="Launch the managed Antigravity CLI with native permission review and ACC workflow tracking. Default model: Gemini 4 Neon (Medium). Fresh prompts create an In Progress note for login recovery. Use aa -nn PROMPT or ag -nn PROMPT to skip registration. Use aa -i PROMPT to attach the clipboard image, or repeat --image FILE to attach local images. The terminal must be interactive. The session header never shows your account email or plan tier (native AGY_CLI_HIDE_ACCOUNT_INFO private mode; export AGY_CLI_HIDE_ACCOUNT_INFO=0 to show them).",
        commands=(HarnessCommand("aa", "launch Antigravity interactively"), HarnessCommand("ag", "alias for aa")),
    ),
    HarnessFamily(
        kind="vibe", title="Mistral Vibe", model_catalog="vibe",
        summary="Native Vibe; sign in on first launch. va1/vx1, va2/vx2 and up to va9/vx9 start independent sessions sharing the same Vibe login. New sessions default to Mistral 5 Flash (-m5f) on high thinking. Thinking flags alone (-l/-h/-max) apply to that default; use -m5n, -53 or -53f with -l/-h/-max, or -ml4 with -l/-m/-h, to pick another model. For example: va -l fix tests or vx2 -53f -max fix tests. Select other aliases with --model or VIBE_ACTIVE_MODEL. Goal mode sends 'Goal:' text, which ACC tracks as the session's active goal (goal indicator and purple run timer); Vibe has no Codex native goal state. -ns disables native skills for the launch; global AGENTS.md remains active. Attach images with repeatable --image FILE or -i/--image-clipboard; ACC sends them as @-mentions and declares supports_images on the model overlay, so vision-capable models (-m5f, -m5n, -ml4, -53f) receive the images natively.",
        commands=(HarnessCommand("va", "launch Vibe interactively without the startup update prompt (run vibe update separately)"), HarnessCommand("vx", "alias for va")),
    ),
    HarnessFamily(
        kind="codex",
        title="Codex",
        summary="Native Codex CLI through the tracked codex wrapper (--yolo). Extra ChatGPT logins: `acc ca instance create/list/remove/move`; `remove N` drops an extra account completely (registry row, home, selection, priority, login console files, and session bindings); `move FROM TO` renumbers an account onto a free id, renaming its `~/.codex-account-N` home, keeping indexed conversations resumable, and rebinding its sessions; `acc ca instance login N` opens that account's sign-in console, where Enter starts the ChatGPT browser login (one console per account, nothing opens a browser on its own); a numbered fresh launch such as `ca2` or `cx2`, or the launch-free switch `cat2`, changes the default reused by plain `ca`, `cx`, and by a bare `codex` run. `cr2`, `cac2`, `codex2` (raw CLI on that account), session retargeting, and `ACC_CODEX_INSTANCE` override without changing that default. `acc ca instance retarget N --session ID` (or `--tmux NAME`) resumes the same conversation and native goal, preserving status, budget, and usage; `--no-reload` prepares the switch without restarting the pane. Query with `acc ca instance priority`, set with `acc ca instance priority N`, or reset with `acc ca instance priority clear`. Priority guides bare CX launches and quota-blocked CX sessions when resets are within five minutes. Codex panes recreated at login start on the preferred account.",
        model_catalog="codex",
        commands=(
            HarnessCommand("ca", "launch a fresh Codex agent in this repo"),
            HarnessCommand("cx", "alias for a fresh Codex launch with account selection"),
            HarnessCommand("cap", "copy a Codex-style prompt to the clipboard"),
            HarnessCommand("cr", "resume a Codex session for this repo"),
            HarnessCommand("cra", "resume-picker across every tracked repo"),
            HarnessCommand("cac", "commit-mode Codex run (stage, sanitize, commit)"),
        ),
    ),
    HarnessFamily(
        kind="claude",
        title="Claude Code",
        summary="Claude Code with --dangerously-skip-permissions.",
        model_catalog="claude",
        commands=(
            HarnessCommand("cca", "launch Claude Code (default Opus 5.6, medium effort). Use -sonnet for Sonnet 5.6 at medium effort"),
            HarnessCommand("ccr", "resume a Claude session for this repo"),
            HarnessCommand("ccra", "resume-picker across every tracked repo"),
            HarnessCommand("ccc", "commit-mode Claude run"),
        ),
    ),
    HarnessFamily(
        kind="cline",
        title="Cline",
        summary="Cline CLI harness.",
        model_catalog="cline",
        commands=(
            HarnessCommand("cla", "launch a fresh Cline agent"),
            HarnessCommand("clr", "resume a Cline session for this repo"),
            HarnessCommand("clra", "resume-picker across every tracked repo"),
            HarnessCommand("clac", "commit-mode Cline run"),
        ),
    ),
    HarnessFamily(
        kind="grok",
        title="Grok",
        summary="xAI Grok CLI; bypassPermissions so subagents inherit approval.",
        model_catalog="grok",
        commands=(
            HarnessCommand("ga", "launch a fresh Grok agent"),
            HarnessCommand("gr", "resume a Grok session for this repo"),
            HarnessCommand("gra", "resume-picker across every tracked repo"),
            HarnessCommand("gac", "commit-mode Grok run"),
        ),
    ),
    HarnessFamily(
        kind="openrouter",
        title="OpenRouter",
        summary="Codex runtime pointed at OpenRouter via the tracked openrouter launcher.",
        model_catalog=CODEX_COMPAT_CATALOG,
        commands=(HarnessCommand("oa", "launch a fresh OpenRouter agent"),
                  HarnessCommand("ora", "resume an OpenRouter session across repos"),
                  HarnessCommand("oac", "commit-mode OpenRouter run")),
    ),
    HarnessFamily(
        kind="nvidia",
        title="NVIDIA",
        summary="Codex runtime pointed at NVIDIA via the tracked nvidia launcher.",
        model_catalog=CODEX_COMPAT_CATALOG,
        commands=(
            HarnessCommand("na", "launch a fresh NVIDIA agent"),
            HarnessCommand("nr", "resume an NVIDIA session for this repo"),
            HarnessCommand("nra", "resume an NVIDIA session across repos"),
            HarnessCommand("nac", "commit-mode NVIDIA run"),
        ),
    ),
    HarnessFamily(
        kind="qwen",
        model_catalog="qwen",
        title="Local (LM Studio / Qwen)",
        summary="Queued local runtime; launches are serialized by the ACC queue worker.",
        commands=(
            HarnessCommand("qa", "queue a fresh Local agent run"),
            HarnessCommand("qr", "resume a Local session for this repo"),
            HarnessCommand("qra", "resume-picker across every tracked repo"),
            HarnessCommand("qac", "commit-mode Local run"),
        ),
    ),
    HarnessFamily(
        kind="opencode",
        model_catalog="opencode",
        title="OpenCode",
        summary="Normal OpenCode v2 TUI (--standalone --auto) uses the transparent acc-kitty theme for background logos unless a theme is set or ACC_KITTY_BACKGROUND_LOGO=0. The default model is DeepSeek V4.1 Flash (opencode/deepseek-v4.1-flash-free) at high variant via OPENCODE_CONFIG_CONTENT. Variant flags: -d (default), -l (low), -h (high), -m/-max (max). Free models (-deepseek-flash / -dsf) are restricted to verified public GitHub repositories only.",
        commands=(
            HarnessCommand("oca", "launch a fresh OpenCode agent"),
            HarnessCommand("ocr", "resume an OpenCode session for this repo"),
            HarnessCommand("ocac", "commit-mode OpenCode run"),
        ),
    ),
)


# Non-harness dispatcher subcommands. Everything reachable as
# ``agent-command-center <name>`` that is not a launcher belongs here.
MANAGEMENT_COMMANDS: dict[str, str] = {
    "save": "save encrypted consoles on one mounted USB stick. Automatic backups run on mount. Keep transfer.key on the source computer.",
    "load": "restore an encrypted console save from one mounted USB stick using the source recovery code. Choose by number, newest first (one save loads automatically). Existing sessions are preserved. Local copies go to tracker backups/transfers.",
    "help": "print this reference; pass a command or runtime to narrow it",
    "kitty-guide": "print a compact models, reasoning-efforts, and parameters tooltip for the ACC launcher command currently typed in a Kitty window (--pid PID, --text TEXT, or --command CMD)",
    "status": "print the tracked agent table",
    "vibe-login": "open a dedicated persistent Chrome or Chromium profile for Mistral. Sign in, then close the window to refresh Vibe tokens. Run again if the login expires.",
    "projects": "list or register shared projects (add [path] --name NAME --label TAG --color R,G,B)",
    "ws": "read or assign the current registered repository workspace for future launches; --clear inherits the default",
    "dws": "read or set the fallback workspace for unassigned projects",
    "monitor": "run the live monitor UI (the ACC tmux pane)",
    "reset": "clear all tracked notes and queue state",
    "sessions": "list, browse, attach, reload, and rename wrapped agent tmux sessions; ACC_SESSIONS_RESTORE_ON_BOOT selects detached tmux panes only (default 0, 1 for all or a harness list such as codex,antigravity); missing Codex panes start on the preferred CX account; find IDs with acc sessions list --plain and open a window with acc sessions attach SESSION_ID; manual reopen can retry a saved Vibe transfer after confirmation if no native conversation ID was recorded; reopened terminals return to their last connected monitor (otherwise project/primary fallback); rename [--category CATEGORY] SESSION_ID \"SUMMARY\" replaces the AI description and sets the task category (feature, bugfix, docs, query, config, refactor, test, prompt, other, performance; the F2 rename editors map the first nine to Alt+1..Alt+9); without --category a category word named in the new title wins, otherwise the AI picks one from the title and the session's prompt history and the command prints category= and category_source= (manual, title, ai or fallback) on stdout",
    "prompt-history": "show one ACC session's conversation in a desktop popup",
    "transfer": (
        "transfer a selected ACC session into a new agent while its source "
        "tmux session stays available. Use --harness aa or ag for Antigravity, va for Vibe, or ca for Codex (the default)"
    ),
    "transfer-menu": (
        "pick a receiving agent, CX account, model, reasoning effort, and optional context"
    ),
    "transfer-window": (
        "choose an available cross-harness destination in a desktop menu with colored remaining limits; type optional instructions at the top and use Up/Down to select; Alt+K / Alt+L select the previous / next model, Alt+, / Alt+. lower / raise reasoning effort (Alt+M and Alt+E still cycle); Enter opens its console, Esc cancels, clicking away keeps the menu open; select with --title TITLE or --session-id ID"
    ),
    "transfer-stopped": (
        "pick one CX account and transfer all live STOPPED Codex windows pinned to secondary accounts"
    ),
    "copy-window": (
        "copy the handoff prompt for an ACC session selected by --title TITLE or --session-id ID"
    ),
    "queue": "inspect the Local/Qwen launch queue (list, cancel, retry, clear-done)",
    "sg": "search tracked repos for a supergoal target",
    "goal-default": "read or set whether prompts get the default /goal prefix",
    "cx-weekly-floor": "read or set the Codex weekly remaining quota floor",
    "afk-time": "read or set the AFK display standby delay in seconds, with an optional muted override",
    "at": "read or set the base or muted AFK display standby delay in seconds (alias of afk-time)",
    "sp": "read or set announcement speed (alias of speed)",
    "vol": "read or set announcement volume (alias of volume)",
    "sil": "mute or unmute announcements (alias of silent)",
    "gd": "read or set automatic goal prefixing (alias of goal-default)",
    "pp": "enable, disable, or configure discovered skills per harness (including ORIGINAL+V2)",
    "codex-select": "switch the persisted Codex login (the `catN` front-end)",
    "s": "refresh every configured rate-limit harness; probe Codex accounts with idle windows, skip rolling ones",
    "voice": "read or set the announcement voice",
    "announce": "speak one announcement through the ACC TTS engine",
    "clarify": "speak the clarify prompt for a pending AskUserQuestion",
    "title": "summarize a prompt and set the terminal title",
    "silent": "mute or unmute all ACC TTS announcements",
    "speed": "read or update the ACC TTS speed multiplier",
    "volume": "read or update the ACC TTS volume percentage",
    "model-status": "print the current model-status payload",
    "lmstudio-log": "tail the LM Studio server log",
    "lmstudio-status": "report LM Studio server health",
    "request-shutdown": "arm shutdown after tracked agents finish; -np skips private repository backup, -dc leaves Discord running; `rs` is a short alias",
    "rs": "short alias for request-shutdown; -np skips backup, -dc leaves Discord running",
    "cancel-shutdown": "disarm a pending shutdown request",
    "watch-sessions-once": "run one session-watch pass and exit",
    "w": "wait until comma-separated CLI window ids, all in-progress windows, or a WS1-8 workspace range are recorded done; numeric ids are permanent and never reused, even after closure or restart (saved in cli_window_id_ledger.sqlite3 in tracker state)",
    "start": "internal: register a launched agent (called by wrappers)",
    "finish": "internal: mark a registered agent finished",
    "session-exec": "internal: run an agent inside its wrapped tmux pane",
    "raw-launch": "internal: launch a runtime without front-end parsing",
    "capture-runtime-session-id": "internal: record the runtime session id of a pane",
    "reassert-session-title": "internal: restore a pane title after the runtime clears it",
    "queue-worker": "internal: drain the Local/Qwen launch queue",
    "process-pending-qwen-interrupts": "internal: deliver queued Local interrupts",
    "vibe-resumed-turn": "internal: print the turn a resumed Vibe session carries across a reboot",
    "turn-start": "internal: mark the start of a queued turn",
    "turn-input": "internal: open or clear a request for input on an active OpenCode turn",
    "turn-complete": "internal: mark a queued turn finished",
    "set-child-pid": "internal: attach the runtime PID to a tracked note",
    "latest-session-id": "internal: resolve the newest runtime session id",
}


# Wrappers generated by lib/codex_agent_tracker.sh that the dispatcher does not
# implement. Running them fails with an argparse usage error, so the reference
# reports them instead of pretending they are usable commands.
INACTIVE_WRAPPERS: dict[str, str] = {
    "fr": "no dispatcher subcommand (legacy wrapper)",
}


# Examples complement parser-derived operands and nested options.
MANAGEMENT_EXAMPLES: dict[str, tuple[str, ...]] = {
    "save": ("acc save",),
    "load": ("acc load",),
    "kitty-guide": (
        "acc kitty-guide --pid 12345                 inspect Kitty PID 12345 and print launcher options if typing an ACC command",
        "acc kitty-guide --command cx1               print the compact tooltip for cx1 from live parameter configuration",
        'acc kitty-guide --text "user@host:~$ cx1 "  parse a terminal prompt line directly',
    ),
    "vibe-login": ("acc vibe-login",),
    "cx-weekly-floor": ("acc cx-weekly-floor", "acc cx-weekly-floor 5", "acc cx-weekly-floor --clear"),
    "at": (
        "acc at 10800                   set a three-hour base idle delay",
        "acc at --muted 300             set a five-minute idle delay when system audio is muted",
    ),
    "afk-time": (
        "acc afk-time 10800             set a three-hour base idle delay",
        "acc afk-time --muted           read the delay used when system audio is muted",
        "acc afk-time --muted 300       set a five-minute idle delay when system audio is muted",
        "acc afk-time --muted --clear   use the base delay when system audio is muted",
        "acc afk-time --clear           restore the 300-second base delay",
    ),
    "request-shutdown": (
        "acc request-shutdown               shut down after tracked agents finish",
        "acc rs                             short alias for the same shutdown request",
        "acc rs -np                         skip private repository backup",
        "acc rs -dc                         leave Discord running",
    ),
    "rs": ("acc rs                             shut down after tracked agents finish", "acc rs -np                         skip private repository backup", "acc rs -dc                         leave Discord running"),
    "s": (
        "acc s                          refresh harnesses; probe idle Codex windows (metadata refresh avoids console scraping; full windows checked after 50 seconds)",
        "acc s -nn                       same refresh; unverified windows are deferred and probes add no notes",
        "acc s --automatic               check for expired or idle Codex and Antigravity windows; skip accounts with active or unverified work",
        "The tracker checks published Codex and Antigravity status every two seconds.",
    ),
    "sessions": ("acc sessions attach SESSION_ID", "acc sessions restore", 'acc sessions rename SESSION_ID "New summary"', 'acc sessions rename --category bugfix SESSION_ID "Fix the crash"'),
    "transfer": ("acc transfer --source-session SESSION_ID --harness aa", "acc transfer --source-session SESSION_ID --harness ca --codex-instance 2"),
    "transfer-window": ('acc transfer-window --title "AI - Project - Current task"', "acc transfer-window --session-id ID"),
    "copy-window": ("acc copy-window --session-id ID",),
    "dws": (
        "acc dws                         show the effective default (initially 6)",
        "acc dws 6                       save the default for unassigned projects",
        "ACC_DEFAULT_WORKSPACE=8 acc dws  override the default for this process",
        "ACC_PROJECTS_FILE selects the metadata file; explicit project assignments take priority.",
    ),
    "ws": (
        "acc projects add                register the current Git repository first",
        "acc ws                          show this repository's effective workspace",
        "acc ws 4                        assign the current registered repository to workspace 4",
        "acc ws --clear                  inherit the default workspace again",
        "Subdirectories and linked worktrees use the primary repository's assignment.",
        "Future CLI launches and reopened ACC windows use the project workspace, regardless of the issuing desktop.",
        "Existing windows keep their placement; assigning a workspace does not move them.",
        "An unassigned monitor defaults to GNOME's primary monitor when detectable; a reopened session prefers its remembered connected monitor, then explicit workspace settings.",
    ),
    "projects": (
        "acc projects list               list the shared catalog as JSON (acc projects also lists)",
        "acc projects add                register the current Git repository",
        'acc projects add /path/to/repo --name "My Project" --label APP --color 59,130,246',
        "Repeated registration preserves existing metadata; RGB channels are 0–255; the limit is 50 projects.",
        "Phrase Automation's Projects menu manages the same catalog; ACC commands leave notes untouched.",
    ),
}


# Cross-cutting environment variables read by the dispatcher and its wrappers.
GLOBAL_ENVIRONMENT: dict[str, str] = {
    "ACC_KITTY_BACKGROUND_LOGO": "Kitty harness backgrounds and OpenCode acc-kitty theme (default on, disable with 0, false, no or off)",
    "ACC_KITTY_BACKGROUND_LOGO_OPACITY": "Kitty logo opacity in (0, 1], default 0.16",
    "OPENCODE_CLI_CONFIG_CONTENT": "OpenCode v2 CLI JSON overrides. An explicit theme takes precedence over acc-kitty.",
    "OPENCODE_CONFIG_DIR": "OpenCode configuration directory override for themes (default XDG config directory/opencode)",
    "ACC_CODEX_WEEKLY_FLOOR_PERCENT": "override the saved weekly remaining percentage floor (0–100; 0 disables it, default off)",
    "ACC_CODEX_WEEKLY_FLOOR_INSTANCES": "comma-separated Codex account IDs covered by the weekly floor (default 2,3)",
    "ACC_AFK_SCREENSAVER_SECONDS": "idle delay for the automatic AFK status dashboard (default 60 seconds)",
    "ACC_AFK_STATUS_HOTKEY": "override the AFK status shortcut at installation (for example <Super>y)",
    "ACC_GROK_WRAPPER_RUN_ID": "internal guard preventing a tracked Grok wrapper from re-entering the same run",
    "ACC_HARNESS_REFRESH_ONLY": "internal installer refresh flag; regenerates harnesses without rebuilding native runtimes",
    "ACC_SKIP_SERVICE_START": "internal installer flag; 1 refreshes files without starting or restarting user services",
    "ACC_DEFAULT_WORKSPACE": "override the saved fallback workspace (1–10); explicit projects still win",
    "ACC_PROJECTS_FILE": "shared project metadata path (default ~/.config/agent-command-center/projects.json)",
    "ACC_TRACKER_STATE_DIR": "state root for notes, queue, and the session registry (default ~/.local/state/codex-agent-tracker)",
    "ACC_PYTHON_UNICODE_VERSION": "Unicode data for standalone native session-container formatting: 15.0.0, 15.1.0, or 16.0.0; Python dispatch sets unicodedata.unidata_version automatically, and missing/unknown input fails closed when required",
    "ACC_STATE_DIR": "preferred name for the state root; falls back to ACC_TRACKER_STATE_DIR",
    "ACC_DIR": "repository checkout the installed wrappers and service run from",
    "OPENROUTER_API_KEY": "optional OpenRouter API key for AI window naming, task categorization/logo tinting, workflow summaries, and oa/openr; checked dynamically from the private project .env on every attempt (when absent, no API calls are made, sessions use agent-kind names such as (codex), and the taskbar logo stays default white)",
    "ACC_OPENROUTER_ENV_FILE": "private project .env path checked dynamically for optional OPENROUTER_API_KEY (baked to the primary checkout .env during install)",
    "ACC_TMUX_SESSION": "tmux session name that hosts the monitor and agent panes (default agent_command_center)",
    "ACC_TRACKER_TMUX_SESSION": "legacy tmux session name honored by older wrappers (default codex_agents)",
    "ACC_TMUX_KEEPALIVE_SECONDS": "interval of the tmux keepalive loop (default 10)",
    "ACC_SERVICE_NAME": "systemd unit that owns the tmux session (default agent-command-center-tmux.service)",
    "ACC_HARNESS_REFRESH_SERVICE_NAME": "systemd unit that refreshes generated harnesses at login (default acc-harness-refresh.service)",
    "ACC_TRACKER_SERVICE_NAME": "legacy systemd unit name (default codex-agent-tracker-tmux.service)",
    "ACC_COMMAND": "installed dispatcher command name (default agent-command-center)",
    "ACC_TRACKER_COMMAND": "legacy dispatcher command name (default codex-agent-tracker)",
    "ACC_INSTALL_LMSTUDIO": "1 runs the LM Studio local-agents installer during install",
    "ACC_LMSTUDIO_LOCAL_AGENTS_DIR": "checkout of the linux_lmstudio_local_agents owner repo ACC delegates LM Studio serving to (default ~/projects/linux_lmstudio_local_agents)",
    "ACC_LMSTUDIO_LOCAL_AGENTS_REPO_URL": "clone URL for the linux_lmstudio_local_agents owner repo when ACC links it on demand",
    "ACC_INSTALL_TTS_ANNOUNCEMENTS": "1 enables the optional TTS hook integration during install (also selectable as tts_announcements); saved voices are reused",
    "ACC_TTS_SPEED": "fallback TTS speed used when ATTS_SPEED is unset",
    "ATTS_SPEED": "TTS playback speed; wins over the saved setting and ACC_TTS_SPEED",
    "ACC_TTS_VOLUME_PERCENT": "fallback TTS volume used when ATTS_VOLUME_PERCENT is unset",
    "ATTS_VOLUME_PERCENT": "TTS playback volume percent; wins over the saved setting and the fallback",
    "ACC_QWEN_PARALLELISM": "how many Local/Qwen runs the queue worker may run at once",
    "ACC_QWEN_HANDOFF_DELAY": "seconds to wait before handing a queued Local run to the runtime (defaults to 0)",
    "KBW_STARTUP_RESTORE": "internal Notes login attach mode; skipped restores return a failure status without a session error dialog; successful attaches report placed X11 window IDs for the startup grid",
    "ACC_SESSIONS_RESTORE_ON_BOOT": "0 disables bulk recovery (default), 1 restores all eligible detached tmux panes, or use a comma-separated harness list such as codex,vibe. Invalid lists and old session pins disable recovery. Notes opens eligible In Progress windows independently.",
    "CLAUDE_CLARIFY_VOICE": "shared Claude and Vibe clarification voice (default af_jessica). For Vibe, set it in the ACC tracker environment",
    "CLAUDE_CONFIG_DIR": "native Claude Code configuration and transcript directory, saved for tracked session recovery (default ~/.claude)",
    "CLAUDE_CODE_OAUTH_TOKEN_FILE": "private file containing an optional long-lived token for ACC Claude launches (default ~/.config/claude-code/oauth-token)",
    "ACC_CLAUDE_NO_SKILLS": "set to 1 by cca -ns so Claude's SessionStart hook omits managed global policy reminders for that launch",
    "ACC_CLAUDE_FORCE_AGENTS_HOOK": "set to 1 to force Claude's SessionStart hook to print the full project AGENTS.md even when no project CLAUDE.md exists (for older Claude Code releases without native AGENTS.md loading)",
    "CLINE_DIR": "native Cline configuration directory, saved for managed launches (default ~/.cline)",
    "CLINE_DATA_DIR": "Cline data directory override, saved for session recovery",
    "CLINE_DB_DATA_DIR": "Cline database directory override, saved for session recovery",
    "CLINE_SESSION_DATA_DIR": "Cline transcript directory override, saved for session recovery",
    "CLINE_SANDBOX": "Cline sandbox mode, saved for session recovery",
    "CLINE_SANDBOX_DATA_DIR": "Cline sandbox data directory, saved for session recovery",
    "CLINE_SESSION_BACKEND_MODE": "Cline history backend selector, saved for session recovery",
    "GROK_HOME": "native Grok configuration and conversation directory, saved for managed launches (default ~/.grok)",
    "XDG_DATA_HOME": "base directory for OpenCode session storage, saved for managed launches (default ~/.local/share)",
    "VIBE_HOME": "Vibe configuration, skills and login home (default ~/.vibe). Relative paths use the launch project",
    "VIBE_SESSION_LOGGING__SAVE_DIR": "native Vibe session directory, carried into managed panes; login restore uses the verified saved directory when available",
    "VIBE_ENABLE_UPDATE_CHECKS": "set to false inside managed Vibe launches and resumes; run vibe update separately",
    "VIBE_ACTIVE_MODEL": "Vibe model alias for new sessions (defaults to Vibe configuration)",
    "VIBE_ENABLED_SKILLS": "Vibe skill allowlist; ACC sets an empty list for va -ns",
    "VIBE_DISABLED_SKILLS": "Vibe skill denylist; ACC sets a wildcard for va -ns",
    "ACC_VIBE_SESSION_ID": "internal ACC registry id used by the Vibe session-start hook",
    "ACC_VIBE_ADMIN_WORKSPACE_ID": "Mistral admin workspace id whose usage page feeds Vibe tokens into the daily token totals (default 6b685734-9baf-462e-b0d0-4136b5dc5c63)",
    "ACC_VIBE_ADMIN_USAGE": "set to 0 to disable the 5-minute admin.mistral.ai Vibe token refresh (default enabled, retries failures after 15 minutes)",
    "ACC_CODEX_INSTANCE": "ChatGPT Codex account instance id (ca1/ca2 pin this; 1 is ~/.codex; extra homes from acc ca instance create)",
    "ACC_PROJECT_SHORTCUTS_FILE": "JSON project-path shortcuts file (prefers ~/projects/linux_keyboard_workflows/default.json)",
    "ACC_PROJECT_SHORTCUT_PATH": "internal cache of the project path selected by the shortcut helper; do not set manually",
    "ACC_PROJECT_SHORTCUT_FILE_CACHE": "internal cache of the shortcut file path used by the project helper; do not set manually",
    "ACC_PROJECT_SHORTCUT_SIGNATURE": "internal shortcut-file change signature used to refresh cached project selection; do not set manually",
    "ACC_PASTE_CONTINUE_TIMEOUT": "seconds the prompt reader waits for additional pasted lines",
    "ACC_ANNOUNCE_DEDUP_SECONDS": "window that suppresses repeated TTS announcements",
    "ACC_LOG_DIR": "tracker event log directory (default ~/projects/linux_agent_command_center/.log)",
    "ACC_USE_EXTERNAL_KITTY_DESCRIPTION": "use the external kitty window-title helper",
    "ACC_PP_DEFAULT_SKILLS": "comma-separated programming skills enabled after provider setup (default general-programming-guidelines,v2:commits,v2:worktree,v2:workflow,v2:docs)",
    "ACC_WORKFLOW_FILE": "stable path to the current Markdown plan in tracker state; an idle prompt opens a fresh file and archives its predecessor beside it; prompts during work extend the current plan",
    "ACC_RAW_LAUNCH": "set inside raw-launch runs so wrappers skip front-end parsing",
    "ACC_SESSION_RUN": "set inside a wrapped tmux pane run",
    "ATTS_NO_AUDIO": "generate TTS clips without playing them (used by tests)",
    "ATTS_LIFECYCLE_TRACKED": "marks a runtime as lifecycle-tracked for announcements",
    "ACC_CLI_WINDOW_DONE": "comma-separated stable ids of CLI instances that have finished, sourced from the tracker env file",
    "ACC_CLI_WINDOW_ENV_FILE": "override path for the env file that stores ACC_CLI_WINDOW_DONE",
    "ACC_RUN_ID": "per-launch tracker run token passed through the launch environment",
    "ACC_FEATURE_KEY": "per-launch feature key passed to the tracker",
    "ACC_LABEL": "agent label shown in the tracker for a launch (defaults to the harness name)",
    "ACC_DISPLAY": "display name of the agent in status output (for example Codex Agent, Local)",
    "ACC_INSTANCE": "instance number for multi-instance launches",
    "ACC_MODEL_NAME": "model name recorded for a tracked launch",
    "ACC_MODEL_EXPLICIT": "1 marks an explicitly chosen model name",
    "ACC_LMSTUDIO_MODEL": "local LM Studio model key for Local/Qwen launches",
    "ACC_QWEN_CONSOLE_MODEL": "console model override for Local/Qwen launches",
    "QWEN_CODEX_LMSTUDIO_MODEL": "default Local/Qwen LM Studio model override (honored by qa and qwen-local)",
    "LMLA_MAIN_MODEL": "LM Studio active main model override (honored by lmstudio-boot, qa, and qwen-local)",
    "ACC_AGENT_PROJECT_NAME": "project name passed to the tracker for a launch (distinct from the ACC_PROJECT_NAME checkout variable)",
    "ACC_PROJECT_PATH": "project path passed to the tracker for a launch",
    "ACC_QUEUE_ID": "queue id of a queued launch",
    "ACC_COMPLETION_MESSAGE": "custom completion message announced for a launch",
    "ACC_TERMINAL_DEVICE": "terminal device recorded for a tracked launch",
    "ACC_SKIP_TRACKER": "1 launches without registering with the tracker",
    "ACC_WORKSPACE": "workspace slot override for a launch",
}

for _pp_harness in ("CA", "CCA", "CLA", "QA", "OA", "NA", "OCA", "GA"):
    GLOBAL_ENVIRONMENT[f"ACC_PP_{_pp_harness}"] = (
        f"programming-prompt action for {_pp_harness.lower()} "
        "(enable, disable, or status override)"
    )


# Derived from agent_parameter_catalog.PARAMETER_SPECS for callers importing FLAG_DOCS directly.
FLAG_DOCS: dict[str, str] = agent_parameter_catalog.flag_docs_map()

_EFFORT_DESTS = frozenset({"reasoning_effort", "opencode_variant"})

# --- Focused sibling modules -------------------------------------------
# The monolithic body of this script lives in the sibling modules below.
# Each sibling is exec'd into this module's own namespace so every public
# name, module attribute and CLI entrypoint keeps working unchanged.
from sibling_loader import load_siblings

load_siblings(globals(), ['acc_help_harness_names', 'acc_help_render_rows', 'acc_help_render_flags', 'acc_help_sections', 'acc_help_overview', 'acc_help_topics', 'acc_help_kitty_regexes', 'acc_help_kitty_screen', 'acc_help_kitty_guide'])


