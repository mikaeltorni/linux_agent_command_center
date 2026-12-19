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
        summary="Native Vibe; sign in on first launch. va1/vx1, va2/vx2 and up to va9/vx9 start independent sessions sharing the same Vibe login. Thinking flags alone (-l/-m/-h) apply to the default model -ml4; use -ml4 with -l/-m/-h, or -53 / -53f with -l/-h/-max, to pick another model. For example: va -l fix tests or vx2 -53f -max fix tests. Select other aliases with --model or VIBE_ACTIVE_MODEL. Goal mode sends 'Goal:' text, which ACC tracks as the session's active goal (goal indicator and purple run timer); Vibe has no Codex native goal state. -ns disables native skills for the launch; global AGENTS.md remains active. Attach images with repeatable --image FILE or -i/--image-clipboard; ACC sends them as @-mentions and declares supports_images on the model overlay, so vision-capable models (-ml4, -53f) receive the images natively.",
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
            HarnessCommand("cca", "launch a fresh Claude Code agent"),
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
        summary="Normal OpenCode v2 TUI (--standalone --auto); default model is DeepSeek V4.1 Flash (opencode/deepseek-v4.1-flash-free) at high variant via OPENCODE_CONFIG_CONTENT. Variant flags: -d (default), -l (low), -h (high), -m/-max (max). Free models (-deepseek-flash / -dsf) are restricted to verified public GitHub repositories only.",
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
    "help": "print this reference; pass a command or runtime to narrow it",
    "kitty-guide": "print a compact models, reasoning-efforts, and parameters tooltip for the ACC launcher command currently typed in a Kitty window (--pid PID, --text TEXT, or --command CMD)",
    "status": "print the tracked agent table",
    "vibe-login": "open a dedicated persistent Chrome or Chromium profile for Mistral. Sign in, then close the window to refresh Vibe tokens. Run again if the login expires.",
    "projects": "list or register shared projects (add [path] --name NAME --label TAG --color R,G,B)",
    "ws": "read or assign the current registered repository workspace for future launches; --clear inherits the default",
    "dws": "read or set the fallback workspace for unassigned projects",
    "monitor": "run the live monitor UI (the ACC tmux pane)",
    "reset": "clear all tracked notes and queue state",
    "sessions": "list, browse, attach, reload, and rename wrapped agent tmux sessions; AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT selects detached tmux panes only (default 0, 1 for all or a harness list such as codex,antigravity); missing Codex panes start on the preferred CX account; find IDs with acc sessions list --plain and open a window with acc sessions attach SESSION_ID; manual reopen can retry a saved Vibe transfer after confirmation if no native conversation ID was recorded; reopened terminals return to their last connected monitor (otherwise project/primary fallback); rename [--category CATEGORY] SESSION_ID \"SUMMARY\" replaces the AI description and sets the task category (feature, bugfix, docs, query, config, refactor, test, prompt, other; the F2 rename editors map them to Alt+1..Alt+9); without --category a category word named in the new title wins, otherwise the AI picks one from the title and the session's prompt history and the command prints category= and category_source= (manual, title, ai or fallback) on stdout",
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
    "_auto-rate-limit-worker": "internal: monitor idle Codex account windows",
    "queue-worker": "internal: drain the Local/Qwen launch queue",
    "process-pending-qwen-interrupts": "internal: deliver queued Local interrupts",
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
    "ACC_CODEX_WEEKLY_FLOOR_PERCENT": "override the saved weekly remaining percentage floor (0–100; 0 disables it, default off)",
    "ACC_CODEX_WEEKLY_FLOOR_INSTANCES": "comma-separated Codex account IDs covered by the weekly floor (default 2,3)",
    "ACC_AFK_SCREENSAVER_SECONDS": "idle delay for the automatic AFK status dashboard (default 10 seconds)",
    "ACC_AFK_STATUS_HOTKEY": "override the AFK status shortcut at installation (for example <Super>y)",
    "ACC_GROK_WRAPPER_RUN_ID": "internal guard preventing a tracked Grok wrapper from re-entering the same run",
    "ACC_HARNESS_REFRESH_ONLY": "internal installer refresh flag; regenerates harnesses without rebuilding native runtimes",
    "ACC_SKIP_SERVICE_START": "internal installer flag; 1 refreshes files without starting or restarting user services",
    "ACC_DEFAULT_WORKSPACE": "override the saved fallback workspace (1–10); explicit projects still win",
    "ACC_PROJECTS_FILE": "shared project metadata path (default ~/.config/agent-command-center/projects.json)",
    "CODEX_AGENT_TRACKER_STATE_DIR": "state root for notes, queue, and the session registry (default ~/.local/state/codex-agent-tracker)",
    "AGENT_COMMAND_CENTER_STATE_DIR": "preferred name for the state root; falls back to CODEX_AGENT_TRACKER_STATE_DIR",
    "AGENT_COMMAND_CENTER_DIR": "repository checkout the installed wrappers and service run from",
    "OPENROUTER_API_KEY": "optional OpenRouter API key for AI window naming, task categorization/logo tinting, workflow summaries, and oa/openr; checked dynamically from the private project .env on every attempt (when absent, no API calls are made, sessions use agent-kind names such as (codex), and the taskbar logo stays default white)",
    "ACC_OPENROUTER_ENV_FILE": "private project .env path checked dynamically for optional OPENROUTER_API_KEY (baked to the primary checkout .env during install)",
    "AGENT_COMMAND_CENTER_TMUX_SESSION": "tmux session name that hosts the monitor and agent panes (default agent_command_center)",
    "CODEX_AGENT_TRACKER_TMUX_SESSION": "legacy tmux session name honored by older wrappers (default codex_agents)",
    "AGENT_COMMAND_CENTER_TMUX_KEEPALIVE_SECONDS": "interval of the tmux keepalive loop (default 10)",
    "AGENT_COMMAND_CENTER_SERVICE_NAME": "systemd unit that owns the tmux session (default agent-command-center-tmux.service)",
    "AGENT_COMMAND_CENTER_HARNESS_REFRESH_SERVICE_NAME": "systemd unit that refreshes generated harnesses at login (default acc-harness-refresh.service)",
    "CODEX_AGENT_TRACKER_SERVICE_NAME": "legacy systemd unit name (default codex-agent-tracker-tmux.service)",
    "AGENT_COMMAND_CENTER_COMMAND": "installed dispatcher command name (default agent-command-center)",
    "CODEX_AGENT_TRACKER_COMMAND": "legacy dispatcher command name (default codex-agent-tracker)",
    "AGENT_COMMAND_CENTER_INSTALL_LMSTUDIO": "1 runs the LM Studio local-agents installer during install",
    "AGENT_COMMAND_CENTER_INSTALL_TTS_ANNOUNCEMENTS": "1 enables the optional TTS hook integration during install (also selectable as tts_announcements); saved voices are reused",
    "AGENT_COMMAND_CENTER_TTS_SPEED": "fallback TTS speed used when ATTS_SPEED is unset",
    "ATTS_SPEED": "TTS playback speed; wins over the saved setting and AGENT_COMMAND_CENTER_TTS_SPEED",
    "AGENT_COMMAND_CENTER_TTS_VOLUME_PERCENT": "fallback TTS volume used when ATTS_VOLUME_PERCENT is unset",
    "ATTS_VOLUME_PERCENT": "TTS playback volume percent; wins over the saved setting and the fallback",
    "AGENT_COMMAND_CENTER_QWEN_PARALLELISM": "how many Local/Qwen runs the queue worker may run at once",
    "AGENT_COMMAND_CENTER_QWEN_HANDOFF_DELAY": "seconds to wait before handing a queued Local run to the runtime (defaults to 0)",
    "PHRASE_AUTOMATION_STARTUP_RESTORE": "internal Notes login attach mode; skipped restores return a failure status without a session error dialog; successful attaches report placed X11 window IDs for the startup grid",
    "AGENT_COMMAND_CENTER_SESSIONS_RESTORE_ON_BOOT": "0 disables bulk recovery (default), 1 restores all eligible detached tmux panes, or use a comma-separated harness list such as codex,vibe. Invalid lists and old session pins disable recovery. Notes opens eligible In Progress windows independently.",
    "CLAUDE_CLARIFY_VOICE": "shared Claude and Vibe clarification voice (default af_jessica). For Vibe, set it in the ACC tracker environment",
    "CLAUDE_CONFIG_DIR": "native Claude Code configuration and transcript directory, saved for tracked session recovery (default ~/.claude)",
    "CLAUDE_CODE_OAUTH_TOKEN_FILE": "private file containing an optional long-lived token for ACC Claude launches (default ~/.config/claude-code/oauth-token)",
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
    "AGENT_COMMAND_CENTER_PASTE_CONTINUE_TIMEOUT": "seconds the prompt reader waits for additional pasted lines",
    "AGENT_COMMAND_CENTER_ANNOUNCE_DEDUP_SECONDS": "window that suppresses repeated TTS announcements",
    "AGENT_COMMAND_CENTER_LOG_DIR": "tracker event log directory (default ~/projects/linux_agent_command_center/.log)",
    "AGENT_COMMAND_CENTER_USE_EXTERNAL_KITTY_DESCRIPTION": "use the external kitty window-title helper",
    "ACC_PP_DEFAULT_SKILLS": "comma-separated programming skills enabled after provider setup (default general-programming-guidelines,v2:commits,v2:worktree,v2:workflow,v2:docs)",
    "ACC_WORKFLOW_FILE": "stable path to the current Markdown plan in tracker state; an idle prompt opens a fresh file and archives its predecessor beside it; prompts during work extend the current plan",
    "AGENT_COMMAND_CENTER_RAW_LAUNCH": "set inside raw-launch runs so wrappers skip front-end parsing",
    "AGENT_COMMAND_CENTER_SESSION_RUN": "set inside a wrapped tmux pane run",
    "ATTS_NO_AUDIO": "generate TTS clips without playing them (used by tests)",
    "ATTS_LIFECYCLE_TRACKED": "marks a runtime as lifecycle-tracked for announcements",
    "ACC_CLI_WINDOW_DONE": "comma-separated stable ids of CLI instances that have finished, sourced from the tracker env file",
    "ACC_CLI_WINDOW_ENV_FILE": "override path for the env file that stores ACC_CLI_WINDOW_DONE",
}

for _pp_harness in ("CA", "CCA", "CLA", "QA", "OA", "NA", "OCA", "GA"):
    GLOBAL_ENVIRONMENT[f"ACC_PP_{_pp_harness}"] = (
        f"programming-prompt action for {_pp_harness.lower()} "
        "(enable, disable, or status override)"
    )


# Derived from agent_parameter_catalog.PARAMETER_SPECS for callers importing FLAG_DOCS directly.
FLAG_DOCS: dict[str, str] = agent_parameter_catalog.flag_docs_map()

_EFFORT_DESTS = frozenset({"reasoning_effort", "opencode_variant"})


def harness_command_names() -> tuple[str, ...]:
    """Return every documented harness front-end command name, in order."""
    return tuple(
        command.name for family in HARNESS_FAMILIES for command in family.commands
    )


def _family_for_command(name: str) -> HarnessFamily | None:
    """Return the runtime family that owns one front-end command."""
    for family in HARNESS_FAMILIES:
        if any(command.name == name for command in family.commands):
            return family
    return None


def _subparsers(
    parser: argparse.ArgumentParser, *, warn_when_empty: bool = False
) -> dict[str, argparse.ArgumentParser]:
    """Return a parser's subcommand name to subparser mapping.

    Args:
        parser: Parser to inspect.
        warn_when_empty: Log a warning when the parser has no subcommands at
            all. Only the top-level dispatcher is expected to have them, so
            probing leaf subparsers for nested commands stays silent.

    Returns:
        Mapping of subcommand name to its parser; empty when there are none.
    """
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return dict(action.choices)
    if warn_when_empty:
        logger.warning("dispatcher parser exposes no subcommands")
    return {}


def _is_help_action(action: argparse.Action) -> bool:
    """Return whether an action is argparse's own ``--help`` switch."""
    return action.dest == "help"


def _option_label(action: argparse.Action) -> str:
    """Render one option as ``-x/--long VALUE`` with its metavar."""
    joined = "/".join(action.option_strings)
    if action.nargs == 0 or isinstance(
        action, (argparse._StoreConstAction, argparse._StoreTrueAction)
    ):
        return joined
    metavar = action.metavar or action.dest.upper()
    if action.nargs == "?":
        return f"{joined} [{metavar}]"
    return f"{joined} {metavar}"


def _wrap(label: str, values: list[str], indent: int = 6) -> list[str]:
    """Wrap a ``label: value, value`` line to the reference width."""
    if not values:
        return []
    prefix = f"{' ' * indent}{label:<9}"
    return textwrap.wrap(
        ", ".join(values),
        width=_WIDTH,
        initial_indent=prefix,
        subsequent_indent=" " * (indent + 9),
    )


# Column where a flag row's description starts, relative to the row indent.
_LABEL_COLUMN = 24


def _render_rows(
    heading: str,
    rows: list[tuple[str, str]],
    indent: int = 6,
) -> list[str]:
    """Render ``label -> description`` pairs one per line under a heading.

    Flags are the part of the reference operators scan for, so each one gets its
    own aligned row instead of being folded into a wrapped prose paragraph where
    short switches such as ``-ng`` and ``-nn`` disappear.

    Args:
        heading: Section heading printed above the rows (e.g. ``options:``).
        rows: ``(label, description)`` pairs; an empty description prints the
            label alone.
        indent: Indentation of the heading; rows are indented two further.

    Returns:
        The rendered lines, or an empty list when there are no rows.
    """
    if not rows:
        return []
    lines = [f"{' ' * indent}{heading}"]
    row_indent = " " * (indent + 2)
    description_indent = " " * (indent + 2 + _LABEL_COLUMN)
    for label, description in rows:
        if not description:
            lines.append(f"{row_indent}{label}")
            continue
        if len(label) >= _LABEL_COLUMN:
            lines.append(f"{row_indent}{label}")
            lines.extend(
                textwrap.wrap(
                    description,
                    width=_WIDTH,
                    initial_indent=description_indent,
                    subsequent_indent=description_indent,
                )
            )
            continue
        first = f"{row_indent}{label:<{_LABEL_COLUMN}}"
        wrapped = textwrap.wrap(
            description,
            width=_WIDTH,
            initial_indent=first,
            subsequent_indent=description_indent,
        )
        lines.extend(wrapped)
    return lines


def _flag_rows(
    subparser: argparse.ArgumentParser,
    command_name: str = "",
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Split one command's options into ordinary flags and effort selectors.

    Parameters: subparser - harness argument parser; command_name - optional base launcher command.
    Returns: option and effort reference rows derived from live ParameterSpec entries.
    """
    print(f"subparser={subparser} command_name={command_name}", file=sys.stderr)
    options: list[tuple[str, str]] = []
    efforts: list[tuple[str, str]] = []
    seen_labels: set[str] = set()
    for action in subparser._actions:
        if not action.option_strings or _is_help_action(action):
            continue
        if action.dest == "model" and isinstance(action, argparse._StoreConstAction):
            continue
        spec = agent_parameter_catalog.parameter_spec_for_flag(action.option_strings[0])
        if (
            action.dest in _EFFORT_DESTS
            and isinstance(action, argparse._StoreConstAction)
            and spec is None
        ):
            default = subparser.get_default(action.dest)
            const = getattr(action, "const", None)
            marker = " (default)" if const is not None and const == default else ""
            note = next((item.description for item in effort_specs() if item.name == str(const)), "")
            description = f"{const}{marker}" + (f" — {note}" if note else "")
            efforts.extend((option, description) for option in action.option_strings)
            continue
        label = spec.label if spec is not None else _option_label(action)
        doc = spec.description if spec is not None else (action.help or "")
        options.append((label, doc))
        seen_labels.add(label)
    trailing_specs = agent_parameter_catalog.trailing_parameter_specs_for_command(
        command_name,
        allow_trailing_title=bool(getattr(subparser, "acc_trailing_title", False)),
    )
    for spec in trailing_specs:
        if spec.label not in seen_labels:
            options.append((spec.label, spec.description))
            seen_labels.add(spec.label)
    _reference_result = options, efforts
    print(_reference_result, file=sys.stderr)
    return _reference_result


def _render_command(name: str, role: str, subparser: argparse.ArgumentParser) -> list[str]:
    """Render one harness command: its role, options, efforts, and models.

    Parameters: name - frontend command name; role - frontend operation description; subparser - harness argument parser.
    Returns: rendered reference lines.
    """
    print(f"name={name} role={role} subparser={subparser}", file=sys.stderr)
    lines = [f"  {name}  {role}"]

    positional = [
        action for action in subparser._actions if not action.option_strings
    ]
    if positional:
        note = (
            "joined; /goal-prefixed by default (-ng opts out)"
            if subparser.get_default("goal") is not None
            else "joined and forwarded verbatim"
        )
        lines.extend(_wrap("prompt:", [f"PROMPT... (multi-word; {note})"]))

    options, efforts = _flag_rows(subparser, command_name=name)
    lines.extend(_render_rows("options:", options))
    lines.extend(_render_rows("effort:", efforts))

    family = _family_for_command(name)
    catalog_kind = (
        subparser.get_default("model_catalog")
        or MODEL_FLAG_COMMAND_KINDS.get(name, "")
        or (family.model_catalog if family is not None else "")
    )
    if catalog_kind:
        rows = [
            (f"-{spec.flag}", f"{spec.label} ({spec.model})".strip())
            for spec in model_specs(catalog_kind)
        ]
        lines.extend(_render_rows("models:", rows))
        lines.append(
            f"        (aliases and exact ids: MODELS / {catalog_kind})"
        )
        suffixes = "/".join(spec.suffix for spec in effort_specs())
        lines.append(f"        selectors: MODEL_ALIAS + EFFORT_SUFFIX ({suffixes}); bare or single-dash, before PROMPT")
    elif [action.dest for action in subparser._actions].count("model") == 1:
        lines.extend(
            _render_rows("models:", [("--model ID", "no shortcut flags for this runtime")])
        )
    lines.append("")
    _reference_result = lines
    print(_reference_result, file=sys.stderr)
    return _reference_result


def _render_harness_section(
    subparsers: dict[str, argparse.ArgumentParser],
    families: tuple[HarnessFamily, ...],
    agent_types: dict,
) -> list[str]:
    """Render the per-runtime harness command section."""
    lines = ["HARNESS COMMANDS", ""]
    for family in families:
        config = agent_types.get(family.kind, {})
        lines.append(f"{family.title} — kind '{family.kind}' — {family.summary}")
        env_bits = []
        if config.get("model_env"):
            env_bits.append(f"model env {config['model_env']}")
        if config.get("api_key_env"):
            env_bits.append(f"key env {config['api_key_env']}")
        if config.get("queue"):
            env_bits.append("queued runtime")
        if env_bits:
            lines.append(f"  ({'; '.join(env_bits)})")
        lines.append("")
        for command in family.commands:
            subparser = subparsers.get(command.name)
            if subparser is None:
                logger.warning("documented command %s has no subparser", command.name)
                continue
            lines.extend(_render_command(command.name, command.role, subparser))
    return lines


def _render_models_section(catalogs: tuple[str, ...], allowed_commands: set[str] | None = None) -> list[str]:
    """Render selectable model flags, aliases, and exact upstream ids.

    Parameters: catalogs - catalog identifiers; allowed_commands - optional visible command names.
    Returns: rendered model reference lines.
    """
    print(f"catalogs={catalogs} allowed_commands={allowed_commands}", file=sys.stderr)
    lines = ["MODELS", ""]
    for kind in catalogs:
        specs = MODEL_CATALOGS.get(kind, ())
        commands = [
            command for command, mapped in MODEL_FLAG_COMMAND_KINDS.items() if mapped == kind and (allowed_commands is None or command in allowed_commands)
        ]
        lines.append(f"{kind} catalog — accepted by: {', '.join(commands) or 'none'}")
        for spec in specs:
            alias_text = (
                "  aliases: " + ", ".join(f"-{alias}" for alias in spec.aliases)
                if spec.aliases
                else ""
            )
            note = f"  [{spec.note}]" if spec.note else ""
            lines.append(f"  -{spec.flag:<22} {spec.model:<32} {spec.label}{note}")
            if alias_text:
                lines.append(f"   {alias_text}")
        lines.append("")
    lines.append("  'ls' as the prompt prints the model list for that command.")
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_runtime_section(agent_types: dict) -> list[str]:
    """Render the runtime binary, args, home dir, and env var of each kind."""
    lines = ["RUNTIMES", ""]
    for kind, config in agent_types.items():
        lines.append(f"  {kind} — {config.get('display', kind)}")
        lines.append(f"      binary:   {config.get('command', '')}")
        if config.get("args"):
            lines.append(f"      args:     {' '.join(config['args'])}")
        lines.append(f"      home:     {config.get('codex_home', '')}")
        lines.append(f"      queued:   {'yes' if config.get('queue') else 'no'}")
        if config.get("model_env"):
            lines.append(f"      model:    ${config['model_env']}")
        if config.get("api_key_env"):
            lines.append(f"      api key:  ${config['api_key_env']}")
        lines.append("")
    return lines


def _render_parser_reference(parser: argparse.ArgumentParser) -> list[str]:
    """Render accepted operands and flags, including nested subcommands.

    Parameters: parser - management parser whose usage is being documented.
    Returns: indented argparse help lines for this parser and its descendants.
    """
    print(f"parser={parser}", file=sys.stderr)
    lines = [f"      {line}" if line else "" for line in parser.format_help().splitlines()]
    for nested in _subparsers(parser).values():
        lines.append("")
        lines.extend(_render_parser_reference(nested))
    print(lines, file=sys.stderr)
    return lines


def _render_management_command(name: str, subparser: argparse.ArgumentParser | None) -> list[str]:
    """Render a command summary and any maintained detailed operator guidance.

    Parameters: name - registered management command; subparser - its live parser, or None.
    Returns: shared lines used by the full reference and the command topic.
    """
    print(f"name={name} subparser={subparser}", file=sys.stderr)
    lines = [f"  {name} — {MANAGEMENT_COMMANDS[name]}"]
    if subparser is not None:
        nested = _subparsers(subparser)
        if nested:
            lines.extend(_wrap("subcmds:", sorted(nested)))
        options = [
            _option_label(action)
            for action in subparser._actions
            if action.option_strings and not _is_help_action(action)
        ]
        lines.extend(_wrap("options:", options))
        lines.extend(_render_parser_reference(subparser))
    if name in MANAGEMENT_EXAMPLES:
        lines.append("      examples:")
        lines.extend(f"        {example}" for example in MANAGEMENT_EXAMPLES[name])
    print(lines, file=sys.stderr)
    return lines


def _render_management_section(
    subparsers: dict[str, argparse.ArgumentParser],
) -> list[str]:
    """Render every non-harness dispatcher command through its shared owner.

    Parameters: subparsers - registered dispatcher command parsers.
    Returns: the complete management reference section.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    lines = ["MANAGEMENT AND INTERNAL COMMANDS", ""]
    for name in MANAGEMENT_COMMANDS:
        lines.extend(_render_management_command(name, subparsers.get(name)))
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_environment_section(subparsers: dict[str, argparse.ArgumentParser]) -> list[str]:
    """Render environment variables and registered environment commands.

    Parameters: subparsers - dispatcher command parsers and their metadata.
    Returns: environment reference lines.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    lines = ["ENVIRONMENT", ""]
    for name, description in GLOBAL_ENVIRONMENT.items():
        lines.append(f"  {name}")
        lines.append(f"      {description}")
    lines.extend(["", "ENVIRONMENT COMMANDS", ""])
    for name, parser in subparsers.items():
        description = getattr(parser, "acc_environment_description", None)
        if description:
            lines.append(f"  {name} — {description}")
    lines.append("")
    print(lines, file=sys.stderr)
    return lines


def _render_wrapper_section() -> list[str]:
    """Render installed wrappers that have no dispatcher subcommand."""
    lines = ["INSTALLED WRAPPERS WITHOUT A SUBCOMMAND", ""]
    for name, reason in INACTIVE_WRAPPERS.items():
        lines.append(f"  {name} — {reason}")
    lines.append("")
    return lines


def _render_overview() -> list[str]:
    """Render the header and shared launch semantics."""
    return [
        "Agent Command Center — complete parameter reference",
        "",
        "USAGE",
        "",
        "  acc help [TOPIC]        this reference; TOPIC = overview, a command (cca), or runtime (grok)",
        "  <command> [FLAGS] PROMPT...",
        "  <command>               with no arguments on a TTY, prompts for the text",
        "",
        "  Every front-end is a thin wrapper that execs `agent-command-center <command>`.",
        "  The dispatcher joins multi-word prompts, applies the default /goal prefix,",
        "  adds a read-and-apply instruction followed by selected native skill markers,",
        "  resolves model flags to --model, and forwards the reasoning effort to the",
        "  runtime's own flag",
        "  (--effort, --thinking, or model_reasoning_effort).",
        "  Codex-family uses $skill-name; Claude/Grok/OpenCode use /skill-name;",
        "  Cline uses its native skills tool; Cursor uses an always-apply rule.",
        "",
    ]


def _render_common_flags(subparsers: dict[str, argparse.ArgumentParser]) -> list[str]:
    """Render the table of flags shared by the harness launch commands.

    Every launcher registers the same toggles through the shared
    ``_add_goal_flags`` / ``_add_note_flags`` / ``_add_image_flags`` helpers, so
    they are collected once here — with the commands that accept them — instead
    of forcing the operator to read all twenty-plus command blocks to notice
    that ``-ng`` or ``-nn`` exist.

    Parameters: subparsers - registered command parsers.
    Returns: rendered reference lines.
    """
    print(f"subparsers={subparsers}", file=sys.stderr)
    commands = [name for name in harness_command_names() if name in subparsers]
    total = len(commands)
    seen: dict[str, tuple[str, int]] = {}
    for name in commands:
        options, _ = _flag_rows(subparsers[name], command_name=name)
        for label, doc in options:
            previous = seen.get(label)
            seen[label] = (doc or (previous[0] if previous else ""), (previous[1] if previous else 0) + 1)

    rows: list[tuple[str, str]] = []
    for label, (doc, count) in seen.items():
        scope = "" if count == total else f" [{count}/{total} commands]"
        rows.append((label, f"{doc}{scope}" if doc else scope.strip()))
    logger.debug("common launch flags rendered count=%d", len(rows))

    lines = ["COMMON LAUNCH FLAGS", ""]
    lines.append(
        "  Accepted by the harness commands below; the per-command blocks repeat"
    )
    lines.append("  exactly which ones that command takes.")
    lines.append("")
    lines.extend(_render_rows("flags:", rows, indent=2))
    lines.append("")
    lines.append("  Reasoning effort is a separate mutually exclusive tier:")
    effort_rows = [(f"-{spec.suffix}", f"{spec.name} — {spec.description}") for spec in effort_specs()]
    lines.extend(_render_rows("effort:", effort_rows, indent=2))
    lines.append("")
    _reference_result = lines
    print(_reference_result, file=sys.stderr)
    return _reference_result


def _render_compact_reference(subparsers: dict, agent_types: dict) -> list[str]:
    """Render shared options once and summarize each harness command.

    Parameters: subparsers - live command parsers; agent_types - runtime definitions.
    Returns: compact reference lines.
    """
    print(f"subparsers={subparsers} agent_types={agent_types}", file=sys.stderr)
    available = available_harnesses()
    families = tuple(family for family in HARNESS_FAMILIES if available is not None and family.kind in available)
    commands = {command.name for family in families for command in family.commands}
    visible_parsers = {name: parser for name, parser in subparsers.items() if name in commands}
    lines = ["Agent Command Center — available command reference", "", "USAGE", "", "  acc help [TOPIC]   detailed command or runtime reference", "  <command> [FLAGS] PROMPT...", ""]
    if available is None:
        lines.extend(["  Harness availability unavailable: the usage poller has no current status.", ""])
    lines.extend(_render_common_flags(visible_parsers))
    lines.extend(["HARNESS COMMANDS", "", "  For command-specific options and models, run acc help <command>.", ""])
    for family in families:
        lines.append(f"{family.title} — {family.summary}")
        for command in family.commands:
            if command.name in visible_parsers:
                lines.append(f"  {command.name}  {command.role}")
        lines.append("")
    catalogs = tuple(dict.fromkeys(family.model_catalog for family in families if family.model_catalog))
    lines.extend(_render_models_section(catalogs, commands))
    lines.extend(_render_runtime_section({family.kind: agent_types[family.kind] for family in families if family.kind in agent_types}))
    lines.extend(["MANAGEMENT AND INTERNAL COMMANDS", "", "  Use acc help <command> for options and examples.", ""])
    qwen_commands = {"queue", "queue-worker", "process-pending-qwen-interrupts", "lmstudio-log", "lmstudio-status"}
    lines.extend(f"  {name} — {description}" for name, description in MANAGEMENT_COMMANDS.items()
                 if name not in qwen_commands or "qwen" in (available or set()))
    lines.extend(["", "ENVIRONMENT", "", "  Use acc help env for environment variables.", ""])
    print(lines, file=sys.stderr)
    return lines


def _render_active_models() -> list[str]:
    """Show model flags for authenticated providers and live ACC sessions.

    Parameters: none.
    Returns: reference lines ending with the reasoning selector guide.
    """
    print("parameters=none", file=sys.stderr)
    snapshot = read_current_harness_status()
    providers = snapshot["clis"] if snapshot else {}
    accounts = available_cli_instances(snapshot) if snapshot else {}
    visible = {kind for kind, _ in accounts.values()}
    visible.update(kind for kind in ("vibe", "antigravity")
                   if providers.get(kind, {}).get("available") is True)
    visible.update(row.get("kind") for row in live_wrapped_sessions())
    lines = ["ACTIVE HARNESS MODELS", ""]
    for family in HARNESS_FAMILIES:
        if family.kind not in visible:
            continue
        commands = ", ".join(command.name for command in family.commands)
        lines.append(f"{family.title} — {commands}")
        if family.kind == "codex":
            ids = sorted(number for kind, number in accounts.values() if kind == "codex")
            if ids:
                lines.append("  Accounts: " + ", ".join(f"ca{number}/cx{number}" for number in ids))
        for spec in model_specs(family.model_catalog) if family.model_catalog else ():
            tiers = supported_efforts(family.kind, spec.model)
            flags = ", ".join(f"-{flag}" for flag in (spec.flag, *spec.aliases))
            lines.append(f"  {flags:<24} {spec.label}  [{', '.join(tiers) or 'preset'}]")
        lines.append("")
    lines.extend(["REASONING EFFORT", ""])
    lines.extend(f"  -{effort.suffix:<6} --{effort.name:<8} {effort.description}"
                 for effort in effort_specs())
    lines.extend(["", "  Use a tier listed for the model. Example: aa neonh or aa -neon -h.",
                  "  An effort flag by itself selects the launcher's default model."])
    print(lines, file=sys.stderr)
    return lines


def _topic_lines(
    topic: str,
    subparsers: dict[str, argparse.ArgumentParser],
    agent_types: dict,
) -> list[str] | None:
    """Render the reference narrowed to one command, runtime, or section.

    Parameters: topic - requested reference selector; subparsers - live command parsers; agent_types - runtime definitions.
    Returns: narrowed reference lines, or None for an unknown selector.
    """
    print(f"topic={topic} subparsers={subparsers} agent_types={agent_types}", file=sys.stderr)
    normalized = topic.strip().lower()
    if normalized == "active":
        lines = _render_active_models()
        print(lines, file=sys.stderr)
        return lines
    if normalized == "overview":
        lines = _render_compact_reference(subparsers, agent_types)
        print(lines, file=sys.stderr)
        return lines
    family = _family_for_command(normalized)
    if family is not None:
        command = next(c for c in family.commands if c.name == normalized)
        lines = ["HARNESS COMMANDS", "", f"{family.title} — {family.summary}", ""]
        lines.extend(_render_command(command.name, command.role, subparsers[normalized]))
        if family.model_catalog:
            lines.extend(_render_models_section((family.model_catalog,)))
        lines.extend(
            _render_runtime_section({family.kind: agent_types.get(family.kind, {})})
        )
        print(lines, file=sys.stderr)
        return lines

    for candidate in HARNESS_FAMILIES:
        if normalized in {candidate.kind, candidate.title.lower(), *candidate.aliases}:
            lines = _render_harness_section(subparsers, (candidate,), agent_types)
            if candidate.model_catalog:
                lines.extend(_render_models_section((candidate.model_catalog,)))
            lines.extend(
                _render_runtime_section(
                    {candidate.kind: agent_types.get(candidate.kind, {})}
                )
            )
            print(lines, file=sys.stderr)
            return lines

    if normalized in {"flags", "flag", "options"}:
        lines = _render_common_flags(subparsers)
        print(lines, file=sys.stderr)
        return lines
    if normalized in {"models", "model"}:
        lines = _render_models_section(tuple(MODEL_CATALOGS))
        print(lines, file=sys.stderr)
        return lines
    if normalized in {"env", "environment"}:
        lines = _render_environment_section(subparsers)
        print(lines, file=sys.stderr)
        return lines
    if normalized in MANAGEMENT_COMMANDS:
        lines = ["MANAGEMENT AND INTERNAL COMMANDS", ""]
        lines.extend(_render_management_command(normalized, subparsers.get(normalized)))
        print(lines, file=sys.stderr)
        return lines
    print(None, file=sys.stderr)
    return None


def render_reference(
    parser: argparse.ArgumentParser,
    agent_types: dict,
    topic: str | None = None,
) -> str:
    """Render the complete ``acc help`` reference.

    Args:
        parser: The live dispatcher parser, introspected for every subcommand
            and flag so the reference cannot drift from the implementation.
        agent_types: The dispatcher's ``AGENT_TYPES`` runtime table.
        topic: Optional command name, runtime kind, ``models``, ``env``, or a
            management command to narrow the output to.

    Returns:
        The rendered reference text (no trailing newline).
    """
    subparsers = _subparsers(parser, warn_when_empty=True)
    logger.debug("rendering acc help reference (topic=%r)", topic)

    if topic:
        narrowed = _topic_lines(topic, subparsers, agent_types)
        if narrowed is None:
            logger.info("unknown acc help topic %r", topic)
            valid = ", ".join(
                [*harness_command_names(), *(f.kind for f in HARNESS_FAMILIES), "overview", "models", "env"]
            )
            return "\n".join(
                [
                    f"Unknown help topic: {topic}",
                    "",
                    *textwrap.wrap(f"Valid topics: {valid}", width=_WIDTH, subsequent_indent="  "),
                ]
            )
        return "\n".join(narrowed).rstrip()

    lines: list[str] = []
    lines.extend(_render_overview())
    lines.extend(_render_common_flags(subparsers))
    lines.extend(_render_harness_section(subparsers, HARNESS_FAMILIES, agent_types))
    lines.extend(_render_models_section(tuple(MODEL_CATALOGS)))
    lines.extend(_render_runtime_section(agent_types))
    lines.extend(_render_management_section(subparsers))
    lines.extend(_render_environment_section(subparsers))
    lines.extend(_render_wrapper_section())
    return "\n".join(lines).rstrip()


_PROMPT_PREFIX_RE = re.compile(r"^.*?(?:[$#%❯➜])(?:\s+|$)")
_SHELL_SEPARATOR_RE = re.compile(r"(?:&&|\|\||[;|`]|\$\()")
_ENV_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
_SHELL_WRAPPERS = frozenset({"exec", "env", "command", "nohup", "time"})
_KITTY_LISTEN_PREFIX = "unix:@agent-command-center-kitty"


def read_kitty_screen_text(pid: int) -> str:
    """Read visible screen text from the active window of a Kitty process.

    Parameters: pid - OS process id of the Kitty instance.
    Returns: visible screen text of the active Kitty window, or an empty string on failure.
    """
    print(f"pid={pid}", file=sys.stderr)
    if not isinstance(pid, int) or pid <= 0:
        print("", file=sys.stderr)
        return ""
    address = f"{_KITTY_LISTEN_PREFIX}-{pid}"
    try:
        ls_proc = subprocess.run(
            ["kitty", "@", "--to", address, "ls"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("", file=sys.stderr)
        return ""
    if ls_proc.returncode != 0:
        print("", file=sys.stderr)
        return ""
    try:
        os_windows = json.loads(ls_proc.stdout or "[]")
    except json.JSONDecodeError:
        print("", file=sys.stderr)
        return ""
    if not isinstance(os_windows, list) or not os_windows:
        print("", file=sys.stderr)
        return ""
    chosen_os = next(
        (item for item in os_windows if isinstance(item, dict) and item.get("is_focused")),
        next(
            (item for item in os_windows if isinstance(item, dict) and item.get("is_active")),
            os_windows[0] if isinstance(os_windows[0], dict) else None,
        ),
    )
    if not chosen_os:
        print("", file=sys.stderr)
        return ""
    tabs = [tab for tab in (chosen_os.get("tabs") or []) if isinstance(tab, dict)]
    active_tab = next((tab for tab in tabs if tab.get("is_active")), tabs[0] if tabs else None)
    if not active_tab:
        print("", file=sys.stderr)
        return ""
    windows = [win for win in (active_tab.get("windows") or []) if isinstance(win, dict)]
    active_win = next((win for win in windows if win.get("is_active")), windows[0] if windows else None)
    win_id = active_win.get("id") if active_win else None
    if win_id is None:
        print("", file=sys.stderr)
        return ""
    try:
        text_proc = subprocess.run(
            ["kitty", "@", "--to", address, "get-text", "--match", f"id:{win_id}", "--extent", "screen"],
            check=False,
            capture_output=True,
            text=True,
            timeout=1.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        print("", file=sys.stderr)
        return ""
    result = text_proc.stdout if text_proc.returncode == 0 else ""
    print(f"len={len(result)}", file=sys.stderr)
    return result


def extract_kitty_command_tokens(screen_text: str) -> list[str]:
    """Extract the active command tokens being typed at the bottom of a Kitty screen.

    Parameters: screen_text - visible text captured from a Kitty terminal screen.
    Returns: list of command tokens for the final shell segment, or an empty list.
    """
    print(f"screen_text_len={len(screen_text or '')}", file=sys.stderr)
    lines = [line.rstrip() for line in (screen_text or "").splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        print([], file=sys.stderr)
        return []
    prompt_index = None
    for idx in range(len(lines) - 1, max(-1, len(lines) - 7), -1):
        if _PROMPT_PREFIX_RE.match(lines[idx]):
            prompt_index = idx
            break
    if prompt_index is not None:
        combined = "".join(lines[prompt_index:])
        command_line = _PROMPT_PREFIX_RE.sub("", combined, count=1).strip()
    else:
        command_line = lines[-1].strip()
    if not command_line:
        print([], file=sys.stderr)
        return []
    segments = _SHELL_SEPARATOR_RE.split(command_line)
    active_segment = segments[-1].strip() if segments else ""
    if not active_segment:
        print([], file=sys.stderr)
        return []
    try:
        tokens = shlex.split(active_segment)
    except ValueError:
        tokens = active_segment.split()
    index = 0
    while index < len(tokens) and (
        _ENV_ASSIGNMENT_RE.match(tokens[index]) or tokens[index] in _SHELL_WRAPPERS
    ):
        index += 1
    result = tokens[index:]
    print(result, file=sys.stderr)
    return result


def _normalize_launcher_command(command: str) -> tuple[str, str | None]:
    """Normalize a numbered ACC launcher command into its base parser command and instance suffix.

    Parameters: command - raw command token typed in the shell.
    Returns: tuple of (base_command, instance_number_or_None).
    """
    print(f"command={command}", file=sys.stderr)
    raw = (command or "").strip()
    codex_match = re.fullmatch(r"(ca|cx|cr|cac)(\d+)", raw)
    if codex_match:
        result = (codex_match.group(1), codex_match.group(2))
        print(result, file=sys.stderr)
        return result
    vibe_match = re.fullmatch(r"(va|vx)([1-9])", raw)
    if vibe_match:
        result = (vibe_match.group(1), vibe_match.group(2))
        print(result, file=sys.stderr)
        return result
    result = (raw, None)
    print(result, file=sys.stderr)
    return result


def _default_model_for_kind(kind: str) -> str:
    """Return the configured default model id for one harness kind.

    Parameters: kind - harness kind identifier.
    Returns: default model id string, or an empty string when none is configured.
    """
    print(f"kind={kind}", file=sys.stderr)
    if kind == "vibe":
        result = VIBE_DEFAULT_MODEL[2]
    elif kind == "antigravity" and ANTIGRAVITY_MODELS:
        result = ANTIGRAVITY_MODELS[0].model
    else:
        result = DEFAULT_MODELS.get(kind, "")
    print(result, file=sys.stderr)
    return result


def render_kitty_command_guide(
    parser: argparse.ArgumentParser,
    command_name: str,
    typed_tokens: tuple[str, ...] | list[str] = (),
) -> str:
    """Render a compact tooltip of models, reasoning efforts, and options for one ACC command.

    Parameters: parser - live dispatcher parser; command_name - typed launcher command;
        typed_tokens - optional trailing tokens already typed on the command line.
    Returns: formatted tooltip text, or an empty string when command_name is not an ACC launcher.
    """
    print(f"parser={parser} command_name={command_name} typed_tokens={typed_tokens}", file=sys.stderr)
    subparsers = _subparsers(parser)
    base_command, instance_id = _normalize_launcher_command(command_name)
    family = _family_for_command(base_command)
    subparser = subparsers.get(base_command)
    if family is None or subparser is None:
        print("", file=sys.stderr)
        return ""

    suffix_by_effort = {spec.name: spec.suffix for spec in effort_specs()}
    catalog_kind = (
        subparser.get_default("model_catalog")
        or MODEL_FLAG_COMMAND_KINDS.get(base_command, "")
        or family.model_catalog
        or (family.kind if model_specs(family.kind) else "")
    )
    specs = model_specs(catalog_kind) if catalog_kind else ()
    default_model = _default_model_for_kind(family.kind)
    selected_model = None
    if catalog_kind:
        for token in typed_tokens:
            if not token.startswith("-"):
                continue
            resolved = resolve_model_flag(catalog_kind, token)
            if resolved is not None:
                selected_model = resolved
                break
            composed = resolve_model_effort_flag(catalog_kind, token)
            if composed is not None:
                selected_model = composed[0]
                break

    account_note = ""
    if instance_id:
        account_note = f" · account {instance_id}" if family.kind == "codex" else f" · slot {instance_id}"
    lines = [f"{command_name} — {family.title}{account_note}"]

    if specs:
        lines.append("")
        lines.append("Models & reasoning efforts")
        first_alias = ""
        for spec in specs:
            efforts = supported_efforts(family.kind, spec.model)
            if efforts:
                effort_text = "/".join(suffix_by_effort.get(name, name) for name in efforts)
            else:
                effort_text = "no reasoning"
            aliases = [f"-{alias}" for alias in spec.aliases]
            if not first_alias and spec.aliases:
                first_alias = spec.aliases[0]
            alias_part = f" ({', '.join(aliases)})" if aliases else ""
            is_default = bool(default_model and spec.resolved_id == default_model)
            is_selected = bool(selected_model and spec.resolved_id == selected_model)
            marker = "▸ " if is_selected else "  "
            default_tag = " [default]" if is_default else ""
            lines.append(f"{marker}-{spec.flag}{alias_part}  ·  {spec.label}{default_tag}  [{effort_text}]")
        if family.kind != "vibe":
            example_alias = first_alias or specs[0].flag
            example_suffix = suffix_by_effort.get(
                (supported_efforts(family.kind, specs[0].model) or ("high",))[-1],
                "h",
            )
            lines.append(f"  Shorthand: -<model><effort> (e.g. -{example_alias}{example_suffix})")

    options, efforts = _flag_rows(subparser, command_name=base_command)
    if efforts:
        seen_tiers: list[str] = []
        effort_parts: list[str] = []
        default_effort = subparser.get_default("reasoning_effort") or DEFAULT_EFFORTS.get(family.kind)
        for flag, desc in efforts:
            tier = desc.split(" ", 1)[0].strip()
            if tier in seen_tiers:
                continue
            seen_tiers.append(tier)
            suffix = suffix_by_effort.get(tier, flag.lstrip("-"))
            marker = " (default)" if tier == default_effort or "(default)" in desc else ""
            effort_parts.append(f"-{suffix} {tier}{marker}")
        lines.append("")
        lines.append("Reasoning: " + "  ·  ".join(effort_parts))

    if options:
        lines.append("")
        lines.append("Options")
        for label, description in options:
            short_desc = description.split(";", 1)[0].strip() if description else ""
            lines.append(f"  {label:<22} {short_desc}".rstrip())

    result = "\n".join(lines).rstrip()
    print(f"lines={len(lines)}", file=sys.stderr)
    return result


def render_kitty_guide_from_text(
    parser: argparse.ArgumentParser,
    screen_text: str,
) -> str:
    """Parse a Kitty screen capture and render the matching ACC launcher tooltip.

    Parameters: parser - live dispatcher parser; screen_text - visible Kitty terminal text.
    Returns: formatted tooltip text, or an empty string if no ACC launcher command is active.
    """
    print(f"parser={parser} screen_text_len={len(screen_text or '')}", file=sys.stderr)
    tokens = extract_kitty_command_tokens(screen_text)
    if not tokens:
        print("", file=sys.stderr)
        return ""
    result = render_kitty_command_guide(parser, tokens[0], tokens[1:])
    print(f"len={len(result)}", file=sys.stderr)
    return result
